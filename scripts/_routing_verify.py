"""Shared harness for live routing verification scripts (OSPF, IS-IS, SR-MPLS)."""

from __future__ import annotations

import argparse
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from satgonetem.models.node import Node
from satgonetem.services.topology_satcom import NetworkConfig, TopologyManager
from satgonetem.traffic import PingConfig, PingStatus
from satgonetem.utils.project_builder import (
    add_custom_ground_station,
    create_and_load_simulation,
    create_custom_ground_station,
    create_custom_satellite,
    create_empty_project,
)

PING_TIMEOUT_SEC = 20.0
DEFAULT_CONVERGENCE_TIMEOUT_SEC = 30.0


@dataclass(frozen=True)
class VerifyTopology:
    """Nodes in the 4-node verification chain: Gnd0 -- Sat0 -- Sat1 -- Gnd1."""

    topology: TopologyManager
    sat0: Node
    sat1: Node
    gs0: Node
    gs1: Node

    @property
    def all_nodes(self) -> tuple[Node, ...]:
        return (self.gs0, self.sat0, self.sat1, self.gs1)


def _read_tle(path: str, count: int) -> list[dict[str, str]]:
    lines = Path(path).read_text(encoding="utf-8").splitlines()
    if len(lines) < count * 3:
        raise RuntimeError(f"{path} does not contain {count} TLE entries")
    return [
        {
            "name": lines[3 * index].strip(),
            "tle_line1": lines[3 * index + 1].strip(),
            "tle_line2": lines[3 * index + 2].strip(),
        }
        for index in range(count)
    ]


def _wait_for_ping(flow) -> object:
    deadline = time.time() + PING_TIMEOUT_SEC
    while flow.status() == PingStatus.RUNNING and time.time() < deadline:
        time.sleep(0.2)
    if flow.status() != PingStatus.DONE:
        raise RuntimeError(f"ping did not finish: {flow.status()}")
    return flow.results()


def wait_until(
    description: str,
    predicate: Callable[[], bool],
    timeout_sec: float,
    poll_interval_sec: float = 0.5,
) -> None:
    """Poll *predicate* until it returns True or *timeout_sec* elapses."""
    deadline = time.time() + timeout_sec
    last_error: Exception | None = None
    while time.time() < deadline:
        try:
            if predicate():
                return
            last_error = None
        except Exception as exc:  # noqa: BLE001
            last_error = exc
        time.sleep(poll_interval_sec)
    detail = f" (last error: {last_error})" if last_error is not None else ""
    raise RuntimeError(
        f"Timed out after {timeout_sec:.1f}s waiting for {description}{detail}"
    )


def build_chain_topology(simulation_name: str) -> VerifyTopology:
    """Build a 4-node linear chain: Paris(gs0) -- Sat0 -- Sat1 -- Madrid(gs1)."""
    project = create_empty_project(
        simulation_name=simulation_name,
        start_date="03/11/2026 13:00:00",
        end_date="03/11/2026 13:10:00",
    )
    simulation = create_and_load_simulation(
        project.model_dump(), project.simulation_name
    )

    for tle in _read_tle("tle_files/oneweb.txt", 2):
        create_custom_satellite(tle, simulation)

    gs_paris = create_custom_ground_station("Paris", 48.8566, 2.3522, 0.035)
    gs_madrid = create_custom_ground_station("Madrid", 40.4168, -3.7038, 0.650)
    add_custom_ground_station(gs_paris, simulation)
    add_custom_ground_station(gs_madrid, simulation)
    simulation.update_ground_station_links()

    satcom_sats = simulation.get_satellites()
    satcom_gss = simulation.get_ground_stations()
    simulation.create_and_add_inter_satellite_link_connection(
        satcom_sats[0], satcom_sats[1]
    )
    simulation.create_and_add_ground_station_link_connection(
        satcom_sats[0], satcom_gss[0]
    )
    simulation.create_and_add_ground_station_link_connection(
        satcom_sats[1], satcom_gss[1]
    )

    topology = TopologyManager.from_simulation_manager(
        simulation, NetworkConfig(update_time=1)
    )
    sat0 = topology.satellites[satcom_sats[0].topology_uniq_id]
    sat1 = topology.satellites[satcom_sats[1].topology_uniq_id]
    gs0 = topology.ground_stations[satcom_gss[0].topology_uniq_id]
    gs1 = topology.ground_stations[satcom_gss[1].topology_uniq_id]
    topology.set_addressable_satellites([sat0, sat1])

    return VerifyTopology(
        topology=topology,
        sat0=sat0,
        sat1=sat1,
        gs0=gs0,
        gs1=gs1,
    )


def run_routing_verification(
    *,
    simulation_name: str,
    routing_method: str,
    transport: str,
    convergence_timeout: float,
    verify_control_plane: Callable[[VerifyTopology, float], None],
) -> int:
    """Start GoNetEm, initialize *routing_method*, verify state, and ping."""
    env = build_chain_topology(simulation_name)
    topology = env.topology

    try:
        print(f"[{routing_method}] starting GoNetEm ...", flush=True)
        topology.start_gonetem()

        if transport == "docker":
            missing = []
            for node in env.all_nodes:
                if node.container is None:
                    missing.append(node.name)
                node.grpc_client = None
            if missing:
                raise RuntimeError(
                    "launcher did not attach docker containers: " + ", ".join(missing)
                )

        print(f"[{routing_method}] pushing planned addresses ...", flush=True)
        topology.set_ip_addresses()

        print(f"[{routing_method}] initializing routing ...", flush=True)
        if topology.init_routing(routing_method=routing_method) < 0:
            raise RuntimeError(f"Routing initialization failed for {routing_method!r}")

        for node in env.all_nodes:
            print(
                f"  {node.name}: loopback={node.loopback.ipv4}/32 "
                f"links={[f'{i.get_iname()}={i.ipv4}/{i.prefix_len}' for i in node.interfaces]}",
                flush=True,
            )

        print(
            f"[{routing_method}] verifying control/forwarding plane ...",
            flush=True,
        )
        verify_control_plane(env, convergence_timeout)

        cases = (
            ("GS0 -> GS1 loopback (GSL+ISL+GSL)", env.gs0, env.gs1),
            ("GS1 -> GS0 loopback (GSL+ISL+GSL)", env.gs1, env.gs0),
            ("GS0 -> Sat1 loopback (GSL+ISL)", env.gs0, env.sat1),
            ("Sat0 -> Sat1 loopback (ISL)", env.sat0, env.sat1),
        )
        for label, source, destination in cases:
            flows = topology.ping(
                source,
                destination,
                PingConfig(count=3, interval_sec=0.2, preload=1),
            )
            result = _wait_for_ping(flows[0])
            print(
                f"  {label}: tx={result.packets_transmitted} "
                f"rx={result.packets_received} "
                f"loss={result.packet_loss_percent}% "
                f"rtt_avg={result.rtt_avg_ms} ms",
                flush=True,
            )
            if result.packets_received == 0:
                raise RuntimeError(f"{label}: no ICMP replies")

        print(f"OK: {routing_method} routing verified end-to-end", flush=True)
        return 0
    finally:
        try:
            topology.stop_gonetem()
        except Exception as exc:  # noqa: BLE001 - best-effort cleanup
            print(f"cleanup warning: {exc}", file=sys.stderr)


def parse_args(description: str) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument(
        "--transport",
        choices=("grpc", "docker"),
        default="grpc",
        help="command transport for container operations (default: grpc)",
    )
    parser.add_argument(
        "--convergence-timeout",
        type=float,
        default=DEFAULT_CONVERGENCE_TIMEOUT_SEC,
        help=(
            "seconds to wait for routing protocol convergence "
            f"(default: {DEFAULT_CONVERGENCE_TIMEOUT_SEC})"
        ),
    )
    return parser.parse_args()
