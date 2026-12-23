"""Tests for dual-stack IPv6 static, OSPF (OSPFv3), and IS-IS routing."""

from __future__ import annotations

import base64
from types import SimpleNamespace

import networkx as nx

from satgonetem.models.ground_station import GroundStation
from satgonetem.models.interface import Interface
from satgonetem.models.satellite import Satellite
from satgonetem.proto import netem_pb2
from satgonetem.routing.commands import (
    assign_ips,
    build_ipv6_batch_command,
    enable_ipv6_forwarding,
    encode_ipv6_batch,
)
from satgonetem.routing.isis_sr_daemon import ISISSRDaemon, _build_isis_sr_config
from satgonetem.routing.ospf_daemon import OSPFDaemon, _build_ospf_config
from satgonetem.routing.static_daemon import StaticRoutingDaemon


def _wire_dual_stack_pair(
    *,
    ipv6_enabled: bool = True,
    assign_ipv6: bool = True,
):
    gnd0 = GroundStation("Gnd0")
    gnd1 = GroundStation("Gnd1")
    sat2 = Satellite("Sat2")

    gnd0.loopback.set_ipv4("10.0.0.1", 32)
    gnd1.loopback.set_ipv4("10.0.16.1", 32)
    sat2.loopback.set_ipv4("10.128.0.1", 32)

    if assign_ipv6:
        gnd0.loopback.set_ipv6("fd00:1::1", 128)
        gnd1.loopback.set_ipv6("fd00:1:0:1::1", 128)
        sat2.loopback.set_ipv6("fd00:2::1", 128)

    # Gnd0 <-> Sat2
    i_g0 = Interface(name="Gnd0.2")
    i_g0.iname = "eth0"
    i_s2_g0 = Interface(name="Sat2.0")
    i_s2_g0.iname = "eth0"
    i_g0.set_ipv4("10.0.0.4", 31)
    i_s2_g0.set_ipv4("10.0.0.5", 31)
    if assign_ipv6:
        i_g0.set_ipv6("fd00:1::4", 127)
        i_s2_g0.set_ipv6("fd00:1::5", 127)
    i_g0.peer = i_s2_g0
    i_s2_g0.peer = i_g0
    gnd0.interfaces.append(i_g0)
    sat2.interfaces.append(i_s2_g0)

    # Sat2 <-> Gnd1
    i_s2_g1 = Interface(name="Sat2.1")
    i_s2_g1.iname = "eth1"
    i_g1 = Interface(name="Gnd1.2")
    i_g1.iname = "eth0"
    i_g1.set_ipv4("10.0.16.4", 31)
    i_s2_g1.set_ipv4("10.0.16.5", 31)
    if assign_ipv6:
        i_g1.set_ipv6("fd00:1:0:1::4", 127)
        i_s2_g1.set_ipv6("fd00:1:0:1::5", 127)
    i_s2_g1.peer = i_g1
    i_g1.peer = i_s2_g1
    sat2.interfaces.append(i_s2_g1)
    gnd1.interfaces.append(i_g1)

    graph = nx.Graph()
    graph.add_edge(0, 2, weight=10.0)
    graph.add_edge(2, 1, weight=10.0)

    executed: dict[str, list[str]] = {n.name: [] for n in (gnd0, gnd1, sat2)}
    for node in (gnd0, gnd1, sat2):
        node.execute_command = lambda cmd, _n=node.name, **kw: (
            executed[_n].append(cmd) or ""
        )

    topology = SimpleNamespace(
        satellites={2: sat2},
        ground_stations={0: gnd0, 1: gnd1},
        links={},
        status=True,
        use_file_routes=False,
        project_name="test",
        current_time_step=0,
        interface_version=1,
        ipv6_enabled=ipv6_enabled,
        get_satellites=lambda: [sat2],
        get_ground_stations=lambda: [gnd0, gnd1],
        get_current_graph=lambda: graph,
        _get_interface_to_peer=lambda node, peer_id: None,
    )
    return topology, gnd0, gnd1, sat2, executed


class _FakeGrpcClient:
    def __init__(self) -> None:
        self.requests: list[netem_pb2.RouteInstallRequest] = []

    def RouteInstall(self, request: netem_pb2.RouteInstallRequest):
        self.requests.append(request)
        resp = netem_pb2.RouteInstallResponse(
            status=netem_pb2.Status(code=netem_pb2.StatusCode.OK)
        )
        for name, batch in request.nodes.items():
            resp.results[name].CopyFrom(
                netem_pb2.RouteInstallResult(
                    status=netem_pb2.Status(code=netem_pb2.StatusCode.OK),
                    applied=len(batch.routes),
                )
            )
        return resp


class TestCommandsIPv6:
    def test_encode_ipv6_batch_uses_ip_minus_6(self) -> None:
        cmd = encode_ipv6_batch(["route replace fd00:1::1/128 via fd00:2::5 dev eth0"])
        assert "ip -6 -force -batch -" in cmd
        encoded = cmd.split()[1]
        assert base64.b64decode(encoded).decode() == (
            "route replace fd00:1::1/128 via fd00:2::5 dev eth0"
        )

    def test_assign_ips_pushes_ipv4_and_ipv6_when_present(self) -> None:
        _, gnd0, _, _, executed = _wire_dual_stack_pair(ipv6_enabled=True)
        assert build_ipv6_batch_command(gnd0) is not None
        assign_ips(gnd0)
        assert any("ip -force -batch -" in cmd for cmd in executed["Gnd0"])
        assert any("ip -6 -force -batch -" in cmd for cmd in executed["Gnd0"])

    def test_enable_ipv6_forwarding_sets_sysctl(self) -> None:
        _, gnd0, _, _, executed = _wire_dual_stack_pair(ipv6_enabled=True)
        enable_ipv6_forwarding(gnd0)
        assert any("net.ipv6.conf.all.forwarding=1" in cmd for cmd in executed["Gnd0"])


class TestStaticRoutingIPv6:
    def test_init_installs_ipv4_and_ipv6_routes_via_route_install(self) -> None:
        topology, gnd0, gnd1, sat2, executed = _wire_dual_stack_pair(ipv6_enabled=True)
        client = _FakeGrpcClient()
        for node in (gnd0, gnd1, sat2):
            node.grpc_client = client
            node.project_id = "prj1"

        daemon = StaticRoutingDaemon(topology)
        assert daemon.init(max_workers=2) is True

        # Both tables populated on Gnd0 (toward Gnd1)
        assert [e.destination for e in gnd0.ipv4_routing_table] == ["10.0.16.1"]
        assert [e.destination for e in gnd0.ipv6_routing_table] == ["fd00:1:0:1::1"]
        assert gnd0.ipv6_routing_table[0].protocol == "ipv6"
        assert gnd0.ipv6_routing_table[0].prefix == 128
        assert gnd0.ipv6_routing_table[0].gateway == "fd00:1::5"

        # RouteInstall RPC contains both /32 and /128 destinations
        assert len(client.requests) == 1
        gnd0_routes = client.requests[0].nodes["Gnd0"].routes
        destinations = {r.destination for r in gnd0_routes}
        assert "10.0.16.1/32" in destinations
        assert "fd00:1:0:1::1/128" in destinations

        # IPv6 forwarding enabled on nodes
        assert any("net.ipv6.conf.all.forwarding=1" in c for c in executed["Sat2"])

    def test_legacy_fallback_splits_ipv4_and_ipv6_batches(self) -> None:
        topology, gnd0, gnd1, sat2, executed = _wire_dual_stack_pair(ipv6_enabled=True)
        daemon = StaticRoutingDaemon(topology)
        assert daemon.init(max_workers=2) is True

        gnd0_cmds = executed["Gnd0"]
        assert any("ip -force -batch -" in cmd for cmd in gnd0_cmds)
        assert any("ip -6 -force -batch -" in cmd for cmd in gnd0_cmds)

    def test_remove_deletes_and_clears_both_ipv4_and_ipv6_tables(self) -> None:
        topology, gnd0, gnd1, sat2, _ = _wire_dual_stack_pair(ipv6_enabled=True)
        client = _FakeGrpcClient()
        for node in (gnd0, gnd1, sat2):
            node.grpc_client = client
            node.project_id = "prj1"

        daemon = StaticRoutingDaemon(topology)
        assert daemon.init(max_workers=2) is True
        daemon.remove(max_workers=2)

        assert gnd0.ipv4_routing_table == []
        assert gnd0.ipv6_routing_table == []
        assert gnd0.ipv6_previous_routing_table == []

        delete_req = client.requests[-1]
        gnd0_deleted = {
            r.destination
            for r in delete_req.nodes["Gnd0"].routes
            if r.action == netem_pb2.ROUTE_DELETE
        }
        assert "10.0.16.1/32" in gnd0_deleted
        assert "fd00:1:0:1::1/128" in gnd0_deleted

    def test_ipv6_disabled_leaves_ipv6_tables_empty(self) -> None:
        topology, gnd0, _, _, executed = _wire_dual_stack_pair(
            ipv6_enabled=False, assign_ipv6=False
        )
        daemon = StaticRoutingDaemon(topology)
        assert daemon.init(max_workers=2) is True
        assert gnd0.ipv6_routing_table == []
        assert not any("ip -6 -force -batch -" in cmd for cmd in executed["Gnd0"])

    def test_ipv6_enabled_without_ipv6_addresses_raises_clear_error(self) -> None:
        topology, _, _, _, _ = _wire_dual_stack_pair(
            ipv6_enabled=True, assign_ipv6=False
        )
        daemon = StaticRoutingDaemon(topology)
        assert daemon.init(max_workers=2) is False


class TestFRRDaemonsIPv6:
    def test_ospf_config_includes_ospf6_when_ipv6_enabled(self) -> None:
        _, gnd0, _, _, _ = _wire_dual_stack_pair(ipv6_enabled=True)
        cfg_v4 = _build_ospf_config(gnd0, ipv6_enabled=False)
        cfg_v6 = _build_ospf_config(gnd0, ipv6_enabled=True)

        assert "router ospf6" not in cfg_v4
        assert "ipv6 forwarding" not in cfg_v4

        assert "ipv6 forwarding" in cfg_v6
        assert "ipv6 ospf6 area 0" in cfg_v6
        assert "ipv6 ospf6 passive" in cfg_v6
        assert "ipv6 ospf6 network point-to-point" in cfg_v6
        assert "router ospf6" in cfg_v6
        assert f"ospf6 router-id {gnd0.loopback.ipv4}" in cfg_v6

    def test_ospf_daemon_init_node_enables_ipv6_forwarding(self) -> None:
        topology, gnd0, _, _, executed = _wire_dual_stack_pair(ipv6_enabled=True)
        daemon = OSPFDaemon(topology)
        daemon._init_node(gnd0)
        assert any("net.ipv6.conf.all.forwarding=1" in c for c in executed["Gnd0"])
        assert any("ip -6 -force -batch -" in c for c in executed["Gnd0"])

    def test_isis_config_includes_ipv6_router_isis_when_enabled(self) -> None:
        _, gnd0, _, _, _ = _wire_dual_stack_pair(ipv6_enabled=True)
        cfg_v4 = _build_isis_sr_config(gnd0, ipv6_enabled=False)
        cfg_v6 = _build_isis_sr_config(gnd0, ipv6_enabled=True)

        assert "ipv6 router isis" not in cfg_v4
        assert "ipv6 forwarding" not in cfg_v4

        assert "ipv6 forwarding" in cfg_v6
        assert "ipv6 router isis 1" in cfg_v6

    def test_isis_daemon_init_node_enables_ipv6_forwarding(self) -> None:
        topology, gnd0, _, _, executed = _wire_dual_stack_pair(ipv6_enabled=True)
        daemon = ISISSRDaemon(topology)
        daemon._init_node(gnd0)
        assert any("net.ipv6.conf.all.forwarding=1" in c for c in executed["Gnd0"])
        assert any("ip -6 -force -batch -" in c for c in executed["Gnd0"])
