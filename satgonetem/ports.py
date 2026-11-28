"""Narrow ports and default adapters for external boundaries.

The protocols in this module are deliberately small. Production code depends
on them instead of calling ``subprocess`` or creating gRPC stubs directly;
tests substitute fakes without patching library internals.
"""

from __future__ import annotations

import subprocess
from collections.abc import Sequence
from typing import Any, Protocol, runtime_checkable


@runtime_checkable
class CommandRunner(Protocol):
    """Run a finite command and return its completed-process result."""

    def run(
        self, args: Sequence[str], **kwargs: Any
    ) -> subprocess.CompletedProcess[str]: ...


@runtime_checkable
class ProcessRunner(Protocol):
    """Start a long-running process and return the handle."""

    def popen(self, args: Sequence[str], **kwargs: Any) -> subprocess.Popen: ...


class SubprocessRunner:
    """Default adapter backed by :mod:`subprocess`."""

    def run(
        self, args: Sequence[str], **kwargs: Any
    ) -> subprocess.CompletedProcess[str]:
        if not any(key in kwargs for key in ("capture_output", "stdout", "stderr")):
            kwargs["capture_output"] = True
        kwargs.setdefault("text", True)
        return subprocess.run(list(args), **kwargs)

    def popen(self, args: Sequence[str], **kwargs: Any) -> subprocess.Popen:
        return subprocess.Popen(list(args), **kwargs)


default_runner = SubprocessRunner()


@runtime_checkable
class GrpcConnection(Protocol):
    """A gRPC channel/stub pair that can be closed as one unit."""

    channel: Any
    client: Any

    def close(self) -> None: ...


class GrpcClientFactory(Protocol):
    """Create a GoNetEm gRPC connection for a server address."""

    def connect(self, server_address: str) -> GrpcConnection: ...


class _GrpcConnection:
    def __init__(self, channel: Any, client: Any) -> None:
        self.channel = channel
        self.client = client

    def close(self) -> None:
        self.channel.close()


class GoNetEmGrpcClientFactory:
    """Default adapter that creates an insecure GoNetEm channel and stub."""

    def connect(self, server_address: str) -> GrpcConnection:
        import grpc

        import satgonetem.proto.netem_pb2_grpc as netem_grpc

        channel = grpc.insecure_channel(server_address)
        return _GrpcConnection(channel, netem_grpc.NetemStub(channel))


def parse_grpc_endpoint(endpoint: str) -> tuple[str, bool]:
    """Normalize a gRPC endpoint and report whether TLS should be used.

    Args:
        endpoint: ``unix:///path``, an absolute socket path, ``http://host:port``,
            or ``https://host:port``.

    Returns:
        A ``(target, secure)`` tuple suitable for ``grpc.insecure_channel`` or
        ``grpc.secure_channel``.

    Raises:
        TypeError: If *endpoint* is not a string.
        ValueError: If *endpoint* is empty or uses an unsupported form.
    """
    if not isinstance(endpoint, str):
        raise TypeError(f"gRPC endpoint must be a string, got {endpoint!r}")
    value = endpoint.strip()
    if not value:
        raise ValueError("gRPC endpoint must not be empty")

    if value.startswith("unix://"):
        path = value[len("unix://") :]
        if not path:
            raise ValueError(f"gRPC endpoint {endpoint!r} has an empty socket path")
        if not path.startswith("/"):
            path = "/" + path
        return f"unix://{path}", False
    if value.startswith("unix:"):
        path = value[len("unix:") :]
        if not path:
            raise ValueError(f"gRPC endpoint {endpoint!r} has an empty socket path")
        if not path.startswith("/"):
            path = "/" + path
        return f"unix://{path}", False
    if value.startswith("https://"):
        target = value[len("https://") :]
        if not target:
            raise ValueError(f"gRPC endpoint {endpoint!r} has an empty target")
        return target, True
    if value.startswith("http://"):
        target = value[len("http://") :]
        if not target:
            raise ValueError(f"gRPC endpoint {endpoint!r} has an empty target")
        return target, False
    if value.startswith("tcp://"):
        target = value[len("tcp://") :]
        if not target:
            raise ValueError(f"gRPC endpoint {endpoint!r} has an empty target")
        return target, False
    if value.startswith("/"):
        return f"unix://{value}", False
    if ":" in value:
        return value, False
    raise ValueError(
        f"Unsupported gRPC endpoint {endpoint!r}; expected unix:///path, "
        "an absolute socket path, http://host:port, or https://host:port"
    )


@runtime_checkable
class RusckerGrpcConnection(Protocol):
    """A Ruscker channel plus the service stubs used by the launcher."""

    channel: Any
    node: Any
    link: Any
    image: Any

    def close(self) -> None: ...


class RusckerClientFactory(Protocol):
    """Create a Ruscker gRPC connection for an endpoint."""

    def connect(self, endpoint: str) -> RusckerGrpcConnection: ...


class _RusckerGrpcConnection:
    def __init__(self, channel: Any, node: Any, link: Any, image: Any) -> None:
        self.channel = channel
        self.node = node
        self.link = link
        self.image = image

    def close(self) -> None:
        self.channel.close()


class GrpcRusckerClientFactory:
    """Default adapter that creates Ruscker gRPC stubs for an endpoint."""

    def connect(self, endpoint: str) -> RusckerGrpcConnection:
        import grpc

        from satgonetem.proto.ruscker.v1 import (
            image_pb2_grpc,
            link_pb2_grpc,
            node_pb2_grpc,
        )

        target, secure = parse_grpc_endpoint(endpoint)
        # gRPC Python derives an :authority from the unix socket path and
        # percent-encodes it ("home%2F..."), which tonic rejects with an
        # HTTP/2 PROTOCOL_ERROR. A fixed, valid authority keeps unix sockets
        # usable without changing the server.
        options = (
            (("grpc.default_authority", "localhost"),)
            if target.startswith("unix:")
            else ()
        )
        channel = (
            grpc.secure_channel(target, grpc.ssl_channel_credentials(), options=options)
            if secure
            else grpc.insecure_channel(target, options=options)
        )
        return _RusckerGrpcConnection(
            channel,
            node_pb2_grpc.NodeServiceStub(channel),
            link_pb2_grpc.LinkServiceStub(channel),
            image_pb2_grpc.ImageServiceStub(channel),
        )


class ContainerRuntime(Protocol):
    """Container lookup and command execution."""

    def get(self, name: str) -> Any: ...

    def pid(self, container: Any) -> int | None: ...

    def exec(
        self, container: Any, command: list[str], detach: bool = False
    ) -> tuple[int, Any]: ...


class DockerContainerRuntime:
    """Default container adapter backed by the Docker SDK."""

    def __init__(self) -> None:
        self._client = None

    def _get_client(self):
        if self._client is None:
            import docker

            self._client = docker.from_env()
        return self._client

    def get(self, name: str) -> Any:
        return self._get_client().containers.get(name)

    def pid(self, container: Any) -> int | None:
        pid = container.attrs.get("State", {}).get("Pid")
        return int(pid) if pid else None

    def exec(
        self, container: Any, command: list[str], detach: bool = False
    ) -> tuple[int, Any]:
        return container.exec_run(cmd=command, detach=detach)


class NetworkNamespace(Protocol):
    """Create interfaces inside Linux network namespaces."""

    def create_dummy_interface(self, pid: int, name: str) -> None: ...

    def create_veth(
        self,
        source_pid: int,
        destination_pid: int,
        source_name: str,
        destination_name: str,
    ) -> None: ...


class LinuxNetworkNamespace:
    """Default namespace adapter using setns and pyroute2."""

    CLONE_NEWNET = 0x40000000

    @staticmethod
    def _setns(libc: Any, ns_fd: Any, target: str) -> None:
        import ctypes

        if libc.setns(ns_fd.fileno(), LinuxNetworkNamespace.CLONE_NEWNET) != 0:
            errno = ctypes.get_errno()
            raise OSError(errno, f"setns failed for {target}")

    @staticmethod
    def _open_current_netns() -> Any:
        try:
            return open("/proc/thread-self/ns/net", "rb")
        except FileNotFoundError:
            return open("/proc/self/ns/net", "rb")

    @staticmethod
    def _lookup_interface_index(ipr: Any, name: str) -> int:
        indices = ipr.link_lookup(ifname=name)
        if not indices:
            raise RuntimeError(f"Network interface {name!r} not found after creation")
        return int(indices[0])

    @staticmethod
    def _delete_interface_best_effort(ipr: Any, name: str) -> None:
        try:
            indices = ipr.link_lookup(ifname=name)
            if indices:
                ipr.link("del", index=indices[0])
        except Exception:  # noqa: BLE001 - best-effort rollback
            pass

    def create_dummy_interface(self, pid: int, name: str) -> None:
        import ctypes

        from pyroute2 import IPRoute

        libc = ctypes.CDLL("libc.so.6", use_errno=True)
        with self._open_current_netns() as saved_ns:
            entered_target_ns = False
            try:
                with open(f"/proc/{pid}/ns/net", "rb") as ns_fd:
                    self._setns(libc, ns_fd, f"PID {pid}")
                    entered_target_ns = True
                    with IPRoute() as ipr:
                        ipr.link("add", ifname=name, kind="dummy")
                        try:
                            idx = self._lookup_interface_index(ipr, name)
                            ipr.link("set", index=idx, state="up")
                        except BaseException:
                            self._delete_interface_best_effort(ipr, name)
                            raise
            finally:
                # A failed restore would silently leave this thread in the
                # target namespace, so surface it instead of ignoring errno.
                if entered_target_ns:
                    self._setns(libc, saved_ns, "host network namespace")

    def create_veth(
        self,
        source_pid: int,
        destination_pid: int,
        source_name: str,
        destination_name: str,
    ) -> None:
        import ctypes

        from pyroute2 import IPRoute

        libc = ctypes.CDLL("libc.so.6", use_errno=True)
        with self._open_current_netns() as saved_ns:
            entered_target_ns = False
            veth_created = False
            in_destination_ns = False
            try:
                with open(f"/proc/{source_pid}/ns/net", "rb") as ns_fd:
                    self._setns(libc, ns_fd, f"PID {source_pid}")
                    entered_target_ns = True
                    with IPRoute() as ipr:
                        ipr.link(
                            "add",
                            ifname=source_name,
                            kind="veth",
                            peer={
                                "ifname": destination_name,
                                "net_ns_fd": f"/proc/{destination_pid}/ns/net",
                            },
                        )
                        veth_created = True
                        idx = self._lookup_interface_index(ipr, source_name)
                        ipr.link("set", index=idx, state="up")

                with open(f"/proc/{destination_pid}/ns/net", "rb") as ns_fd:
                    self._setns(libc, ns_fd, f"PID {destination_pid}")
                    in_destination_ns = True
                    with IPRoute() as ipr:
                        idx = self._lookup_interface_index(ipr, destination_name)
                        ipr.link("set", index=idx, state="up")
            except BaseException:
                if veth_created:
                    try:
                        if in_destination_ns:
                            with open(f"/proc/{source_pid}/ns/net", "rb") as src_fd:
                                self._setns(libc, src_fd, f"PID {source_pid}")
                        with IPRoute() as ipr:
                            self._delete_interface_best_effort(ipr, source_name)
                    except Exception:  # noqa: BLE001 - preserve primary error
                        pass
                raise
            finally:
                # A failed restore would silently leave this thread in the
                # target namespace, so surface it instead of ignoring errno.
                if entered_target_ns:
                    self._setns(libc, saved_ns, "host network namespace")


__all__ = [
    "CommandRunner",
    "ContainerRuntime",
    "DockerContainerRuntime",
    "GoNetEmGrpcClientFactory",
    "GrpcClientFactory",
    "GrpcConnection",
    "GrpcRusckerClientFactory",
    "LinuxNetworkNamespace",
    "NetworkNamespace",
    "ProcessRunner",
    "RusckerClientFactory",
    "RusckerGrpcConnection",
    "SubprocessRunner",
    "default_runner",
    "parse_grpc_endpoint",
]
