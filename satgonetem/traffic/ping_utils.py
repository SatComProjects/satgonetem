import enum
import re
import shlex
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from satgonetem.traffic.flow import (
    ThreadedFlow,
    resolve_loopback_ip,
    validate_ip_version,
)

if TYPE_CHECKING:
    from satgonetem.models.node import Node


@dataclass
class PingConfig:
    """Configuration for a single ping run executed inside a container.

    Attributes:
        count: Number of ICMP echo requests to send. Maps to -c.
        timeout_sec: Time in seconds to wait for each reply. Maps to -W.
        interval_sec: Interval between packets in seconds. Maps to -i.
            Values below 0.2 require root inside the container.
        packet_size: Payload size in bytes. Maps to -s.
        preload: send <preload> number of packages while waiting replies. Maps to -l
    """

    count: int = 5
    timeout_sec: float = 0.5
    interval_sec: float = 0.2
    packet_size: int = 56
    preload: int = 2
    ip_version: int = 4

    def __post_init__(self) -> None:
        validate_ip_version(self.ip_version)
        if self.interval_sec < 0.002:
            raise ValueError(f"interval_sec must be > 0.002, got {self.interval_sec}")
        if self.preload < 1 or self.preload > 3:
            raise ValueError(f"preload must be > 1 and < 3, got {self.preload}")

    def build_command(self, dst_ip: str, bind_ip: str) -> str:
        """Build the ping shell command string.

        Args:
            dst_ip: Destination IP address to ping.
            bind_ip: Source IP address to bind to (-I flag).

        Returns:
            A complete ping command string ready for Node.execute_command.
        """
        prefix = "ping -6" if self.ip_version == 6 else "ping"
        return (
            f"{prefix} -c {self.count}"
            f" -W {self.timeout_sec}"
            f" -i {self.interval_sec}"
            f" -s {self.packet_size}"
            f" -I {bind_ip}"
            f" -l {self.preload}"
            f" {dst_ip}"
        )


_STATS_RE = re.compile(
    r"(\d+) packets transmitted, (\d+) received"
    r"(?:, \+\d+ \w+)*"
    r", ([\d.]+)% packet loss"
)
_RTT_RE = re.compile(r"rtt min/avg/max/mdev = ([\d.]+)/([\d.]+)/([\d.]+)/([\d.]+) ms")


class PingResults:
    """Parsed results from a single ping run.

    Extracts packet statistics and RTT values from the raw text output
    produced by the Linux ping utility.

    Attributes:
        raw_output: Unmodified ping command output string.
        config: The PingConfig instance used for the run.
    """

    def __init__(self, raw_output: str, config: PingConfig) -> None:
        """
        Args:
            raw_output: Raw text output from the ping command.
            config: The PingConfig instance used to produce this result.

        Raises:
            ValueError: If raw_output is empty or the statistics line is
                not found (indicates ping did not run successfully).
        """
        if not raw_output or not raw_output.strip():
            raise ValueError("ping returned empty output; the command may have failed.")

        self.raw_output: str = raw_output
        self.config: PingConfig = config

        stats_match = _STATS_RE.search(raw_output)
        if stats_match is None:
            raise ValueError(
                f"Could not parse ping statistics from output:\n{raw_output}"
            )

        self._transmitted: int = int(stats_match.group(1))
        self._received: int = int(stats_match.group(2))
        self._loss_percent: float = float(stats_match.group(3))

        rtt_match = _RTT_RE.search(raw_output)
        if rtt_match is not None:
            self._rtt_min: float = float(rtt_match.group(1))
            self._rtt_avg: float = float(rtt_match.group(2))
            self._rtt_max: float = float(rtt_match.group(3))
            self._rtt_mdev: float = float(rtt_match.group(4))
        else:
            self._rtt_min = 0.0
            self._rtt_avg = 0.0
            self._rtt_max = 0.0
            self._rtt_mdev = 0.0

    @property
    def packets_transmitted(self) -> int:
        """Number of ICMP packets sent."""
        return self._transmitted

    @property
    def packets_received(self) -> int:
        """Number of ICMP replies received."""
        return self._received

    @property
    def packet_loss_percent(self) -> float:
        """Packet loss as a percentage (0.0 - 100.0)."""
        return self._loss_percent

    @property
    def reachable(self) -> bool:
        """True if at least one reply was received."""
        return self._received > 0

    @property
    def rtt_min_ms(self) -> float:
        """Minimum round-trip time in milliseconds."""
        return self._rtt_min

    @property
    def rtt_avg_ms(self) -> float:
        """Average round-trip time in milliseconds."""
        return self._rtt_avg

    @property
    def rtt_max_ms(self) -> float:
        """Maximum round-trip time in milliseconds."""
        return self._rtt_max

    @property
    def rtt_mdev_ms(self) -> float:
        """Mean deviation of round-trip times in milliseconds."""
        return self._rtt_mdev

    def print_summary(self) -> None:
        """Print a human-readable summary of the ping results to stdout."""
        print("=" * 50)
        print("          PING RESULTS")
        print("=" * 50)
        print(f"Packets transmitted: {self._transmitted}")
        print(f"Packets received:    {self._received}")
        print(f"Packet loss:         {self._loss_percent:.1f}%")
        print(f"Reachable:           {self.reachable}")
        if self.reachable:
            print(f"RTT min:             {self._rtt_min:.3f} ms")
            print(f"RTT avg:             {self._rtt_avg:.3f} ms")
            print(f"RTT max:             {self._rtt_max:.3f} ms")
            print(f"RTT mdev:            {self._rtt_mdev:.3f} ms")
        print("=" * 50)

    def to_json(self) -> dict[str, Any]:
        """Return a JSON-serializable dict of all parsed ping metrics and config.

        Returns:
            A dict with keys 'config' and the parsed result metrics. Suitable
            for passing directly to json.dumps().
        """
        return {
            "config": {
                "count": self.config.count,
                "timeout_sec": self.config.timeout_sec,
                "interval_sec": self.config.interval_sec,
                "packet_size": self.config.packet_size,
            },
            "packets_transmitted": self._transmitted,
            "packets_received": self._received,
            "packet_loss_percent": self._loss_percent,
            "reachable": self.reachable,
            "rtt_min_ms": self._rtt_min,
            "rtt_avg_ms": self._rtt_avg,
            "rtt_max_ms": self._rtt_max,
            "rtt_mdev_ms": self._rtt_mdev,
        }

    def __repr__(self) -> str:
        return (
            f"PingResults(received={self._received}/{self._transmitted}, "
            f"loss={self._loss_percent:.1f}%, "
            f"rtt_avg={self._rtt_avg:.3f}ms)"
        )


class PingStatus(enum.Enum):
    """Lifecycle state of a PingFlow.

    Attributes:
        IDLE: Flow created but not yet started.
        RUNNING: Ping is executing in the background.
        DONE: Ping completed successfully; results are available.
        ERROR: Ping failed; the causing exception is stored on the flow.
    """

    IDLE = "idle"
    RUNNING = "running"
    DONE = "done"
    ERROR = "error"


class PingFlow(ThreadedFlow):
    """Non-blocking ping between two nodes."""

    STATUS = PingStatus
    flow_name = "PingFlow"

    def _execute(self) -> PingResults:
        dst_ip = resolve_loopback_ip(self.destination, self.config.ip_version)
        bind_ip = resolve_loopback_ip(self.source, self.config.ip_version)
        command = self.config.build_command(dst_ip, bind_ip)
        # ping exits 1 when every probe is lost; the summary is still valid.
        raw = self.source.execute_command(command, ok_exit_codes=(0, 1))
        if not isinstance(raw, str):
            raise RuntimeError(
                f"ping from {self.source.name} to {self.destination.name} "
                "returned no output; verify both containers are running and "
                "a route exists."
            )
        self._last_raw = raw
        return PingResults(raw_output=raw, config=self.config)

    def _stop_process(self) -> None:
        dst_ip = resolve_loopback_ip(self.destination, self.config.ip_version)
        bind_ip = resolve_loopback_ip(self.source, self.config.ip_version)
        pattern = f"[p]ing .*-I {bind_ip} .* {dst_ip}"
        self.source.execute_command(
            f"pkill -f {shlex.quote(pattern)} 2>/dev/null; true", detach=True
        )


def run_ping(
    source: "Node",
    destination: "Node",
    config: PingConfig,
) -> PingResults:
    """Execute a ping from source to destination and return parsed results.

    Runs the ping command on source, bound to source.loopback.ipv4, targeting
    destination.loopback.ipv4. Blocks until the ping completes.

    Args:
        source: Node that runs the ping client.
        destination: Node that is the ping target.
        config: Full ping configuration for this run.

    Returns:
        PingResults populated with packet statistics and RTT values.

    Raises:
        ValueError: If the ping output is empty or unparseable.
        RuntimeError: If source.execute_command does not return a string
            (e.g. the container is not running).
    """
    dst_ip = resolve_loopback_ip(destination, config.ip_version)
    bind_ip = resolve_loopback_ip(source, config.ip_version)
    command = config.build_command(dst_ip, bind_ip)

    # ping exits 1 when every probe is lost; the summary is still valid.
    raw = source.execute_command(command, ok_exit_codes=(0, 1))
    if not isinstance(raw, str):
        raise RuntimeError(
            f"ping from {source.name} to {destination.name} returned no output; "
            "verify both containers are running and a route exists."
        )

    return PingResults(raw_output=raw, config=config)
