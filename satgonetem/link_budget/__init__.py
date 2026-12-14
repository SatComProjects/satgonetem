"""Link budget calculation package for SatGoNetem.

This package provides utilities for computing satellite-ground link budgets.
The default ITU-R atmospheric attenuation model requires the optional ``itur``
dependency (install with ``pip install satgonetem[extra]``); dynamic and
trace-based propagation models work without ``itur``.
"""

from satgonetem.link_budget.budget import LinkBudgetCalculator, LinkBudgetResult
from satgonetem.link_budget.config import AntennaConfig, LinkBudgetConfig
from satgonetem.link_budget.conversions import db_to_linear, linear_to_db
from satgonetem.link_budget.doppler import (
    calculate_doppler_shift_hz,
    calculate_ofdm_ici_penalty_db,
)
from satgonetem.link_budget.geometry import (
    WGS84_A_KM,
    WGS84_B_KM,
    compute_off_axis_angle_deg,
    get_elevation_angle,
)
from satgonetem.link_budget.interference import (
    InterfererSource,
    calculate_cochannel_ci_db,
    compute_constellation_ci_db,
    itur_s465_off_axis_gain_dbi,
)
from satgonetem.link_budget.modcod import ModCod
from satgonetem.link_budget.modulation import (
    calculate_link_capacity,
    calculate_theoretical_link_capacity,
)
from satgonetem.link_budget.nr_mcs import NrMcs, NrMcsEntry
from satgonetem.link_budget.propagation import (
    DynamicRainFadeModel,
    IturPropagationModel,
    PropagationModel,
    TracePropagationModel,
    calculate_atmospheric_attenuation_dB,
    calculate_free_space_loss_db,
    clear_atmospheric_attenuation_cache,
)
from satgonetem.link_budget.receiver import (
    calculate_carrier_to_noise_power_spectral_density_ratio,
    calculate_carrier_to_noise_ratio,
    combine_cn0_and_ci,
    combine_cn_and_ci,
    effective_system_noise_temperature,
    noise_temperature,
    sky_noise_temperature,
)
from satgonetem.link_budget.service import LinkBudgetInputs, LinkBudgetService
from satgonetem.link_budget.strategies import (
    CapacityStrategy,
    ModCodCapacityStrategy,
    NrMcsCapacityStrategy,
    ShannonCapacityStrategy,
)
from satgonetem.link_budget.transmitter import calculate_transmitter_eirp

__all__ = [
    "WGS84_A_KM",
    "WGS84_B_KM",
    "AntennaConfig",
    "CapacityStrategy",
    "DynamicRainFadeModel",
    "InterfererSource",
    "IturPropagationModel",
    "LinkBudgetCalculator",
    "LinkBudgetConfig",
    "LinkBudgetInputs",
    "LinkBudgetResult",
    "LinkBudgetService",
    "ModCod",
    "ModCodCapacityStrategy",
    "NrMcs",
    "NrMcsCapacityStrategy",
    "NrMcsEntry",
    "PropagationModel",
    "ShannonCapacityStrategy",
    "TracePropagationModel",
    "calculate_atmospheric_attenuation_dB",
    "calculate_carrier_to_noise_power_spectral_density_ratio",
    "calculate_carrier_to_noise_ratio",
    "calculate_cochannel_ci_db",
    "calculate_doppler_shift_hz",
    "calculate_free_space_loss_db",
    "calculate_link_capacity",
    "calculate_ofdm_ici_penalty_db",
    "calculate_theoretical_link_capacity",
    "calculate_transmitter_eirp",
    "clear_atmospheric_attenuation_cache",
    "combine_cn0_and_ci",
    "combine_cn_and_ci",
    "compute_constellation_ci_db",
    "compute_off_axis_angle_deg",
    "db_to_linear",
    "effective_system_noise_temperature",
    "get_elevation_angle",
    "itur_s465_off_axis_gain_dbi",
    "linear_to_db",
    "noise_temperature",
    "sky_noise_temperature",
]
