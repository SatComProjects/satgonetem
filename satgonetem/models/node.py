"""
Node - abstract base class for all network nodes in the emulator.

Responsibilities:
  - Core identity and state (name, id, position, interfaces, routing tables).
  - Container command execution and IP address assignment.
  - Interface lifecycle (create, up/down, state sync).
  - Routing daemon delegation (IS-IS / SR-MPLS via frr_manager).
  - OSPF is handled externally by OSPFDaemon.

Cross-cutting concerns such as packet capture, QoS, and traffic generation
are handled by the mixin classes in satgonetem.models.mixins.
"""

from __future__ import annotations

import base64
import ipaddress
import logging
import shlex
from collections.abc import Callable
from typing import Any

# Ensure the protobuf dependency for netem_pb2 is loaded first.
from google.protobuf import empty_pb2  # noqa: F401

from satgonetem.link_budget.antenna import Antenna
from satgonetem.models.interface import Interface
from satgonetem.models.routing_entry import RoutingEntry
from satgonetem.ports import (
    LinuxNetworkNamespace,
    NetworkNamespace,
    local_container_pid,
)
from satgonetem.utils.utils import unique_pair_id


class Node:
    """
    Abstract class defining the interface for all nodes in the emulator.
    """

    def __init__(self, name: str):
        self.name = name
        self.id = int(name[3:])
        self.ipv4_routing_table: list[RoutingEntry] = []
        self.interfaces: list[Interface] = []
        self.ipv4_previous_routing_table: list[RoutingEntry] = []
        self.ipv6_routing_table: list[RoutingEntry] = []
        self.ipv6_previous_routing_table: list[RoutingEntry] = []
        self.entries_to_edit: list[Any] = []
        self.type: str
        self.command_output = ""

        self.position: dict[str, float] = {}
        self.antenna: Antenna | None = None
        # Address blocks assigned by the topology-wide address plans.
        self.address_block: ipaddress.IPv4Network | None = None
        self.address_block_v6: ipaddress.IPv6Network | None = None

        # We create a loopback interface for the node
        self.loopback = Interface("lo", iface_type="lo")

        self.image = ""
        self.network_namespace: NetworkNamespace = LinuxNetworkNamespace()

        # gRPC client for GoNetem NodeRun (set by launcher after topology start)
        self.grpc_client: Any = None
        self.project_id: str = ""

    def _prepare_command(self, command: str | list[str]) -> list[str]:
        """Normalize a command to a list of strings."""
        if isinstance(command, str):
            if command.startswith("sh -c") or command.startswith("bash -c"):
                try:
                    return shlex.split(command)
                except ValueError as exc:
                    raise RuntimeError(
                        f"Malformed shell command for {self.name}: {exc}"
                    ) from exc
            else:
                return ["sh", "-c", command]
        return list(command)

    @property
    def is_attached(self) -> bool:
        """Whether the launcher supplied a project and a NodeRun client."""
        return self.grpc_client is not None and bool(self.project_id)

    def create_dummy_interface(self, name: str) -> None:
        """Create and enable a dummy interface inside the node."""
        interface = shlex.quote(name)
        self.execute_command(
            f"ip link add {interface} type dummy && ip link set {interface} up"
        )

    def connect_to(
        self,
        peer_node: Node,
        peer1_name: str,
        peer2_name: str,
        *,
        pid_resolver: Callable[[str, str], int] = local_container_pid,
    ) -> None:
        """Wire two host-local nodes explicitly (requires the hil extra)."""
        source_pid = pid_resolver(self.project_id, self.name)
        destination_pid = pid_resolver(peer_node.project_id, peer_node.name)
        try:
            self.network_namespace.create_veth(
                source_pid, destination_pid, peer1_name, peer2_name
            )
        except Exception as exc:
            logging.error(
                "Failed to create veth %s<->%s: %s",
                peer1_name,
                peer2_name,
                exc,
            )
            raise

    def execute_command(
        self,
        command: str | list[str],
        detach: bool = False,
        ok_exit_codes: tuple[int, ...] = (0,),
        *,
        timeout_s: float | None = None,
    ) -> str:
        """Run shell text or argv via NodeRun and check the exit code.

        Detached calls check the background launch only and return empty output.
        """
        from satgonetem.proto import netem_pb2

        if not self.is_attached:
            raise RuntimeError(f"{self.name} is not attached to a GoNetEm project")
        cmd = self._prepare_command(command)
        if detach:
            cmd = ["sh", "-c", f"nohup {shlex.join(cmd)} </dev/null >/dev/null 2>&1 &"]
        request = netem_pb2.NodeRunRequest(
            prjId=self.project_id, node=self.name, cmd=cmd
        )
        response = (
            self.grpc_client.NodeRun(request)
            if timeout_s is None
            else self.grpc_client.NodeRun(request, timeout=timeout_s)
        )
        if response.status.code == netem_pb2.StatusCode.ERROR:
            raise RuntimeError(
                f"NodeRun failed for {self.name}: {response.status.error}"
            )
        decoded = response.stdout.decode("utf-8").strip() if response.stdout else ""
        if not detach:
            self.command_output = decoded
        if response.exitCode not in ok_exit_codes:
            stderr = response.stderr.decode("utf-8").strip() if response.stderr else ""
            detail = (
                f"{decoded}\nstderr: {stderr}"
                if decoded and stderr
                else decoded or stderr
            )
            raise RuntimeError(
                f"Command failed in {self.name} (exit {response.exitCode}): {detail}"
            )
        return "" if detach else decoded

    def set_ipv4_to_containers(
        self,
        interface: Interface | None,
        set_lo: bool = True,
    ) -> None:
        """Apply this node's planned IPv4 addresses in one batched command.

        The prefix comes from each :class:`Interface`; it is no longer assumed
        to be ``/31`` here.  ``addr replace`` keeps repeated setup calls
        idempotent and updates an address if a link is recreated.

        Args:
            interface: One interface to push, or ``None`` for all node
                interfaces.
            set_lo: Also apply the node loopback address.
        """
        lines: list[str] = []

        int_list = [interface] if interface is not None else self.interfaces

        for iface in int_list:
            ip = getattr(iface, "ipv4", None)
            if not ip:
                continue
            if iface.prefix_len not in (31, 32):
                raise ValueError(
                    f"{self.name} interface {iface.name} has unsupported IPv4 "
                    f"prefix /{iface.prefix_len}; expected /31 or /32"
                )
            lines.append(
                f"addr replace {ip}/{iface.prefix_len} dev {iface.get_iname()}"
            )

        if (
            set_lo
            and getattr(self, "loopback", None) is not None
            and getattr(self.loopback, "ipv4", None)
        ):
            lines.append(f"addr replace {self.loopback.ipv4}/32 dev lo")

        if not lines:
            return None

        payload = "\n".join(lines)
        b64 = base64.b64encode(payload.encode()).decode()
        cmd = f"echo {b64} | base64 -d | ip -force -batch -"

        self.execute_command(command=["sh", "-c", cmd], detach=False)  # type: ignore

        return None

    def set_ipv6_to_containers(
        self,
        interface: Interface | None,
        set_lo: bool = True,
    ) -> None:
        """Apply this node's planned IPv6 addresses in one batched command.

        The prefix comes from each :class:`Interface`; point-to-point links
        use ``/127`` and loopbacks ``/128``.  ``addr replace`` keeps repeated
        setup calls idempotent and updates an address if a link is recreated.

        Args:
            interface: One interface to push, or ``None`` for all node
                interfaces.
            set_lo: Also apply the node loopback address.
        """
        lines: list[str] = []

        int_list = [interface] if interface is not None else self.interfaces

        for iface in int_list:
            ip = getattr(iface, "ipv6", None)
            if not ip:
                continue
            if iface.ipv6_prefix_len not in (127, 128):
                raise ValueError(
                    f"{self.name} interface {iface.name} has unsupported IPv6 "
                    f"prefix /{iface.ipv6_prefix_len}; expected /127 or /128"
                )
            lines.append(
                f"addr replace {ip}/{iface.ipv6_prefix_len} dev {iface.get_iname()}"
            )

        if (
            set_lo
            and getattr(self, "loopback", None) is not None
            and getattr(self.loopback, "ipv6", None)
        ):
            lines.append(f"addr replace {self.loopback.ipv6}/128 dev lo")

        if not lines:
            return None

        payload = "\n".join(lines)
        b64 = base64.b64encode(payload.encode()).decode()
        cmd = f"echo {b64} | base64 -d | ip -6 -force -batch -"

        self.execute_command(command=["sh", "-c", cmd], detach=False)  # type: ignore

        return None

    def remove_interface_connected_to_node(self, peer: Node) -> None:
        """
        A method that removes the interface connected to a specific node.
        :param peer: The peer node.
        """

        eth_name = f"{peer.name}.{self.id}"

        interface_to_remove = None
        for interface in self.interfaces:
            if interface.peer and eth_name == interface.peer.name:
                interface_to_remove = interface
                break

        if interface_to_remove:
            self.interfaces.remove(interface_to_remove)
            logging.debug(
                "Removed interface %s from node %s connected to %s",
                interface_to_remove.name,
                self.name,
                peer.name,
            )
        else:
            logging.warning(
                f"No interface found in node {self.name} connected to {peer.name}"
            )

        return None

    def init_bmv2(self) -> None:
        """
        A method that initializes P4D in the container.
        """
        command = "/usr/bin/start-service.py --service bmv2"

        self.execute_command(command)

        return None

    def create_interface(
        self,
        name: str,
    ) -> Interface:
        """
        A method that creates an interface for the ground station.
        Args:
            name: The name of the interface to create.
        Returns: The created Interface object.
        """
        interface = Interface(name=name)
        self.interfaces.append(interface)

        return interface

    def get_interfaces(self) -> list[Interface]:
        """
        A method that returns the interfaces of the node.
        :return: The interfaces.
        """
        return self.interfaces

    def hash_node(self) -> int:
        """
        A method that returns the hash of the node.
        :return: The hash of the node.
        """
        return hash(
            (
                self.name,
                self.position["latitude"],
                self.position["longitude"],
                self.position["altitude"],
            )
        )

    def get_routing_table(self) -> list[str]:
        """
        A method that returns the routing table of the node.
        :return: The routing table.
        """
        try:
            routing_table = self.execute_command("ip route show")
        except RuntimeError:
            return []
        return routing_table.split("\n") if routing_table else []

    def add_policy_based_routing_rules(self) -> None:
        """
        Method to add policy-based routing rules for IPv4.
        This method should be overridden by subclasses to implement specific routing rules.
        """
        logging.info(f"Adding policy-based routing rules for {self.name}.")

        for entry in self.ipv4_routing_table:
            rule_id = 10000 + unique_pair_id(
                int(entry.source_node[3:]), int(entry.target_node[3:])
            )  # Get the rule ID based on the target node ID

            command = (
                f"ip rule add to {entry.destination}/{entry.prefix} table {rule_id}"
            )

            logging.info(f"Executing command: {command}")
            self.execute_command(command)

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, Node):
            return False
        return self.name == other.name

    def __hash__(self) -> int:
        return hash(self.name)

    def __str__(self) -> str:
        return self.name

    def __repr__(self) -> str:
        return self.name
