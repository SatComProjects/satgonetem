"""Interference modeling (aggregate C/I, ITU-R S.465 off-axis gain, constellation SINR)."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

from satgonetem.link_budget.antenna import Antenna
from satgonetem.link_budget.constants import SPEED_OF_LIGHT
from satgonetem.link_budget.conversions import db_to_linear, linear_to_db
from satgonetem.link_budget.geometry import (
    compute_off_axis_angle_deg,
    latlonelev_to_xyz,
)
from satgonetem.link_budget.propagation import calculate_free_space_loss_db


@dataclass(frozen=True)
class InterfererSource:
    """A co-channel interfering transmitter for geometry-aware C/I calculation."""

    position: tuple[float, float, float]
    """``(latitude, longitude, altitude_km)`` of the interfering transmitter."""

    antenna: Antenna
    """Transmitting antenna of the interferer."""

    extra_losses_db: float = 0.0
    """Optional atmospheric/polarization/misc attenuation along the interferer path (dB)."""


def itur_s465_off_axis_gain_dbi(
    off_axis_angle_deg: float,
    max_gain_dbi: float,
    diameter_m: float,
    frequency_ghz: float,
) -> float:
    """Compute off-axis antenna gain in dBi per ITU-R S.465-6.

    For small angles near boresight, gain rolls off from *max_gain_dbi* until
    it meets the sidelobe envelope ``32 - 25 * log10(theta)`` (for
    ``theta_min <= theta < 48 deg``) and floors at ``-10 dBi`` for
    ``theta >= 48 deg``.

    Args:
        off_axis_angle_deg: Off-axis angle from boresight in degrees (>= 0).
        max_gain_dbi: Boresight (on-axis) gain in dBi.
        diameter_m: Antenna aperture diameter in metres (> 0).
        frequency_ghz: Carrier frequency in GHz (> 0).

    Returns:
        Off-axis antenna gain in dBi.
    """
    if not math.isfinite(off_axis_angle_deg) or off_axis_angle_deg < 0.0:
        raise ValueError(
            f"off_axis_angle_deg must be finite and non-negative, got {off_axis_angle_deg!r}"
        )
    if not math.isfinite(diameter_m) or diameter_m <= 0.0:
        raise ValueError(f"diameter_m must be finite and positive, got {diameter_m!r}")
    if not math.isfinite(frequency_ghz) or frequency_ghz <= 0.0:
        raise ValueError(
            f"frequency_ghz must be finite and positive, got {frequency_ghz!r}"
        )

    theta = min(float(off_axis_angle_deg), 180.0)
    if theta == 0.0:
        return float(max_gain_dbi)

    wavelength = SPEED_OF_LIGHT / (frequency_ghz * 1e9)
    d_over_lambda = diameter_m / wavelength
    theta_min = (
        max(1.0, 100.0 / d_over_lambda)
        if d_over_lambda >= 50.0
        else max(2.0, 114.0 * (d_over_lambda**-1.09))
    )

    if theta >= 48.0:
        envelope = -10.0
    elif theta >= theta_min:
        envelope = 32.0 - 25.0 * math.log10(theta)
    else:
        # Smooth mainlobe quadratic roll-off between 0 deg and theta_min
        edge_gain = min(float(max_gain_dbi), 32.0 - 25.0 * math.log10(theta_min))
        frac = theta / theta_min
        envelope = float(max_gain_dbi) - (float(max_gain_dbi) - edge_gain) * (
            frac * frac
        )

    return min(float(max_gain_dbi), envelope)


def calculate_cochannel_ci_db(
    desired_rx_power_dbw: float,
    interferer_rx_powers_dbw: Sequence[float],
) -> float | None:
    """Compute aggregate carrier-to-interference ratio ``C/I`` in dB.

    Args:
        desired_rx_power_dbw: Received power of the desired carrier in dBW.
        interferer_rx_powers_dbw: Sequence of received interferer powers in dBW.

    Returns:
        Aggregate ``C/I`` in dB, or ``None`` if *interferer_rx_powers_dbw* is empty.
    """
    if not interferer_rx_powers_dbw:
        return None
    total_i_linear = sum(db_to_linear(p) for p in interferer_rx_powers_dbw)
    if total_i_linear <= 0.0 or not math.isfinite(total_i_linear):
        return None
    return float(desired_rx_power_dbw) - linear_to_db(total_i_linear)


def compute_constellation_ci_db(
    *,
    rx_position: tuple[float, float, float],
    tx_position: tuple[float, float, float],
    tx_antenna: Antenna,
    rx_antenna: Antenna,
    frequency_ghz: float,
    desired_extra_losses_db: float,
    interferers: Sequence[InterfererSource],
) -> float | None:
    """Compute geometry-aware co-channel ``C/I`` (dB) from interfering transmitters.

    Uses WGS-84 off-axis angles and the ITU-R S.465-6 receive antenna pattern to
    attenuate each interferer relative to boresight.
    """
    if not interferers:
        return None

    rx_xyz = latlonelev_to_xyz(*rx_position)
    tx_xyz = latlonelev_to_xyz(*tx_position)
    d_desired_km = math.dist(rx_xyz, tx_xyz)
    if d_desired_km <= 0.0:
        return None

    rx_max_gain = rx_antenna.calculate_gain_db(frequency_ghz)
    rx_diam = rx_antenna.diameter if rx_antenna.diameter > 0.0 else 1.0
    rx_losses = float(getattr(rx_antenna, "losses_db", 0.0))

    desired_eirp = tx_antenna.get_eirp_db(frequency_ghz)
    desired_fsl = calculate_free_space_loss_db(frequency_ghz, d_desired_km)
    desired_rx_dbw = (
        desired_eirp + rx_max_gain - rx_losses - desired_fsl - desired_extra_losses_db
    )

    interferer_powers: list[float] = []
    for src in interferers:
        i_xyz = latlonelev_to_xyz(*src.position)
        d_int_km = math.dist(rx_xyz, i_xyz)
        if d_int_km <= 0.0:
            continue
        theta = compute_off_axis_angle_deg(rx_position, tx_position, src.position)
        rx_gain_off = itur_s465_off_axis_gain_dbi(
            off_axis_angle_deg=theta,
            max_gain_dbi=rx_max_gain,
            diameter_m=rx_diam,
            frequency_ghz=frequency_ghz,
        )
        i_eirp = src.antenna.get_eirp_db(frequency_ghz)
        i_fsl = calculate_free_space_loss_db(frequency_ghz, d_int_km)
        interferer_powers.append(
            i_eirp + rx_gain_off - rx_losses - i_fsl - src.extra_losses_db
        )

    return calculate_cochannel_ci_db(desired_rx_dbw, interferer_powers)
