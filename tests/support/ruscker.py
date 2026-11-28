"""Fakes for the Ruscker gRPC boundary used by launcher tests."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import grpc

from satgonetem.proto.ruscker.v1 import link_pb2, node_pb2


class FakeRpcError(grpc.RpcError):
    """gRPC error with the code/details the launcher inspects."""

    def __init__(self, code: grpc.StatusCode, details: str = "") -> None:
        super().__init__(details)
        self._code = code
        self._details = details

    def code(self) -> grpc.StatusCode:
        return self._code

    def details(self) -> str:
        return self._details

    def __str__(self) -> str:
        return (
            f"{self._code.name}: {self._details}" if self._details else self._code.name
        )


class FakeRusckerImageService:
    def __init__(self, images: list[str] | None = None) -> None:
        self.images = ["satgonetem-ruscker:latest"] if images is None else list(images)
        self.fail = False

    def ListImages(self, _request: Any) -> Any:
        if self.fail:
            raise RuntimeError("image service unavailable")
        parsed = []
        for ref in self.images:
            name, _, tag = ref.partition(":")
            parsed.append(SimpleNamespace(name=name, tag=tag or "latest"))
        return SimpleNamespace(images=parsed)


class FakeRusckerNodeService:
    def __init__(self, image_service: FakeRusckerImageService | None = None) -> None:
        self.image_service = image_service
        self.created: list[Any] = []
        self.started: list[str] = []
        self.exec_calls: list[Any] = []
        self.inspected: list[str] = []
        self.removed: list[str] = []
        self.batch_removed: list[list[str]] = []
        self.fail_create_for: set[str] = set()
        self.fail_start_for: set[str] = set()
        self.fail_remove_for: set[str] = set()
        self.agent_missing = False
        self.exec_exit_code = 0
        self.exec_stdout = b""
        self.exec_stderr = b""
        self.exec_responses: list[tuple[int, bytes, bytes]] = []

    def CreateNode(self, request: Any) -> Any:
        if request.name in self.fail_create_for:
            raise RuntimeError(f"cannot create {request.name}")
        self.created.append(request)
        node_id = f"node-{len(self.created) - 1}"
        return SimpleNamespace(node_id=node_id)

    def _summary_for(self, node_id: str, name: str | None = None) -> Any:
        pid = 1000 + int(node_id.rsplit("-", 1)[-1])
        return SimpleNamespace(
            node_id=node_id,
            name=name or node_id,
            status=node_pb2.NODE_STATUS_RUNNING,
            pid=pid,
        )

    def StartNode(self, request: Any) -> Any:
        if request.node_id in self.fail_start_for:
            raise RuntimeError(f"cannot start {request.node_id}")
        self.started.append(request.node_id)
        pid = 1000 + int(request.node_id.rsplit("-", 1)[-1])
        return SimpleNamespace(node_id=request.node_id, pid=pid)

    def Exec(self, request: Any) -> Any:
        self.exec_calls.append(request)
        if self.exec_responses:
            exit_code, stdout, stderr = self.exec_responses.pop(0)
            return SimpleNamespace(exit_code=exit_code, stdout=stdout, stderr=stderr)
        if self.agent_missing:
            return SimpleNamespace(
                exit_code=127,
                stdout=b"",
                stderr=b"exec failed: execvp sgn-exec: No such file or directory",
            )
        return SimpleNamespace(
            exit_code=self.exec_exit_code,
            stdout=self.exec_stdout,
            stderr=self.exec_stderr,
        )

    def InspectNode(self, request: Any) -> Any:
        self.inspected.append(request.node_id)
        # Created node names are the Ruscker project-scoped names; tests only
        # need a running summary with a positive PID.
        return SimpleNamespace(summary=self._summary_for(request.node_id))

    def ListNodes(self, _request: Any) -> Any:
        return SimpleNamespace(
            nodes=[
                self._summary_for(f"node-{index}", request.name)
                for index, request in enumerate(self.created)
            ]
        )

    def BatchRemoveNodes(self, request: Any) -> Any:
        chunk = list(request.node_ids)
        self.batch_removed.append(chunk)
        results = []
        for node_id in chunk:
            error = "remove failed" if node_id in self.fail_remove_for else ""
            if not error:
                self.removed.append(node_id)
            results.append(SimpleNamespace(node_id=node_id, error=error))
        return SimpleNamespace(results=results)

    def RemoveNode(self, request: Any) -> Any:
        if request.node_id in self.fail_remove_for:
            raise RuntimeError(f"cannot remove {request.node_id}")
        self.removed.append(request.node_id)
        return SimpleNamespace(node_id=request.node_id)


class FakeRusckerLinkService:
    def __init__(self) -> None:
        self.created: list[Any] = []
        self.updated: list[Any] = []
        self.deleted: list[str] = []
        self.batch_deleted: list[list[str]] = []
        self.fail_create_for: set[frozenset[str]] = set()
        self.fail_update = False
        self.fail_delete = False

    def CreateLink(self, request: Any) -> Any:
        key = frozenset((request.node_a, request.node_b))
        if key in self.fail_create_for:
            raise RuntimeError(f"cannot create link {key}")
        self.created.append(request)
        link_id = f"link-{len(self.created) - 1}"
        return SimpleNamespace(
            link=SimpleNamespace(
                link_id=link_id,
                kind=link_pb2.LINK_KIND_P2P_VETH,
                node_a=request.node_a,
                if_a=request.if_a,
                node_b=request.node_b,
                if_b=request.if_b,
            )
        )

    def UpdateLink(self, request: Any) -> Any:
        if self.fail_update:
            raise RuntimeError("update failed")
        self.updated.append(request)
        return SimpleNamespace(link=SimpleNamespace(link_id=request.link_id))

    def ListLinks(self, request: Any) -> Any:
        summaries = []
        for index, created in enumerate(self.created):
            if request.node_id and request.node_id not in (
                created.node_a,
                created.node_b,
            ):
                continue
            summaries.append(
                SimpleNamespace(
                    link_id=f"link-{index}",
                    kind=link_pb2.LINK_KIND_P2P_VETH,
                    node_a=created.node_a,
                    if_a=created.if_a,
                    node_b=created.node_b,
                    if_b=created.if_b,
                )
            )
        return SimpleNamespace(links=summaries)

    def DeleteLink(self, request: Any) -> Any:
        if self.fail_delete:
            raise RuntimeError("delete failed")
        self.deleted.append(request.link_id)
        return SimpleNamespace(link_id=request.link_id)

    def BatchDeleteLinks(self, request: Any) -> Any:
        ids = list(request.link_ids)
        self.batch_deleted.append(ids)
        results = []
        for link_id in ids:
            error = "delete failed" if self.fail_delete else ""
            if not error:
                self.deleted.append(link_id)
            results.append(SimpleNamespace(link_id=link_id, error=error))
        return SimpleNamespace(results=results)


class FakeRusckerConnection:
    def __init__(
        self,
        node: FakeRusckerNodeService | None = None,
        link: FakeRusckerLinkService | None = None,
        image: FakeRusckerImageService | None = None,
    ) -> None:
        self.image = image or FakeRusckerImageService()
        self.node = node or FakeRusckerNodeService(self.image)
        self.link = link or FakeRusckerLinkService()
        self.channel = SimpleNamespace(close=self._close)
        self.closed = False

    def _close(self) -> None:
        self.closed = True

    def close(self) -> None:
        self._close()


class FakeRusckerClientFactory:
    def __init__(self, connection: FakeRusckerConnection) -> None:
        self.connection = connection
        self.endpoints: list[str] = []
        self.error: Exception | None = None

    def connect(self, endpoint: str) -> FakeRusckerConnection:
        self.endpoints.append(endpoint)
        if self.error is not None:
            raise self.error
        return self.connection


def make_node(name: str) -> Any:
    node = SimpleNamespace(
        name=name,
        id=int(name[3:]),
        image="",
        container=None,
        container_pid=None,
        container_runtime=None,
    )
    return node


def make_link(
    source: Any,
    target: Any,
    *,
    delay: int = 12,
    loss: float = 0.0,
    jitter: int = 0,
    link_type: str = "InterSatelliteLink",
    capacity: int = 1000,
    peer1_capacity: int = 0,
    peer2_capacity: int = 0,
    use_budget: bool = False,
) -> Any:
    link = SimpleNamespace(
        source=source,
        target=target,
        delay=delay,
        loss=loss,
        jitter=jitter,
        type=link_type,
        capacity=capacity,
        default_capacity_kbps=capacity,
        peer1_capacity=peer1_capacity,
        peer2_capacity=peer2_capacity,
        use_budget=use_budget,
    )
    link.get_capacity = lambda: link.peer1_capacity or link.capacity
    return link
