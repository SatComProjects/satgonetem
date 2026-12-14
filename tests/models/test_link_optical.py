"""Unit tests for pure-domain optical link metrics on :class:`Link`."""

from __future__ import annotations

import pytest

from satgonetem.models.link import (
    Link,
    OpticalEndpointMetrics,
    OpticalLinkMetrics,
)
from satgonetem.models.satellite import Satellite


def _sat(
    name: str, lat: float = 0.0, lon: float = 0.0, alt: float = 550.0
) -> Satellite:
    sat = Satellite(name)
    sat.position = {"latitude": lat, "longitude": lon, "altitude": alt}
    return sat


def test_link_optical_defaults() -> None:
    link = Link(
        _sat("Sat1"), _sat("Sat2"), distance=1_000_000.0, type="InterSatelliteLink"
    )

    assert link.optical_metrics is None
    assert link.has_optical_metrics is False
    assert link.temporary_unavailable is False
    assert link.recovery_time is None


def test_optical_link_metrics_basic_vs_advanced() -> None:
    basic = OpticalLinkMetrics(model="basic", terminal_a_id="t1", terminal_b_id="t2")
    assert basic.is_advanced is False

    endpoint_a = OpticalEndpointMetrics(
        azimuth_deg=12.5,
        relative_azimuth_deg=-3.2,
        elevation_deg=-4.1,
        angular_velocity_deg_s=0.15,
        estimated_duration_s=240.0,
    )
    endpoint_b = OpticalEndpointMetrics(
        azimuth_deg=-167.5,
        relative_azimuth_deg=2.8,
        elevation_deg=-4.0,
        angular_velocity_deg_s=0.14,
    )
    advanced = OpticalLinkMetrics(
        model="advanced",
        terminal_a_id="t1",
        terminal_b_id="t2",
        range_rate_km_s=-0.42,
        los_min_altitude_km=490.5,
        source=endpoint_a,
        destination=endpoint_b,
    )
    assert advanced.is_advanced is True

    link = Link(
        _sat("Sat1"), _sat("Sat2"), distance=1_200_000.0, type="InterSatelliteLink"
    )
    link.optical_metrics = basic
    assert link.has_optical_metrics is False

    link.optical_metrics = advanced
    assert link.has_optical_metrics is True


def test_optical_metrics_to_dict_omits_none_fields() -> None:
    ep = OpticalEndpointMetrics(azimuth_deg=45.0, elevation_deg=-5.0)
    assert ep.to_dict() == {"azimuth_deg": 45.0, "elevation_deg": -5.0}

    metrics = OpticalLinkMetrics(
        model="advanced",
        terminal_a_id="a",
        terminal_b_id="b",
        range_rate_km_s=-0.1,
        los_min_altitude_km=420.0,
        source=ep,
        destination=None,
    )
    assert metrics.to_dict() == {
        "model": "advanced",
        "terminal_a_id": "a",
        "terminal_b_id": "b",
        "range_rate_km_s": -0.1,
        "los_min_altitude_km": 420.0,
        "source": {"azimuth_deg": 45.0, "elevation_deg": -5.0},
    }


def test_optical_metrics_are_frozen() -> None:
    metrics = OpticalLinkMetrics(model="basic")
    with pytest.raises(AttributeError):
        metrics.model = "advanced"  # type: ignore[misc]
