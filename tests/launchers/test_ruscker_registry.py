"""Tests for Ruscker backend selection and endpoint resolution."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from satgonetem.launchers.registry import (
    available_launchers,
    create_launcher,
    register_launcher,
    resolve_server_address,
)
from satgonetem.launchers.ruscker_client import DEFAULT_RUSCKER_ENDPOINT
from satgonetem.launchers.ruscker_launcher import RusckerLauncher
from tests.support.ruscker import FakeRusckerClientFactory, FakeRusckerConnection

pytestmark = pytest.mark.unit


def test_ruscker_is_a_builtin_launcher():
    names = available_launchers()

    assert "GONETEM" in names
    assert "RUSCKER" in names


def test_resolve_server_address_uses_backend_specific_endpoint():
    assert (
        resolve_server_address(
            "GONETEM",
            gonetem_server="localhost:10110",
            ruscker_endpoint="unix:///tmp/ruscker.sock",
        )
        == "localhost:10110"
    )
    assert (
        resolve_server_address(
            "RUSCKER",
            gonetem_server="localhost:10110",
            ruscker_endpoint="unix:///tmp/ruscker.sock",
        )
        == "unix:///tmp/ruscker.sock"
    )


def test_resolve_server_address_falls_back_to_ruscker_default():
    assert (
        resolve_server_address("RUSCKER", gonetem_server="localhost:10110")
        == DEFAULT_RUSCKER_ENDPOINT
    )


def test_create_ruscker_launcher_uses_resolved_endpoint():
    connection = FakeRusckerConnection()
    factory = FakeRusckerClientFactory(connection)

    launcher = create_launcher(
        "RUSCKER",
        topology_manager=SimpleNamespace(ruscker_image="image:1"),
        server_address="unix:///tmp/ruscker.sock",
        project_name="project",
        client_factory=factory,
    )

    assert isinstance(launcher, RusckerLauncher)
    assert launcher._server_address == "unix:///tmp/ruscker.sock"
    assert launcher._default_image == "image:1"


def test_create_ruscker_launcher_accepts_ruscker_endpoint_alias():
    launcher = create_launcher(
        "RUSCKER",
        topology_manager=SimpleNamespace(ruscker_image="image:1"),
        ruscker_endpoint="unix:///tmp/alias.sock",
        project_name="project",
    )

    assert launcher._server_address == "unix:///tmp/alias.sock"


def test_registered_factory_still_receives_kwargs():
    class _Factory:
        received: dict = {}

        def __init__(self, **kwargs):
            _Factory.received = kwargs

    register_launcher("CUSTOM", _Factory)

    launcher = create_launcher(
        "custom", server_address="localhost:10110", project_name="p"
    )

    assert isinstance(launcher, _Factory)
    assert _Factory.received["server_address"] == "localhost:10110"
