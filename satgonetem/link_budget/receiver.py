"""Receiver-side link budget calculations."""

import math

from satgonetem.link_budget.constants import BOLTZMANN_CONSTANT
from satgonetem.link_budget.conversions import db_to_linear, linear_to_db


def calculate_carrier_to_noise_power_spectral_density_ratio(
    eirp_db: float,
    g_over_t_db: float,
    free_space_loss_db: float,
    other_losses_db: float,
) -> float:
    """Calculate :math:`C/N_0` in dB-Hz.

    Args:
        eirp_db: Equivalent isotropic radiated power in dBW.
        g_over_t_db: Receiver figure of merit (G/T) in dB/K.
        free_space_loss_db: Free-space path loss in dB.
        other_losses_db: Additional losses (atmospheric, pointing, etc.) in dB.

    Returns:
        Carrier-to-noise power spectral density ratio in dB-Hz.
    """
    k_db = linear_to_db(BOLTZMANN_CONSTANT)
    total_losses_db = other_losses_db + free_space_loss_db
    return eirp_db + g_over_t_db - total_losses_db - k_db


def calculate_carrier_to_noise_ratio(
    c_over_n0_dbhz: float,
    bandwidth_hz: float,
) -> float:
    """Calculate :math:`C/N` in dB.

    Args:
        c_over_n0_dbhz: Carrier-to-noise power spectral density in dB-Hz.
        bandwidth_hz: Noise bandwidth in Hz.

    Returns:
        Carrier-to-noise ratio in dB.
    """
    bandwidth_dbhz = linear_to_db(bandwidth_hz)
    return c_over_n0_dbhz - bandwidth_dbhz


def combine_cn_and_ci(
    cn_db: float,
    ci_db: float | None,
) -> float:
    """Combine thermal ``C/N`` (dB) with interference ``C/I`` (dB) into ``C/(N+I)`` (dB).

    Uses ``(C/(N+I))^-1 = (C/N)^-1 + (C/I)^-1``.  When *ci_db* is ``None``,
    returns *cn_db* unchanged.
    """
    if ci_db is None:
        return cn_db
    if not math.isfinite(cn_db) or not math.isfinite(ci_db):
        raise ValueError(
            f"cn_db and ci_db must be finite, got cn_db={cn_db!r}, ci_db={ci_db!r}"
        )
    inv_total = db_to_linear(-cn_db) + db_to_linear(-ci_db)
    return -linear_to_db(inv_total)


def combine_cn0_and_ci(
    cn0_dbhz: float,
    bandwidth_hz: float,
    ci_db: float | None,
) -> float:
    """Return effective ``C/(N0 + I0)`` in dB-Hz incorporating *ci_db*."""
    if ci_db is None:
        return cn0_dbhz
    cn_db = calculate_carrier_to_noise_ratio(cn0_dbhz, bandwidth_hz)
    sinr_db = combine_cn_and_ci(cn_db, ci_db)
    return sinr_db + linear_to_db(bandwidth_hz)


def noise_temperature(
    noise_figure_db: float,
    reference_temperature: float = 290.0,
) -> float:
    """Calculate receiver noise temperature from noise figure.

    Args:
        noise_figure_db: Noise figure in dB.
        reference_temperature: Reference temperature in Kelvin (default 290 K).

    Returns:
        Noise temperature in Kelvin.
    """
    noise_factor = db_to_linear(noise_figure_db)
    return reference_temperature * (noise_factor - 1.0)


def sky_noise_temperature(
    atmospheric_attenuation_db: float,
    medium_temperature_k: float = 275.0,
    cosmic_temperature_k: float = 2.7,
) -> float:
    """Calculate downlink sky noise temperature caused by atmospheric attenuation.

    Uses the standard ITU-R radiative transfer relation:
    ``T_sky = T_m * (1 - 10^(-A/10)) + T_cosmic * 10^(-A/10)``.

    Args:
        atmospheric_attenuation_db: Total atmospheric attenuation in dB (>= 0).
        medium_temperature_k: Mean radiating temperature of the atmosphere in K.
        cosmic_temperature_k: Cosmic background noise temperature in K.

    Returns:
        Sky noise temperature in Kelvin.

    Raises:
        ValueError: If inputs are non-finite or outside physical bounds.
    """
    if (
        not math.isfinite(atmospheric_attenuation_db)
        or atmospheric_attenuation_db < 0.0
    ):
        raise ValueError(
            "atmospheric_attenuation_db must be finite and non-negative, "
            f"got {atmospheric_attenuation_db!r}"
        )
    if not math.isfinite(medium_temperature_k) or medium_temperature_k <= 0.0:
        raise ValueError(
            "medium_temperature_k must be finite and positive, "
            f"got {medium_temperature_k!r}"
        )
    if not math.isfinite(cosmic_temperature_k) or cosmic_temperature_k < 0.0:
        raise ValueError(
            "cosmic_temperature_k must be finite and non-negative, "
            f"got {cosmic_temperature_k!r}"
        )

    transmittance = 10.0 ** (-atmospheric_attenuation_db / 10.0)
    return (
        medium_temperature_k * (1.0 - transmittance)
        + cosmic_temperature_k * transmittance
    )


def effective_system_noise_temperature(
    rx_tsys_k: float,
    atmospheric_attenuation_db: float = 0.0,
    include_sky_noise: bool = False,
    medium_temperature_k: float = 275.0,
    cosmic_temperature_k: float = 2.7,
) -> float:
    """Return effective receiver system noise temperature in Kelvin.

    When *include_sky_noise* is ``True`` (downlink, where the ground-station
    antenna looks at the sky), adds the excess thermal noise radiated by the
    attenuating atmosphere/rain to the clear-sky *rx_tsys_k*.  When ``False``
    (uplink, where the satellite looks at the warm Earth), returns *rx_tsys_k*
    unchanged.
    """
    if not math.isfinite(rx_tsys_k) or rx_tsys_k <= 0.0:
        raise ValueError(f"rx_tsys_k must be finite and positive, got {rx_tsys_k!r}")
    if not include_sky_noise or atmospheric_attenuation_db == 0.0:
        return rx_tsys_k

    t_sky = sky_noise_temperature(
        atmospheric_attenuation_db=atmospheric_attenuation_db,
        medium_temperature_k=medium_temperature_k,
        cosmic_temperature_k=cosmic_temperature_k,
    )
    delta_t_sky = max(0.0, t_sky - cosmic_temperature_k)
    return rx_tsys_k + delta_t_sky
