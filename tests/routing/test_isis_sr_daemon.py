"""Tests for the FRR IS-IS SR-MPLS daemon and config builder."""

from __future__ import annotations

import logging
from unittest.mock import MagicMock

import pytest

from satgonetem.models.interface import Interface
from satgonetem.models.node import Node
from satgonetem.routing.frr_service import FRR_CONFIG_PATH, FRR_INIT_SCRIPT
from satgonetem.routing.isis_sr_daemon import (
    ISIS_HELLO_INTERVAL,
    ISIS_HELLO_MULTIPLIER,
    ISIS_INSTANCE,
    SR_GLOBAL_BLOCK_HIGH,
    SR_GLOBAL_BLOCK_LOW,
    ISISSRDaemon,
    _apply_config,
    _build_isis_sr_config,
)

pytestmark = pytest.mark.unit


def make_node(
    name: str = "Sat0", loopback_ip: str = "10.0.0.1", node_id: int = 1
) -> Node:
    node = Node(name)
    node.id = node_id
    node.loopback.ipv4 = loopback_ip
    node.execute_command = MagicMock()
    return node


def make_iface(iname: str, peer_name: str, ip: str = "10.1.0.0") -> Interface:
    iface = Interface(name=iname)
    iface.ipv4 = ip
    iface.peer = MagicMock()
    iface.peer.name = peer_name
    return iface


def test_build_isis_sr_config_core_directives():
    node = make_node("Sat3", loopback_ip="10.0.0.3", node_id=3)
    node.interfaces = [
        make_iface("Sat3.1", "Sat4"),
        make_iface("Sat3.2", "Gnd0"),
    ]
    config = _build_isis_sr_config(node)

    assert "frr defaults traditional" in config
    assert "hostname Sat3" in config
    assert "service integrated-vtysh-config" in config
    assert "interface lo" in config
    assert f"ip router isis {ISIS_INSTANCE}" in config
    assert "isis passive" in config
    assert "interface eth1" in config
    assert "! ISL to Sat4" in config
    assert "interface eth2" in config
    assert "! GSL to Gnd0" in config
    assert "isis network point-to-point" in config
    assert f"isis hello-interval {ISIS_HELLO_INTERVAL}" in config
    assert f"isis hello-multiplier {ISIS_HELLO_MULTIPLIER}" in config
    assert "isis bfd" in config
    assert f"router isis {ISIS_INSTANCE}" in config
    assert "net 49.0001.0100.0000.0003.00" in config
    assert "is-type level-2-only" in config
    assert "metric-style wide" in config
    assert "segment-routing on" in config
    assert (
        f"segment-routing global-block {SR_GLOBAL_BLOCK_LOW} {SR_GLOBAL_BLOCK_HIGH}"
        in config
    )
    assert "segment-routing prefix 10.0.0.3/32 index 3" in config


def test_apply_config_uses_frr():
    node = make_node()
    _apply_config(node, "config content")
    cmd = node.execute_command.call_args[0][0]

    assert "bird" not in cmd
    assert FRR_CONFIG_PATH in cmd
    assert FRR_INIT_SCRIPT in cmd


def test_stop_node_uses_frrinit_stop():
    node = make_node()
    daemon = ISISSRDaemon(MagicMock())
    daemon._stop_node(node)

    node.execute_command.assert_called_once_with(
        f"{FRR_INIT_SCRIPT} stop 2>/dev/null || true"
    )


def test_init_fails_fast_when_frr_lacks_isis(caplog):
    node = make_node()
    node.execute_command.side_effect = RuntimeError("isisd not found")
    topology = MagicMock()
    topology.get_satellites.return_value = [node]
    topology.get_ground_stations.return_value = []
    daemon = ISISSRDaemon(topology)

    with caplog.at_level(logging.ERROR):
        assert daemon.init(max_workers=1) is False

    assert "FRR with isisd" in caplog.text
    assert node.execute_command.call_count == 1


def test_init_proceeds_when_probe_passes():
    node = make_node()
    topology = MagicMock()
    topology.get_satellites.return_value = [node]
    topology.get_ground_stations.return_value = []
    daemon = ISISSRDaemon(topology)
    daemon._init_node = MagicMock()

    assert daemon.init(max_workers=1) is True
    daemon._init_node.assert_called_once_with(node)


def test_init_node_enables_mpls_assigns_ips_and_applies_frr():
    node = make_node("Sat1", loopback_ip="10.0.0.2", node_id=2)
    node.interfaces = [make_iface("Sat1.1", "Sat2", ip="10.1.0.0")]
    daemon = ISISSRDaemon(MagicMock())

    daemon._init_node(node)

    cmds = [call.args[0] for call in node.execute_command.call_args_list]
    assert len(cmds) == 3
    assert "net.mpls.platform_labels=1048575" in cmds[0]
    assert "ip -force -batch -" in cmds[1]
    assert FRR_CONFIG_PATH in cmds[2]
