"""Configuration classes for link budget and antenna parameters."""

from __future__ import annotations

import math
from dataclasses import dataclass

from satgonetem.link_budget.antenna import Antenna
from satgonetem.link_budget.nr_mcs import NrMcs
from satgonetem.link_budget.propagation import PropagationModel
from satgonetem.link_budget.strategies import (
    CapacityStrategy,
    ModCodCapacityStrategy,
    NrMcsCapacityStrategy,
    ShannonCapacityStrategy,
)

VALID_MODCOD_SCHEMES: tuple[str, ...] = ("5g-nr", "dvb-s2x", "shannon")


def _require_positive_finite(name: str, value: object) -> None:
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(float(value))
        or float(value) <= 0.0
    ):
        raise ValueError(f"{name} must be finite and positive, got {value!r}")


def _require_non_negative_finite(name: str, value: object) -> None:
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(float(value))
        or float(value) < 0.0
    ):
        raise ValueError(f"{name} must be finite and non-negative, got {value!r}")


def _require_overhead(name: str, value: object) -> None:
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(float(value))
        or not (0.0 <= float(value) < 1.0)
    ):
        raise ValueError(f"{name} must be finite and in [0, 1), got {value!r}")


@dataclass
class LinkBudgetConfig:
    """RF link budget configuration applied to satellite-ground links.

    Defaults correspond to a Ka-band satellite-ground pair (19.0 GHz downlink,
    29.0 GHz uplink), realistic clear-sky ground-station and warm-Earth
    satellite receiver noise temperatures, and **5G NR / NTN MCS** (3GPP TS
    38.214) capacity selection in both directions (64QAM DL, DFT-s-OFDM 64QAM
    UL).  Both 64QAM and 256QAM 5G NR tables as well as DVB-S2/S2X and Shannon
    strategies are selectable.

    Attributes:
        downlink_freq_ghz: Carrier frequency for the downlink (satellite -> ground)
            in GHz.
        uplink_freq_ghz: Carrier frequency for the uplink (ground -> satellite)
            in GHz.
        bandwidth_hz_downlink: Signal bandwidth for the downlink in Hz.
        bandwidth_hz_uplink: Signal bandwidth for the uplink in Hz.
        rx_tsys_k_downlink: Ground-station clear-sky receiver system noise
            temperature in Kelvin.
        rx_tsys_k_uplink: Satellite receiver system noise temperature in Kelvin
            (looking at warm Earth, typically 500-700 K).
        unavailability_percent: Time percentage of atmospheric unavailability
            in ``(0, 100]``.
        modcod_scheme: Default capacity scheme: ``"5g-nr"`` (default),
            ``"dvb-s2x"``, or ``"shannon"``.
        nr_mcs_table_downlink: 5G NR MCS table for downlink: ``"64qam"``
            (Table 5.1.3.1-1, default), ``"256qam"`` (Table 5.1.3.1-2), or
            ``"64qam_dfts"`` (Table 6.1.4.1-1).
        nr_mcs_table_uplink: 5G NR MCS table for uplink: ``"64qam_dfts"``
            (Table 6.1.4.1-1, default), ``"64qam"``, or ``"256qam"``.
        nr_overhead_downlink: Fractional OFDM control/guard/DMRS overhead for
            5G NR downlink in ``[0, 1)`` (default ``0.14``).
        nr_overhead_uplink: Fractional OFDM control/guard/DMRS overhead for
            5G NR uplink in ``[0, 1)`` (default ``0.08``).
        rolloff_factor: RRC roll-off factor in ``[0, 1]`` used when
            ``modcod_scheme="dvb-s2x"``.
        pointing_loss_db: Additional pointing / polarization / miscellaneous
            losses in dB (>= 0).
        implementation_margin_db: Modem implementation / link margin in dB
            subtracted before MCS/MODCOD selection (>= 0).
        include_sky_noise_downlink: Add rain/atmospheric sky noise to the
            ground-station ``rx_tsys_k_downlink`` when ``True``.
        use_linear_es_n0: Use linear AWGN ``Es/N0`` thresholds instead of
            non-linear ``C_sat/(N0*Rs)`` thresholds when
            ``modcod_scheme="dvb-s2x"``.
        downlink_strategy: Optional explicit :class:`CapacityStrategy` override
            for the downlink.
        uplink_strategy: Optional explicit :class:`CapacityStrategy` override
            for the uplink.
    """

    downlink_freq_ghz: float = 19.0
    uplink_freq_ghz: float = 29.0
    bandwidth_hz_downlink: float = 500e6
    bandwidth_hz_uplink: float = 500e6
    rx_tsys_k_downlink: float = 150.0
    rx_tsys_k_uplink: float = 550.0
    unavailability_percent: float = 0.1
    modcod_scheme: str = "5g-nr"
    nr_mcs_table_downlink: str = "64qam"
    nr_mcs_table_uplink: str = "64qam_dfts"
    nr_overhead_downlink: float = 0.14
    nr_overhead_uplink: float = 0.08
    rolloff_factor: float = 0.25
    pointing_loss_db: float = 0.0
    implementation_margin_db: float = 0.0
    include_sky_noise_downlink: bool = True
    use_linear_es_n0: bool = False
    min_elevation_deg: float = 5.0
    c_over_i_db: float | None = None
    residual_doppler_hz: float = 0.0
    subcarrier_spacing_hz: float = 30_000.0
    propagation_model: PropagationModel | None = None
    downlink_strategy: CapacityStrategy | None = None
    uplink_strategy: CapacityStrategy | None = None

    def __post_init__(self) -> None:
        _require_positive_finite("downlink_freq_ghz", self.downlink_freq_ghz)
        _require_positive_finite("uplink_freq_ghz", self.uplink_freq_ghz)
        _require_positive_finite("bandwidth_hz_downlink", self.bandwidth_hz_downlink)
        _require_positive_finite("bandwidth_hz_uplink", self.bandwidth_hz_uplink)
        _require_positive_finite("rx_tsys_k_downlink", self.rx_tsys_k_downlink)
        _require_positive_finite("rx_tsys_k_uplink", self.rx_tsys_k_uplink)
        if (
            isinstance(self.unavailability_percent, bool)
            or not isinstance(self.unavailability_percent, (int, float))
            or not math.isfinite(float(self.unavailability_percent))
            or not (0.0 < float(self.unavailability_percent) <= 100.0)
        ):
            raise ValueError(
                "unavailability_percent must be finite and in (0, 100], "
                f"got {self.unavailability_percent!r}"
            )
        scheme = (
            self.modcod_scheme.lower() if isinstance(self.modcod_scheme, str) else ""
        )
        if scheme not in VALID_MODCOD_SCHEMES:
            valid = ", ".join(VALID_MODCOD_SCHEMES)
            raise ValueError(
                f"modcod_scheme must be one of ({valid}), got {self.modcod_scheme!r}"
            )
        self.modcod_scheme = scheme
        NrMcs.get_table(self.nr_mcs_table_downlink)
        NrMcs.get_table(self.nr_mcs_table_uplink)
        self.nr_mcs_table_downlink = self.nr_mcs_table_downlink.lower()
        self.nr_mcs_table_uplink = self.nr_mcs_table_uplink.lower()
        _require_overhead("nr_overhead_downlink", self.nr_overhead_downlink)
        _require_overhead("nr_overhead_uplink", self.nr_overhead_uplink)
        if (
            isinstance(self.rolloff_factor, bool)
            or not isinstance(self.rolloff_factor, (int, float))
            or not math.isfinite(float(self.rolloff_factor))
            or not (0.0 <= float(self.rolloff_factor) <= 1.0)
        ):
            raise ValueError(
                "rolloff_factor must be finite and in [0, 1], "
                f"got {self.rolloff_factor!r}"
            )
        _require_non_negative_finite("pointing_loss_db", self.pointing_loss_db)
        _require_non_negative_finite(
            "implementation_margin_db", self.implementation_margin_db
        )
        if (
            isinstance(self.min_elevation_deg, bool)
            or not isinstance(self.min_elevation_deg, (int, float))
            or not math.isfinite(float(self.min_elevation_deg))
            or not (0.0 <= float(self.min_elevation_deg) < 90.0)
        ):
            raise ValueError(
                "min_elevation_deg must be finite and in [0, 90), "
                f"got {self.min_elevation_deg!r}"
            )
        if self.c_over_i_db is not None and (
            isinstance(self.c_over_i_db, bool)
            or not isinstance(self.c_over_i_db, (int, float))
            or not math.isfinite(float(self.c_over_i_db))
        ):
            raise ValueError(
                f"c_over_i_db must be finite or None, got {self.c_over_i_db!r}"
            )
        _require_non_negative_finite("residual_doppler_hz", self.residual_doppler_hz)
        _require_positive_finite("subcarrier_spacing_hz", self.subcarrier_spacing_hz)

    def _build_strategy_for(
        self,
        *,
        override: CapacityStrategy | None,
        nr_table: str,
        nr_overhead: float,
    ) -> CapacityStrategy:
        if override is not None:
            return override
        if self.modcod_scheme == "5g-nr":
            return NrMcsCapacityStrategy(
                table=nr_table,
                overhead=nr_overhead,
                implementation_margin_db=self.implementation_margin_db,
            )
        if self.modcod_scheme == "dvb-s2x":
            return ModCodCapacityStrategy(
                rolloff_factor=self.rolloff_factor,
                implementation_margin_db=self.implementation_margin_db,
                use_linear_es_n0=self.use_linear_es_n0,
            )
        return ShannonCapacityStrategy()

    def build_downlink_strategy(self) -> CapacityStrategy:
        """Return the configured downlink capacity strategy."""
        return self._build_strategy_for(
            override=self.downlink_strategy,
            nr_table=self.nr_mcs_table_downlink,
            nr_overhead=self.nr_overhead_downlink,
        )

    def build_uplink_strategy(self) -> CapacityStrategy:
        """Return the configured uplink capacity strategy."""
        return self._build_strategy_for(
            override=self.uplink_strategy,
            nr_table=self.nr_mcs_table_uplink,
            nr_overhead=self.nr_overhead_uplink,
        )


@dataclass
class AntennaConfig:
    """Antenna parameters used to build :class:`~satgonetem.link_budget.antenna.Antenna`
    instances.

    Attributes mirror those of :class:`~satgonetem.link_budget.antenna.Antenna`.
    """

    diameter: float = 0.0
    efficiency: float = 0.6
    sspa_output_power_db: float = 0.0
    losses_db: float = 0.0
    eirp_db: float | None = None
    gain_db: float | None = None

    def to_antenna(self) -> Antenna:
        """Create an :class:`Antenna` from this configuration."""
        return Antenna(
            diameter=self.diameter,
            efficiency=self.efficiency,
            sspa_output_power_db=self.sspa_output_power_db,
            losses_db=self.losses_db,
            eirp_db=self.eirp_db,
            gain_db=self.gain_db,
        )
