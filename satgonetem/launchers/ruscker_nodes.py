"""Ruscker node creation, startup, and command-agent readiness."""

from __future__ import annotations

import logging
import time
from typing import Any

import grpc

from satgonetem.launchers.ruscker_runtime import AGENT_COMMAND, RusckerContainer
from satgonetem.proto.ruscker.v1 import node_pb2

AGENT_READY_TIMEOUT_S = 10.0
AGENT_READY_POLL_S = 0.1
SHARED_TMP_DIR = "/tmp"


class RusckerNodeMixin:
    """Create, start, and attach Ruscker nodes to topology nodes."""

    _node_ids: dict[str, str]
    _node_names: dict[str, str]
    _containers: dict[str, RusckerContainer]

    def _create_and_start_node(self, node: Any) -> None:
        """Create one Ruscker node, start it, and attach its runtime handles."""
        image = self._image_for_node(node)
        ruscker_name = self._ruscker_name(node.name)
        request = node_pb2.CreateNodeRequest(
            name=ruscker_name,
            hostname=node.name,
            image=image,
            command=[AGENT_COMMAND],
            mounts=[
                node_pb2.BindMount(
                    source=SHARED_TMP_DIR,
                    target=SHARED_TMP_DIR,
                    read_only=False,
                )
            ],
            security=node_pb2.SecurityOptions(cap_add=["NET_ADMIN"]),
        )
        try:
            response = self._node_service.CreateNode(request)
        except grpc.RpcError as exc:
            raise RuntimeError(
                f"RusckerLauncher: CreateNode failed for {node.name}: {exc}"
            ) from exc
        node_id = response.node_id
        if not node_id:
            raise RuntimeError(
                f"RusckerLauncher: CreateNode returned no node id for {node.name}"
            )
        self._node_ids[node.name] = node_id
        self._node_names[node.name] = ruscker_name

        try:
            start = self._node_service.StartNode(
                node_pb2.StartNodeRequest(node_id=node_id)
            )
        except grpc.RpcError as exc:
            raise RuntimeError(
                f"RusckerLauncher: StartNode failed for {node.name}: {exc}"
            ) from exc
        pid = int(start.pid) if start.pid else None
        container = RusckerContainer(
            node_id=node_id,
            name=ruscker_name,
            pid=pid,
            node_service=self._node_service,
        )
        self._containers[node.name] = container
        node.container = container
        node.container_pid = pid
        node.container_runtime = self._container_runtime
        logging.debug(
            "RusckerLauncher: node %s -> %s (id=%s, pid=%s)",
            node.name,
            ruscker_name,
            node_id,
            pid,
        )
        self._wait_for_agent(container)

    def _wait_for_agent(
        self,
        container: RusckerContainer,
        timeout_s: float | None = None,
    ) -> None:
        """Wait until the node-side command agent answers.

        Raises:
            RuntimeError: If the agent does not answer within the configured
                timeout (the last transport error is included).
        """
        if timeout_s is None:
            timeout_s = getattr(self, "_agent_ready_timeout", AGENT_READY_TIMEOUT_S)
        deadline = time.monotonic() + timeout_s
        last_error: Exception | None = None
        while True:
            try:
                exit_code, output = self._container_runtime.exec(
                    container, ["/bin/true"]
                )
            except RuntimeError as exc:
                # A 127 from ruscker-init can be transient under a large
                # concurrent startup burst; retry until the deadline and
                # report the last error in the timeout message.
                last_error = exc
            else:
                if exit_code == 0:
                    return
                last_error = RuntimeError(
                    "command agent probe exited "
                    f"{exit_code}: {output.decode('utf-8', errors='replace').strip()}"
                )
            if time.monotonic() >= deadline:
                raise RuntimeError(
                    f"RusckerLauncher: command agent did not become ready in "
                    f"node {container.name} within {timeout_s:.0f}s: {last_error}"
                )
            time.sleep(AGENT_READY_POLL_S)
