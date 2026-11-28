"""Shared per-link capacity rules for network launchers.

Backends expose the same capacity knobs to users: an ISL default, a
ground-station default, and a ground-object default. Link budgets may instead
provide explicit per-direction peer capacities. Keeping the selection in one
place prevents the two launchers from drifting apart.
"""

from __future__ import annotations

from typing import Any


def resolve_link_capacities(launcher: Any, link: Any) -> tuple[int, int]:
    """Return the ``(peer1, peer2)`` capacity in kbps for *link*.

    A budget link uses its explicit peer capacities, including a zero value
    that models a physically unclosable direction. Any other link uses
    ``peer*_capacity``, then the legacy ``capacity`` attribute, then the
    backend default for the link type.

    Args:
        launcher: Object exposing ``isl_capacity_kbps``,
            ``gnd_capacity_kbps``, and ``ground_object_capacity_kbps``.
        link: Link-like object with optional ``use_budget``,
            ``peer*_capacity``, ``capacity``, and ``type`` attributes.

    Returns:
        The two directional capacities in kbps.
    """
    use_budget = bool(getattr(link, "use_budget", False))
    peer1_raw = getattr(link, "peer1_capacity", None)
    peer2_raw = getattr(link, "peer2_capacity", None)
    peer1 = int(peer1_raw or 0)
    peer2 = int(peer2_raw or 0)
    fallback = int(getattr(link, "capacity", 0) or 0)
    link_type = getattr(link, "type", "")

    if link_type == "GroundStationLink":
        default = launcher.gnd_capacity_kbps
    elif link_type == "GroundObjectLink":
        default = launcher.ground_object_capacity_kbps
    else:
        default = launcher.isl_capacity_kbps

    rate1 = (
        peer1
        if (use_budget and peer1_raw is not None)
        else (peer1 or fallback or default)
    )
    rate2 = (
        peer2
        if (use_budget and peer2_raw is not None)
        else (peer2 or fallback or default)
    )
    return rate1, rate2


def apply_default_link_capacities(
    launcher: Any,
    isl_kbps: int,
    gnd_kbps: int,
    links: list[Any],
) -> None:
    """Store new defaults and push them onto non-budget links.

    Budget links keep the capacities computed by the link-budget service; only
    the non-budget defaults are overwritten. Callers still have to push the new
    values to the backend (each launcher does that with its own update call).

    Args:
        launcher: Object exposing the three capacity attributes.
        isl_kbps: New inter-satellite link capacity in kbps.
        gnd_kbps: New ground-station link capacity in kbps.
        links: Links to update in place.
    """
    launcher.isl_capacity_kbps = isl_kbps
    launcher.gnd_capacity_kbps = gnd_kbps
    for link in links:
        if getattr(link, "use_budget", False):
            continue
        link_type = getattr(link, "type", "")
        if link_type == "GroundStationLink":
            capacity = gnd_kbps
        elif link_type == "GroundObjectLink":
            capacity = launcher.ground_object_capacity_kbps
        else:
            capacity = isl_kbps
        link.default_capacity_kbps = capacity
        link.peer1_capacity = capacity
        link.peer2_capacity = capacity
