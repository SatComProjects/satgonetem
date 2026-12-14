"""High-level link budget calculator.

Provides a single entry-point for computing the complete link budget between
a satellite and a ground station.
"""

import math
from dataclasses import dataclass
from typing import cast

from satgonetem.link_budget.antenna import Antenna
from satgonetem.link_budget.conversions import linear_to_db
from satgonetem.link_budget.geometry import get_elevation_angle
from satgonetem.link_budget.modcod import ModCod
from satgonetem.link_budget.modulation import (
    calculate_link_capacity,
)
from satgonetem.link_budget.propagation import (
    calculate_atmospheric_attenuation_dB,
    calculate_free_space_loss_db,
)
from satgonetem.link_budget.receiver import (
    calculate_carrier_to_noise_power_spectral_density_ratio,
    calculate_carrier_to_noise_ratio,
    effective_system_noise_temperature,
)
from satgonetem.link_budget.transmitter import calculate_transmitter_eirp


@dataclass
class LinkBudgetResult:
    """Result container for a one-way link budget computation."""

    elevation_angle: float
    """Elevation angle above the horizon in degrees."""

    free_space_loss_db: float
    """Free-space path loss in dB."""

    atmospheric_attenuation_db: float
    """Total atmospheric attenuation in dB."""

    eirp_db: float
    """Transmitter EIRP in dBW."""

    g_over_t_db: float
    """Receiver figure of merit (G/T) in dB/K."""

    cn0_dbhz: float
    """Carrier-to-noise power spectral density in dB-Hz."""

    cn_db: float | None
    """Carrier-to-noise ratio in dB (optional)."""

    best_modcod: ModCod | None
    """Selected MODCOD, if applicable."""

    capacity_bps: float | None
    """Link capacity in bits per second."""

    capacity_kbps: int | None
    """Link capacity in kilobits per second (rounded down)."""


class LinkBudgetCalculator:
    """Orchestrates link budget calculations for satellite-ground links.

    The calculator can be used directly or as a building block inside higher-level
    models such as :class:`~satgonetem.models.link.Link`.
    """

    def __init__(
        self,
        frequency_ghz_downlink: float = 19.0,
        frequency_ghz_uplink: float = 29.0,
        bandwidth_hz_downlink: float = 500e6,
        bandwidth_hz_uplink: float = 500e6,
        rolloff_factor: float = 0.25,
        unavailability_percent: float = 0.1,
        rx_tsys_k: float = 150.0,
        rx_tsys_k_uplink: float | None = None,
        pointing_loss_db: float = 0.0,
        implementation_margin_db: float = 0.0,
        include_sky_noise_downlink: bool = True,
        use_linear_es_n0: bool = False,
    ):
        self.frequency_ghz_downlink = frequency_ghz_downlink
        self.frequency_ghz_uplink = frequency_ghz_uplink
        self.bandwidth_hz_downlink = bandwidth_hz_downlink
        self.bandwidth_hz_uplink = bandwidth_hz_uplink
        self.rolloff_factor = rolloff_factor
        self.unavailability_percent = unavailability_percent
        self.rx_tsys_k = rx_tsys_k
        self.rx_tsys_k_uplink = (
            rx_tsys_k_uplink if rx_tsys_k_uplink is not None else rx_tsys_k
        )
        self.pointing_loss_db = pointing_loss_db
        self.implementation_margin_db = implementation_margin_db
        self.include_sky_noise_downlink = include_sky_noise_downlink
        self.use_linear_es_n0 = use_linear_es_n0

    def compute_elevation_angle(
        self,
        sat_position: dict,
        gnd_position: dict,
    ) -> float:
        """Compute the elevation angle from ground station to satellite.

        Args:
            sat_position: Dict with ``latitude``, ``longitude``, ``altitude``.
            gnd_position: Dict with ``latitude``, ``longitude``, ``altitude``.

        Returns:
            Elevation angle above the horizon in degrees.
        """
        return get_elevation_angle(
            sat_coordinates=(
                sat_position["latitude"],
                sat_position["longitude"],
                sat_position["altitude"],
            ),
            gnd_coordinates=(
                gnd_position["latitude"],
                gnd_position["longitude"],
                gnd_position["altitude"],
            ),
        )

    @staticmethod
    def _require_positive_finite(pairs: tuple[tuple[str, object], ...]) -> None:
        for name, value in pairs:
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(float(value))
                or float(value) <= 0
            ):
                raise ValueError(f"{name} must be positive and finite, got {value!r}")

    def compute_one_way_shannon_capacity(
        self,
        tx_node: object,
        rx_node: object,
        frequency_ghz: float,
        distance_km: float,
        elevation_angle: float,
        gs_lat: float,
        gs_lon: float,
        gs_diameter: float,
        bandwidth_hz: float,
    ) -> int:
        """Compute one-way Shannon capacity in kbps.

        This is the simplified link budget used historically by
        :class:`~satgonetem.models.link.Link`.

        Args:
            tx_node: Transmitting node (must expose ``antenna`` attributes).
            rx_node: Receiving node (must expose ``antenna`` attributes).
            frequency_ghz: Carrier frequency in GHz.
            distance_km: Slant range in kilometres.
            elevation_angle: Elevation angle in degrees.
            gs_lat: Ground station latitude in degrees.
            gs_lon: Ground station longitude in degrees.
            gs_diameter: Ground station antenna diameter in metres.
            bandwidth_hz: Signal bandwidth in Hz.

        Returns:
            Capacity in kbps.
        """
        self._require_positive_finite(
            (
                ("frequency_ghz", frequency_ghz),
                ("distance_km", distance_km),
                ("bandwidth_hz", bandwidth_hz),
                ("rx_tsys_k", self.rx_tsys_k),
            )
        )
        ant = getattr(tx_node, "antenna", None)
        if ant is None:
            return 0

        try:
            gdb = ant.calculate_gain_db(frequency_ghz)
        except (AttributeError, TypeError, ValueError):
            gdb = getattr(ant, "gain_db", None)
        gdb = gdb if gdb is not None else 0.0

        sspa = getattr(ant, "sspa_output_power_db", 0.0)
        losses = getattr(ant, "losses_db", 0.0)

        eirp_db = None
        get_eirp_db = getattr(ant, "get_eirp_db", None)
        if callable(get_eirp_db):
            try:
                eirp_db = float(get_eirp_db(frequency_ghz))
            except (AttributeError, TypeError, ValueError):
                eirp_db = None
        if eirp_db is None:
            eirp_db = calculate_transmitter_eirp(sspa, gdb, losses)

        rx_ant = getattr(rx_node, "antenna", None)
        rx_gain_db: float = 0.0
        rx_losses_db: float = 0.0
        if rx_ant is not None:
            try:
                rx_gain_db = rx_ant.calculate_gain_db(frequency_ghz)
            except (AttributeError, TypeError, ValueError):
                rx_gain_db = cast(float, getattr(rx_ant, "gain_db", None))
            rx_gain_db = rx_gain_db if rx_gain_db is not None else 0.0
            raw_rx_losses = getattr(rx_ant, "losses_db", 0.0)
            if isinstance(raw_rx_losses, (int, float)) and not isinstance(
                raw_rx_losses, bool
            ):
                rx_losses_db = float(raw_rx_losses)

        fsl_db = calculate_free_space_loss_db(frequency_ghz, distance_km)

        att = calculate_atmospheric_attenuation_dB(
            lat_GS=gs_lat,
            lon_GS=gs_lon,
            frequency_ghz=frequency_ghz,
            elevation_angle=elevation_angle,
            unavailability=self.unavailability_percent,
            antenna_diameter=gs_diameter,
        )
        atm_loss_db = att[0] if isinstance(att, (list, tuple)) else float(att)
        other_losses_db = atm_loss_db + float(self.pointing_loss_db)
        g_over_t_db = rx_gain_db - rx_losses_db - linear_to_db(self.rx_tsys_k)

        cn0_dbhz = calculate_carrier_to_noise_power_spectral_density_ratio(
            eirp_db=eirp_db,
            g_over_t_db=g_over_t_db,
            free_space_loss_db=fsl_db,
            other_losses_db=other_losses_db,
        )

        cn_db = calculate_carrier_to_noise_ratio(cn0_dbhz, bandwidth_hz)
        snr_lin = 10.0 ** (cn_db / 10.0)
        capacity_bps = bandwidth_hz * math.log2(1.0 + max(0.0, snr_lin))
        return int(capacity_bps / 1000.0)

    def _compute_one_way_modcod(
        self,
        *,
        tx_node: object,
        rx_node: object,
        sat_node: object,
        gnd_node: object,
        frequency_ghz: float,
        frequency_name: str,
        bandwidth_hz: float,
        bandwidth_name: str,
        rx_tsys_k: float,
        rx_tsys_name: str,
        include_sky_noise: bool,
        distance_km: float,
        gs_lat: float,
        gs_lon: float,
        gs_diameter: float,
    ) -> LinkBudgetResult:
        self._require_positive_finite(
            (
                ("distance_km", distance_km),
                (frequency_name, frequency_ghz),
                (bandwidth_name, bandwidth_hz),
                ("gs_diameter", gs_diameter),
                (rx_tsys_name, rx_tsys_k),
            )
        )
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

        sat_position = getattr(sat_node, "position", None)
        gnd_position = getattr(gnd_node, "position", None)
        if sat_position is None or gnd_position is None:
            raise ValueError(
                "Both nodes must have position attributes for elevation angle calculation"
            )
        elevation_angle = self.compute_elevation_angle(
            sat_position=sat_position,
            gnd_position=gnd_position,
        )

        attenuations = calculate_atmospheric_attenuation_dB(
            lat_GS=gs_lat,
            lon_GS=gs_lon,
            frequency_ghz=frequency_ghz,
            elevation_angle=elevation_angle,
            unavailability=self.unavailability_percent,
            antenna_diameter=gs_diameter,
        )
        atmospheric_db = (
            attenuations[0]
            if isinstance(attenuations, (list, tuple))
            else float(attenuations)
        )

        tx_antenna = getattr(tx_node, "antenna", None)
        if tx_antenna is None:
            raise ValueError("Transmitter antenna EIRP is not available")
        eirp_db = getattr(tx_antenna, "eirp_db", None)
        if eirp_db is None:
            get_eirp_db = getattr(tx_antenna, "get_eirp_db", None)
            if not callable(get_eirp_db):
                raise ValueError("Transmitter antenna EIRP is not available")
            try:
                eirp_db = float(get_eirp_db(frequency_ghz))
            except (AttributeError, TypeError, ValueError) as exc:
                raise ValueError("Transmitter antenna EIRP is not available") from exc

        g_over_t_db: float | None = getattr(rx_node, "g_over_t_db", None)
        if not isinstance(g_over_t_db, (int, float)) or isinstance(g_over_t_db, bool):
            g_over_t_db = None
        if g_over_t_db is None:
            antenna: Antenna | None = getattr(rx_node, "antenna", None)
            if antenna is None:
                raise ValueError("Receiver antenna is not available")
            try:
                rx_gain_db = antenna.calculate_gain_db(frequency_ghz)
            except (AttributeError, TypeError, ValueError) as exc:
                raise ValueError("Receiver antenna is not available") from exc
            raw_rx_losses = getattr(antenna, "losses_db", 0.0)
            rx_losses_db = (
                float(raw_rx_losses)
                if isinstance(raw_rx_losses, (int, float))
                and not isinstance(raw_rx_losses, bool)
                else 0.0
            )
            eff_tsys_k = effective_system_noise_temperature(
                rx_tsys_k=rx_tsys_k,
                atmospheric_attenuation_db=atmospheric_db,
                include_sky_noise=include_sky_noise,
            )
            g_over_t_db = rx_gain_db - rx_losses_db - linear_to_db(eff_tsys_k)

        fsl_db = calculate_free_space_loss_db(frequency_ghz, distance_km)

        cn0_dbhz = calculate_carrier_to_noise_power_spectral_density_ratio(
            eirp_db=eirp_db,
            g_over_t_db=g_over_t_db,
            free_space_loss_db=fsl_db,
            other_losses_db=atmospheric_db + float(self.pointing_loss_db),
        )

        cn_db = calculate_carrier_to_noise_ratio(cn0_dbhz, bandwidth_hz)

        symbol_rate_hz = bandwidth_hz / (1.0 + self.rolloff_factor)
        metric_db = (
            cn0_dbhz
            - linear_to_db(symbol_rate_hz)
            - float(self.implementation_margin_db)
        )

        if self.use_linear_es_n0:
            best_modcod = ModCod.best_for_es_n0(metric_db)
        else:
            best_modcod = ModCod.best_for_csat_n0_rs(metric_db)

        if best_modcod is not None:
            capacity_bps = calculate_link_capacity(
                bandwidth_hz=bandwidth_hz,
                rolloff_factor=self.rolloff_factor,
                bits_per_symbol=best_modcod.spectral_efficiency,
            )
            capacity_kbps = int(capacity_bps / 1000.0)
        else:
            capacity_bps = None
            capacity_kbps = None

        return LinkBudgetResult(
            elevation_angle=elevation_angle,
            free_space_loss_db=fsl_db,
            atmospheric_attenuation_db=atmospheric_db,
            eirp_db=eirp_db,
            g_over_t_db=g_over_t_db,
            cn0_dbhz=cn0_dbhz,
            cn_db=cn_db,
            best_modcod=best_modcod,
            capacity_bps=capacity_bps,
            capacity_kbps=capacity_kbps,
        )

    def compute_downlink_modcod(
        self,
        sat_node: object,
        gnd_node: object,
        distance_km: float,
        gs_lat: float,
        gs_lon: float,
        gs_diameter: float,
    ) -> LinkBudgetResult:
        """Compute a full downlink budget (satellite -> ground) using MODCOD selection."""
        return self._compute_one_way_modcod(
            tx_node=sat_node,
            rx_node=gnd_node,
            sat_node=sat_node,
            gnd_node=gnd_node,
            frequency_ghz=self.frequency_ghz_downlink,
            frequency_name="frequency_ghz_downlink",
            bandwidth_hz=self.bandwidth_hz_downlink,
            bandwidth_name="bandwidth_hz_downlink",
            rx_tsys_k=self.rx_tsys_k,
            rx_tsys_name="rx_tsys_k",
            include_sky_noise=self.include_sky_noise_downlink,
            distance_km=distance_km,
            gs_lat=gs_lat,
            gs_lon=gs_lon,
            gs_diameter=gs_diameter,
        )

    def compute_uplink_modcod(
        self,
        gnd_node: object,
        sat_node: object,
        distance_km: float,
        gs_lat: float,
        gs_lon: float,
        gs_diameter: float,
    ) -> LinkBudgetResult:
        """Compute a full uplink budget (ground -> satellite) using MODCOD selection."""
        return self._compute_one_way_modcod(
            tx_node=gnd_node,
            rx_node=sat_node,
            sat_node=sat_node,
            gnd_node=gnd_node,
            frequency_ghz=self.frequency_ghz_uplink,
            frequency_name="frequency_ghz_uplink",
            bandwidth_hz=self.bandwidth_hz_uplink,
            bandwidth_name="bandwidth_hz_uplink",
            rx_tsys_k=self.rx_tsys_k_uplink,
            rx_tsys_name="rx_tsys_k_uplink",
            include_sky_noise=False,
            distance_km=distance_km,
            gs_lat=gs_lat,
            gs_lon=gs_lon,
            gs_diameter=gs_diameter,
        )
