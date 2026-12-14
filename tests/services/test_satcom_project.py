"""Direct contract tests for the extracted sat_com project helpers."""

from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from sat_com_application.event_bus.bus import EventBus
from sat_com_application.simulation_manager import SimulationManager
from sat_com_application.time_managers import SimulationTimeManager

from satgonetem.services.network_config import NetworkConfig
from satgonetem.services.satcom_event_bridge import SatComEventBridge
from satgonetem.services.satcom_project import load_simulation, require_tick_action
from satgonetem.services.topology_satcom import TopologyManager


@pytest.fixture(scope="module")
def topology():
    path = Path(__file__).resolve().parents[2] / "topology_files/test_topology.json"
    return TopologyManager.from_file(str(path))


class TestLoadSimulation:
    def test_loads_the_project_into_a_simulation_manager(self, topology):
        sim_manager = load_simulation(topology.simulation_property)

        assert isinstance(sim_manager, SimulationManager)
        assert [sat.satellite_name for sat in sim_manager.get_satellites()] == [
            sat.satellite_name for sat in topology.simulation_manager.get_satellites()
        ]

    def test_loads_with_event_bus_and_publishes_initial_links(self, topology):
        bus = EventBus()
        bridge = SatComEventBridge(bus)

        sim_manager = load_simulation(topology.simulation_property, event_bus=bus)

        assert sim_manager.event_bus is bus
        delta = bridge.drain()
        assert len(delta.created) > 0


class TestEventBusWiring:
    def test_network_config_validates_use_event_bus(self):
        cfg = NetworkConfig(use_event_bus=True)
        assert cfg.use_event_bus is True
        with pytest.raises(TypeError, match="use_event_bus"):
            NetworkConfig(use_event_bus="yes")  # type: ignore[arg-type]

    def test_from_satcom_wires_event_bus_when_enabled(self, topology):
        mgr = TopologyManager.from_satcom(
            topology.simulation_property,
            NetworkConfig(use_event_bus=True),
        )
        assert mgr._event_bridge is not None
        assert mgr.simulation_manager.event_bus is mgr._event_bridge.event_bus
        # Initial load events are drained/cleared by init() so tick 1 starts clean.
        assert mgr._event_bridge.drain().is_empty

    def test_from_satcom_leaves_event_bus_disabled_when_false(self, topology):
        mgr = TopologyManager.from_satcom(
            topology.simulation_property,
            NetworkConfig(use_event_bus=False),
        )
        assert mgr._event_bridge is None
        assert mgr.simulation_manager.event_bus is None

    def test_from_simulation_manager_attaches_bridge_when_enabled(self, topology):
        sim_manager = load_simulation(topology.simulation_property)
        assert sim_manager.event_bus is None
        mgr = TopologyManager.from_simulation_manager(
            sim_manager, NetworkConfig(use_event_bus=True)
        )
        assert mgr._event_bridge is not None
        assert sim_manager.event_bus is mgr._event_bridge.event_bus


class TestRequireTickAction:
    def test_accepts_a_time_manager_with_a_tick_action(self, topology):
        require_tick_action(topology.simulation_manager)

    def test_rejects_none(self):
        with pytest.raises(ValueError, match="Simulation manager is not set"):
            require_tick_action(None)

    def test_rejects_a_time_manager_without_a_tick_action(self):
        time_manager = SimpleNamespace(on_tick_actions=[])

        with pytest.raises(ValueError, match="no tick action"):
            require_tick_action(SimpleNamespace(time_manager=time_manager))

    def test_facade_delegate_keeps_the_original_errors(self):
        manager = TopologyManager.__new__(TopologyManager)

        with pytest.raises(ValueError, match="Simulation manager is not set"):
            manager._setup_update_actions()

        manager.simulation_manager = SimpleNamespace(
            time_manager=SimpleNamespace(on_tick_actions=[])
        )
        with pytest.raises(ValueError, match="no tick action"):
            manager._setup_update_actions()

    def test_real_time_manager_registers_a_tick_action(self):
        time_manager = SimulationTimeManager(datetime(2024, 1, 1), datetime(2024, 1, 2))
        time_manager.register_action(lambda: None)

        require_tick_action(SimpleNamespace(time_manager=time_manager))
