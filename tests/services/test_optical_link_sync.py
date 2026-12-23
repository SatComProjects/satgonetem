"""Unit tests for optical ISL factory extraction and polling sync."""

from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from sat_com_model.models import (
    InterSatelliteLinkDirection,
    OpticalConstraint,
    OpticalInterSatelliteLinkModel,
)
from sat_com_model.models import (
    Satellite as SatComSatellite,
)

from satgonetem.models.link import OpticalEndpointMetrics, OpticalLinkMetrics
from satgonetem.models.satellite import Satellite
from satgonetem.services.mixins.topology_sync import TopologySyncMixin
from satgonetem.services.satcom_link_factory import (
    apply_satcom_optical_state,
    create_link_from_satcom_link,
    extract_optical_metrics_from_satcom_link,
    is_satcom_link_active,
)


def _make_sat(uid: int, lat: float, lon: float, alt: float = 550.0) -> Satellite:
    sat = Satellite(f"Sat{uid}")
    sat.position = {"latitude": lat, "longitude": lon, "altitude": alt}
    return sat


def _make_manager(sats: dict[int, Satellite], links_data: list[SimpleNamespace]):
    class _SyncHarness(TopologySyncMixin):
        def __init__(self) -> None:
            self.satellites = sats
            self.ground_stations: dict = {}
            self.links: dict = {}
            self.isl_link_capacity = 100_000
            self.gnd_link_capacity = 50_000
            self.ground_object_link_capacity = 50_000
            self.use_budget = False
            self.link_budget_config = None
            self.initial_sync = False
            self.simulation_manager = SimpleNamespace(
                get_all_links=lambda: list(links_data)
            )

    return _SyncHarness()


def _satcom_isl(
    src_uid: int,
    dst_uid: int,
    *,
    direction=InterSatelliteLinkDirection.ORBITAL,
    model=OpticalInterSatelliteLinkModel.ADVANCED,
    disabled: bool = False,
    temporary_unavailable: bool = False,
    recovery_time: datetime | None = None,
    with_constraints: bool = True,
) -> SimpleNamespace:
    src_constraint = (
        OpticalConstraint(
            azimuth_angle_degree=10.0,
            relative_azimuth_angle_degree=-2.5,
            elevation_angle_degree=-4.0,
            range_distance_km=1200.0,
            angular_velocity_rate_degree_per_second=0.12,
            los_min_altitude_km=480.0,
            estimated_duration=300.0,
            range_rate=-0.25,
        )
        if with_constraints
        else None
    )
    dst_constraint = (
        OpticalConstraint(
            azimuth_angle_degree=-170.0,
            relative_azimuth_angle_degree=2.0,
            elevation_angle_degree=-3.8,
            range_distance_km=1200.0,
            angular_velocity_rate_degree_per_second=0.11,
            los_min_altitude_km=480.0,
            estimated_duration=295.0,
            range_rate=-0.25,
        )
        if with_constraints
        else None
    )
    src_sat = SatComSatellite(satellite_name=f"Sat{src_uid}", object_id=src_uid)
    src_sat.topology_uniq_id = src_uid
    dst_sat = SatComSatellite(satellite_name=f"Sat{dst_uid}", object_id=dst_uid)
    dst_sat.topology_uniq_id = dst_uid
    return SimpleNamespace(
        source=src_sat,
        destination=dst_sat,
        type="InterSatelliteLink",
        disabled=disabled,
        inter_satellite_direction=direction,
        optical_link_model=model,
        source_optical_terminal=SimpleNamespace(terminal_id="term-a"),
        destination_optical_terminal=SimpleNamespace(terminal_id="term-b"),
        source_constraint=src_constraint,
        destination_constraint=dst_constraint,
        temporary_unavailable=temporary_unavailable,
        recovery_time=recovery_time,
    )


def test_create_link_maps_inter_shell_direction_and_optical_metrics() -> None:
    sats = {1: _make_sat(1, 0.0, 0.0), 2: _make_sat(2, 1.0, 1.0)}
    recovery = datetime(2024, 1, 1, 0, 5, tzinfo=timezone.utc)
    satcom_link = _satcom_isl(
        1,
        2,
        direction=InterSatelliteLinkDirection.INTER_SHELL,
        model=OpticalInterSatelliteLinkModel.ADVANCED,
        temporary_unavailable=True,
        recovery_time=recovery,
    )
    manager = _make_manager(sats, [satcom_link])

    link = create_link_from_satcom_link(manager, satcom_link)

    assert link.direction == "InterShell"
    assert link.is_active is False
    assert link.temporary_unavailable is True
    assert link.recovery_time == recovery
    assert link.has_optical_metrics is True
    assert link.optical_metrics == OpticalLinkMetrics(
        model="advanced",
        terminal_a_id="term-a",
        terminal_b_id="term-b",
        range_rate_km_s=-0.25,
        los_min_altitude_km=480.0,
        source=OpticalEndpointMetrics(
            azimuth_deg=10.0,
            relative_azimuth_deg=-2.5,
            elevation_deg=-4.0,
            angular_velocity_deg_s=0.12,
            estimated_duration_s=300.0,
        ),
        destination=OpticalEndpointMetrics(
            azimuth_deg=-170.0,
            relative_azimuth_deg=2.0,
            elevation_deg=-3.8,
            angular_velocity_deg_s=0.11,
            estimated_duration_s=295.0,
        ),
    )


def test_is_satcom_link_active_respects_temporary_unavailable() -> None:
    assert (
        is_satcom_link_active(
            SimpleNamespace(disabled=False, temporary_unavailable=False)
        )
        is True
    )
    assert (
        is_satcom_link_active(
            SimpleNamespace(disabled=False, temporary_unavailable=True)
        )
        is False
    )
    assert (
        is_satcom_link_active(
            SimpleNamespace(is_active=True, temporary_unavailable=True)
        )
        is False
    )


def test_polling_sync_handles_temporary_unavailable_and_recovery() -> None:
    sats = {1: _make_sat(1, 0.0, 0.0), 2: _make_sat(2, 1.0, 1.0)}
    live_links: list[SimpleNamespace] = [
        _satcom_isl(1, 2, temporary_unavailable=False, with_constraints=True)
    ]
    manager = _make_manager(sats, live_links)

    # Tick 0 (initial sync): link is active
    manager._sync_links()
    key = frozenset(("Sat1", "Sat2"))
    assert manager.links[key].is_active is True
    assert manager.links[key].has_optical_metrics is True

    # Tick 1: optical link becomes temporarily unavailable -> marked for removal
    recovery = datetime(2024, 1, 1, 0, 1, tzinfo=timezone.utc)
    live_links[0] = _satcom_isl(
        1, 2, temporary_unavailable=True, recovery_time=recovery, with_constraints=True
    )
    pending = manager._sync_links()
    assert manager.links[key].is_active is False
    assert manager.links[key].temporary_unavailable is True
    assert manager.links[key].recovery_time == recovery
    assert len(pending["links_to_remove"]) == 1

    # Simulate LinkOpsMixin cleanup after backend LinkDel
    del manager.links[key]

    # Tick 2: still temporarily unavailable -> recreated inactive, NO spurious add/remove
    pending = manager._sync_links()
    assert manager.links[key].is_active is False
    assert pending["links_to_add"] == []
    assert pending["links_to_remove"] == []

    # Tick 3: link recovers -> re-activated with to_add=True, recovery_time cleared
    live_links[0] = _satcom_isl(
        1, 2, temporary_unavailable=False, recovery_time=None, with_constraints=True
    )
    pending = manager._sync_links()
    assert manager.links[key].is_active is True
    assert manager.links[key].temporary_unavailable is False
    assert manager.links[key].recovery_time is None
    assert len(pending["links_to_add"]) == 1


def test_extract_optical_metrics_returns_none_for_non_isl() -> None:
    gsl = SimpleNamespace(type="GroundStationLink")
    assert extract_optical_metrics_from_satcom_link(gsl) is None

    link = create_link_from_satcom_link(
        _make_manager({1: _make_sat(1, 0.0, 0.0), 2: _make_sat(2, 1.0, 1.0)}, []),
        _satcom_isl(
            1, 2, model=OpticalInterSatelliteLinkModel.BASIC, with_constraints=False
        ),
    )
    assert link.optical_metrics is not None
    assert link.optical_metrics.model == "basic"
    assert link.has_optical_metrics is False
    apply_satcom_optical_state(link, gsl)


def test_normalize_satcom_isl_event_preserves_optical_metrics() -> None:
    from sat_com_application.event_bus.events import ISLUpdatedEvent

    from satgonetem.services.satcom_event_bridge import normalize_satcom_event

    event = ISLUpdatedEvent(
        link_id="isl-1",
        satellite_a_id=1,
        satellite_b_id=2,
        direction="inter_shell",
        distance_km=1450.5,
        optical_link_model="advanced",
        terminal_a_id="t-a",
        terminal_b_id="t-b",
        azimuth_a_deg=-45.5,
        relative_azimuth_a_deg=-10.2,
        elevation_a_deg=-5.0,
        angular_velocity_a_deg_s=0.18,
        azimuth_b_deg=134.5,
        relative_azimuth_b_deg=9.8,
        elevation_b_deg=-4.9,
        angular_velocity_b_deg_s=0.17,
        range_rate=-0.35,
        los_min_altitude_km=410.0,
        temporary_unavailable=False,
    )
    normalized = normalize_satcom_event(event)

    assert normalized is not None
    assert normalized.optical_metrics == OpticalLinkMetrics(
        model="advanced",
        terminal_a_id="t-a",
        terminal_b_id="t-b",
        range_rate_km_s=-0.35,
        los_min_altitude_km=410.0,
        source=OpticalEndpointMetrics(
            azimuth_deg=-45.5,
            relative_azimuth_deg=-10.2,
            elevation_deg=-5.0,
            angular_velocity_deg_s=0.18,
        ),
        destination=OpticalEndpointMetrics(
            azimuth_deg=134.5,
            relative_azimuth_deg=9.8,
            elevation_deg=-4.9,
            angular_velocity_deg_s=0.17,
        ),
    )


def test_event_sync_no_spurious_remove_while_temporary_unavailable() -> None:
    from sat_com_application.event_bus.events import ISLUpdatedEvent

    from satgonetem.services.satcom_event_bridge import (
        TickDelta,
        normalize_satcom_event,
    )

    sats = {1: _make_sat(1, 0.0, 0.0), 2: _make_sat(2, 1.0, 1.0)}
    recovery = datetime(2024, 1, 1, 0, 2, tzinfo=timezone.utc)
    live_links = [
        _satcom_isl(
            1,
            2,
            temporary_unavailable=True,
            recovery_time=recovery,
            with_constraints=True,
        )
    ]
    manager = _make_manager(sats, live_links)
    manager.initial_sync = True

    ev = normalize_satcom_event(
        ISLUpdatedEvent(
            link_id="isl-1",
            satellite_a_id=1,
            satellite_b_id=2,
            distance_km=1200.0,
            optical_link_model="advanced",
            terminal_a_id="term-a",
            terminal_b_id="term-b",
            azimuth_a_deg=10.0,
            elevation_a_deg=-4.0,
            temporary_unavailable=True,
            recovery_time=recovery,
        )
    )
    assert ev is not None
    delta = TickDelta(created={}, updated={ev.key: ev}, removed={}, raw_events=(ev,))

    # Link was previously removed from manager.links when it first went unavailable.
    pending = manager._sync_links_from_events(delta)
    assert pending["links_to_add"] == []
    assert pending["links_to_remove"] == []
    assert manager.links[ev.key].is_active is False
    assert manager.links[ev.key].temporary_unavailable is True
    assert manager.links[ev.key].has_optical_metrics is True


def test_advanced_optical_polling_vs_event_bus_parity() -> None:
    from sat_com_builder.models import (
        OrbitalConnectivityProperty,
        SimulationProperty,
        WalkerShellProperty,
    )
    from sat_com_constellation.models import WalkerConstellationProperty

    from satgonetem.services.network_config import NetworkConfig
    from satgonetem.services.topology_satcom import TopologyManager

    def _build(use_event_bus: bool) -> TopologyManager:
        prop = SimulationProperty(
            start_date="01/01/2024 00:00:00",
            end_date="01/01/2024 00:05:00",
            simulation_name="OpticalParity",
            optical_inter_satellite_link_model=OpticalInterSatelliteLinkModel.ADVANCED,
            walker_shells=[
                WalkerShellProperty(
                    type="delta",
                    constellation_property=WalkerConstellationProperty(
                        identifier="LEO",
                        amount_of_orbit_plane=6,
                        amount_of_satellite_per_orbit_plane=11,
                        inclination=86.4,
                        phase_difference_between_satellites=True,
                        mean_revolution_per_day=14.35,
                    ),
                    orbital_connectivity_property=OrbitalConnectivityProperty(
                        adjacent_inter_satellite_shifting=0,
                    ),
                )
            ],
        )
        tm = TopologyManager.from_satcom(
            prop,
            NetworkConfig(update_time=10, use_event_bus=use_event_bus),
        )
        tm.init()
        return tm

    tm_poll = _build(use_event_bus=False)
    tm_bus = _build(use_event_bus=True)

    for _ in range(3):
        tm_poll.update_simulation()
        tm_bus.update_simulation()

        assert set(tm_poll.links.keys()) == set(tm_bus.links.keys())
        isl_keys = [
            k for k, lk in tm_poll.links.items() if lk.type == "InterSatelliteLink"
        ]
        assert len(isl_keys) > 0
        for key in isl_keys:
            lp = tm_poll.links[key]
            lb = tm_bus.links[key]
            assert lp.is_active == lb.is_active
            assert lp.direction == lb.direction
            assert lp.temporary_unavailable == lb.temporary_unavailable
            assert lp.has_optical_metrics is True
            assert lb.has_optical_metrics is True
            assert lp.optical_metrics is not None
            assert lb.optical_metrics is not None
            assert lp.optical_metrics.model == lb.optical_metrics.model == "advanced"
            assert lp.optical_metrics.terminal_a_id
            assert lb.optical_metrics.terminal_a_id
            assert lp.optical_metrics.terminal_b_id
            assert lb.optical_metrics.terminal_b_id
            assert lp.optical_metrics.los_min_altitude_km == pytest.approx(
                lb.optical_metrics.los_min_altitude_km
            )
            assert lp.optical_metrics.range_rate_km_s == pytest.approx(
                lb.optical_metrics.range_rate_km_s
            )
            assert lp.optical_metrics.source is not None
            assert lb.optical_metrics.source is not None
            assert lp.optical_metrics.source.azimuth_deg == pytest.approx(
                lb.optical_metrics.source.azimuth_deg
            )
            assert lp.optical_metrics.source.elevation_deg == pytest.approx(
                lb.optical_metrics.source.elevation_deg
            )
