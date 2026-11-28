"""Launcher backend registry.

The default GoNetEm backend is resolved dynamically so existing tests and
embedders can replace the class at its module path. Additional backends
register a factory under a name used by ``NetworkConfig.network_launcher``.

``RUSCKER`` is built in as an alternative to GoNetEm. The registry also
resolves the endpoint for the selected backend so ``TopologyManager`` does not
need a backend-name switch: GoNetEm uses ``gonetem_server`` and Ruscker uses
``ruscker_endpoint``.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

LauncherFactory = Callable[..., Any]

_FACTORIES: dict[str, LauncherFactory] = {}


def register_launcher(name: str, factory: LauncherFactory) -> None:
    """Register a launcher factory under *name* (case-insensitive)."""
    _FACTORIES[name.upper()] = factory


def resolve_server_address(
    name: str = "GONETEM",
    *,
    gonetem_server: str,
    ruscker_endpoint: str | None = None,
) -> str:
    """Return the gRPC endpoint used by the selected backend.

    Args:
        name: Launcher backend identifier.
        gonetem_server: GoNetEm TCP address used for ``GONETEM`` and custom
            backends.
        ruscker_endpoint: Ruscker endpoint used for ``RUSCKER``. When omitted,
            the launcher default is used.
    """
    if (name or "GONETEM").upper() == "RUSCKER":
        if ruscker_endpoint:
            return ruscker_endpoint
        from satgonetem.launchers.ruscker_client import DEFAULT_RUSCKER_ENDPOINT

        return DEFAULT_RUSCKER_ENDPOINT
    return gonetem_server


def create_launcher(name: str = "GONETEM", **kwargs: Any) -> Any:
    """Create the launcher selected by *name*.

    Raises:
        ValueError: If no backend is registered for *name*.
    """
    key = (name or "GONETEM").upper()
    if key == "GONETEM":
        from satgonetem.launchers import gonetem_launcher

        return gonetem_launcher.GoNetEmLauncher(**kwargs)
    if key == "RUSCKER":
        from satgonetem.launchers.ruscker_client import DEFAULT_RUSCKER_ENDPOINT
        from satgonetem.launchers.ruscker_launcher import RusckerLauncher

        endpoint = (
            kwargs.pop("ruscker_endpoint", None)
            or kwargs.pop("server_address", None)
            or DEFAULT_RUSCKER_ENDPOINT
        )
        return RusckerLauncher(server_address=endpoint, **kwargs)
    factory = _FACTORIES.get(key)
    if factory is None:
        raise ValueError(f"Unknown network launcher backend: {name!r}")
    return factory(**kwargs)


def available_launchers() -> list[str]:
    """Return registered backend names, including the built-in backends."""
    names = ["GONETEM", "RUSCKER"]
    names.extend(name for name in _FACTORIES if name not in names)
    return names
