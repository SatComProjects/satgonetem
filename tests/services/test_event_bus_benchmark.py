"""Benchmark comparing polling vs. sat_com_topology EventBus tick latency."""

from __future__ import annotations

import statistics
import time
from pathlib import Path

import pytest

from satgonetem.services.network_config import NetworkConfig
from satgonetem.services.topology_satcom import TopologyManager

DATA_DIR = Path(__file__).resolve().parents[2] / "satgonetem/data/topology_files"


def _measure_ticks(
    topology_path: Path, *, use_event_bus: bool, ticks: int = 10
) -> tuple[int, float, float]:
    mgr = TopologyManager.from_file(
        str(topology_path),
        network_config=NetworkConfig(update_time=30, use_event_bus=use_event_bus),
    )
    samples_ms: list[float] = []
    for _ in range(ticks):
        t0 = time.perf_counter()
        mgr.update_simulation()
        samples_ms.append((time.perf_counter() - t0) * 1000.0)
    return (
        len(mgr.links),
        statistics.median(samples_ms),
        sum(samples_ms) / len(samples_ms),
    )


@pytest.mark.benchmark
@pytest.mark.parametrize(
    "topology_name", ["test_topology.json", "iridium_topology.json"]
)
def test_event_bus_vs_polling_tick_benchmark(topology_name: str, capsys):
    topology_path = DATA_DIR / topology_name
    if not topology_path.is_file():
        pytest.skip(f"Topology fixture not found: {topology_path}")

    poll_links, poll_med, poll_mean = _measure_ticks(
        topology_path, use_event_bus=False, ticks=10
    )
    ev_links, ev_med, ev_mean = _measure_ticks(
        topology_path, use_event_bus=True, ticks=10
    )

    assert poll_links == ev_links
    with capsys.disabled():
        print(
            f"\n[{topology_name} | {poll_links} links] "
            f"polling: median={poll_med:.2f}ms mean={poll_mean:.2f}ms | "
            f"event_bus: median={ev_med:.2f}ms mean={ev_mean:.2f}ms | "
            f"ratio={ev_med / poll_med:.2f}x"
        )
