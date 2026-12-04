"""Tests for building a topology from scenario shells and ground stations."""

from __future__ import annotations

from satgonetem.experiment import GroundStationSpec, Scenario, ShellSpec
from satgonetem.experiment.builder import _walker_shell, build_scenario_topology
from satgonetem.services.topology_satcom import NetworkConfig, TopologyManager


def test_builds_walker_shell_and_ground_station():
    scenario = Scenario(
        name="tiny",
        topology=None,
        duration_s=60,
        shells=(ShellSpec("LEO", planes=3, satellites_per_plane=3),),
        ground_stations=(GroundStationSpec("Berlin", 52.52, 13.405, 0.034),),
    )

    topology = build_scenario_topology(scenario, NetworkConfig(update_time=1))

    assert len(topology.get_satellites()) == 9
    assert len(topology.get_ground_stations()) == 1
    assert topology.get_ground_stations()[0].name == "Gnd9"
    assert topology.address_plan is not None
    assert topology.get_links()


def test_scenario_topology_round_trips_through_file(tmp_path):
    scenario = Scenario(
        name="round-trip",
        topology=None,
        duration_s=60,
        shells=(ShellSpec("LEO", planes=3, satellites_per_plane=3),),
        ground_stations=(GroundStationSpec("Berlin", 52.52, 13.405, 0.034),),
    )
    topology = build_scenario_topology(scenario, NetworkConfig(update_time=1))
    target = tmp_path / "topology.json"

    topology.to_file(str(target))
    restored = TopologyManager.from_file(str(target))

    assert len(restored.get_ground_stations()) == 1
    assert restored.get_ground_stations()[0].name == "Gnd9"


def test_builder_rejects_file_backed_scenario():
    scenario = Scenario(
        name="file-backed",
        topology="test_topology.json",
        duration_s=60,
    )

    try:
        build_scenario_topology(scenario)
    except ValueError as exc:
        assert "shell-based" in str(exc)
    else:  # pragma: no cover - defensive
        raise AssertionError("expected ValueError")


def test_walker_shell_uses_ballard_fast_layout_for_delta_only():
    delta_shell = _walker_shell(
        ShellSpec("LEO", planes=3, satellites_per_plane=3, pattern="delta"),
        ["Ground Stations"],
    )
    assert delta_shell.type == "delta"
    assert delta_shell.constellation_property.design is not None
    assert delta_shell.constellation_property.design.method == "ballard"
    assert delta_shell.constellation_property.design.mode == "layout"
    assert delta_shell.constellation_property.design.search_effort == "fast"

    star_shell = _walker_shell(
        ShellSpec("POLAR", planes=3, satellites_per_plane=3, pattern="star"),
        ["Ground Stations"],
    )
    assert star_shell.type == "star"
    assert star_shell.constellation_property.design is None
