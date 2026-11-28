"""Ruscker teardown and crash-safe cleanup."""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

import grpc

from satgonetem.proto.ruscker.v1 import link_pb2, node_pb2

BATCH_NODE_CHUNK_SIZE = 128


class RusckerTeardownMixin:
    """Stop/remove nodes and links, including orphans from an earlier run."""

    _node_ids: dict[str, str]
    _node_names: dict[str, str]
    _containers: dict[str, Any]
    _link_ids: dict[frozenset[str], str]

    def _project_node_ids(self) -> set[str]:
        """Return every Ruscker node id carrying this launcher's prefix."""
        try:
            response = self._node_service.ListNodes(
                node_pb2.ListNodesRequest(include_stopped=True)
            )
        except Exception as exc:  # noqa: BLE001 - boundary translation
            raise RuntimeError(
                f"RusckerLauncher: ListNodes failed during teardown: {exc}"
            ) from exc
        prefix = self._ruscker_name_prefix()
        return {
            summary.node_id
            for summary in response.nodes
            if summary.name.startswith(prefix)
        }

    def _remove_nodes(self, node_ids: set[str]) -> bool:
        """Force-remove *node_ids*; return whether every removal succeeded."""
        if not node_ids:
            return True
        ordered = sorted(node_ids)
        succeeded = True
        for start in range(0, len(ordered), BATCH_NODE_CHUNK_SIZE):
            chunk = ordered[start : start + BATCH_NODE_CHUNK_SIZE]
            chunk_ok = True
            try:
                response = self._node_service.BatchRemoveNodes(
                    node_pb2.BatchRemoveNodesRequest(node_ids=chunk, force=True)
                )
            except Exception as exc:  # noqa: BLE001 - fall back per node
                logging.error(
                    "RusckerLauncher: BatchRemoveNodes failed (%s); "
                    "removing nodes one by one",
                    exc,
                )
                for node_id in chunk:
                    chunk_ok = self._remove_one_node(node_id) and chunk_ok
                succeeded = succeeded and chunk_ok
                continue
            failures = {result.node_id for result in response.results if result.error}
            if failures:
                for node_id in sorted(failures):
                    logging.error(
                        "RusckerLauncher: BatchRemoveNodes failed for %s",
                        node_id,
                    )
                    chunk_ok = self._remove_one_node(node_id) and chunk_ok
            if len(response.results) != len(chunk):
                logging.error(
                    "RusckerLauncher: BatchRemoveNodes returned %d result(s) "
                    "for %d node(s)",
                    len(response.results),
                    len(chunk),
                )
                chunk_ok = False
            succeeded = succeeded and chunk_ok
        return succeeded

    def _remove_one_node(self, node_id: str) -> bool:
        try:
            self._node_service.RemoveNode(
                node_pb2.RemoveNodeRequest(node_id=node_id, force=True)
            )
            return True
        except grpc.RpcError as exc:
            if exc.code() == grpc.StatusCode.NOT_FOUND:
                return True
            logging.error("RusckerLauncher: could not remove node %s: %s", node_id, exc)
            return False
        except Exception as exc:  # noqa: BLE001 - cleanup keeps going
            logging.error("RusckerLauncher: could not remove node %s: %s", node_id, exc)
            return False

    def _link_ids_for_nodes(self, node_ids: set[str]) -> tuple[set[str], bool]:
        """Return link ids attached to *node_ids* and whether listing worked."""
        link_ids = set(self._link_ids.values())
        succeeded = True
        for node_id in sorted(node_ids):
            try:
                response = self._link_service.ListLinks(
                    link_pb2.ListLinksRequest(node_id=node_id)
                )
            except Exception as exc:  # noqa: BLE001 - cleanup keeps going
                logging.error(
                    "RusckerLauncher: ListLinks failed for node %s during teardown: %s",
                    node_id,
                    exc,
                )
                succeeded = False
                continue
            link_ids.update(
                summary.link_id for summary in response.links if summary.link_id
            )
        return link_ids, succeeded

    def _delete_link_ids(self, link_ids: set[str]) -> bool:
        """Delete *link_ids* by id, returning whether all deletes succeeded."""
        if not link_ids:
            return True
        ordered = sorted(link_ids)
        succeeded = True
        for start in range(0, len(ordered), BATCH_NODE_CHUNK_SIZE):
            chunk = ordered[start : start + BATCH_NODE_CHUNK_SIZE]
            chunk_ok = True
            try:
                response = self._link_service.BatchDeleteLinks(
                    link_pb2.BatchDeleteLinksRequest(link_ids=chunk)
                )
            except Exception as exc:  # noqa: BLE001 - fall back per link
                logging.error(
                    "RusckerLauncher: BatchDeleteLinks failed (%s); "
                    "deleting links one by one",
                    exc,
                )
                for link_id in chunk:
                    chunk_ok = self._delete_one_link(link_id) and chunk_ok
                succeeded = succeeded and chunk_ok
                continue
            failures = {result.link_id for result in response.results if result.error}
            for link_id in sorted(failures):
                logging.error(
                    "RusckerLauncher: BatchDeleteLinks failed for %s", link_id
                )
                chunk_ok = self._delete_one_link(link_id) and chunk_ok
            if len(response.results) != len(chunk):
                logging.error(
                    "RusckerLauncher: BatchDeleteLinks returned %d result(s) "
                    "for %d link(s)",
                    len(response.results),
                    len(chunk),
                )
                chunk_ok = False
            succeeded = succeeded and chunk_ok
        return succeeded

    def _delete_one_link(self, link_id: str) -> bool:
        try:
            self._link_service.DeleteLink(link_pb2.DeleteLinkRequest(link_id=link_id))
            return True
        except grpc.RpcError as exc:
            if exc.code() == grpc.StatusCode.NOT_FOUND:
                return True
            logging.error("RusckerLauncher: could not delete link %s: %s", link_id, exc)
            return False
        except Exception as exc:  # noqa: BLE001 - cleanup keeps going
            logging.error("RusckerLauncher: could not delete link %s: %s", link_id, exc)
            return False

    def _clear_runtime_state(self) -> None:
        """Drop every handle that belongs to the closed project."""
        self._node_ids.clear()
        self._node_names.clear()
        self._containers.clear()
        self._link_ids.clear()

    # NetworkLauncher contract

    def close_project(
        self,
        progress_cb: Callable[[str, int, int], None] | None = None,
    ) -> None:
        """Delete the project's links and force-remove its nodes.

        The transport is kept alive when cleanup is incomplete so
        :meth:`force_close_project` (called by the manager as a fallback) can
        retry instead of losing the only handle to the daemon.

        Raises:
            RuntimeError: If the daemon is unreachable or cleanup is
                incomplete.
        """
        if self._connection is None and not self._node_ids and not self._link_ids:
            return
        self._get_connection()
        node_ids = set(self._node_ids.values())
        if progress_cb:
            progress_cb("CLOSE_NODE_COUNT", 0, len(node_ids))

        link_ids, list_ok = self._link_ids_for_nodes(node_ids)
        links_ok = list_ok and self._delete_link_ids(link_ids)
        nodes_ok = self._remove_nodes(node_ids)
        if not (links_ok and nodes_ok):
            if progress_cb:
                progress_cb("CLOSE_ERROR", 0, 0)
            raise RuntimeError(
                "RusckerLauncher: close_project did not complete; "
                f"links_ok={links_ok}, nodes_ok={nodes_ok}"
            )

        if progress_cb:
            progress_cb("CLOSE_NODE_CLOSE", len(node_ids), len(node_ids))
        self._clear_runtime_state()
        self._close_transport()
        if progress_cb:
            progress_cb("CLOSE_COMPLETED", len(node_ids), len(node_ids))

    def force_close_project(self) -> bool:
        """Best-effort cleanup that does not trust the cached handles.

        Returns:
            True when the daemon confirms that no project node remains (or
            there was nothing to clean). False when cleanup is incomplete and
            the caller must retain the launcher for a retry.
        """
        try:
            self._get_connection()
        except Exception as exc:  # noqa: BLE001 - report as unconfirmed
            if not self._node_ids and not self._link_ids:
                self._close_transport()
                return True
            logging.error(
                "RusckerLauncher: cannot reconnect to %s for force-close: %s",
                self._server_address,
                exc,
            )
            return False

        node_ids = set(self._node_ids.values())
        list_ok = True
        try:
            node_ids |= self._project_node_ids()
        except Exception as exc:  # noqa: BLE001 - fall back to tracked handles
            list_ok = False
            logging.error(
                "RusckerLauncher: could not list project nodes during "
                "force-close (%s); using tracked handles only",
                exc,
            )
            if not node_ids and not self._link_ids:
                return False

        link_ids, links_listed = self._link_ids_for_nodes(node_ids)
        list_ok = list_ok and links_listed
        links_ok = self._delete_link_ids(link_ids)
        nodes_ok = self._remove_nodes(node_ids)
        if not (list_ok and links_ok and nodes_ok):
            logging.error(
                "RusckerLauncher: force-close incomplete "
                "(list_ok=%s, links_ok=%s, nodes_ok=%s)",
                list_ok,
                links_ok,
                nodes_ok,
            )
            return False

        self._clear_runtime_state()
        self._close_transport()
        return True
