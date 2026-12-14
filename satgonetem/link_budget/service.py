"""High-level link-budget orchestrator.

:class:`LinkBudgetService` ties together geometry, propagation, transmitter,
receiver and capacity-strategy components to produce a one-way capacity
estimate.  It follows the **Dependency-Inversion** principle: callers depend on
the high-level service, not on individual `itur` calls or low-level formulae.
"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass
from numbers import Real

from satgonetem.link_budget.antenna import Antenna
from satgonetem.link_budget.conversions import linear_to_db
from satgonetem.link_budget.doppler import calculate_ofdm_ici_penalty_db
from satgonetem.link_budget.propagation import (
    PropagationModel,
    calculate_atmospheric_attenuation_dB,
    calculate_free_space_loss_db,
)
from satgonetem.link_budget.receiver import (
    calculate_carrier_to_noise_power_spectral_density_ratio,
    calculate_carrier_to_noise_ratio,
    combine_cn0_and_ci,
    effective_system_noise_temperature,
)
from satgonetem.link_budget.strategies import CapacityStrategy, ShannonCapacityStrategy

logger = logging.getLogger(__name__)


def _is_positive_finite(value: object) -> bool:
    """Return True when *value* is a finite real number greater than zero."""
    if isinstance(value, bool) or not isinstance(value, Real):
        return False
    return math.isfinite(float(value)) and float(value) > 0.0


@dataclass
class LinkBudgetInputs:
    """Inputs required for a one-way link-budget computation."""

    tx_antenna: Antenna
    """Transmitting antenna."""

    rx_antenna: Antenna
    """Receiving antenna."""

    frequency_ghz: float
    """Carrier frequency in GHz."""

    distance_km: float
    """Slant range in kilometres."""

    elevation_angle: float
    """Elevation angle above the horizon in degrees."""

    gs_lat: float
    """Ground-station latitude in degrees."""

    gs_lon: float
    """Ground-station longitude in degrees."""

    gs_diameter: float
    """Ground-station antenna diameter in metres (used by the rain model)."""

    bandwidth_hz: float
    """Signal bandwidth in Hz."""

    rx_tsys_k: float = 100.0
    """Receiver clear-sky system noise temperature in Kelvin."""

    unavailability_percent: float = 0.1
    """Time percentage of unavailability in %."""

    pointing_loss_db: float = 0.0
    """Additional pointing / polarization / miscellaneous losses in dB."""

    include_sky_noise: bool = False
    """When True (downlink), add rain/atmospheric sky noise to *rx_tsys_k*."""

    min_elevation_deg: float = 0.0
    """Minimum elevation mask in degrees; links below this angle are unclosable."""

    c_over_i_db: float | None = None
    """Optional aggregate carrier-to-interference ratio ``C/I`` in dB."""

    residual_doppler_hz: float = 0.0
    """Residual uncompensated Doppler / frequency offset in Hz (0 disables ICI)."""

    subcarrier_spacing_hz: float = 30_000.0
    """OFDM subcarrier spacing in Hz used for residual Doppler ICI calculation."""

    propagation_model: PropagationModel | None = None
    """Optional pluggable propagation model (defaults to ITU-R P.618)."""

    time_step: int = 0
    """Simulation time step passed to dynamic propagation models."""


class LinkBudgetService:
    """Orchestrates one-way link-budget calculations.

    Example::

        inputs = LinkBudgetInputs(
            tx_antenna=sat.antenna,
            rx_antenna=gs.antenna,
            frequency_ghz=19.0,
            distance_km=1000.0,
            elevation_angle=45.0,
            gs_lat=43.6,
            gs_lon=1.44,
            gs_diameter=1.2,
            bandwidth_hz=500e6,
        )
        service = LinkBudgetService(capacity_strategy=ModCodCapacityStrategy())
        capacity_kbps = service.compute_one_way(inputs)
    """

    def __init__(self, capacity_strategy: CapacityStrategy | None = None) -> None:
        self.capacity_strategy = capacity_strategy or ShannonCapacityStrategy()
        self.last_link_unclosable: bool = False

    def compute_one_way(self, inputs: LinkBudgetInputs) -> int:
        """Compute one-way capacity in kbps.

        The calculation follows the classic chain:
        **EIRP → FSL + Atm → C/N₀ → Strategy → Capacity**.

        Args:
            inputs: All RF and geometric parameters for the link.

        Returns:
            Capacity in kbps (rounded down, with positive sub-kbps rates
            clamped to 1 kbps).  Returns *0* when an antenna is missing, when a
            numeric input (frequency, distance, bandwidth) is not finite and
            positive, when gain/EIRP computation fails, when free-space loss or
            :math:`C/N_0` cannot be computed, when atmospheric attenuation
            cannot be computed, or when the link is physically unclosable (in
            which case ``self.last_link_unclosable`` is set to ``True``).
        """
        self.last_link_unclosable = False
        if inputs.tx_antenna is None or inputs.rx_antenna is None:
            logger.debug("Link budget inputs are missing an antenna")
            return 0

        for name in ("frequency_ghz", "distance_km", "bandwidth_hz"):
            value = getattr(inputs, name)
            if not _is_positive_finite(value):
                logger.debug("Invalid link budget %s: %r", name, value)
                return 0

        # --- Transmitter EIRP ---
        try:
            tx_eirp_db = inputs.tx_antenna.get_eirp_db(inputs.frequency_ghz)
        except (ValueError, TypeError) as exc:
            logger.debug("TX EIRP computation failed: %s", exc)
            return 0
        if not math.isfinite(tx_eirp_db):
            logger.debug("TX EIRP is not finite: %r", tx_eirp_db)
            return 0

        # --- Free-space loss ---
        try:
            fsl_db = calculate_free_space_loss_db(
                inputs.frequency_ghz, inputs.distance_km
            )
        except (ValueError, TypeError, ArithmeticError) as exc:
            logger.debug("Free-space loss computation failed: %s", exc)
            return 0

        # --- Atmospheric attenuation ---
        if not math.isfinite(inputs.elevation_angle):
            return 0
        if (
            inputs.elevation_angle <= 0.0
            or inputs.elevation_angle < inputs.min_elevation_deg
        ):
            self.last_link_unclosable = True
            return 0
        try:
            if inputs.propagation_model is not None:
                atm_loss_db = float(
                    inputs.propagation_model.compute_attenuation_db(
                        lat_gs=inputs.gs_lat,
                        lon_gs=inputs.gs_lon,
                        frequency_ghz=inputs.frequency_ghz,
                        elevation_angle=inputs.elevation_angle,
                        unavailability=inputs.unavailability_percent,
                        antenna_diameter=inputs.gs_diameter,
                        time_step=inputs.time_step,
                    )
                )
            else:
                attenuations = calculate_atmospheric_attenuation_dB(
                    lat_GS=inputs.gs_lat,
                    lon_GS=inputs.gs_lon,
                    frequency_ghz=inputs.frequency_ghz,
                    elevation_angle=inputs.elevation_angle,
                    unavailability=inputs.unavailability_percent,
                    antenna_diameter=inputs.gs_diameter,
                )
                atm_loss_db = (
                    attenuations[0]
                    if isinstance(attenuations, (list, tuple))
                    else float(attenuations)
                )
        except Exception as exc:
            logger.warning(
                "Atmospheric attenuation failed (itur may be missing): %s", exc
            )
            return 0

        if math.isinf(atm_loss_db) and atm_loss_db > 0.0:
            self.last_link_unclosable = True
            return 0
        if not math.isfinite(atm_loss_db) or atm_loss_db < 0.0:
            logger.debug("Invalid atmospheric attenuation: %r", atm_loss_db)
            return 0

        # --- Receiver G/T (with RX feeder losses and optional downlink sky noise) ---
        try:
            rx_gain_db = inputs.rx_antenna.calculate_gain_db(inputs.frequency_ghz)
            rx_losses_db = float(getattr(inputs.rx_antenna, "losses_db", 0.0))
            eff_tsys_k = effective_system_noise_temperature(
                rx_tsys_k=inputs.rx_tsys_k,
                atmospheric_attenuation_db=atm_loss_db,
                include_sky_noise=inputs.include_sky_noise,
            )
            g_over_t_db = rx_gain_db - rx_losses_db - linear_to_db(eff_tsys_k)
        except (ValueError, TypeError) as exc:
            logger.debug("RX G/T computation failed: %s", exc)
            return 0
        if not math.isfinite(g_over_t_db):
            logger.debug("RX G/T is not finite: %r", g_over_t_db)
            return 0

        other_losses_db = atm_loss_db + float(inputs.pointing_loss_db)
        if not math.isfinite(other_losses_db):
            logger.debug("Other losses not finite: %r", other_losses_db)
            return 0

        # --- C/N₀ (with optional C/I interference and Doppler ICI penalty) ---
        try:
            cn0_dbhz = calculate_carrier_to_noise_power_spectral_density_ratio(
                eirp_db=tx_eirp_db,
                g_over_t_db=g_over_t_db,
                free_space_loss_db=fsl_db,
                other_losses_db=other_losses_db,
            )
            cn0_dbhz = combine_cn0_and_ci(
                cn0_dbhz, inputs.bandwidth_hz, inputs.c_over_i_db
            )
            if inputs.residual_doppler_hz != 0.0:
                pre_ici_snr = calculate_carrier_to_noise_ratio(
                    cn0_dbhz, inputs.bandwidth_hz
                )
                ici_penalty_db = calculate_ofdm_ici_penalty_db(
                    residual_freq_offset_hz=inputs.residual_doppler_hz,
                    subcarrier_spacing_hz=inputs.subcarrier_spacing_hz,
                    snr_db=pre_ici_snr,
                )
                cn0_dbhz -= ici_penalty_db
        except (ValueError, TypeError, ArithmeticError) as exc:
            logger.debug("C/N0 computation failed: %s", exc)
            return 0
        if not math.isfinite(cn0_dbhz):
            logger.debug("C/N0 is not finite: %r", cn0_dbhz)
            return 0

        # --- Capacity via strategy ---
        try:
            capacity_bps = self.capacity_strategy.compute_capacity(
                cn0_dbhz, inputs.bandwidth_hz
            )
        except RuntimeError as exc:
            logger.debug("Capacity strategy could not close link: %s", exc)
            self.last_link_unclosable = True
            return 0
        if not math.isfinite(capacity_bps) or capacity_bps < 0.0:
            return 0
        if capacity_bps == 0.0:
            self.last_link_unclosable = True
            return 0

        return max(1, int(capacity_bps / 1000.0))
