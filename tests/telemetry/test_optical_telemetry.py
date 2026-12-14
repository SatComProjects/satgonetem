"""Unit tests for optical ISL telemetry serialization and optical_test_topology.json."""

from __future__ import annotations

import warnings
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

from sat_com_model.models import OpticalInterSatelliteLinkModel

from satgonetem.data import sample_topology_names, topology_files_dir
from satgonetem.models.link import (
    Link,
    OpticalEndpointMetrics,
    OpticalLinkMetrics,
)
from satgonetem.models.satellite import Satellite
from satgonetem.services.topology_satcom import TopologyManager
from satgonetem.telemetry.collector import MetricsCollector

REPO_ROOT = Path(__file__).resolve().parents[2]


def _sat(
    name: str, lat: float = 0.0, lon: float = 0.0, alt: float = 550.0
) -> Satellite:
    sat = Satellite(name)
    sat.position = {"latitude": lat, "longitude": lon, "altitude": alt}
    return sat


def test_metrics_collector_emits_optical_block_when_populated() -> None:
    link = Link(
        _sat("Sat1"), _sat("Sat2"), distance=1_200_000.0, type="InterSatelliteLink"
    )
    recovery = datetime(2024, 1, 1, 0, 5, tzinfo=timezone.utc)
    link.temporary_unavailable = True
    link.recovery_time = recovery
    link.optical_metrics = OpticalLinkMetrics(
        model="advanced",
        terminal_a_id="t1",
        terminal_b_id="t2",
        range_rate_km_s=-0.2,
        los_min_altitude_km=450.0,
        source=OpticalEndpointMetrics(azimuth_deg=15.0, elevation_deg=-3.5),
    )
    plain = Link(
        _sat("Sat1"), _sat("Sat3"), distance=900_000.0, type="GroundStationLink"
    )

    topology = SimpleNamespace(
        links={
            frozenset(("Sat1", "Sat2")): link,
            frozenset(("Sat1", "Sat3")): plain,
        },
        satellites={},
        ground_stations={},
        current_time_step=1,
        update_time=5,
    )
    sample = MetricsCollector(topology).sample()
    by_pair = {(item["src"], item["dst"]): item for item in sample["links"]}

    assert "optical" not in by_pair[("Sat1", "Sat3")]
    optical_entry = by_pair[("Sat1", "Sat2")]["optical"]
    assert optical_entry["model"] == "advanced"
    assert optical_entry["terminal_a_id"] == "t1"
    assert optical_entry["terminal_b_id"] == "t2"
    assert optical_entry["temporary_unavailable"] is True
    assert optical_entry["recovery_time"] == recovery.isoformat()
    assert optical_entry["range_rate_km_s"] == -0.2
    assert optical_entry["los_min_altitude_km"] == 450.0
    assert optical_entry["source"] == {"azimuth_deg": 15.0, "elevation_deg": -3.5}


def test_optical_test_topology_loads_and_emits_optical_telemetry() -> None:
    assert "optical_test_topology.json" in sample_topology_names()
    pkg_path = topology_files_dir() / "optical_test_topology.json"
    repo_path = REPO_ROOT / "topology_files" / "optical_test_topology.json"
    assert pkg_path.is_file()
    assert repo_path.is_file()
    assert pkg_path.read_text(encoding="utf-8") == repo_path.read_text(encoding="utf-8")

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always", FutureWarning)
        tm = TopologyManager.from_file(str(pkg_path))

    future_warnings = [w for w in caught if issubclass(w.category, FutureWarning)]
    assert future_warnings == []
    assert tm.simulation_property is not None
    assert (
        tm.simulation_property.optical_inter_satellite_link_model
        is OpticalInterSatelliteLinkModel.ADVANCED
    )

    tm.init()
    tm.update_simulation()

    isls = [lk for lk in tm.links.values() if lk.type == "InterSatelliteLink"]
    assert len(isls) > 0
    assert all(lk.has_optical_metrics for lk in isls)

    sample = MetricsCollector(tm).sample()
    optical_links = [item for item in sample["links"] if "optical" in item]
    assert len(optical_links) == len(isls)
    assert all(item["optical"]["model"] == "advanced" for item in optical_links)
