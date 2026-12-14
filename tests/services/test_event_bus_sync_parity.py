"""Parity and behavioral tests for event-driven TopologySyncMixin."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

import pytest

from satgonetem.models.ground_station import GroundStation
from satgonetem.models.link import Link
from satgonetem.models.satellite import Satellite
from satgonetem.services.network_config import NetworkConfig
from satgonetem.services.topology_satcom import TopologyManager

TEST_TOPOLOGY_PATH = (
    Path(__file__).resolve().parents[2] / "topology_files/test_topology.json"
)


def _link_snapshot(manager: TopologyManager) -> dict[frozenset[str], tuple[bool, int]]:
    """Return {link_key: (is_active, delay_ms)} for active/known links."""
    return {
        key: (bool(link.is_active), int(link.delay))
        for key, link in manager.links.items()
    }


def _assert_topology_parity(
    polling: TopologyManager,
    event_driven: TopologyManager,
    *,
    delay_tolerance_ms: int = 1,
) -> None:
    poll_snap = _link_snapshot(polling)
    ev_snap = _link_snapshot(event_driven)
    assert set(ev_snap.keys()) == set(poll_snap.keys())
    for key in poll_snap:
        poll_active, poll_delay = poll_snap[key]
        ev_active, ev_delay = ev_snap[key]
        assert ev_active == poll_active, f"Active mismatch for {key}"
        assert abs(ev_delay - poll_delay) <= delay_tolerance_ms, (
            f"Delay mismatch for {key}: event={ev_delay}ms vs poll={poll_delay}ms"
        )


class TestEventDrivenSyncParity:
    """Verify event-driven ticks match legacy polling across lifecycle operations."""

    def test_multi_tick_parity_with_polling(self):
        polling = TopologyManager.from_file(
            str(TEST_TOPOLOGY_PATH),
            network_config=NetworkConfig(update_time=30, use_event_bus=False),
        )
        event_driven = TopologyManager.from_file(
            str(TEST_TOPOLOGY_PATH),
            network_config=NetworkConfig(update_time=30, use_event_bus=True),
        )

        _assert_topology_parity(polling, event_driven)

        for _ in range(5):
            polling.update_simulation()
            event_driven.update_simulation()
            _assert_topology_parity(polling, event_driven)
            assert event_driven.last_tick_event_counts
            assert sum(event_driven.last_tick_event_counts.values()) > 0

    def test_event_driven_sync_does_not_call_full_sync_links_on_tick(self):
        mgr = TopologyManager.from_file(
            str(TEST_TOPOLOGY_PATH),
            network_config=NetworkConfig(update_time=30, use_event_bus=True),
        )
        with patch.object(
            mgr,
            "_sync_links",
            side_effect=AssertionError("should not poll _sync_links"),
        ):
            mgr.update_simulation()

        assert sum(mgr.last_tick_event_counts.values()) > 0

    def test_simulate_link_failure_parity(self):
        polling = TopologyManager.from_file(
            str(TEST_TOPOLOGY_PATH),
            network_config=NetworkConfig(update_time=30, use_event_bus=False),
        )
        event_driven = TopologyManager.from_file(
            str(TEST_TOPOLOGY_PATH),
            network_config=NetworkConfig(update_time=30, use_event_bus=True),
        )

        target_key = next(iter(polling.links.keys()))
        polling.simulate_link_failure(polling.links[target_key])
        event_driven.simulate_link_failure(event_driven.links[target_key])

        _assert_topology_parity(polling, event_driven)
        assert target_key not in event_driven.links

    def test_move_to_time_and_reset_simulation_parity(self):
        polling = TopologyManager.from_file(
            str(TEST_TOPOLOGY_PATH),
            network_config=NetworkConfig(update_time=30, use_event_bus=False),
        )
        event_driven = TopologyManager.from_file(
            str(TEST_TOPOLOGY_PATH),
            network_config=NetworkConfig(update_time=30, use_event_bus=True),
        )

        target_time = polling.start_time + timedelta(minutes=5)
        polling.move_to_time(target_time)
        event_driven.move_to_time(target_time)
        _assert_topology_parity(polling, event_driven)

        polling.reset_simulation()
        event_driven.reset_simulation()
        _assert_topology_parity(polling, event_driven)

    def test_topology_event_listener_receives_tick_events_and_requires_bus(self):
        disabled = TopologyManager.from_file(
            str(TEST_TOPOLOGY_PATH),
            network_config=NetworkConfig(update_time=30, use_event_bus=False),
        )
        with pytest.raises(RuntimeError, match="Event bus is not enabled"):
            disabled.add_topology_event_listener(lambda _evt: None)

        mgr = TopologyManager.from_file(
            str(TEST_TOPOLOGY_PATH),
            network_config=NetworkConfig(update_time=30, use_event_bus=True),
        )
        seen = []
        mgr.add_topology_event_listener(seen.append)
        mgr.update_simulation()
        assert len(seen) > 0

        count_before = len(seen)
        mgr.remove_topology_event_listener(seen.append)
        mgr.update_simulation()
        assert len(seen) == count_before


class TestLinkElevationOverride:
    """Verify Link.update_distance_and_delay accepts event-supplied elevation."""

    def test_update_distance_and_delay_uses_supplied_elevation_for_budget(self):
        sat = Satellite("Sat1")
        sat.position = {"latitude": 0.0, "longitude": 0.0, "altitude": 550_000.0}
        gs = GroundStation("Gnd1")
        gs.position = {"latitude": 0.0, "longitude": 0.0, "altitude": 0.0}
        link = Link(
            source=sat,
            target=gs,
            distance=600_000.0,
            type="GroundStationLink",
            use_budget=True,
        )

        with patch.object(
            link,
            "_compute_elevation_angle",
            side_effect=AssertionError("should reuse supplied elevation"),
        ):
            link.update_distance_and_delay(580_000.0, elevation_deg=45.0)

        assert link.distance == pytest.approx(580_000.0)
        assert link.elevation_deg == pytest.approx(45.0)
