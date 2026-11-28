"""Ruscker-backed network launcher.

The launcher talks directly to ``rusckerd`` over its versioned gRPC API
(``ruscker.v1``, ruscker v0.4.0): nodes are created with ``NodeService``,
point-to-point links with ``LinkService``, and commands with
``NodeService.Exec``. GoNetEm remains the default backend; this class is
selected with ``NetworkConfig(network_launcher="RUSCKER")``.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any

from satgonetem.launchers.base_launcher import NetworkLauncher
from satgonetem.launchers.ruscker_client import (
    DEFAULT_RUSCKER_ENDPOINT,
    DEFAULT_RUSCKER_IMAGE,
    RusckerClientMixin,
)
from satgonetem.launchers.ruscker_links import RusckerLinkMixin
from satgonetem.launchers.ruscker_nodes import RusckerNodeMixin
from satgonetem.launchers.ruscker_runtime import (
    RusckerContainer,
    RusckerContainerRuntime,
)
from satgonetem.launchers.ruscker_teardown import RusckerTeardownMixin
from satgonetem.ports import (
    GrpcRusckerClientFactory,
    RusckerClientFactory,
    parse_grpc_endpoint,
)


class RusckerLauncher(
    RusckerNodeMixin,
    RusckerLinkMixin,
    RusckerTeardownMixin,
    RusckerClientMixin,
    NetworkLauncher,
):
    """Launch and manage a topology through a rusckerd gRPC daemon."""

    def __init__(
        self,
        topology_manager: Any,
        server_address: str = DEFAULT_RUSCKER_ENDPOINT,
        project_name: str = "constellation",
        isl_capacity_kbps: int = 100_000,
        gnd_capacity_kbps: int = 100_000,
        ground_object_capacity_kbps: int = 100_000,
        netem_limit: int = 1000,
        txqueuelen: int = 1000,
        image: str | None = None,
        client_factory: RusckerClientFactory | None = None,
        agent_ready_timeout: float = 10.0,
    ) -> None:
        super().__init__(
            project_name,
            isl_capacity_kbps,
            gnd_capacity_kbps,
            ground_object_capacity_kbps,
            netem_limit,
            txqueuelen,
        )
        parse_grpc_endpoint(server_address)
        self._topology_manager = topology_manager
        self._server_address = server_address
        self._project_name = project_name
        self._default_image = image or getattr(
            topology_manager, "ruscker_image", DEFAULT_RUSCKER_IMAGE
        )
        self._client_factory = client_factory or GrpcRusckerClientFactory()
        self._agent_ready_timeout = float(agent_ready_timeout)
        self._connection: Any = None

        self._node_ids: dict[str, str] = {}
        self._node_names: dict[str, str] = {}
        self._containers: dict[str, RusckerContainer] = {}
        self._link_ids: dict[frozenset[str], str] = {}
        self._link_lock = threading.RLock()
        self._container_runtime = RusckerContainerRuntime(
            node_service_getter=lambda: self._node_service,
            containers=self._containers,
        )

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def start_containers(
        self,
        nodes: list,
        workers: int = 64,
        progress_cb: Callable[[str, int, int], None] | None = None,
        controller: bool = False,
        links: list | None = None,
    ) -> tuple[float, float]:
        """Create and start one Ruscker node per topology node.

        Links are wired separately by :meth:`wire_links` so the manager can
        report container and link setup times independently.
        """
        if controller:
            raise NotImplementedError(
                "RusckerLauncher does not support the controller/OVS switch"
            )

        nodes = list(nodes)
        self._get_connection()
        self._verify_images(nodes)
        if progress_cb:
            progress_cb("NODE_COUNT", 0, len(nodes))

        started_at = time.perf_counter()
        started = 0
        failure: Exception | None = None
        if nodes:
            max_workers = max(1, min(int(workers or 1), len(nodes)))
            with ThreadPoolExecutor(max_workers=max_workers) as executor:
                futures = {
                    executor.submit(self._create_and_start_node, node): node
                    for node in nodes
                }
                for future in as_completed(futures):
                    node = futures[future]
                    try:
                        future.result()
                    except Exception as exc:  # noqa: BLE001 - aggregate startup
                        if failure is None:
                            failure = exc
                        logging.error(
                            "RusckerLauncher: failed to start node %s: %s",
                            node.name,
                            exc,
                        )
                    else:
                        started += 1
                        if progress_cb:
                            progress_cb("NODE_START", started, len(nodes))

        container_time = time.perf_counter() - started_at
        if failure is not None:
            self._cleanup_failed_start(nodes)
            raise RuntimeError(
                f"RusckerLauncher: started {started} of {len(nodes)} node(s): {failure}"
            ) from failure

        if progress_cb:
            progress_cb("COMPLETED", 0, 0)
        return container_time, 0.0

    def _cleanup_failed_start(self, nodes: list[Any]) -> None:
        """Best-effort cleanup after a partial startup failure."""
        try:
            cleaned = self.force_close_project()
        except Exception as exc:  # noqa: BLE001 - preserve primary startup error
            logging.error("RusckerLauncher: cleanup after failed start failed: %s", exc)
            cleaned = False
        if cleaned:
            for node in nodes:
                node.container = None
                node.container_pid = None
        else:
            logging.error(
                "RusckerLauncher: force-close after failed start did not "
                "complete; retaining project handles for a retry"
            )

    def wire_links(
        self,
        links: list,
        workers: int = 64,
        progress_cb: Callable[[str, int, int], None] | None = None,
    ) -> None:
        """Create every link and apply its initial impairment."""
        links = list(links)
        if progress_cb:
            progress_cb("LINK_COUNT", 0, len(links))
        if not links:
            return
        self._get_connection()
        max_workers = max(1, min(int(workers or 1), len(links)))
        setup = 0
        failure: Exception | None = None
        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            futures = {
                executor.submit(self._wire_one_link, link): link for link in links
            }
            for future in as_completed(futures):
                link = futures[future]
                try:
                    future.result()
                except Exception as exc:  # noqa: BLE001 - aggregate link setup
                    if failure is None:
                        failure = exc
                    logging.error(
                        "RusckerLauncher: failed to wire %s<->%s: %s",
                        link.source.name,
                        link.target.name,
                        exc,
                    )
                else:
                    setup += 1
                    if progress_cb:
                        progress_cb("LINK_SETUP", setup, len(links))
        if failure is not None:
            raise RuntimeError(
                f"RusckerLauncher: set up {setup} of {len(links)} link(s): {failure}"
            ) from failure

    def _wire_one_link(self, link: Any) -> None:
        link_id = self._create_link(link)
        try:
            self._apply_impairment(link_id, link)
        except Exception:
            try:
                self._delete_link_by_id(link_id)
            except Exception as cleanup_exc:  # noqa: BLE001 - preserve primary
                logging.error(
                    "RusckerLauncher: failed to roll back link %s: %s",
                    link_id,
                    cleanup_exc,
                )
            raise
        self._remember_link(link, link_id)
