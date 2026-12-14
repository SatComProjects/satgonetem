"""Geometric utilities for satellite-ground link calculations (WGS-84 ellipsoid)."""

import math

import numpy as np

# WGS-84 ellipsoid parameters (km)
WGS84_A_KM: float = 6378.137
WGS84_F: float = 1.0 / 298.257223563
WGS84_B_KM: float = WGS84_A_KM * (1.0 - WGS84_F)
WGS84_E2: float = WGS84_F * (2.0 - WGS84_F)


def latlonelev_to_xyz(
    lat: float, lon: float, elev: float
) -> tuple[float, float, float]:
    """Convert geodetic WGS-84 coordinates to ECEF Cartesian coordinates.

    Args:
        lat: Geodetic latitude in degrees.
        lon: Geodetic longitude in degrees.
        elev: Altitude above the WGS-84 ellipsoid in kilometres.

    Returns:
        A ``(x, y, z)`` ECEF tuple in kilometres.
    """
    lat_rad = math.radians(lat)
    lon_rad = math.radians(lon)
    sin_lat = math.sin(lat_rad)
    cos_lat = math.cos(lat_rad)
    n_km = WGS84_A_KM / math.sqrt(1.0 - WGS84_E2 * sin_lat * sin_lat)

    x = (n_km + elev) * cos_lat * math.cos(lon_rad)
    y = (n_km + elev) * cos_lat * math.sin(lon_rad)
    z = (n_km * (1.0 - WGS84_E2) + elev) * sin_lat
    return x, y, z


def get_elevation_angle(
    sat_coordinates: tuple[float, float, float],
    gnd_coordinates: tuple[float, float, float],
) -> float:
    """Compute the true geodetic elevation angle from a ground station to a satellite.

    Projects the WGS-84 ECEF slant vector ``p_sat - p_gnd`` onto the ground
    station's local geodetic Up unit vector ``u = (cos(lat)*cos(lon),
    cos(lat)*sin(lon), sin(lat))`` and returns ``atan2(up, horizontal)`` in
    degrees.

    Args:
        sat_coordinates: ``(latitude, longitude, altitude_km)`` of the satellite.
        gnd_coordinates: ``(latitude, longitude, altitude_km)`` of the ground station.

    Returns:
        Elevation angle above the local geodetic horizon in degrees, in
        ``[-90, 90]``.
    """
    sat_vec = np.array(latlonelev_to_xyz(*sat_coordinates), dtype=float)
    gnd_vec = np.array(latlonelev_to_xyz(*gnd_coordinates), dtype=float)
    delta = sat_vec - gnd_vec
    dist = float(np.linalg.norm(delta))
    if dist < 1e-12:
        return 90.0 if sat_coordinates[2] >= gnd_coordinates[2] else -90.0

    lat_rad = math.radians(gnd_coordinates[0])
    lon_rad = math.radians(gnd_coordinates[1])
    up_hat = np.array(
        [
            math.cos(lat_rad) * math.cos(lon_rad),
            math.cos(lat_rad) * math.sin(lon_rad),
            math.sin(lat_rad),
        ],
        dtype=float,
    )
    up_comp = float(np.dot(delta, up_hat))
    horiz_vec = delta - up_comp * up_hat
    horiz_comp = float(np.linalg.norm(horiz_vec))
    return math.degrees(math.atan2(up_comp, horiz_comp))


def compute_off_axis_angle_deg(
    observer_coordinates: tuple[float, float, float],
    target_coordinates: tuple[float, float, float],
    interferer_coordinates: tuple[float, float, float],
) -> float:
    """Compute the off-axis angle (degrees) at *observer* between *target* and *interferer*.

    Args:
        observer_coordinates: ``(lat, lon, alt_km)`` of the receiving antenna.
        target_coordinates: ``(lat, lon, alt_km)`` of the desired transmitter.
        interferer_coordinates: ``(lat, lon, alt_km)`` of the interfering transmitter.

    Returns:
        Off-axis separation angle in degrees in ``[0, 180]``.
    """
    obs = np.array(latlonelev_to_xyz(*observer_coordinates), dtype=float)
    v_target = np.array(latlonelev_to_xyz(*target_coordinates), dtype=float) - obs
    v_int = np.array(latlonelev_to_xyz(*interferer_coordinates), dtype=float) - obs
    norm_t = float(np.linalg.norm(v_target))
    norm_i = float(np.linalg.norm(v_int))
    if norm_t < 1e-12 or norm_i < 1e-12:
        return 0.0
    cos_a = float(np.dot(v_target, v_int) / (norm_t * norm_i))
    cos_a = max(-1.0, min(1.0, cos_a))
    return math.degrees(math.acos(cos_a))
