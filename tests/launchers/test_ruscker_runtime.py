"""Tests for the Ruscker container handle and command transport."""

from __future__ import annotations

import base64
import json
from types import SimpleNamespace

import pytest

from satgonetem.launchers.ruscker_runtime import (
    AGENT_CLIENT,
    RusckerContainer,
    RusckerContainerRuntime,
)
from satgonetem.proto.ruscker.v1 import node_pb2

pytestmark = pytest.mark.unit


class _NodeService:
    def __init__(self, response: SimpleNamespace | None = None) -> None:
        self.response = response or SimpleNamespace(exit_code=0, stdout=b"", stderr=b"")
        self.requests: list[object] = []
        self.inspect_response = SimpleNamespace(
            summary=SimpleNamespace(
                node_id="n1", name="node", status=node_pb2.NODE_STATUS_RUNNING, pid=42
            )
        )

    def Exec(self, request):
        self.requests.append(request)
        return self.response

    def InspectNode(self, request):
        self.requests.append(request)
        return self.inspect_response


def _runtime(service: _NodeService, *, name: str = "Sat0") -> RusckerContainerRuntime:
    container = RusckerContainer("n1", name, 42, service)
    return RusckerContainerRuntime(lambda: service, {name: container})


def test_exec_transports_command_through_agent_client():
    service = _NodeService(
        SimpleNamespace(exit_code=0, stdout=b"hello\n", stderr=b"warning\n")
    )
    runtime = _runtime(service)

    exit_code, output = runtime.exec(runtime.get("Sat0"), ["sh", "-c", "echo hi"])

    assert exit_code == 0
    assert output == b"hello\n\nwarning\n"
    request = service.requests[0]
    assert isinstance(request, node_pb2.ExecRequest)
    assert request.node_id == "n1"
    assert request.command[0] == AGENT_CLIENT
    payload = json.loads(base64.b64decode(request.command[1]).decode())
    assert payload == {"command": ["sh", "-c", "echo hi"], "detach": False}


def test_exec_forwards_detach_flag():
    service = _NodeService()
    runtime = _runtime(service)

    runtime.exec(runtime.get("Sat0"), ["sleep", "10"], detach=True)

    payload = json.loads(base64.b64decode(service.requests[0].command[1]).decode())
    assert payload["detach"] is True


def test_exec_reports_missing_agent_client():
    service = _NodeService(
        SimpleNamespace(
            exit_code=127,
            stdout=b"",
            stderr=b"exec failed: execvp sgn-exec: No such file or directory",
        )
    )
    runtime = _runtime(service)

    with pytest.raises(RuntimeError, match="ruscker/Dockerfile"):
        runtime.exec(runtime.get("Sat0"), ["true"])


def test_exec_wraps_transport_errors():
    service = _NodeService()

    def fail(_request):
        raise RuntimeError("daemon gone")

    service.Exec = fail  # type: ignore[method-assign]
    runtime = _runtime(service)

    with pytest.raises(RuntimeError, match="exec failed in node Sat0"):
        runtime.exec(runtime.get("Sat0"), ["true"])


def test_runtime_get_unknown_container_raises():
    runtime = _runtime(_NodeService())

    with pytest.raises(KeyError, match="no container"):
        runtime.get("Sat9")


def test_container_attrs_and_reload_refresh_pid():
    service = _NodeService()
    container = RusckerContainer("n1", "node", 42, service)

    assert container.attrs == {"State": {"Pid": 42, "Running": True}}
    service.inspect_response = SimpleNamespace(
        summary=SimpleNamespace(
            node_id="n1", name="node", status=node_pb2.NODE_STATUS_STOPPED, pid=0
        )
    )

    container.reload()

    assert container.pid is None
    assert container.attrs["State"]["Running"] is False
