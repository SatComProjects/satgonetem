"""Present the latest worker and backend observations."""

from __future__ import annotations

import time
from typing import Any

PHASE_LABELS = {
    "preparing": "Preparing topology",
    "starting": "Starting GoNetEm",
    "addressing": "Applying addresses",
    "routing": "Initializing routing",
    "running": "Running",
    "finalizing": "Finalizing and cleaning up",
    "completed": "Completed",
    "cancelled": "Stopped",
    "failed": "Failed",
}


def _age(observed_at: float) -> str:
    seconds = max(0, int(time.time() - observed_at))
    return f"{seconds} s ago" + (" · stale" if seconds >= 8 else "")


def _project_status(backend: dict[str, Any]) -> list[str]:
    if not backend:
        return ["GoNetEm status  Awaiting observation"]
    age = _age(backend["observed_at"])
    if "error" in backend:
        return [f"GoNetEm status  Unavailable · {age}", backend["error"]]

    project = "Running" if backend["project_running"] else "Stopped"
    return [
        f"GoNetEm status  {project} · {age}",
        f"Running nodes (GoNetEm)  {backend['nodes_running']} / {backend['nodes_total']}",
        f"Interfaces up  {backend['interfaces_up']} / {backend['interfaces_total']}",
    ]


def _node_status(detail: dict[str, Any]) -> list[str]:
    lines = ["", f"Node  {detail['node']} · {_age(float(detail['observed_at']))}"]
    if "error" in detail:
        return [*lines, f"Inspection unavailable  {detail['error']}"]
    lines.append(f"Docker state  {detail['docker_state']}")
    if detail["docker_state"] == "running":
        lines.extend(
            (
                "",
                "Installed addresses",
                detail["addresses"] or "None",
                "",
                "Installed IPv4 routes",
                detail["ipv4_routes"] or "None",
            )
        )
    return lines


def health_text(
    status: dict[str, Any],
    backend: dict[str, Any],
    *,
    stopping: bool,
    selected_node: str | None,
) -> str:
    if not status:
        return "Choose /run to start an experiment."
    phase = status["phase"]
    mode = status.get("mode")
    lines = [
        f"Run  {'Stopping' if stopping else PHASE_LABELS[phase]}"
        + (f" · {mode}" if mode else "")
    ]
    if "run_dir" in status:
        lines.append(status["run_dir"])
    if "sim_time_s" in status and mode != "dry":
        duration = status["duration_s"]
        elapsed = min(status["sim_time_s"], duration)
        lines.append(f"Simulation  {elapsed:g} / {duration:g} s")
    if mode == "live":
        lines.extend(_project_status(backend))
        addresses = status.get("addresses")
        lines.append(
            f"Address setup  {f'Applied · {addresses}' if addresses else 'Unconfirmed'}"
        )
        routing = status.get("routing")
        routing_state = "Disabled"
        if routing:
            routing_state = (
                f"{routing} · initialized"
                if status.get("routing_initialized")
                else f"{routing} · unconfirmed"
            )
        lines.append(f"Routing  {routing_state}")
    elif mode:
        lines.append("Backend  Offline" if mode == "offline" else "Validation only")
    if "links_total" in status:
        lines.append(
            f"Links up  {status['links_up']} / {status['links_total']}"
            f" · sim {status['metrics_time_s']:g} s · {_age(status['sampled_at'])}"
        )
        lines.append(
            f"Topology  {status['satellites']} satellites · {status['ground_stations']} ground stations"
        )
    detail = backend.get("detail", {})
    if selected_node:
        if detail.get("node") == selected_node:
            lines.extend(_node_status(detail))
        else:
            lines.extend(("", f"Node  {selected_node} · awaiting observation"))
    for error in status.get("errors", []):
        lines.append(f"Error  {error}")
    return "\n".join(lines)
