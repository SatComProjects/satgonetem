"""Doppler shift and OFDM residual frequency-offset ICI modeling."""

from __future__ import annotations

import math

from satgonetem.link_budget.constants import SPEED_OF_LIGHT
from satgonetem.link_budget.conversions import db_to_linear


def calculate_doppler_shift_hz(
    radial_velocity_mps: float,
    frequency_ghz: float,
) -> float:
    """Compute one-way Doppler frequency shift in Hz.

    Uses ``f_D = -(v_r / c) * f_c``, where positive *radial_velocity_mps* means
    the distance between satellite and ground station is increasing (receding,
    negative Doppler shift).

    Args:
        radial_velocity_mps: Line-of-sight range rate ``dr/dt`` in m/s.
        frequency_ghz: Carrier frequency in GHz (> 0).

    Returns:
        Doppler frequency shift in Hz.
    """
    if not math.isfinite(radial_velocity_mps):
        raise ValueError(
            f"radial_velocity_mps must be finite, got {radial_velocity_mps!r}"
        )
    if not math.isfinite(frequency_ghz) or frequency_ghz <= 0.0:
        raise ValueError(
            f"frequency_ghz must be finite and positive, got {frequency_ghz!r}"
        )
    return -(float(radial_velocity_mps) / SPEED_OF_LIGHT) * (float(frequency_ghz) * 1e9)


def calculate_ofdm_ici_penalty_db(
    residual_freq_offset_hz: float,
    subcarrier_spacing_hz: float,
    snr_db: float,
) -> float:
    """Compute OFDM Inter-Carrier Interference (ICI) SNR degradation in dB.

    Models residual uncompensated Doppler / oscillator frequency offset
    ``delta_f`` relative to OFDM subcarrier spacing ``delta_f_sc``:

        Delta_ICI [dB] = 10 * log10(1 + (pi^2 / 3) * (delta_f / delta_f_sc)^2 * SNR_lin)

    Args:
        residual_freq_offset_hz: Residual frequency error in Hz (magnitude used).
        subcarrier_spacing_hz: OFDM subcarrier spacing in Hz (e.g. 15e3, 30e3,
            60e3, 120e3).
        snr_db: Pre-ICI carrier-to-noise-plus-interference ratio in dB.

    Returns:
        Non-negative SNR degradation in dB to subtract from *snr_db*.
    """
    if not math.isfinite(residual_freq_offset_hz):
        raise ValueError(
            f"residual_freq_offset_hz must be finite, got {residual_freq_offset_hz!r}"
        )
    if not math.isfinite(subcarrier_spacing_hz) or subcarrier_spacing_hz <= 0.0:
        raise ValueError(
            "subcarrier_spacing_hz must be finite and positive, "
            f"got {subcarrier_spacing_hz!r}"
        )
    if not math.isfinite(snr_db):
        raise ValueError(f"snr_db must be finite, got {snr_db!r}")

    eps = abs(float(residual_freq_offset_hz)) / float(subcarrier_spacing_hz)
    if eps == 0.0:
        return 0.0

    snr_lin = max(0.0, db_to_linear(snr_db))
    ici_factor = (math.pi * math.pi / 3.0) * (eps * eps) * snr_lin
    return 10.0 * math.log10(1.0 + ici_factor)
