"""Tests for Ruscker-specific NetworkConfig fields."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from satgonetem.services.network_config import (
    NetworkConfig,
    apply_config,
    config_from_instance,
)

pytestmark = pytest.mark.unit


def test_ruscker_defaults_preserve_gonetem_default_launcher():
    config = NetworkConfig()

    assert config.network_launcher == "GONETEM"
    assert config.ruscker_endpoint == "unix:///run/ruscker/rusckerd.sock"
    assert config.ruscker_image == "satgonetem-ruscker:latest"


def test_ruscker_fields_from_mapping():
    config = NetworkConfig.from_mapping(
        {
            "network_launcher": "RUSCKER",
            "ruscker_endpoint": "unix:///tmp/ruscker.sock",
            "ruscker_image": "custom:1",
        }
    )

    assert config.network_launcher == "RUSCKER"
    assert config.ruscker_endpoint == "unix:///tmp/ruscker.sock"
    assert config.ruscker_image == "custom:1"


@pytest.mark.parametrize("field", ["ruscker_endpoint", "ruscker_image"])
def test_ruscker_fields_must_be_non_empty_strings(field):
    with pytest.raises(TypeError, match=field):
        NetworkConfig(**{field: 1})
    with pytest.raises(ValueError, match=field):
        NetworkConfig(**{field: "  "})


def test_apply_config_copies_ruscker_fields():
    manager = SimpleNamespace(simulation_manager=SimpleNamespace(project_name="p"))

    apply_config(
        manager,
        NetworkConfig(
            network_launcher="RUSCKER",
            ruscker_endpoint="unix:///tmp/ruscker.sock",
            ruscker_image="custom:1",
        ),
    )

    assert manager.network_launcher == "RUSCKER"
    assert manager.ruscker_endpoint == "unix:///tmp/ruscker.sock"
    assert manager.ruscker_image == "custom:1"


def test_config_from_instance_reads_ruscker_fields():
    manager = SimpleNamespace(
        simulation_manager=SimpleNamespace(project_name="p"),
        network_launcher="RUSCKER",
        ruscker_endpoint="unix:///tmp/ruscker.sock",
        ruscker_image="custom:1",
    )

    config = config_from_instance(manager)

    assert config.network_launcher == "RUSCKER"
    assert config.ruscker_endpoint == "unix:///tmp/ruscker.sock"
    assert config.ruscker_image == "custom:1"
