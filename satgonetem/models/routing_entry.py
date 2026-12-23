from __future__ import annotations

from satgonetem.models.interface import Interface
from satgonetem.utils.ip_utils import IPUtils


class RoutingEntry:
    def __init__(
        self,
        destination: str,
        interface: Interface,
        gateway: str,
        prefix: int = 16,
        protocol: str = "ipv4",
        target_node: str = "",
        source_node: str = "",
        source: str = "",
    ) -> None:
        if protocol not in ("ipv4", "ipv6"):
            raise ValueError(
                "Unsupported protocol. Only 'ipv4' and 'ipv6' are supported."
            )

        max_prefix = 32 if protocol == "ipv4" else 128
        if not (0 <= prefix <= max_prefix):
            family_label = "IPv4" if protocol == "ipv4" else "IPv6"
            raise ValueError(
                f"Invalid prefix length for {family_label}: {prefix}. "
                f"Must be between 0 and {max_prefix}."
            )

        self.protocol = protocol
        self.prefix = prefix
        summarizer = (
            IPUtils.summarize_ipv4_address
            if protocol == "ipv4"
            else IPUtils.summarize_ipv6_address
        )
        family_label = "IPv4" if protocol == "ipv4" else "IPv6"
        try:
            self.destination = summarizer(destination, prefix)
        except ValueError as exc:
            raise ValueError(
                f"Invalid {family_label} address: {destination} to destination {target_node}"
            ) from exc
        self.interface = interface
        self.gateway = gateway
        self.target_node = target_node
        self.update = True
        self.source_node = source_node
        if source:
            self.source = summarizer(source, prefix)
        else:
            self.source = source

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, RoutingEntry):
            return NotImplemented
        return (
            self.destination == other.destination
            and self.interface == other.interface
            and self.gateway == other.gateway
            and self.prefix == other.prefix
            and getattr(self, "protocol", "ipv4") == getattr(other, "protocol", "ipv4")
        )

    def __hash__(self) -> int:
        return hash(
            (
                self.destination,
                self.interface,
                self.gateway,
                self.prefix,
                getattr(self, "protocol", "ipv4"),
            )
        )

    @classmethod
    def from_validated(
        cls,
        destination: str,
        interface: Interface,
        gateway: str,
        prefix: int,
        target_node: str,
        source_node: str,
        source: str,
        protocol: str = "ipv4",
    ) -> RoutingEntry:
        """Create an entry without re-validating/summarizing IPs.

        Assumes ``destination`` and ``source`` are already summarized to
        ``prefix``.  This skips the expensive IP parsing done by ``__init__``
        and is intended for hot paths where inputs are known to be valid.
        """
        entry = cls.__new__(cls)
        entry.protocol = protocol
        entry.prefix = prefix
        entry.destination = destination
        entry.interface = interface
        entry.gateway = gateway
        entry.target_node = target_node
        entry.update = True
        entry.source_node = source_node
        entry.source = source
        return entry

    def __str__(self) -> str:
        return f"Destination: {self.destination}, Interface: {self.interface.name}, Gateway: {self.gateway}, Node name: {self.target_node}"

    def get_prefix(self) -> str:
        """
        Returns the prefix length of the routing entry.
        """
        return "/" + str(self.prefix)
