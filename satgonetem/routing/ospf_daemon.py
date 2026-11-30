"""FRR OSPF routing daemon.

All OSPF logic lives here. The daemon writes an integrated FRR OSPF v2
configuration directly to each container and manages the FRR service lifecycle.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from satgonetem.routing.commands import assign_ips
from satgonetem.routing.frr_daemon import FRRRoutingDaemon
from satgonetem.routing.frr_service import apply_frr_config

if TYPE_CHECKING:
    from satgonetem.models.node import Node

OSPF_AREA = 0
OSPF_HELLO_INTERVAL = 1
OSPF_DEAD_COUNT = 3


class OSPFDaemon(FRRRoutingDaemon):
    """FRR-based OSPF v2 routing daemon.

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
        _assign_ips(node)
        config = _build_ospf_config(node)
        _apply_config(node, config)


def _build_ospf_config(node: Node) -> str:
    """Build a complete integrated FRR OSPF v2 configuration for one node.

    Args:
        node: The node whose loopback IP, name, and interfaces are used.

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
        "interface lo",
        f" ip ospf area {OSPF_AREA}",
        "!",
    ]
    for iface in node.interfaces:
        peer_name = iface.peer.name if iface.peer is not None else "unknown"
        lines += [
            f"interface {iface.get_iname()}",
            f" ! link to {peer_name}",
            " ip ospf network point-to-point",
            f" ip ospf hello-interval {OSPF_HELLO_INTERVAL}",
            f" ip ospf dead-interval {dead_interval}",
            f" ip ospf area {OSPF_AREA}",
            "!",
        ]
    lines += [
        "router ospf",
        f" ospf router-id {node.loopback.ipv4}",
        " passive-interface lo",
        " redistribute connected",
        "!",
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
