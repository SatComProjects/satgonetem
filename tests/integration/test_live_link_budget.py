"""Live integration test for dynamic RF link-budget QoS in GoNetEm containers."""

from __future__ import annotations

import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from satgonetem.link_budget.config import AntennaConfig, LinkBudgetConfig
from satgonetem.models.link import Link
from satgonetem.services.network_config import NetworkConfig
from satgonetem.services.topology_satcom import TopologyManager
from tests.support.live import (
    LiveEnvironment,
    teardown_live_topology,
    unique_project_name,
)

pytestmark = pytest.mark.integration

_TC_RATE_RE = re.compile(r"\brate\s+([0-9]+(?:\.[0-9]+)?)(bit|Kbit|Mbit|Gbit)\b")
_UNIT_TO_KBPS = {
    "bit": 1e-3,
    "Kbit": 1.0,
    "Mbit": 1e3,
    "Gbit": 1e6,
}


def _parse_tc_rate_kbps(qdisc_output: str) -> float:
    """Extract the TBF rate in kbps from ``tc qdisc show`` output."""
    match = _TC_RATE_RE.search(qdisc_output)
    if match is None:
        raise AssertionError(f"Could not find TBF rate in tc output:\n{qdisc_output}")
    value = float(match.group(1))
    unit = match.group(2)
    return value * _UNIT_TO_KBPS[unit]


def _endpoint_interfaces(link: Link) -> list[tuple[Any, Any, int]]:
    """Return ``(node, interface, expected_kbps)`` for source and target."""
    source_name, target_name = link.get_names()
    by_name = {interface.name: interface for interface in link.peer_interfaces}
    return [
        (link.source, by_name[source_name], link.peer1_capacity),
        (link.target, by_name[target_name], link.peer2_capacity),
    ]


def _assert_live_gsl_rates(link: Link) -> None:
    """Verify both container namespaces enforce the link's per-direction TBF rates."""
    for node, interface, expected_kbps in _endpoint_interfaces(link):
        iname = interface.get_iname()
        qdiscs = node.execute_command(f"tc qdisc show dev {iname}")
        assert "qdisc tbf" in qdiscs, (
            f"{node.name}/{iname}: missing TBF root qdisc:\n{qdiscs}"
        )
        assert "qdisc netem" in qdiscs, (
            f"{node.name}/{iname}: missing netem qdisc:\n{qdiscs}"
        )
        actual_kbps = _parse_tc_rate_kbps(qdiscs)
        assert actual_kbps == pytest.approx(expected_kbps, rel=0.02, abs=10.0), (
            f"{node.name}/{iname}: expected ~{expected_kbps} kbps, "
            f"got {actual_kbps} kbps:\n{qdiscs}"
        )


def _build_budget_topology(repo_root: Path) -> TopologyManager:
    """Build a minimal 2-node (1 satellite + 1 ground station) budget topology.

    Places the ground station directly under the satellite's initial sub-satellite
    point so the initial elevation is near 90 deg and remains well above the
    horizon across multiple ``update_simulation()`` steps.
    """
    from satgonetem.utils.project_builder import (
        add_custom_ground_station,
        create_and_load_simulation,
        create_custom_ground_station,
        create_custom_satellite,
        create_empty_project,
    )

    tle_lines = (repo_root / "tle_files" / "oneweb.txt").read_text().splitlines()
    tle = {
        "name": tle_lines[0].strip(),
        "tle_line1": tle_lines[1].strip(),
        "tle_line2": tle_lines[2].strip(),
    }

    base_name = unique_project_name("LiveLinkBudget")
    project = create_empty_project(
        simulation_name=base_name,
        start_date="03/11/2026 13:00:00",
        end_date="03/11/2026 13:10:00",
    )
    simulation = create_and_load_simulation(
        project.model_dump(), project.simulation_name
    )
    create_custom_satellite(tle, simulation)

    satcom_sat = simulation.get_satellites()[0]
    sat_lat, sat_lon, _sat_alt = (
        satcom_sat.spatial_position.to_latitude_longitude_altitude()
    )
    ground_station = create_custom_ground_station(
        "SubSatGS", float(sat_lat), float(sat_lon), 0.05
    )
    add_custom_ground_station(ground_station, simulation)
    satcom_gs = simulation.get_ground_stations()[0]
    simulation.create_and_add_ground_station_link_connection(satcom_sat, satcom_gs)

    topology = TopologyManager.from_simulation_manager(
        simulation,
        NetworkConfig(
            update_time=5,
            project_name=base_name,
            use_budget=True,
            gnd_link_capacity=12_345,  # sentinel fallback; must NOT be used
        ),
    )

    topology.set_link_budget_config(
        LinkBudgetConfig(
            downlink_freq_ghz=19.0,
            uplink_freq_ghz=29.0,
            bandwidth_hz_downlink=100e6,
            bandwidth_hz_uplink=100e6,
            modcod_scheme="5g-nr",
            nr_mcs_table_downlink="64qam",
            nr_mcs_table_uplink="64qam_dfts",
        )
    )
    topology.set_antenna(
        topology.get_satellites(),
        AntennaConfig(
            diameter=0.5,
            efficiency=0.6,
            sspa_output_power_db=10.0,
            losses_db=1.0,
        ),
    )
    topology.set_antenna(
        topology.get_ground_stations(),
        AntennaConfig(
            diameter=1.2,
            efficiency=0.6,
            sspa_output_power_db=15.0,
            losses_db=1.0,
        ),
    )
    return topology


@pytest.fixture(scope="module")
def live_budget_topology(
    live_env: LiveEnvironment, repo_root: Path
) -> Iterator[TopologyManager]:
    """Start a 2-node budget-enabled topology and always tear it down."""
    topology = _build_budget_topology(repo_root)
    project_id: str | None = None
    try:
        topology.start_gonetem()
        project_id = topology.project_id
        if not project_id:
            raise RuntimeError("GoNetEm returned an empty project id")
        topology.set_ip_addresses()
        topology.init_routing(routing_method="static")
        yield topology
    finally:
        if project_id is None:
            project_id = getattr(topology, "project_id", None)
        teardown_live_topology(topology, live_env.server_address, project_id)


def test_live_link_budget_initial_and_updated_capacities(
    live_budget_topology: TopologyManager,
) -> None:
    """Container TBF rates match computed DL/UL link-budget capacities initially
    and after both RF reconfiguration and ``update_simulation()`` steps.
    """
    topology = live_budget_topology
    gsl = next(
        link for link in topology.get_links() if link.type == "GroundStationLink"
    )

    # 1. Initial 5G NR (100 MHz, 64QAM DL / 64QAM-DFTS UL) capacities must not
    #    be the 12_345 kbps fallback and must be enforced in both containers.
    assert gsl.peer1_capacity > 0 and gsl.peer1_capacity != 12_345
    assert gsl.peer2_capacity > 0 and gsl.peer2_capacity != 12_345
    initial_p1, initial_p2 = gsl.peer1_capacity, gsl.peer2_capacity
    _assert_live_gsl_rates(gsl)

    # 2. Reconfigure RF budget (switch to 256QAM & 200 MHz) and push via
    #    update_simulation(); both container TBF rates must update accordingly.
    topology.set_link_budget_config(
        LinkBudgetConfig(
            downlink_freq_ghz=19.0,
            uplink_freq_ghz=29.0,
            bandwidth_hz_downlink=200e6,
            bandwidth_hz_uplink=200e6,
            modcod_scheme="5g-nr",
            nr_mcs_table_downlink="256qam",
            nr_mcs_table_uplink="256qam",
        )
    )
    assert gsl.peer1_capacity > initial_p1
    assert gsl.peer2_capacity > initial_p2
    topology.update_simulation()
    _assert_live_gsl_rates(gsl)

    # 3. Advance simulation by another tick (satellite moves, slant range changes)
    #    and verify live container TBF rates remain synchronized with the budget.
    dist_before = gsl.distance
    topology.update_simulation()
    assert gsl.distance != dist_before
    _assert_live_gsl_rates(gsl)
