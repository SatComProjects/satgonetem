"""Tests for satgonetem.link_budget.geometry."""

import math

import pytest

from satgonetem.link_budget.geometry import (
    WGS84_B_KM,
    compute_off_axis_angle_deg,
    get_elevation_angle,
    latlonelev_to_xyz,
)


class TestLatlonelevToXyz:
    def test_equator_prime_meridian(self):
        x, y, z = latlonelev_to_xyz(0.0, 0.0, 0.0)
        assert x == pytest.approx(6378.137)
        assert y == pytest.approx(0.0, abs=1e-9)
        assert z == pytest.approx(0.0, abs=1e-9)

    def test_north_pole_uses_wgs84_semi_minor_axis(self):
        x, y, z = latlonelev_to_xyz(90.0, 0.0, 0.0)
        assert x == pytest.approx(0.0, abs=1e-9)
        assert y == pytest.approx(0.0, abs=1e-9)
        assert z == pytest.approx(WGS84_B_KM, abs=1e-6)

    def test_with_altitude(self):
        x, y, z = latlonelev_to_xyz(0.0, 0.0, 100.0)
        assert x == pytest.approx(6378.137 + 100.0)


class TestGetElevationAngle:
    def test_same_point(self):
        """Satellite directly above ground station -> elevation 90 degrees."""
        angle = get_elevation_angle(
            sat_coordinates=(0.0, 0.0, 550.0),
            gnd_coordinates=(0.0, 0.0, 0.0),
        )
        assert angle == pytest.approx(90.0, abs=1e-6)

    def test_far_apart(self):
        """Satellite on opposite side of Earth -> elevation -90 degrees."""
        angle = get_elevation_angle(
            sat_coordinates=(0.0, 180.0, 550.0),
            gnd_coordinates=(0.0, 0.0, 0.0),
        )
        assert angle == pytest.approx(-90.0, abs=1e-3)

    def test_returns_float(self):
        angle = get_elevation_angle(
            sat_coordinates=(10.0, 20.0, 550.0),
            gnd_coordinates=(0.0, 0.0, 0.0),
        )
        assert isinstance(angle, float)

    def test_known_geometry(self):
        """Validate against an analytically computed case.

        For a satellite at altitude h=550 km directly above the equator at
        lon=20 deg and a ground station at the equator at lon=0 deg, the Earth
        central angle theta equals 20 degrees. The expected elevation angle is:

            el = arctan((cos(20) - R_E / (R_E + 550)) / sin(20))
        """

        R_E = 6378.137
        h = 550.0
        theta_deg = 20.0
        theta = math.radians(theta_deg)
        expected = math.degrees(
            math.atan((math.cos(theta) - R_E / (R_E + h)) / math.sin(theta))
        )
        angle = get_elevation_angle(
            sat_coordinates=(0.0, 20.0, h),
            gnd_coordinates=(0.0, 0.0, 0.0),
        )
        assert angle == pytest.approx(expected, abs=1e-4)

    def test_ground_altitude_is_included_in_elevation(self):
        R_E = 6378.137
        h_sat = 550.0
        h_gnd = 5.0
        theta_deg = 20.0
        theta = math.radians(theta_deg)
        expected = math.degrees(
            math.atan(
                (math.cos(theta) - (R_E + h_gnd) / (R_E + h_sat)) / math.sin(theta)
            )
        )
        angle = get_elevation_angle(
            sat_coordinates=(0.0, 20.0, h_sat),
            gnd_coordinates=(0.0, 0.0, h_gnd),
        )
        assert angle == pytest.approx(expected, abs=1e-4)

    def test_same_lat_lon_sat_below_ground_returns_negative_90(self):
        angle = get_elevation_angle(
            sat_coordinates=(0.0, 0.0, 1.0),
            gnd_coordinates=(0.0, 0.0, 5.0),
        )
        assert angle == pytest.approx(-90.0, abs=1e-6)

    def test_mid_latitude_overhead_is_90_deg_on_wgs84(self):
        angle = get_elevation_angle(
            sat_coordinates=(45.0, 2.0, 550.0),
            gnd_coordinates=(45.0, 2.0, 0.1),
        )
        assert angle == pytest.approx(90.0, abs=1e-6)


class TestComputeOffAxisAngle:
    def test_collinear_target_and_interferer_gives_zero(self):
        angle = compute_off_axis_angle_deg(
            observer_coordinates=(45.0, 2.0, 0.0),
            target_coordinates=(45.0, 2.0, 550.0),
            interferer_coordinates=(45.0, 2.0, 1200.0),
        )
        assert angle == pytest.approx(0.0, abs=1e-6)

    def test_separated_interferer_gives_positive_angle(self):
        angle = compute_off_axis_angle_deg(
            observer_coordinates=(0.0, 0.0, 0.0),
            target_coordinates=(0.0, 0.0, 550.0),
            interferer_coordinates=(0.0, 10.0, 550.0),
        )
        assert 10.0 < angle < 90.0
