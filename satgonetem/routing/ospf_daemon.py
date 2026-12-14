"""FRR OSPF routing daemon.

All OSPF logic lives here. The daemon writes an integrated FRR OSPF v2
configuration directly to each container and manages the FRR service lifecycle.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from satgonetem.routing.commands import assign_ips, enable_ipv6_forwarding
from satgonetem.routing.frr_daemon import FRRRoutingDaemon
from satgonetem.routing.frr_service import apply_frr_config

if TYPE_CHECKING:
    from satgonetem.models.node import Node

OSPF_AREA = 0
OSPF_HELLO_INTERVAL = 1
OSPF_DEAD_COUNT = 3


class OSPFDaemon(FRRRoutingDaemon):
    """FRR-based OSPF v2 (and optional OSPFv3 for IPv6) routing daemon.

    Writes an integrated FRR OSPF configuration to each container and starts
    or reloads FRR. When new links are added, rebuilds and reloads the config
    only for the directly affected nodes.
    """

    protocol_name = "OSPF"

    def _init_node(self, node: Node) -> None:
        """Assign IPs, build FRR OSPF config, and start/reload FRR on one node.

        Args:
            node: The node to configure.
        """
        ipv6_enabled = getattr(self.topology, "ipv6_enabled", False) is True
        if ipv6_enabled:
            _enable_ipv6_forwarding(node)
        _assign_ips(node)
        config = (
            _build_ospf_config(node, ipv6_enabled=True)
            if ipv6_enabled
            else _build_ospf_config(node)
        )
        _apply_config(node, config)


def _build_ospf_config(node: Node, *, ipv6_enabled: bool = False) -> str:
    """Build a complete integrated FRR OSPF configuration for one node.

    When *ipv6_enabled* is True, includes OSPFv3 (``router ospf6`` and
    per-interface ``ipv6 ospf6`` directives) alongside OSPF v2.

    Args:
        node: The node whose loopback IP, name, and interfaces are used.
        ipv6_enabled: Include OSPFv3 configuration when True.

    Returns:
        An FRR configuration file as a string.
    """
    dead_interval = OSPF_HELLO_INTERVAL * OSPF_DEAD_COUNT
    lines = [
        "frr defaults traditional",
        f"hostname {node.name}",
        "log syslog informational",
        "service integrated-vtysh-config",
        "!",
    ]
    if ipv6_enabled:
        lines += ["ipv6 forwarding", "!"]
    lines += [
        "interface lo",
        f" ip ospf area {OSPF_AREA}",
    ]
    if ipv6_enabled:
        lines += [
            f" ipv6 ospf6 area {OSPF_AREA}",
            " ipv6 ospf6 passive",
        ]
    lines.append("!")
    for iface in node.interfaces:
        peer_name = iface.peer.name if iface.peer is not None else "unknown"
        lines += [
            f"interface {iface.get_iname()}",
            f" ! link to {peer_name}",
            " ip ospf network point-to-point",
            f" ip ospf hello-interval {OSPF_HELLO_INTERVAL}",
            f" ip ospf dead-interval {dead_interval}",
            f" ip ospf area {OSPF_AREA}",
        ]
        if ipv6_enabled:
            lines += [
                " ipv6 ospf6 network point-to-point",
                f" ipv6 ospf6 hello-interval {OSPF_HELLO_INTERVAL}",
                f" ipv6 ospf6 dead-interval {dead_interval}",
                f" ipv6 ospf6 area {OSPF_AREA}",
            ]
        lines.append("!")
    lines += [
        "router ospf",
        f" ospf router-id {node.loopback.ipv4}",
        " passive-interface lo",
        " redistribute connected",
        "!",
    ]
    if ipv6_enabled:
        lines += [
            "router ospf6",
            f" ospf6 router-id {node.loopback.ipv4}",
            " redistribute connected",
            "!",
        ]
    lines += [
        "line vty",
        "!",
    ]
    return "\n".join(lines) + "\n"


def _apply_config(node: Node, config: str) -> None:
    """Install an FRR OSPF config and start or reload FRR in the container.

    Args:
        node: The node that will run FRR.
        config: Complete integrated FRR configuration as a string.
    """
    apply_frr_config(node, config)


_assign_ips = assign_ips
_enable_ipv6_forwarding = enable_ipv6_forwarding
