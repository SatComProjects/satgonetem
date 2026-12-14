"""Tests for IPv6 support in ping, iperf3, connectivity matrix, and scenarios."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest
import yaml

from satgonetem.connectivity import build_connectivity_matrix
from satgonetem.experiment.runner import ExperimentRunner
from satgonetem.experiment.scenario import Scenario, ScenarioError, TrafficSpec
from satgonetem.models.ground_station import GroundStation
from satgonetem.traffic.iperf3_config import Iperf3Config
from satgonetem.traffic.iperf3_flow import Iperf3Flow
from satgonetem.traffic.iperf3_io import _is_iperf3_server_listening
from satgonetem.traffic.iperf3_runner import run_iperf3_flow
from satgonetem.traffic.ping_utils import PingConfig, PingFlow, run_ping

_PING_OK_OUTPUT = """\
PING fd00:1:0:1::1(fd00:1:0:1::1) from fd00:1::1 : 56 data bytes
64 bytes from fd00:1:0:1::1: icmp_seq=1 ttl=64 time=12.3 ms

--- fd00:1:0:1::1 ping statistics ---
1 packets transmitted, 1 received, 0% packet loss, time 0ms
rtt min/avg/max/mdev = 12.300/12.300/12.300/0.000 ms
"""

_IPERF3_OK_JSON = json.dumps(
    {
        "start": {"connected": [], "test_start": {"protocol": "TCP"}},
        "intervals": [
            {
                "streams": [
                    {
                        "socket": 5,
                        "start": 0.0,
                        "end": 1.0,
                        "seconds": 1.0,
                        "bytes": 1_000_000,
                        "bits_per_second": 8_000_000.0,
                        "retransmits": 0,
                        "sender": True,
                    }
                ],
                "sum": {
                    "start": 0.0,
                    "end": 1.0,
                    "seconds": 1.0,
                    "bytes": 1_000_000,
                    "bits_per_second": 8_000_000.0,
                    "retransmits": 0,
                    "sender": True,
                },
            }
        ],
        "end": {
            "sum_sent": {
                "start": 0.0,
                "end": 1.0,
                "seconds": 1.0,
                "bytes": 1_000_000,
                "bits_per_second": 8_000_000.0,
                "retransmits": 0,
            },
            "sum_received": {
                "start": 0.0,
                "end": 1.0,
                "seconds": 1.0,
                "bytes": 1_000_000,
                "bits_per_second": 8_000_000.0,
            },
        },
    }
)


def _dual_stack_node(name: str, ipv4: str, ipv6: str = "") -> GroundStation:
    node = GroundStation(name)
    node.loopback.set_ipv4(ipv4, 32)
    if ipv6:
        node.loopback.set_ipv6(ipv6, 128)
    return node


class TestPingIPv6:
    def test_ping_config_rejects_invalid_ip_version(self) -> None:
        with pytest.raises(ValueError, match="ip_version"):
            PingConfig(ip_version=5)

    def test_ping_config_builds_ipv6_command(self) -> None:
        cmd = PingConfig(count=3, ip_version=6).build_command(
            "fd00:1:0:1::1", "fd00:1::1"
        )
        assert cmd.startswith("ping -6 -c 3")
        assert "-I fd00:1::1" in cmd
        assert cmd.endswith(" fd00:1:0:1::1")

    def test_run_ping_ipv6_uses_loopback_ipv6(self) -> None:
        src = _dual_stack_node("Gnd0", "10.0.0.1", "fd00:1::1")
        dst = _dual_stack_node("Gnd1", "10.0.16.1", "fd00:1:0:1::1")
        commands: list[str] = []
        src.execute_command = lambda cmd, **kw: commands.append(cmd) or _PING_OK_OUTPUT

        res = run_ping(src, dst, PingConfig(count=1, ip_version=6))
        assert res.reachable is True
        assert "ping -6 " in commands[0]
        assert "fd00:1::1" in commands[0]
        assert "fd00:1:0:1::1" in commands[0]

    def test_ping_flow_ipv6_raises_when_ipv6_missing(self) -> None:
        src = _dual_stack_node("Gnd0", "10.0.0.1", "")
        dst = _dual_stack_node("Gnd1", "10.0.16.1", "fd00:1:0:1::1")
        flow = PingFlow(src, dst, PingConfig(count=1, ip_version=6))
        with pytest.raises(ValueError, match="IPv6"):
            flow._execute()


class TestIperf3IPv6:
    def test_iperf3_config_rejects_invalid_ip_version(self) -> None:
        with pytest.raises(ValueError, match="ip_version"):
            Iperf3Config(ip_version=7)

    def test_iperf3_config_builds_ipv6_client_command(self) -> None:
        cmd = Iperf3Config(ip_version=6, duration=5).build_client_command(
            "fd00:1:0:1::1", "fd00:1::1", "/tmp/out.json"
        )
        assert " -6 " in cmd
        assert "fd00:1:0:1::1" in cmd
        assert "fd00:1::1" in cmd

    def test_server_listening_probe_brackets_ipv6_address(self) -> None:
        dst = _dual_stack_node("Gnd1", "10.0.16.1", "fd00:1:0:1::1")
        seen: list[str] = []
        dst.execute_command = lambda cmd, **kw: (
            seen.append(cmd) or "LISTEN 0 128 [fd00:1:0:1::1]:5201"
        )
        assert _is_iperf3_server_listening(dst, "fd00:1:0:1::1", 5201) is True
        assert "[fd00:1:0:1::1]:5201" in seen[0]

    def test_run_iperf3_flow_ipv6_uses_loopback_ipv6(self) -> None:
        src = _dual_stack_node("Gnd0", "10.0.0.1", "fd00:1::1")
        dst = _dual_stack_node("Gnd1", "10.0.16.1", "fd00:1:0:1::1")
        src_cmds: list[str] = []
        dst_cmds: list[str] = []

        def src_exec(cmd, **kw):
            src_cmds.append(cmd)
            if cmd.startswith("cat "):
                return _IPERF3_OK_JSON
            return ""

        def dst_exec(cmd, **kw):
            dst_cmds.append(cmd)
            if "ss -ltn" in cmd:
                return "LISTEN"
            return ""

        src.execute_command = src_exec
        dst.execute_command = dst_exec

        res = run_iperf3_flow(src, dst, Iperf3Config(duration=1, ip_version=6))
        assert res.avg_throughput_mbps > 0
        assert any("fd00:1:0:1::1" in c for c in dst_cmds)
        assert any(" -6 " in c and "fd00:1::1" in c for c in src_cmds)

    def test_iperf3_flow_ipv6_raises_when_ipv6_missing(self) -> None:
        src = _dual_stack_node("Gnd0", "10.0.0.1", "fd00:1::1")
        dst = _dual_stack_node("Gnd1", "10.0.16.1", "")
        flow = Iperf3Flow(src, dst, Iperf3Config(duration=1, ip_version=6))
        with pytest.raises(ValueError, match="IPv6"):
            flow._execute()


class TestConnectivityAndScenarioIPv6:
    def test_build_connectivity_matrix_forwards_ip_version_6(self) -> None:
        n0 = _dual_stack_node("Gnd0", "10.0.0.1", "fd00:1::1")
        n1 = _dual_stack_node("Gnd1", "10.0.16.1", "fd00:1:0:1::1")
        seen_versions: list[int] = []

        def fake_flow_factory(src, dst, cfg):
            seen_versions.append(cfg.ip_version)
            return SimpleNamespace(
                source=src,
                destination=dst,
                delay=0.0,
                results=lambda: SimpleNamespace(
                    reachable=True,
                    packets_transmitted=1,
                    packets_received=1,
                    packet_loss_percent=0.0,
                    rtt_min_ms=1.0,
                    rtt_avg_ms=1.0,
                    rtt_max_ms=1.0,
                ),
            )

        class _FakeScheduler:
            def __init__(self, flows, **kw):
                self._flows = flows

            def run(self):
                pass

            def join(self):
                pass

            def results(self, flow):
                return flow.results()

        matrix = build_connectivity_matrix(
            [n0, n1],
            ip_version=6,
            flow_factory=fake_flow_factory,
            scheduler_factory=_FakeScheduler,
        )
        assert len(matrix.results) == 2
        assert seen_versions == [6, 6]

    def test_traffic_spec_accepts_and_roundtrips_ip_version_6(self) -> None:
        spec = TrafficSpec.from_mapping(
            {"src": "Gnd0", "dst": "Gnd1", "tool": "ping", "ip_version": 6}
        )
        assert spec.ip_version == 6
        assert spec.to_dict()["ip_version"] == 6

    def test_traffic_spec_rejects_invalid_ip_version(self) -> None:
        with pytest.raises(ScenarioError, match="ip_version"):
            TrafficSpec.from_mapping(
                {"src": "Gnd0", "dst": "Gnd1", "tool": "ping", "ip_version": 5}
            )

    def test_scenario_rejects_ipv6_traffic_when_ipv6_disabled(self) -> None:
        raw = yaml.safe_dump(
            {
                "name": "bad-v6",
                "topology": "test_topology.json",
                "duration_s": 10,
                "network": {"ipv6_enabled": False},
                "traffic": [
                    {"src": "Gnd0", "dst": "Gnd1", "tool": "ping", "ip_version": 6}
                ],
            }
        )
        with pytest.raises(ScenarioError, match="ipv6_enabled"):
            Scenario.from_yaml(raw, "scenario.yaml")

    def test_runner_forwards_ip_version_to_ping_and_iperf3(self) -> None:
        raw = yaml.safe_dump(
            {
                "name": "v6-run",
                "topology": "test_topology.json",
                "duration_s": 10,
                "network": {"ipv6_enabled": True},
                "traffic": [
                    {"src": "Gnd0", "dst": "Gnd1", "tool": "ping", "ip_version": 6},
                    {
                        "src": "Gnd0",
                        "dst": "Gnd1",
                        "tool": "iperf3",
                        "duration_s": 5,
                        "ip_version": 6,
                    },
                ],
            }
        )
        scenario = Scenario.from_yaml(raw, "scenario.yaml")
        captured: list[tuple[str, int]] = []
        n0 = _dual_stack_node("Gnd0", "10.0.0.1", "fd00:1::1")
        n1 = _dual_stack_node("Gnd1", "10.0.16.1", "fd00:1:0:1::1")
        fake_topo = SimpleNamespace(
            get_node_by_name=lambda name: n0 if name == "Gnd0" else n1,
            ping=lambda s, d, cfg: captured.append(("ping", cfg.ip_version)) or [],
            run_iperf3=lambda s, d, cfg: (
                captured.append(("iperf3", cfg.ip_version)) or []
            ),
        )
        runner = ExperimentRunner(scenario)
        runner._create_flow(fake_topo, scenario.traffic[0])
        runner._create_flow(fake_topo, scenario.traffic[1])
        assert captured == [("ping", 6), ("iperf3", 6)]
