"""Read-only Docker diagnostics scoped to a GoNetEm project."""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from satgonetem.ports import CommandRunner, default_runner


def container_name(project_id: str, node: str) -> str:
    """Return the container name assigned by GoNetEm."""
    return f"ntm{project_id}.{node}"


def inspect_project_node(
    project: Mapping[str, Any], node: str, *, runner: CommandRunner = default_runner
) -> dict[str, str]:
    """Read Docker state and installed addresses/routes for a reported node."""
    project_id = project.get("id")
    if not isinstance(project_id, str) or not re.fullmatch(
        r"[a-zA-Z0-9_-]+", project_id
    ):
        raise ValueError("GoNetEm returned an invalid project ID")
    if not re.fullmatch(r"[a-zA-Z0-9_.-]+", node) or not any(
        item["name"] == node for item in project["nodes"]
    ):
        raise ValueError(f"{node!r} is not a node in the active project")
    name = container_name(project_id, node)

    def read(*args: str) -> str:
        result = runner.run(["docker", *args], check=True, timeout=2.0)
        return result.stdout.strip()

    state = read(
        "inspect", "--type", "container", "--format", "{{.State.Status}}", name
    )
    detail = {"node": node, "docker_state": state}
    if state == "running":
        detail["addresses"] = read("exec", name, "ip", "-brief", "address", "show")
        detail["ipv4_routes"] = read("exec", name, "ip", "-4", "route", "show")
    return detail
