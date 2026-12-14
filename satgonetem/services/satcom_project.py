"""Simulation-project loading and tick-action validation for TopologyManager.

These helpers translate between sat_com project objects and a construction
ready state.  They never import ``topology_satcom``; the facade composes the
returned manager itself.
"""

from __future__ import annotations

from typing import Any

from sat_com_application.event_bus.bus import EventBus
from sat_com_application.simulation_manager import SimulationManager
from sat_com_builder.models import SimulationProperty

from satgonetem.services.satcom_event_bridge import SatComEventBridge
from satgonetem.utils.project_builder import create_and_load_simulation


def load_simulation(
    simulation_property: SimulationProperty,
    *,
    event_bus: EventBus | None = None,
    event_factories: Any = None,
) -> SimulationManager:
    """Build and load the SimulationManager from an in-memory project.

    Args:
        simulation_property: A configured SimulationProperty instance.
        event_bus: Optional EventBus wired before ``load_simulation()``.
        event_factories: Optional EventFactories override for custom events.

    Returns:
        The loaded SimulationManager for the project.
    """
    return create_and_load_simulation(
        simulation_property.model_dump(),
        simulation_property.simulation_name,
        event_bus=event_bus,
        event_factories=event_factories,
    )


def create_event_bridge() -> tuple[EventBus, SatComEventBridge]:
    """Construct a fresh ``EventBus`` and subscribed :class:`SatComEventBridge`."""
    bus = EventBus()
    return bus, SatComEventBridge(bus)


def attach_event_bridge(
    simulation_manager: SimulationManager | None,
    *,
    use_event_bus: bool,
    existing_bridge: SatComEventBridge | None = None,
) -> SatComEventBridge | None:
    """Return an active :class:`SatComEventBridge` for *simulation_manager*, if enabled.

    When *existing_bridge* is supplied it is returned directly. Otherwise, if
    *simulation_manager* already carries an ``event_bus`` a bridge subscribes to
    it; if *use_event_bus* is True and no bus is attached yet, a fresh bus is
    installed on *simulation_manager*.
    """
    if existing_bridge is not None:
        return existing_bridge
    if simulation_manager is None:
        return None
    existing_bus = getattr(simulation_manager, "event_bus", None)
    if existing_bus is not None:
        return SatComEventBridge(existing_bus)
    if not use_event_bus:
        return None
    bus, bridge = create_event_bridge()
    simulation_manager.event_bus = bus
    return bridge


def require_tick_action(simulation_manager: SimulationManager | None) -> None:
    """Keep sat_com_topology's default per-tick update.

    When the simulation is loaded, SimulationManager.set_time_manager() registers
    the simulation's own update as the time manager's tick action. It runs the
    update protocol: by default satellites, ground stations, user terminals and
    every link type, inter-satellite links included (see
    SimulationManager.get_default_update_protocol). Nothing is registered here;
    this only checks that a tick action exists.

    Args:
        simulation_manager: The manager whose time manager must have a tick
            action.

    Raises:
        ValueError: If *simulation_manager* is None, or if its time manager has
            no tick action (the simulation would never update).
    """
    if simulation_manager is None:
        raise ValueError("Simulation manager is not set")

    if not simulation_manager.time_manager.on_tick_actions:
        raise ValueError(
            "The time manager has no tick action: load the simulation through "
            "sat_com_topology (SimulationManager.set_time_manager) so its "
            "default update runs on each tick"
        )
