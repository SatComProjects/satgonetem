"""Unit tests for satgonetem.services.satcom_event_bridge."""

from __future__ import annotations

import asyncio
import datetime

import pytest
from sat_com_application.event_bus.bus import EventBus
from sat_com_application.event_bus.events import (
    EventType,
    GSLCreatedEvent,
    GSLRemovedEvent,
    GSLUpdatedEvent,
    ISLCreatedEvent,
    ISLRemovedEvent,
    ISLUpdatedEvent,
    UTLCreatedEvent,
    UTLRemovedEvent,
    UTLUpdatedEvent,
)

from satgonetem.services.satcom_event_bridge import (
    NormalizedLinkEvent,
    SatComEventBridge,
    TickDelta,
    normalize_satcom_event,
)

T0 = datetime.datetime(2026, 1, 1, 0, 0, 0)
T1 = datetime.datetime(2026, 1, 1, 0, 1, 0)


class TestNormalizeSatcomEvent:
    """Normalization across ISL, GSL, and UTL event schemas."""

    def test_normalizes_isl_created(self):
        event = ISLCreatedEvent(
            link_id="abc123",
            sim_time=T0,
            satellite_a_id=1,
            satellite_b_id=2,
            direction="ORBITAL",
            distance_km=1250.5,
        )
        normalized = normalize_satcom_event(event)
        assert isinstance(normalized, NormalizedLinkEvent)
        assert normalized.action == "created"
        assert normalized.link_type == "InterSatelliteLink"
        assert normalized.key == frozenset(("Sat1", "Sat2"))
        assert normalized.link_id == "abc123"
        assert normalized.src_uid == 1
        assert normalized.dst_uid == 2
        assert normalized.distance_km == pytest.approx(1250.5)
        assert normalized.direction == "ORBITAL"
        assert normalized.sim_time == T0

    def test_normalizes_isl_updated_with_temporary_unavailable(self):
        event = ISLUpdatedEvent(
            link_id="abc123",
            sim_time=T1,
            satellite_a_id=1,
            satellite_b_id=2,
            distance_km=1300.0,
            temporary_unavailable=True,
            recovery_time=T1,
        )
        normalized = normalize_satcom_event(event)
        assert normalized is not None
        assert normalized.action == "updated"
        assert normalized.temporary_unavailable is True
        assert normalized.recovery_time == T1

    def test_normalizes_gsl_created_and_updated_field_asymmetry(self):
        created = GSLCreatedEvent(
            link_id="gsl1",
            sim_time=T0,
            satellite_id=5,
            ground_station_id=10,
            distance_km=750.0,
            elevation_angle=35.2,
            estimated_duration=420.0,
            estimated_disconnection_time=T1,
        )
        updated = GSLUpdatedEvent(
            link_id="gsl1",
            sim_time=T1,
            satellite_id=5,
            ground_station_id=10,
            distance_km=710.0,
            elevation_above_horizon_angle=42.5,
            estimated_link_duration=360.0,
            estimated_disconnection_time=T1,
        )
        norm_created = normalize_satcom_event(created)
        norm_updated = normalize_satcom_event(updated)
        assert norm_created is not None
        assert norm_updated is not None
        assert norm_created.key == frozenset(("Sat5", "Gnd10"))
        assert norm_created.elevation_deg == pytest.approx(35.2)
        assert norm_created.estimated_duration_s == pytest.approx(420.0)
        assert norm_updated.key == frozenset(("Sat5", "Gnd10"))
        assert norm_updated.elevation_deg == pytest.approx(42.5)
        assert norm_updated.estimated_duration_s == pytest.approx(360.0)

    def test_sentinel_minus_one_values_normalized_to_none(self):
        event = GSLUpdatedEvent(
            link_id="gsl2",
            satellite_id=3,
            ground_station_id=9,
            distance_km=-1,
            elevation_above_horizon_angle=-1,
            estimated_link_duration=-1,
        )
        normalized = normalize_satcom_event(event)
        assert normalized is not None
        assert normalized.distance_km is None
        assert normalized.elevation_deg is None
        assert normalized.estimated_duration_s is None

    def test_normalizes_utl_events(self):
        created = UTLCreatedEvent(
            link_id="utl1",
            satellite_id=4,
            user_terminal_id=20,
            elevation_above_horizon_angle=25.0,
            estimated_link_duration=180.0,
        )
        updated = UTLUpdatedEvent(
            link_id="utl1",
            satellite_id=4,
            user_terminal_id=20,
            distance_km=900.0,
            elevation_above_horizon_angle=30.0,
            estimated_link_duration=150.0,
        )
        removed = UTLRemovedEvent(
            link_id="utl1",
            satellite_id=4,
            user_terminal_id=20,
        )
        norm_c = normalize_satcom_event(created)
        norm_u = normalize_satcom_event(updated)
        norm_r = normalize_satcom_event(removed)
        assert norm_c is not None and norm_c.link_type == "UserTerminalLink"
        assert norm_c.key == frozenset(("Sat4", "Gnd20"))
        assert norm_c.distance_km is None
        assert norm_u is not None and norm_u.distance_km == pytest.approx(900.0)
        assert norm_r is not None and norm_r.action == "removed"

    def test_unknown_event_returns_none(self):
        assert normalize_satcom_event(object()) is None


class TestSatComEventBridge:
    """Subscription, coalescing, draining, validation, and observers."""

    def test_rejects_invalid_event_bus(self):
        with pytest.raises(TypeError, match="event_bus"):
            SatComEventBridge(None)
        with pytest.raises(TypeError, match="event_bus"):
            SatComEventBridge(object())

    def test_subscribes_and_drains_published_events(self):
        bus = EventBus()
        bridge = SatComEventBridge(bus)

        asyncio.run(
            bus.publish(
                GSLCreatedEvent(
                    link_id="g1",
                    satellite_id=1,
                    ground_station_id=10,
                    distance_km=800.0,
                    elevation_angle=30.0,
                )
            )
        )
        asyncio.run(
            bus.publish(
                ISLRemovedEvent(
                    link_id="i1",
                    satellite_a_id=1,
                    satellite_b_id=2,
                )
            )
        )

        delta = bridge.drain()
        assert isinstance(delta, TickDelta)
        assert not delta.is_empty
        assert frozenset(("Sat1", "Gnd10")) in delta.created
        assert frozenset(("Sat1", "Sat2")) in delta.removed
        assert delta.counts == {"created": 1, "updated": 0, "removed": 1}
        assert len(delta.raw_events) == 2

        # Second drain is empty.
        second = bridge.drain()
        assert second.is_empty
        assert second.counts == {"created": 0, "updated": 0, "removed": 0}

    def test_coalesces_created_then_updated_into_created_with_latest_metrics(self):
        bus = EventBus()
        bridge = SatComEventBridge(bus)

        asyncio.run(
            bus.publish(
                GSLCreatedEvent(
                    link_id="g1",
                    satellite_id=1,
                    ground_station_id=10,
                    distance_km=800.0,
                    elevation_angle=30.0,
                )
            )
        )
        asyncio.run(
            bus.publish(
                GSLUpdatedEvent(
                    link_id="g1",
                    satellite_id=1,
                    ground_station_id=10,
                    distance_km=750.0,
                    elevation_above_horizon_angle=38.0,
                )
            )
        )

        delta = bridge.drain()
        key = frozenset(("Sat1", "Gnd10"))
        assert key in delta.created
        assert key not in delta.updated
        assert delta.created[key].action == "created"
        assert delta.created[key].distance_km == pytest.approx(750.0)
        assert delta.created[key].elevation_deg == pytest.approx(38.0)

    def test_coalesces_created_then_removed_into_noop(self):
        bus = EventBus()
        bridge = SatComEventBridge(bus)

        asyncio.run(
            bus.publish(
                ISLCreatedEvent(link_id="i1", satellite_a_id=1, satellite_b_id=2)
            )
        )
        asyncio.run(
            bus.publish(
                ISLRemovedEvent(link_id="i1", satellite_a_id=1, satellite_b_id=2)
            )
        )

        delta = bridge.drain()
        assert delta.created == {}
        assert delta.updated == {}
        assert delta.removed == {}

    def test_coalesces_removed_then_created_into_created(self):
        bus = EventBus()
        bridge = SatComEventBridge(bus)

        asyncio.run(
            bus.publish(
                GSLRemovedEvent(link_id="g1", satellite_id=1, ground_station_id=10)
            )
        )
        asyncio.run(
            bus.publish(
                GSLCreatedEvent(
                    link_id="g2",
                    satellite_id=1,
                    ground_station_id=10,
                    distance_km=600.0,
                )
            )
        )

        delta = bridge.drain()
        key = frozenset(("Sat1", "Gnd10"))
        assert key in delta.created
        assert key not in delta.removed
        assert delta.created[key].link_id == "g2"

    def test_coalesces_updated_then_removed_into_removed(self):
        bus = EventBus()
        bridge = SatComEventBridge(bus)

        asyncio.run(
            bus.publish(
                ISLUpdatedEvent(
                    link_id="i1", satellite_a_id=1, satellite_b_id=2, distance_km=500.0
                )
            )
        )
        asyncio.run(
            bus.publish(
                ISLRemovedEvent(link_id="i1", satellite_a_id=1, satellite_b_id=2)
            )
        )

        delta = bridge.drain()
        key = frozenset(("Sat1", "Sat2"))
        assert key in delta.removed
        assert key not in delta.updated

    def test_clear_discards_buffered_events(self):
        bus = EventBus()
        bridge = SatComEventBridge(bus)

        asyncio.run(
            bus.publish(
                ISLCreatedEvent(link_id="i1", satellite_a_id=1, satellite_b_id=2)
            )
        )
        bridge.clear()
        assert bridge.drain().is_empty

    def test_listeners_receive_events_and_errors_are_isolated(self):
        bus = EventBus()
        bridge = SatComEventBridge(bus)
        seen: list[NormalizedLinkEvent] = []

        def broken_listener(_event: NormalizedLinkEvent) -> None:
            raise RuntimeError("observer failure")

        def good_listener(event: NormalizedLinkEvent) -> None:
            seen.append(event)

        with pytest.raises(TypeError, match="callable"):
            bridge.add_listener("not-callable")  # type: ignore[arg-type]

        bridge.add_listener(broken_listener)
        bridge.add_listener(good_listener)
        bridge.add_listener(good_listener)  # duplicate ignored

        asyncio.run(
            bus.publish(
                ISLCreatedEvent(link_id="i1", satellite_a_id=1, satellite_b_id=2)
            )
        )
        assert len(seen) == 1
        assert seen[0].link_id == "i1"

        bridge.remove_listener(good_listener)
        asyncio.run(
            bus.publish(
                ISLRemovedEvent(link_id="i1", satellite_a_id=1, satellite_b_id=2)
            )
        )
        assert len(seen) == 1

    def test_subscribes_to_all_nine_link_event_types(self):
        bus = EventBus()
        SatComEventBridge(bus)
        expected = {
            EventType.ISL_CREATED,
            EventType.ISL_UPDATED,
            EventType.ISL_REMOVED,
            EventType.GSL_CREATED,
            EventType.GSL_UPDATED,
            EventType.GSL_REMOVED,
            EventType.UTL_CREATED,
            EventType.UTL_UPDATED,
            EventType.UTL_REMOVED,
        }
        assert expected.issubset(set(bus._listeners.keys()))
