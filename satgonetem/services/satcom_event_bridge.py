"""Event-bus adapter bridging sat_com_topology events into TopologyManager ticks.

This leaf module subscribes to ``sat_com_application.event_bus.bus.EventBus``,
normalizes upstream ISL/GSL/UTL event payloads into a single schema, coalesces
multiple transitions for the same link within a tick into a :class:`TickDelta`,
and notifies optional read-only observers.
"""

from __future__ import annotations

import asyncio
import logging
import math
import threading
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any, Literal

from sat_com_application.event_bus.events import EventType

from satgonetem.models.link import OpticalEndpointMetrics, OpticalLinkMetrics

LinkAction = Literal["created", "updated", "removed"]
LinkKind = Literal["InterSatelliteLink", "GroundStationLink", "UserTerminalLink"]
EventListener = Callable[["NormalizedLinkEvent"], Any]

_SUBSCRIBED_EVENT_TYPES: tuple[EventType, ...] = (
    EventType.ISL_CREATED,
    EventType.ISL_UPDATED,
    EventType.ISL_REMOVED,
    EventType.GSL_CREATED,
    EventType.GSL_UPDATED,
    EventType.GSL_REMOVED,
    EventType.UTL_CREATED,
    EventType.UTL_UPDATED,
    EventType.UTL_REMOVED,
)

_EVENT_CLASSIFICATION: dict[EventType, tuple[LinkKind, LinkAction]] = {
    EventType.ISL_CREATED: ("InterSatelliteLink", "created"),
    EventType.ISL_UPDATED: ("InterSatelliteLink", "updated"),
    EventType.ISL_REMOVED: ("InterSatelliteLink", "removed"),
    EventType.GSL_CREATED: ("GroundStationLink", "created"),
    EventType.GSL_UPDATED: ("GroundStationLink", "updated"),
    EventType.GSL_REMOVED: ("GroundStationLink", "removed"),
    EventType.UTL_CREATED: ("UserTerminalLink", "created"),
    EventType.UTL_UPDATED: ("UserTerminalLink", "updated"),
    EventType.UTL_REMOVED: ("UserTerminalLink", "removed"),
}


def _clean_finite_float(value: Any) -> float | None:
    """Return *value* as a finite float (allowing negative values), or ``None``."""
    if value is None or isinstance(value, bool):
        return None
    try:
        numeric = float(value)
    except (TypeError, ValueError):
        return None
    return numeric if math.isfinite(numeric) else None


def _clean_non_negative_float(value: Any) -> float | None:
    """Return *value* as a finite non-negative float, or ``None`` for sentinels."""
    numeric = _clean_finite_float(value)
    if numeric is None or numeric < 0.0:
        return None
    return numeric


def _extract_event_optical_metrics(event: Any) -> OpticalLinkMetrics | None:
    """Build pure-domain :class:`OpticalLinkMetrics` from an ISL event."""
    raw_model = getattr(event, "optical_link_model", None)
    model = str(raw_model) if raw_model is not None else None
    raw_term_a = getattr(event, "terminal_a_id", None)
    raw_term_b = getattr(event, "terminal_b_id", None)
    term_a = str(raw_term_a) if raw_term_a is not None else None
    term_b = str(raw_term_b) if raw_term_b is not None else None
    range_rate = _clean_finite_float(getattr(event, "range_rate", None))
    los_min_alt = _clean_finite_float(getattr(event, "los_min_altitude_km", None))

    src_ep = OpticalEndpointMetrics(
        azimuth_deg=_clean_finite_float(getattr(event, "azimuth_a_deg", None)),
        relative_azimuth_deg=_clean_finite_float(
            getattr(event, "relative_azimuth_a_deg", None)
        ),
        elevation_deg=_clean_finite_float(getattr(event, "elevation_a_deg", None)),
        angular_velocity_deg_s=_clean_finite_float(
            getattr(event, "angular_velocity_a_deg_s", None)
        ),
        estimated_duration_s=_clean_non_negative_float(
            getattr(event, "estimated_duration_a", None)
        ),
    )
    dst_ep = OpticalEndpointMetrics(
        azimuth_deg=_clean_finite_float(getattr(event, "azimuth_b_deg", None)),
        relative_azimuth_deg=_clean_finite_float(
            getattr(event, "relative_azimuth_b_deg", None)
        ),
        elevation_deg=_clean_finite_float(getattr(event, "elevation_b_deg", None)),
        angular_velocity_deg_s=_clean_finite_float(
            getattr(event, "angular_velocity_b_deg_s", None)
        ),
        estimated_duration_s=_clean_non_negative_float(
            getattr(event, "estimated_duration_b", None)
        ),
    )
    source = src_ep if src_ep.to_dict() else None
    destination = dst_ep if dst_ep.to_dict() else None

    if (
        model is None
        and term_a is None
        and term_b is None
        and range_rate is None
        and los_min_alt is None
        and source is None
        and destination is None
    ):
        return None

    return OpticalLinkMetrics(
        model=model,
        terminal_a_id=term_a,
        terminal_b_id=term_b,
        range_rate_km_s=range_rate,
        los_min_altitude_km=los_min_alt,
        source=source,
        destination=destination,
    )


def _clean_positive_float(value: Any) -> float | None:
    """Return *value* as a finite positive float, or ``None`` for sentinels."""
    numeric = _clean_non_negative_float(value)
    if numeric is None or numeric <= 0.0:
        return None
    return numeric


@dataclass(frozen=True)
class NormalizedLinkEvent:
    """Uniform representation of an ISL, GSL, or UTL lifecycle event."""

    action: LinkAction
    link_type: LinkKind
    key: frozenset[str]
    link_id: str
    src_uid: int
    dst_uid: int
    sim_time: datetime | None = None
    distance_km: float | None = None
    elevation_deg: float | None = None
    estimated_duration_s: float | None = None
    estimated_disconnection_time: datetime | None = None
    direction: str | None = None
    temporary_unavailable: bool | None = None
    recovery_time: datetime | None = None
    optical_metrics: OpticalLinkMetrics | None = None


@dataclass(frozen=True)
class TickDelta:
    """Coalesced link lifecycle transitions accumulated since the last drain."""

    created: dict[frozenset[str], NormalizedLinkEvent]
    updated: dict[frozenset[str], NormalizedLinkEvent]
    removed: dict[frozenset[str], NormalizedLinkEvent]
    raw_events: tuple[NormalizedLinkEvent, ...] = ()

    @property
    def is_empty(self) -> bool:
        """Return True when no link transitions are pending."""
        return not (self.created or self.updated or self.removed)

    @property
    def counts(self) -> dict[str, int]:
        """Return summary counters for telemetry and diagnostics."""
        return {
            "created": len(self.created),
            "updated": len(self.updated),
            "removed": len(self.removed),
        }


def normalize_satcom_event(event: Any) -> NormalizedLinkEvent | None:
    """Translate an upstream sat_com_application link event to a normalized form.

    Returns ``None`` for unsupported or malformed events rather than raising, so
    unexpected upstream event types cannot crash a simulation tick.
    """
    event_type = getattr(event, "type", None)
    if not isinstance(event_type, EventType):
        return None
    classification = _EVENT_CLASSIFICATION.get(event_type)
    if classification is None:
        return None

    link_type, action = classification
    link_id = str(getattr(event, "link_id", "") or "")
    sim_time = getattr(event, "sim_time", None)

    try:
        if link_type == "InterSatelliteLink":
            src_uid = int(event.satellite_a_id)
            dst_uid = int(event.satellite_b_id)
            key = frozenset((f"Sat{src_uid}", f"Sat{dst_uid}"))
            raw_direction = getattr(event, "direction", None)
            direction = str(raw_direction) if raw_direction is not None else None
            return NormalizedLinkEvent(
                action=action,
                link_type=link_type,
                key=key,
                link_id=link_id,
                src_uid=src_uid,
                dst_uid=dst_uid,
                sim_time=sim_time,
                distance_km=_clean_positive_float(getattr(event, "distance_km", None)),
                direction=direction,
                temporary_unavailable=getattr(event, "temporary_unavailable", None),
                recovery_time=getattr(event, "recovery_time", None),
                optical_metrics=_extract_event_optical_metrics(event),
            )

        src_uid = int(event.satellite_id)
        if link_type == "GroundStationLink":
            dst_uid = int(event.ground_station_id)
        else:
            dst_uid = int(event.user_terminal_id)
        key = frozenset((f"Sat{src_uid}", f"Gnd{dst_uid}"))

        # Upstream uses ``elevation_angle`` / ``estimated_duration`` on
        # GSLCreatedEvent and ``elevation_above_horizon_angle`` /
        # ``estimated_link_duration`` on GSLUpdatedEvent and UTL* events.
        raw_elevation = getattr(event, "elevation_above_horizon_angle", None)
        if raw_elevation is None:
            raw_elevation = getattr(event, "elevation_angle", None)

        raw_duration = getattr(event, "estimated_link_duration", None)
        if raw_duration is None:
            raw_duration = getattr(event, "estimated_duration", None)

        return NormalizedLinkEvent(
            action=action,
            link_type=link_type,
            key=key,
            link_id=link_id,
            src_uid=src_uid,
            dst_uid=dst_uid,
            sim_time=sim_time,
            distance_km=_clean_positive_float(getattr(event, "distance_km", None)),
            elevation_deg=_clean_non_negative_float(raw_elevation),
            estimated_duration_s=_clean_non_negative_float(raw_duration),
            estimated_disconnection_time=getattr(
                event, "estimated_disconnection_time", None
            ),
        )
    except (AttributeError, TypeError, ValueError) as exc:
        logging.warning("Skipping malformed sat_com event %r: %s", event, exc)
        return None


class SatComEventBridge:
    """Thread-safe subscriber that buffers and coalesces sat_com link events."""

    def __init__(self, event_bus: Any) -> None:
        subscribe = getattr(event_bus, "subscribe", None)
        if event_bus is None or not callable(subscribe):
            raise TypeError(
                "SatComEventBridge requires an event_bus with a callable subscribe() method"
            )
        self.event_bus = event_bus
        self._lock = threading.Lock()
        self._created: dict[frozenset[str], NormalizedLinkEvent] = {}
        self._updated: dict[frozenset[str], NormalizedLinkEvent] = {}
        self._removed: dict[frozenset[str], NormalizedLinkEvent] = {}
        self._raw: list[NormalizedLinkEvent] = []
        self._listeners: list[EventListener] = []

        for event_type in _SUBSCRIBED_EVENT_TYPES:
            subscribe(event_type, self._on_event)

    async def _on_event(self, event: Any) -> None:
        self.record_event(event)

    def record_event(self, event: Any) -> NormalizedLinkEvent | None:
        """Normalize, coalesce, and broadcast a single upstream event."""
        normalized = normalize_satcom_event(event)
        if normalized is None:
            return None

        key = normalized.key
        with self._lock:
            self._raw.append(normalized)
            if normalized.action == "created":
                self._removed.pop(key, None)
                self._updated.pop(key, None)
                self._created[key] = normalized
            elif normalized.action == "updated":
                if key in self._created:
                    self._created[key] = replace(normalized, action="created")
                elif key not in self._removed:
                    self._updated[key] = normalized
            elif normalized.action == "removed":
                if key in self._created:
                    self._created.pop(key, None)
                else:
                    self._updated.pop(key, None)
                    self._removed[key] = normalized
            listeners = tuple(self._listeners)

        for listener in listeners:
            try:
                listener(normalized)
            except Exception:  # noqa: BLE001 - observer failure must not abort tick
                logging.exception("Topology event listener %r failed", listener)

        return normalized

    def add_listener(self, callback: EventListener) -> None:
        """Register a read-only observer invoked for each normalized link event."""
        if not callable(callback):
            raise TypeError(
                f"Topology event listener must be callable, got {callback!r}"
            )
        with self._lock:
            if callback not in self._listeners:
                self._listeners.append(callback)

    def remove_listener(self, callback: EventListener) -> None:
        """Unregister a previously added observer if present."""
        with self._lock:
            if callback in self._listeners:
                self._listeners.remove(callback)

    def drain(self) -> TickDelta:
        """Atomically return and clear all coalesced link transitions."""
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            pass
        else:
            logging.warning(
                "SatComEventBridge.drain() called while an asyncio event loop is "
                "running on this thread; sat_com_topology defers event delivery "
                "via loop.create_task() when a loop is active"
            )

        with self._lock:
            delta = TickDelta(
                created=dict(self._created),
                updated=dict(self._updated),
                removed=dict(self._removed),
                raw_events=tuple(self._raw),
            )
            self._created.clear()
            self._updated.clear()
            self._removed.clear()
            self._raw.clear()
        return delta

    def clear(self) -> None:
        """Discard all buffered link transitions."""
        with self._lock:
            self._created.clear()
            self._updated.clear()
            self._removed.clear()
            self._raw.clear()
