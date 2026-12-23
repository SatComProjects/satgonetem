"""Lifecycle observations for callers supervising an experiment."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, Protocol

RunPhase = Literal[
    "preparing", "starting", "addressing", "routing", "running", "finalizing"
]


class BackendStatusSource(Protocol):
    def inspect_node(self, project: dict, node_name: str) -> dict[str, str]: ...

    def get_backend_status(self, *, timeout_s: float | None = None) -> dict: ...


@dataclass(frozen=True)
class RunProgress:
    """A synchronous observation at a safe checkpoint in the runner."""

    phase: RunPhase
    run_dir: Path
    sim_time_s: float = 0.0
    sample: dict[str, Any] | None = None
    backend: BackendStatusSource | None = None
    ipv6_enabled: bool = False
