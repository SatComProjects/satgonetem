"""FRR IS-IS SR-MPLS routing daemon.

All IS-IS + Segment Routing MPLS logic lives here. The daemon writes an
integrated FRR IS-IS + SR-MPLS configuration directly to each container,
enables kernel MPLS forwarding, and manages the FRR service lifecycle.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from satgonetem.routing.commands import (
    assign_ips,
    enable_ipv6_forwarding,
    enable_mpls,
    format_net_address,
)
from satgonetem.routing.frr_daemon import FRRRoutingDaemon
from satgonetem.routing.frr_service import apply_frr_config, frr_supports_isis

if TYPE_CHECKING:
    from satgonetem.models.node import Node

ISIS_INSTANCE = "1"
ISIS_HELLO_INTERVAL = 1
ISIS_HELLO_MULTIPLIER = 3
SR_GLOBAL_BLOCK_LOW = 16000
SR_GLOBAL_BLOCK_HIGH = 23999


class ISISSRDaemon(FRRRoutingDaemon):
    """FRR-based IS-IS SR-MPLS routing daemon.

    Writes an integrated FRR IS-IS + SR-MPLS configuration to each container,
    enables kernel MPLS forwarding, and starts or reloads FRR. When new links
    are added, rebuilds and reloads the config for directly affected nodes.
    """

    protocol_name = "IS-IS SR"

    def _validate_nodes(self, nodes: list[Node]) -> bool:
        if nodes and not frr_supports_isis(nodes[0]):
            logging.error(
                "IS-IS SR requires FRR with isisd and vtysh; the selected "
                "image does not provide them. Build the FRR node images with "
                "`make` or use another routing method."
            )
            return False
        return True

    def _init_node(self, node: Node) -> None:
        """Enable MPLS, assign IPs, build FRR IS-IS SR config, and start FRR."""
        ipv6_enabled = getattr(self.topology, "ipv6_enabled", False) is True
        _enable_mpls(node)
        if ipv6_enabled:
            _enable_ipv6_forwarding(node)
        _assign_ips(node)
        config = (
            _build_isis_sr_config(node, ipv6_enabled=True)
            if ipv6_enabled
            else _build_isis_sr_config(node)
        )
        _apply_config(node, config)


def _build_isis_sr_config(node: Node, *, ipv6_enabled: bool = False) -> str:
    """Build a complete integrated FRR IS-IS + SR-MPLS configuration for one node.

    The configuration includes:
    - Global FRR settings (hostname, integrated vtysh config)
    - Loopback passive IS-IS interface
    - Per-interface point-to-point IS-IS with timers and BFD
    - ``router isis`` block with ISO NET, wide metrics, and SR-MPLS SRGB + node prefix-SID
    - When *ipv6_enabled* is True, ``ipv6 forwarding`` and ``ipv6 router isis``
      on ``lo`` and all transit interfaces.

    Args:
        node: The node whose loopback IP, node ID, name, and interfaces are used.
        ipv6_enabled: Include IPv6 IS-IS directives when True.

    Returns:
        An FRR configuration file as a string.
    """
    net = _format_net_address(node.loopback.ipv4)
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
        f" ip router isis {ISIS_INSTANCE}",
    ]
    if ipv6_enabled:
        lines.append(f" ipv6 router isis {ISIS_INSTANCE}")
    lines += [
        " isis passive",
        "!",
    ]
    for iface in node.interfaces:
        iname = iface.get_iname()
        peer_name = iface.peer.name if iface.peer else "unknown"
        if "Gnd" in peer_name:
            link_type = "GSL"
        elif "Sat" in peer_name:
            link_type = "ISL"
        else:
            link_type = "link"
        lines += [
            f"interface {iname}",
            f" ! {link_type} to {peer_name}",
            f" ip router isis {ISIS_INSTANCE}",
        ]
        if ipv6_enabled:
            lines.append(f" ipv6 router isis {ISIS_INSTANCE}")
        lines += [
            " isis network point-to-point",
            f" isis hello-interval {ISIS_HELLO_INTERVAL}",
            f" isis hello-multiplier {ISIS_HELLO_MULTIPLIER}",
            " isis bfd",
            "!",
        ]
    lines += [
        f"router isis {ISIS_INSTANCE}",
        f" net {net}",
        " is-type level-2-only",
        " metric-style wide",
        " spf-delay-ietf init-delay 50 short-delay 100 long-delay 5000 holddown 5000 time-to-learn 500",
        " lsp-gen-interval 1",
        " segment-routing on",
        f" segment-routing global-block {SR_GLOBAL_BLOCK_LOW} {SR_GLOBAL_BLOCK_HIGH}",
        " segment-routing node-msd 8",
        f" segment-routing prefix {node.loopback.ipv4}/32 index {node.id}",
        "!",
        "line vty",
        "!",
    ]
    return "\n".join(lines) + "\n"


def _apply_config(node: Node, config: str) -> None:
    """Install an FRR IS-IS SR config and start or reload FRR in the container.

    Args:
        node: The node that will run FRR.
        config: Complete integrated FRR configuration as a string.
    """
    apply_frr_config(node, config)


_format_net_address = format_net_address
_enable_mpls = enable_mpls
_assign_ips = assign_ips
_enable_ipv6_forwarding = enable_ipv6_forwarding
