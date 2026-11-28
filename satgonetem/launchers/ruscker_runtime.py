"""Node handles and command execution for the Ruscker launcher.

Ruscker v0.4.0 runs ``NodeService.Exec`` processes with a fixed capability
profile that excludes ``CAP_NET_ADMIN``. Topology configuration (addresses,
routes, qdiscs, routing daemons) therefore cannot run through a plain
``Exec``. The custom images ship two helpers:

* ``sgn-agent`` runs as the node PID 1 with ``NET_ADMIN`` and executes
  commands on a Unix socket inside the node;
* ``sgn-exec`` is a tiny client that forwards one command to that agent.

The launcher still uses ``NodeService.Exec`` (as the launcher contract
requires); the client/agent pair only restores the capabilities that Ruscker's
``Exec`` profile drops.
"""

from __future__ import annotations

import base64
import json
from typing import Any

from satgonetem.proto.ruscker.v1 import node_pb2

AGENT_COMMAND = "/usr/local/bin/sgn-agent"
AGENT_CLIENT = "/usr/local/bin/sgn-exec"


class RusckerContainer:
    """Container-like handle attached to a :class:`~satgonetem.models.node.Node`."""

    def __init__(
        self,
        node_id: str,
        name: str,
        pid: int | None,
        node_service: Any,
    ) -> None:
        self.node_id = node_id
        self.name = name
        self.pid = pid
        self._node_service = node_service

    @property
    def attrs(self) -> dict[str, Any]:
        """Docker-shaped state dictionary used by :class:`HILManager`."""
        return {"State": {"Pid": self.pid, "Running": self.pid is not None}}

    def reload(self) -> None:
        """Refresh the cached PID from ``NodeService.InspectNode``.

        Raises:
            RuntimeError: If the node cannot be inspected.
        """
        try:
            response = self._node_service.InspectNode(
                node_pb2.InspectNodeRequest(node_id=self.node_id)
            )
        except Exception as exc:  # noqa: BLE001 - boundary translation
            raise RuntimeError(
                f"Ruscker: could not inspect node {self.name}: {exc}"
            ) from exc
        summary = response.summary
        running = summary.status == node_pb2.NODE_STATUS_RUNNING
        self.pid = int(summary.pid) if running and summary.pid else None

    def __repr__(self) -> str:
        return f"RusckerContainer(name={self.name!r}, node_id={self.node_id!r})"


class RusckerContainerRuntime:
    """``ContainerRuntime`` adapter backed by Ruscker ``NodeService``.

    Exec calls are wrapped in a client invocation so the command runs with the
    node agent's capabilities. The HTTP/gRPC transport remains
    ``NodeService.Exec``.
    """

    def __init__(
        self,
        node_service_getter: Any,
        containers: dict[str, RusckerContainer],
        agent_client: str = AGENT_CLIENT,
    ) -> None:
        self._node_service_getter = node_service_getter
        self._containers = containers
        self._agent_client = agent_client

    def get(self, name: str) -> RusckerContainer:
        """Return the handle registered for *name*."""
        try:
            return self._containers[name]
        except KeyError as exc:
            raise KeyError(f"Ruscker: no container registered for {name!r}") from exc

    @staticmethod
    def pid(container: RusckerContainer) -> int | None:
        """Return the cached kernel PID of *container*."""
        return container.pid

    def exec(
        self, container: RusckerContainer, command: list[str], detach: bool = False
    ) -> tuple[int, bytes]:
        """Run *command* inside *container* through the node agent.

        Args:
            container: Node handle returned by :meth:`get`.
            command: Argument vector to execute.
            detach: When true the agent starts the command in the background
                and returns immediately.

        Returns:
            ``(exit_code, combined_stdout_stderr)``.

        Raises:
            RuntimeError: If the RPC transport fails or the agent client is
                missing from the image.
        """
        request = {
            "command": [str(part) for part in command],
            "detach": bool(detach),
        }
        payload = base64.b64encode(
            json.dumps(request, separators=(",", ":")).encode("utf-8")
        ).decode("ascii")
        try:
            response = self._node_service_getter().Exec(
                node_pb2.ExecRequest(
                    node_id=container.node_id,
                    command=[self._agent_client, payload],
                )
            )
        except Exception as exc:  # noqa: BLE001 - boundary translation
            raise RuntimeError(
                f"Ruscker: exec failed in node {container.name}: {exc}"
            ) from exc

        stdout = bytes(response.stdout or b"")
        stderr = bytes(response.stderr or b"")
        if response.exit_code == 127 and b"exec failed" in stderr:
            raise RuntimeError(
                f"Ruscker: node {container.name} has no {self._agent_client!r}; "
                "use an image built from ruscker/Dockerfile"
            )
        output = stdout + b"\n" + stderr if stdout and stderr else stdout or stderr
        return int(response.exit_code), output
