"""TopologySyncMixin for TopologyManager."""

from __future__ import annotations

import logging
import os
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import TYPE_CHECKING, Any

from sat_com_model.models import Link as SatComLink

from satgonetem.models.ground_station import GroundStation
from satgonetem.models.link import Link
from satgonetem.models.satellite import Satellite
from satgonetem.services.mixins.simulation_loop import ensure_simulation_lock
from satgonetem.services.satcom_event_bridge import (
    NormalizedLinkEvent,
    SatComEventBridge,
    TickDelta,
)
from satgonetem.services.satcom_link_factory import (
    apply_satcom_optical_state,
    create_link_from_satcom_link,
    create_test_link,
    is_satcom_link_active,
    refresh_link_distances,
)
from satgonetem.services.topology_link_plan import (
    build_link_key,
    removed_link_keys,
)

if TYPE_CHECKING:
    from satgonetem.models.node import Node


def _apply_link_active_state(link: Any, new_active: bool) -> None:
    """Update *link*'s active flag and add/remove markers in one place (DRY)."""
    if new_active:
        link.to_remove = False
        link.to_delete = False
    if link.is_active != new_active:
        link.is_active = new_active
        if new_active:
            link.to_add = True
            link.to_remove = False
        else:
            link.to_add = False
            link.to_remove = True


def _collect_pending_link_ops(links: dict[Any, Link]) -> dict[str, list[Link]]:
    """Bucket links by pending add/update/remove flags in a single pass."""
    links_to_add: list[Link] = []
    links_to_update: list[Link] = []
    links_to_remove: list[Link] = []
    for link in links.values():
        if getattr(link, "to_remove", False):
            links_to_remove.append(link)
            continue
        if getattr(link, "to_add", False):
            links_to_add.append(link)
        elif getattr(link, "to_update", False):
            links_to_update.append(link)
    return {
        "links_to_add": links_to_add,
        "links_to_update": links_to_update,
        "links_to_remove": links_to_remove,
    }


def _apply_event_metadata(link: Link, event: NormalizedLinkEvent) -> None:
    """Copy optional v5 telemetry metadata from *event* onto *link*."""
    if event.elevation_deg is not None:
        link.elevation_deg = event.elevation_deg
    if event.estimated_duration_s is not None:
        link.estimated_duration_s = event.estimated_duration_s
    if event.estimated_disconnection_time is not None:
        link.estimated_disconnection_time = event.estimated_disconnection_time
    if event.temporary_unavailable is not None:
        link.temporary_unavailable = bool(event.temporary_unavailable)
        if not link.temporary_unavailable and event.recovery_time is None:
            link.recovery_time = None
    if event.recovery_time is not None:
        link.recovery_time = event.recovery_time
    if event.optical_metrics is not None:
        link.optical_metrics = event.optical_metrics


class TopologySyncMixin:
    """TopologySync functionality."""

    initial_sync: bool

    def init(self) -> None:
        """Initialize topology from the simulation manager."""
        self._sync_satellites()
        self._sync_ground_stations()
        self._sync_links()
        self._initialize_address_plan()
        self._assign_interfaces_to_nodes()
        self._add_loopback_interfaces_to_list()
        _ = self.check_for_updates()  # Init hashes
        event_bridge = getattr(self, "_event_bridge", None)
        if event_bridge is not None:
            event_bridge.clear()

    def _sync_satellites(self) -> None:
        """Sync all satellites from the simulation manager into self.satellites.

        Fetches satellite data from the simulation manager, constructs a
        Satellite instance for each entry in parallel, and stores each one
        keyed by its integer node ID.

        Raises:
            ValueError: If self.simulation_manager is None.
        """
        if self.simulation_manager is None:
            raise ValueError("Simulation manager is not set")

        satellites_data = self.simulation_manager.get_satellites()
        num_satellites = len(satellites_data)

        if num_satellites == 0:
            logging.info("No satellites found to sync.")
            return

        def process_satellite(sat_com_satellite):
            sat_id = f"Sat{getattr(sat_com_satellite, 'topology_uniq_id', 'Unknown')}"
            satellite = Satellite(sat_id)
            satellite.satcom_object = sat_com_satellite
            satellite.sync_position_from_satcom()
            return satellite

        max_workers = min(32, (os.cpu_count() or 4) * 4, num_satellites)
        synced_count = 0
        error_count = 0

        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            futures = {
                executor.submit(process_satellite, s): s for s in satellites_data
            }
            for future in as_completed(futures):
                try:
                    satellite = future.result()
                    self.satellites[satellite.id] = satellite
                    synced_count += 1
                except Exception as e:
                    error_count += 1
                    logging.error(f"Error syncing satellite: {e}")

        logging.info(
            f"Satellite sync complete: {synced_count}/{num_satellites} "
            f"(Ok: {synced_count} | Fail: {error_count})"
        )

    def _sync_ground_stations(self) -> None:
        """Sync all ground stations from the simulation manager into self.ground_stations.

        Fetches ground station data from the simulation manager, constructs a
        GroundStation instance for each entry in parallel, and stores each one
        keyed by its integer node ID.

        Raises:
            ValueError: If self.simulation_manager is None.
        """
        if self.simulation_manager is None:
            raise ValueError("Simulation manager is not set")

        gs_data = self.simulation_manager.get_ground_stations()
        num_gs = len(gs_data)

        if num_gs == 0:
            logging.info("No ground stations found to sync.")
            return

        def process_ground_station(sat_com_gs):
            gs_id = f"Gnd{getattr(sat_com_gs, 'topology_uniq_id', 'Unknown')}"
            gs = GroundStation(gs_id)
            gs.satcom_object = sat_com_gs
            gs.city = getattr(sat_com_gs, "label", None)
            gs.sync_position_from_satcom()
            gs.type = "GroundStation"
            return gs

        max_workers = min(32, (os.cpu_count() or 4) * 4, num_gs)
        synced_count = 0
        error_count = 0

        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            futures = {pool.submit(process_ground_station, gs): gs for gs in gs_data}
            for future in as_completed(futures):
                try:
                    gs = future.result()
                    self.ground_stations[gs.id] = gs
                    synced_count += 1
                except Exception as e:
                    error_count += 1
                    logging.error(f"Error syncing ground station: {e}")

        logging.info(
            f"Ground station sync complete: {synced_count}/{num_gs} "
            f"(Ok: {synced_count} | Fail: {error_count})"
        )

    def _sync_links(self, add_anyway: bool = False) -> dict[str, list[Link]]:
        """Sync all links from the simulation manager into self.links.

        Performs a single sequential pass: existing links have their state
        refreshed, new links are created, and links that disappeared from the
        simulation manager are flagged for removal. Distances for real Link
        objects are computed in one vectorized batch.

        Args:
            add_anyway: If True, mark newly discovered links with to_add=True
                even outside the initial sync phase.

        Returns:
            Dict with ``links_to_add``, ``links_to_update`` and
            ``links_to_remove`` lists, collected in one pass so callers do not
            need to rescan ``self.links``.

        Raises:
            ValueError: If self.simulation_manager is None.
        """
        if self.simulation_manager is None:
            raise ValueError("Simulation manager is not set")

        links_data = self.simulation_manager.get_all_links()
        num_links = len(links_data)

        current_keys: set = set()
        new_count = 0
        error_count = 0
        distance_refresh_links: list[Link] = []

        for sat_com_link in links_data:
            src = getattr(sat_com_link, "source", None)
            dst = getattr(sat_com_link, "destination", None)
            if not src or not dst:
                continue
            try:
                key = self._build_link_key(src, dst)
            except ValueError as exc:
                error_count += 1
                logging.error(f"Error building link key: {exc}")
                continue

            current_keys.add(key)
            try:
                link = self.links.get(key)
                if link is None:
                    link = self._create_link_from_satcom_link(sat_com_link)
                    if (self.initial_sync or add_anyway) and link.is_active:
                        link.to_add = True
                    self.links[key] = link
                    new_count += 1
                else:
                    # Strategies that recreate link objects every tick must not
                    # leave the wrapper pointing at an object that is no longer
                    # in the simulation manager.
                    link.satcom_object = sat_com_link
                    new_active = is_satcom_link_active(sat_com_link)
                    _apply_link_active_state(link, new_active)
                    apply_satcom_optical_state(link, sat_com_link)
                    if isinstance(link, Link):
                        distance_refresh_links.append(link)
                    else:
                        link.sync_distance_from_satcom_and_delay()
            except Exception as exc:
                error_count += 1
                logging.error(f"Error syncing link: {exc}")

        error_count += self._refresh_link_distances(distance_refresh_links)

        removed_count = 0
        for key in removed_link_keys(self.links.keys(), current_keys):
            self.links[key].to_remove = True
            removed_count += 1

        pending = _collect_pending_link_ops(self.links)
        self.initial_sync = True
        logging.info(
            f"Link sync complete: {num_links} links "
            f"(Errors: {error_count} | Added: {new_count} | Removed: {removed_count})"
        )
        return pending

    def _index_live_satcom_links(
        self,
    ) -> tuple[dict[str, SatComLink], dict[frozenset[str], SatComLink]]:
        """Build lookup maps by link_id.hex and link key for live sat_com links."""
        by_id: dict[str, SatComLink] = {}
        by_key: dict[frozenset[str], SatComLink] = {}
        for sat_com_link in self.simulation_manager.get_all_links():
            link_id = getattr(sat_com_link, "link_id", None)
            if link_id is not None:
                hex_id = getattr(link_id, "hex", None)
                if hex_id:
                    by_id[str(hex_id)] = sat_com_link
            src = getattr(sat_com_link, "source", None)
            dst = getattr(sat_com_link, "destination", None)
            if src is not None and dst is not None:
                try:
                    by_key[self._build_link_key(src, dst)] = sat_com_link
                except ValueError:
                    continue
        return by_id, by_key

    def _sync_links_from_events(self, delta: TickDelta) -> dict[str, list[Link]]:
        """Apply a coalesced :class:`TickDelta` from ``SatComEventBridge``.

        Touches only links reported by the event bus, reusing event-provided
        distance and elevation values and falling back to vectorized distance
        refresh only when an event omits a valid distance.
        """
        if self.simulation_manager is None:
            raise ValueError("Simulation manager is not set")

        satcom_by_id: dict[str, SatComLink] | None = None
        satcom_by_key: dict[frozenset[str], SatComLink] | None = None

        def resolve_satcom_link(event: NormalizedLinkEvent) -> SatComLink | None:
            nonlocal satcom_by_id, satcom_by_key
            if satcom_by_id is None or satcom_by_key is None:
                satcom_by_id, satcom_by_key = self._index_live_satcom_links()
            if event.link_id and event.link_id in satcom_by_id:
                return satcom_by_id[event.link_id]
            return satcom_by_key.get(event.key)

        error_count = 0
        distance_refresh_links: list[Link] = []

        for key, event in delta.removed.items():
            link = self.links.get(key)
            if link is not None:
                link.to_remove = True
                _apply_event_metadata(link, event)

        for key, event in delta.created.items():
            try:
                sat_com_link = resolve_satcom_link(event)
                if sat_com_link is None:
                    logging.warning(
                        "Skipping created event for absent sat_com link %s (%s)",
                        key,
                        event.link_id,
                    )
                    continue
                existing = self.links.get(key)
                if existing is None:
                    link = self._create_link_from_satcom_link(sat_com_link)
                    if self.initial_sync and link.is_active:
                        link.to_add = True
                    if event.distance_km is not None:
                        link.update_distance_and_delay(
                            event.distance_km * 1000.0,
                            elevation_deg=event.elevation_deg,
                        )
                    _apply_event_metadata(link, event)
                    self.links[key] = link
                else:
                    existing.satcom_object = sat_com_link
                    new_active = getattr(
                        sat_com_link,
                        "is_active",
                        not getattr(sat_com_link, "disabled", False),
                    )
                    if new_active:
                        existing.to_remove = False
                        existing.to_delete = False
                        existing.to_add = True
                    existing.is_active = new_active
                    if event.distance_km is not None:
                        existing.update_distance_and_delay(
                            event.distance_km * 1000.0,
                            elevation_deg=event.elevation_deg,
                        )
                    elif isinstance(existing, Link):
                        distance_refresh_links.append(existing)
                    else:
                        existing.sync_distance_from_satcom_and_delay()
                    _apply_event_metadata(existing, event)
            except Exception as exc:
                error_count += 1
                logging.error("Error applying created link event %s: %s", key, exc)

        for key, event in delta.updated.items():
            try:
                link = self.links.get(key)
                if link is None:
                    sat_com_link = resolve_satcom_link(event)
                    if sat_com_link is None:
                        continue
                    link = self._create_link_from_satcom_link(sat_com_link)
                    if self.initial_sync and link.is_active:
                        link.to_add = True
                    self.links[key] = link

                sat_obj = getattr(link, "satcom_object", None)
                new_active = not bool(event.temporary_unavailable)
                if sat_obj is not None:
                    new_active = new_active and bool(
                        getattr(
                            sat_obj,
                            "is_active",
                            not getattr(sat_obj, "disabled", False),
                        )
                    )
                _apply_link_active_state(link, new_active)

                if event.distance_km is not None:
                    link.update_distance_and_delay(
                        event.distance_km * 1000.0,
                        elevation_deg=event.elevation_deg,
                    )
                elif isinstance(link, Link):
                    distance_refresh_links.append(link)
                else:
                    link.sync_distance_from_satcom_and_delay()
                _apply_event_metadata(link, event)
            except Exception as exc:
                error_count += 1
                logging.error("Error applying updated link event %s: %s", key, exc)

        error_count += self._refresh_link_distances(distance_refresh_links)

        pending = _collect_pending_link_ops(self.links)
        self.initial_sync = True
        logging.info(
            "Event-driven link sync complete: %d created, %d updated, %d removed (Errors: %d)",
            len(delta.created),
            len(delta.updated),
            len(delta.removed),
            error_count,
        )
        return pending

    def _refresh_link_distances(self, links: list[Link]) -> int:
        """Refresh link distances and delays in one vectorized batch.

        Args:
            links: Existing Link objects whose endpoints have fresh positions.

        Returns:
            Number of links that could not be refreshed.
        """
        return refresh_link_distances(links)

    def _sync_links_to_delete(self) -> None:
        """Mark links absent from the simulation manager for removal.

        Retained for callers that need a delete-only pass. The main update loop
        folds this into :meth:`_sync_links` to avoid rebuilding every link key
        twice per tick.

        Raises:
            ValueError: If self.simulation_manager is None.
        """
        if self.simulation_manager is None:
            raise ValueError("Simulation manager is not set")

        links = self.simulation_manager.get_all_links()

        current_keys = set()
        for sat_com_link in links:
            source = getattr(sat_com_link, "source", None)
            destination = getattr(sat_com_link, "destination", None)
            if not source or not destination:
                continue
            try:
                key = self._build_link_key(source, destination)
            except ValueError as exc:
                logging.warning(
                    "Skipping link with unsupported endpoints during delete sync: %s",
                    exc,
                )
                continue
            current_keys.add(key)

        keys_to_delete = set(self.links.keys()) - current_keys
        for key in keys_to_delete:
            self.links[key].to_remove = True

    def _sync_node_positions(self) -> None:
        """Update the position of every satellite from its satcom_object.

        Iterates over all satellites in self.satellites and delegates position
        synchronisation to each node's sync_position_from_satcom method.
        """
        for satellite in self.satellites.values():
            satellite.sync_position_from_satcom()

    def _create_link_from_satcom_link(self, sat_com_link: SatComLink) -> Link:
        """Construct a Link from a sat_com_model SatComLink.

        Args:
            sat_com_link: The sat_com_model link object to convert.

        Returns:
            A fully initialised Link instance with satcom_object set.
        """
        return create_link_from_satcom_link(self, sat_com_link)

    def _build_link_key(self, source: Node, target: Node) -> frozenset:
        """Return a direction-independent link key."""
        return build_link_key(source, target)

    def update_simulation(self, advance_timestep: bool = True) -> None:
        """
        Advance the simulation by one timestep and apply all topology changes.

        Steps:
        1. Tick the sat_com time manager.
        2. Sync satellite positions and link states from sat_com_model
           (including marking stale links for removal).
        3. Delete stale links, then execute add/update link operations.
        4. Sync emulator interface state to reflect updated link topology.

        The whole pass holds the per-instance simulation lock. Every caller is
        serialized, so concurrent loop ticks or API mutations cannot interleave
        link-sync/delete/add passes or corrupt ``current_time_step`` and routing
        state. Calls block until the in-flight pass finishes.

        Returns:
            None

        Raises:
            ValueError: If simulation_manager has not been initialised.
        """
        with ensure_simulation_lock(self):
            start_t = time.perf_counter()
            logging.info(
                "Simulation update started for time step %d, %.3fs",
                self.current_time_step,
                start_t,
            )

            if self.simulation_manager is None:
                raise ValueError("Simulation manager is not set")

            if advance_timestep:
                # tick() advances simulation time before executing actions, so
                # an action that raises has still consumed the step. Track the
                # counter against time actually advanced, not tick success.
                time_manager = self.simulation_manager.time_manager
                time_before = time_manager.get_current_time()
                try:
                    self._update_simulation_manager_time()
                finally:
                    if time_manager.get_current_time() != time_before:
                        self.current_time_step += 1

            self._sync_node_positions()
            event_bridge = getattr(self, "_event_bridge", None)
            if isinstance(event_bridge, SatComEventBridge):
                delta = event_bridge.drain()
                self.last_tick_event_counts = dict(delta.counts)
                link_changes = self._sync_links_from_events(delta)
            else:
                link_changes = self._sync_links()
            links_to_add = link_changes["links_to_add"]
            links_to_update = link_changes["links_to_update"]
            links_to_remove = link_changes["links_to_remove"]
            pending_delete_count = len(links_to_remove)

            # Delete first: HIL handovers reuse bridge/interface names, so the old
            # link must be gone before the new one is created.
            delete_stats = self.bulk_link_operations(
                to_add=False,
                to_update=False,
                links_to_add=[],
                links_to_update=[],
                links_to_remove=links_to_remove,
            )
            self._perform_local_link_operations(
                to_add=False,
                to_update=False,
                links_to_add=[],
                links_to_update=[],
                links_to_remove=links_to_remove,
            )

            link_stats = self.bulk_link_operations(
                to_del=False,
                links_to_add=links_to_add,
                links_to_update=links_to_update,
                links_to_remove=[],
            )
            self._perform_local_link_operations(
                to_del=False,
                links_to_add=links_to_add,
                links_to_update=links_to_update,
                links_to_remove=[],
            )

            link_stats["deleted_count"] = delete_stats["deleted_count"]
            link_stats["delete_time_total"] = delete_stats["delete_time_total"]
            link_stats["delete_time_wall"] = delete_stats.get("delete_time_wall", 0.0)
            link_stats["delete_time_per_link"] = delete_stats["delete_time_per_link"]
            self.last_link_operation_stats = dict(link_stats)

            if (
                link_stats["added_count"]
                or link_stats["updated_count"]
                or pending_delete_count
            ):
                self._update_routing_after_link_changes(link_stats["links_to_add"])

            if (
                link_stats["added_count"] > 0
                or link_stats["updated_count"] > 0
                or link_stats["deleted_count"] > 0
            ):
                parts = [
                    f"Link operations ({self.routing} routing) -",
                    f"Add attempts: {link_stats['added_count']}",
                ]
                if link_stats["added_count"] > 0:
                    parts.append(
                        f"(sum: {link_stats['add_time_total'] * 1000:.2f}ms, "
                        f"wall: {link_stats['add_time_wall'] * 1000:.2f}ms, "
                        f"per-link: {link_stats['add_time_per_link'] * 1000:.4f}ms)"
                    )
                parts.append(f"Update attempts: {link_stats['updated_count']}")
                if link_stats["updated_count"] > 0:
                    parts.append(
                        f"(sum: {link_stats['update_time_total'] * 1000:.2f}ms, "
                        f"wall: {link_stats['update_time_wall'] * 1000:.2f}ms, "
                        f"per-link: {link_stats['update_time_per_link'] * 1000:.4f}ms)"
                    )
                parts.append(f"Delete attempts: {link_stats['deleted_count']}")
                if link_stats["deleted_count"] > 0:
                    parts.append(
                        f"(sum: {link_stats['delete_time_total'] * 1000:.2f}ms, "
                        f"wall: {link_stats['delete_time_wall'] * 1000:.2f}ms, "
                        f"per-link: {link_stats['delete_time_per_link'] * 1000:.4f}ms)"
                    )
                if link_stats.get("update_error_count"):
                    parts.append(f"Update failures: {link_stats['update_error_count']}")
                logging.info(" ".join(parts))

            self._sync_interfaces_and_links()

            elapsed_ms = (time.perf_counter() - start_t) * 1000
            logging.info(
                "Simulation update completed for time step %d, total time: %.2fms",
                self.current_time_step,
                elapsed_ms,
            )

    def _sync_interfaces_and_links(self) -> None:
        """
        Propagate current link active/inactive state to peer Interface objects.

        Called after every topology update to keep Interface.is_active consistent
        with Link.is_active.

        Returns:
            None
        """
        for link in self.links.values():
            link.update_interfaces_state()

    def _create_test_link(self, node1, node2) -> Link | None:
        """Create a test link between two nodes for performance testing.

        Args:
            node1: Source node (Satellite or GroundStation)
            node2: Target node (Satellite or GroundStation)

        Returns:
            A Link object marked for addition, or None if link cannot be created
        """
        return create_test_link(self, node1, node2)
