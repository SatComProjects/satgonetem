"""Unit tests for optical ISL configuration in Scenario and build_scenario_topology."""

from __future__ import annotations

import warnings

import pytest
from sat_com_model.models import OpticalInterSatelliteLinkModel

from satgonetem.experiment.builder import build_scenario_topology
from satgonetem.experiment.scenario import Scenario, ScenarioError, ShellSpec


def test_scenario_parses_optical_fields_and_addressing_plan() -> None:
    yaml_text = """
name: optical-demo
duration_s: 30
optical_link_model: advanced
isl_strategy: intra-shell-static-connectivity
shells:
  - identifier: LEO
    planes: 6
    satellites_per_plane: 11
    pattern: delta
    addressing_plan: FULL_MESH_WALKER_DELTA
"""
    scenario = Scenario.from_yaml(yaml_text, "optical.yaml")
    assert scenario.optical_link_model == "advanced"
    assert scenario.isl_strategy == "intra-shell-static-connectivity"
    assert scenario.shells[0].addressing_plan == "FULL_MESH_WALKER_DELTA"

    serialized = scenario.to_dict()
    assert serialized["optical_link_model"] == "advanced"
    assert serialized["isl_strategy"] == "intra-shell-static-connectivity"
    assert serialized["shells"][0]["addressing_plan"] == "FULL_MESH_WALKER_DELTA"


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("optical_link_model", "laser-ultra"),
        ("isl_strategy", "unknown-strategy"),
    ],
)
def test_scenario_rejects_invalid_optical_fields(field: str, value: str) -> None:
    yaml_text = f"""
name: bad-optical
duration_s: 10
{field}: {value}
shells:
  - identifier: LEO
"""
    with pytest.raises(ScenarioError):
        Scenario.from_yaml(yaml_text, "bad.yaml")


def test_shell_spec_rejects_invalid_addressing_plan() -> None:
    with pytest.raises(ScenarioError):
        ShellSpec(identifier="LEO", addressing_plan="NOT_A_PLAN")


def test_build_scenario_topology_wires_advanced_optical_model_without_future_warnings() -> (
    None
):
    scenario = Scenario(
        name="optical-build",
        topology=None,
        duration_s=30.0,
        optical_link_model="advanced",
        isl_strategy="intra-shell-static-connectivity",
        shells=(
            ShellSpec(
                identifier="LEO",
                planes=6,
                satellites_per_plane=11,
                inclination_deg=86.4,
                revs_per_day=14.35,
                pattern="delta",
                addressing_plan="FULL_MESH_WALKER_DELTA",
            ),
        ),
    )

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always", FutureWarning)
        topology = build_scenario_topology(scenario)

    future_warnings = [w for w in caught if issubclass(w.category, FutureWarning)]
    assert future_warnings == []

    assert topology.simulation_property is not None
    assert (
        topology.simulation_property.optical_inter_satellite_link_model
        is OpticalInterSatelliteLinkModel.ADVANCED
    )
    topology.init()
    isls = [lk for lk in topology.links.values() if lk.type == "InterSatelliteLink"]
    assert len(isls) > 0
    assert all(lk.has_optical_metrics for lk in isls)
