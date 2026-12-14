"""Tests for IPv6 support in IPUtils, RoutingEntry, and Node."""

from __future__ import annotations

import pytest

from satgonetem.models.interface import Interface
from satgonetem.models.node import Node
from satgonetem.models.routing_entry import RoutingEntry
from satgonetem.utils.ip_utils import IPUtils


class TestIPUtilsIPv6:
    def test_is_valid_ipv6_accepts_valid_addresses(self) -> None:
        assert IPUtils.is_valid_ipv6("fd00:1::1") is True
        assert IPUtils.is_valid_ipv6("::1") is True
        assert IPUtils.is_valid_ipv6("2001:db8::abcd") is True

    def test_is_valid_ipv6_rejects_invalid_and_ipv4(self) -> None:
        assert IPUtils.is_valid_ipv6("10.0.0.1") is False
        assert IPUtils.is_valid_ipv6("not-an-ip") is False
        assert IPUtils.is_valid_ipv6("") is False

    def test_summarize_ipv6_address_host_and_prefix(self) -> None:
        assert IPUtils.summarize_ipv6_address("fd00:1::1", 128) == "fd00:1::1"
        assert IPUtils.summarize_ipv6_address("fd00:1::5", 64) == "fd00:1::"
        assert IPUtils.summarize_ipv6_address("fd00:1::5", 127) == "fd00:1::4"

    @pytest.mark.parametrize("prefix", [-1, 129])
    def test_summarize_ipv6_address_rejects_invalid_prefix(self, prefix: int) -> None:
        with pytest.raises(ValueError, match="Prefix must be between 0 and 128"):
            IPUtils.summarize_ipv6_address("fd00:1::1", prefix)

    def test_summarize_ipv6_address_rejects_ipv4_or_garbage(self) -> None:
        with pytest.raises(ValueError, match="Invalid IPv6 address"):
            IPUtils.summarize_ipv6_address("10.0.0.1", 64)
        with pytest.raises(ValueError, match="Invalid IPv6 address"):
            IPUtils.summarize_ipv6_address("not::valid::ip", 64)


class TestRoutingEntryIPv6:
    def test_valid_ipv6_entry_stores_summarized_destination_and_protocol(self) -> None:
        iface = Interface(name="Sat0.1")
        entry = RoutingEntry(
            destination="fd00:1::5",
            interface=iface,
            gateway="fd00:2::5",
            prefix=128,
            protocol="ipv6",
            target_node="Gnd0",
            source_node="Sat0",
            source="fd00:2::1",
        )
        assert entry.protocol == "ipv6"
        assert entry.destination == "fd00:1::5"
        assert entry.gateway == "fd00:2::5"
        assert entry.prefix == 128
        assert entry.get_prefix() == "/128"
        assert entry.source == "fd00:2::1"

    def test_ipv6_prefix_validation(self) -> None:
        iface = Interface(name="Sat0.1")
        with pytest.raises(ValueError, match="Invalid prefix"):
            RoutingEntry(
                destination="fd00:1::1",
                interface=iface,
                gateway="fd00:2::5",
                prefix=129,
                protocol="ipv6",
            )
        with pytest.raises(ValueError, match="Invalid prefix"):
            RoutingEntry(
                destination="fd00:1::1",
                interface=iface,
                gateway="fd00:2::5",
                prefix=-1,
                protocol="ipv6",
            )

    def test_invalid_ipv6_destination_raises(self) -> None:
        iface = Interface(name="Sat0.1")
        with pytest.raises(ValueError, match="Invalid IPv6 address"):
            RoutingEntry(
                destination="10.0.0.1",
                interface=iface,
                gateway="fd00:2::5",
                prefix=128,
                protocol="ipv6",
            )

    def test_from_validated_preserves_protocol(self) -> None:
        iface = Interface(name="Sat0.1")
        entry = RoutingEntry.from_validated(
            destination="fd00:1::1",
            interface=iface,
            gateway="fd00:2::5",
            prefix=128,
            target_node="Gnd0",
            source_node="Sat0",
            source="fd00:2::1",
            protocol="ipv6",
        )
        assert entry.protocol == "ipv6"
        assert entry.destination == "fd00:1::1"
        assert entry.get_prefix() == "/128"

    def test_node_initializes_ipv6_routing_tables(self) -> None:
        node = Node("Sat0")
        assert node.ipv6_routing_table == []
        assert node.ipv6_previous_routing_table == []
