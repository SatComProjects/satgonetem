"""Tests that the lifecycle passes the selected backend endpoint."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from satgonetem.services.mixins.network_lifecycle import NetworkLifecycleMixin

pytestmark = pytest.mark.unit


class _Topology(NetworkLifecycleMixin):
    def __init__(self, **attributes):
        self.network_launcher = "GONETEM"
        self.gonetem_server = "localhost:10110"
        self.ruscker_endpoint = "unix:///run/ruscker/rusckerd.sock"
        self.project_name = "test"
        self.isl_link_capacity = 100_000
        self.gnd_link_capacity = 100_000
        self.ground_object_link_capacity = 100_000
        self.link_netem_limit = 1000
        self.link_txqueuelen = 1000
        self.satellites = {}
        self.ground_stations = {}
        self.links = {}
        self.hil_manager = None
        self.launcher = None
        self.status = False
        self.gonetem_status = False
        self.routing_initiated = False
        for name, value in attributes.items():
            setattr(self, name, value)

    def get_gonetem_status(self):
        return self.gonetem_status

    def set_status(self, value):
        self.status = value

    def set_gonetem_status(self, value):
        self.gonetem_status = value

    def set_routing_initiated(self, value):
        self.routing_initiated = value


def test_start_gonetem_uses_gonetem_server_for_default_backend():
    topology = _Topology()
    fake_launcher = MagicMock()
    fake_launcher.start_containers.return_value = (0.0, 0.0)

    with patch(
        "satgonetem.launchers.registry.create_launcher",
        return_value=fake_launcher,
    ) as create:
        topology.start_gonetem()

    assert create.call_args.kwargs["server_address"] == "localhost:10110"


def test_start_gonetem_uses_ruscker_endpoint_for_ruscker_backend():
    topology = _Topology(
        network_launcher="RUSCKER",
        ruscker_endpoint="unix:///tmp/ruscker.sock",
    )
    fake_launcher = MagicMock()
    fake_launcher.start_containers.return_value = (0.0, 0.0)

    with patch(
        "satgonetem.launchers.registry.create_launcher",
        return_value=fake_launcher,
    ) as create:
        topology.start_gonetem()

    assert create.call_args.kwargs["server_address"] == "unix:///tmp/ruscker.sock"
    assert create.call_args.args[0] == "RUSCKER"
