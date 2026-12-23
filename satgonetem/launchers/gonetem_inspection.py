"""Read-only GoNetEm diagnostics scoped to a GoNetEm project."""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from typing import Any


def inspect_project_node(
    project: Mapping[str, Any], node: str, *, run: Callable[..., str]
) -> dict[str, str]:
    """Read ProjectGetStatus state and installed addresses/routes for a reported node."""
    project_id = project.get("id")
    if not isinstance(project_id, str) or not re.fullmatch(
        r"[a-zA-Z0-9_-]+", project_id
    ):
        raise ValueError("GoNetEm returned an invalid project ID")
    selected = next((item for item in project["nodes"] if item["name"] == node), None)
    if not re.fullmatch(r"[a-zA-Z0-9_.-]+", node) or selected is None:
        raise ValueError(f"{node!r} is not a node in the active project")
    detail = {
        "node": node,
        "node_state": "running" if selected["running"] else "stopped",
    }
    if selected["running"]:
        detail["addresses"] = run(["ip", "-brief", "address", "show"], timeout_s=2.0)
        detail["ipv4_routes"] = run(["ip", "-4", "route", "show"], timeout_s=2.0)
    return detail
