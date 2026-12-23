import ipaddress
from functools import lru_cache

import numpy as np


class IPUtils:
    IPV4_ADDRESS_LENGTH = 32

    @staticmethod
    def get_ipv4_address_entropy(ipv4_address: str) -> float:
        """Calculate the entropy of an IPv4 address."""
        if not IPUtils.is_valid_ipv4(ipv4_address):
            raise ValueError("Invalid IPv4 address.")

        parts = ipv4_address.split(".")

        count_0 = 0
        count_1 = 0

        for part in parts:
            binary_part = f"{int(part):08b}"
            count_0 += binary_part.count("0")
            count_1 += binary_part.count("1")

        p_1 = count_1 / (count_0 + count_1)
        p_0 = count_0 / (count_0 + count_1)

        if p_0 == 0 or p_1 == 0:
            return 0
        entropy = -(p_0 * np.log2(p_0) + p_1 * np.log2(p_1))
        return float(32 * entropy)

    @staticmethod
    def quaddot(binary: str) -> str:
        "Returns a quad-dotted string representation of a 32-bit binary number"
        return f"{int(binary[0:8], 2)}.{int(binary[8:16], 2)}.{int(binary[16:24], 2)}.{int(binary[24:], 2)}"

    @staticmethod
    @lru_cache(maxsize=4096)
    def is_valid_ipv4(ip: str) -> bool:
        """Check if the given string is a valid IPv4 address."""
        parts = ip.split(".")
        if len(parts) != 4:
            return False
        try:
            return all(part and 0 <= int(part) <= 255 for part in parts)
        except ValueError:
            return False

    @staticmethod
    @lru_cache(maxsize=4096)
    def ipv4_to_binary(ip_address: str) -> str:
        """Convert an IPv4 address to a 32-bit binary string."""
        parts = ip_address.split(".")
        if len(parts) != 4:
            raise ValueError("Invalid IPv4 address.")
        try:
            octets = [int(p) for p in parts]
        except ValueError:
            raise ValueError("Invalid IPv4 address.") from None
        if any(not 0 <= o <= 255 for o in octets):
            raise ValueError("Invalid IPv4 address.")
        return f"{octets[0]:08b}{octets[1]:08b}{octets[2]:08b}{octets[3]:08b}"

    @staticmethod
    @lru_cache(maxsize=4096)
    def summarize_ipv4_address(ip_address: str, prefix: int) -> str:
        """Summarize an IP address with a given prefix length."""
        if not (0 <= prefix <= 32):
            raise ValueError("Prefix must be between 0 and 32.")

        parts = ip_address.split(".")
        if len(parts) != 4:
            raise ValueError("Invalid IPv4 address.")
        try:
            octets = [int(p) for p in parts]
        except ValueError:
            raise ValueError("Invalid IPv4 address.") from None
        if any(not 0 <= o <= 255 for o in octets):
            raise ValueError("Invalid IPv4 address.")

        ip_int = (octets[0] << 24) | (octets[1] << 16) | (octets[2] << 8) | octets[3]
        mask = 0xFFFFFFFF << (32 - prefix)
        ip_int &= mask
        return (
            f"{(ip_int >> 24) & 0xFF}."
            f"{(ip_int >> 16) & 0xFF}."
            f"{(ip_int >> 8) & 0xFF}."
            f"{ip_int & 0xFF}"
        )

    @staticmethod
    @lru_cache(maxsize=4096)
    def is_valid_ipv6(ip: str) -> bool:
        """Check if the given string is a valid IPv6 address."""
        if not isinstance(ip, str) or not ip:
            return False
        try:
            ipaddress.IPv6Address(ip)
        except ValueError:
            return False
        return True

    @staticmethod
    @lru_cache(maxsize=4096)
    def summarize_ipv6_address(ip_address: str, prefix: int) -> str:
        """Summarize an IPv6 address with a given prefix length."""
        if not (0 <= prefix <= 128):
            raise ValueError("Prefix must be between 0 and 128.")
        try:
            addr = ipaddress.IPv6Address(ip_address)
        except ValueError as exc:
            raise ValueError("Invalid IPv6 address.") from exc
        network = ipaddress.IPv6Network(f"{addr}/{prefix}", strict=False)
        return str(network.network_address)
