"""Unit tests for optical ISL persistence and link-failure rollback state."""

from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

from sat_com_model.models import (
    InterSatelliteLinkDirection,
    OpticalInterSatelliteLinkModel,
)

from satgonetem.services.mixins.simulation_loop import _LINK_STATE_ATTRIBUTES
from satgonetem.services.topology_persistence import (
    restore_runtime_state,
    serialize_runtime_state,
)


def test_serialize_and_restore_inter_shell_and_optical_model(monkeypatch) -> None:
    from satgonetem.services.network_config import NetworkConfig

    sat_a = SimpleNamespace(
        satellite_name="SSO 0",
        topology_uniq_id=1,
        object_id=0,
        domain="public",
        get_movement_model=lambda: None,
    )
    sat_b = SimpleNamespace(
        satellite_name="LEO 0",
        topology_uniq_id=2,
        object_id=1,
        domain="public",
        get_movement_model=lambda: None,
    )
    isl = SimpleNamespace(
        source=sat_a,
        destination=sat_b,
        inter_satellite_direction=InterSatelliteLinkDirection.INTER_SHELL,
        optical_link_model=OpticalInterSatelliteLinkModel.ADVANCED,
    )
    t0 = datetime(2024, 1, 1, tzinfo=timezone.utc)
    sim_manager = SimpleNamespace(
        time_manager=SimpleNamespace(current_time=t0, start_date=t0, end_date=t0),
        get_satellites=lambda: [sat_a, sat_b],
        get_ground_stations=lambda: [],
        get_user_terminals=lambda: [],
        get_point_of_presences=lambda: [],
        get_inter_satellites_links=lambda: [isl],
        get_ground_stations_links=lambda: [],
        get_user_terminal_links=lambda: [],
        get_static_ground_object_links=lambda: [],
    )
    manager = SimpleNamespace(simulation_manager=sim_manager, links={})

    state = serialize_runtime_state(manager)
    assert len(state["links"]["inter_satellite"]) == 1
    record = state["links"]["inter_satellite"][0]
    assert record["direction"] == "INTER_SHELL"
    assert record["optical_link_model"] == "advanced"

    restored_links: list[SimpleNamespace] = []

    def _create_isl(a, b):
        link = SimpleNamespace(
            source=a,
            destination=b,
            inter_satellite_direction=InterSatelliteLinkDirection.UNDEFINED,
            optical_link_model=OpticalInterSatelliteLinkModel.BASIC,
        )
        restored_links.append(link)
        return link

    restore_sim_manager = SimpleNamespace(
        time_manager=SimpleNamespace(set_time=lambda _dt: None),
        get_satellites=lambda: [sat_a, sat_b],
        get_ground_stations=lambda: [],
        get_user_terminals=lambda: [],
        get_point_of_presences=lambda: [],
        create_and_add_inter_satellite_link_connection=_create_isl,
    )
    monkeypatch.setattr(
        "satgonetem.services.topology_persistence.create_and_load_simulation",
        lambda *_a, **_kw: restore_sim_manager,
    )

    restore_runtime_state(state, NetworkConfig())
    assert len(restored_links) == 1
    assert (
        restored_links[0].inter_satellite_direction
        is InterSatelliteLinkDirection.INTER_SHELL
    )
    assert (
        restored_links[0].optical_link_model is OpticalInterSatelliteLinkModel.ADVANCED
    )


def test_simulation_loop_link_state_attributes_include_optical_fields() -> None:
    assert "optical_link_model" in _LINK_STATE_ATTRIBUTES
    assert "temporary_unavailable" in _LINK_STATE_ATTRIBUTES
    assert "recovery_time" in _LINK_STATE_ATTRIBUTES
