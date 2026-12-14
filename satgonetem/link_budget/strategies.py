"""Capacity-calculation strategies for link-budget analysis.

This module implements the **Strategy** pattern so that different capacity
models (Shannon limit, DVB-S2X MODCOD, etc.) can be plugged into
:class:`~satgonetem.link_budget.service.LinkBudgetService` without modifying
existing code.
"""

from __future__ import annotations

import math
from typing import Protocol

from satgonetem.link_budget.conversions import db_to_linear, linear_to_db
from satgonetem.link_budget.modcod import ModCod
from satgonetem.link_budget.modulation import calculate_link_capacity
from satgonetem.link_budget.nr_mcs import NrMcs
from satgonetem.link_budget.receiver import calculate_carrier_to_noise_ratio


class CapacityStrategy(Protocol):
    """Protocol for capacity-calculation strategies."""

    def compute_capacity(self, cn0_dbhz: float, bandwidth_hz: float) -> float:
        """Return capacity in bits per second.

        Args:
            cn0_dbhz: Carrier-to-noise power spectral density in dB-Hz.
            bandwidth_hz: Signal bandwidth in Hz.

        Returns:
            Capacity in bps.
        """
        ...


class ShannonCapacityStrategy:
    """Shannon theoretical capacity: ``C = B · log₂(1 + SNR)``."""

    def compute_capacity(self, cn0_dbhz: float, bandwidth_hz: float) -> float:
        """Compute Shannon capacity in bps.

        Args:
            cn0_dbhz: Carrier-to-noise power spectral density in dB-Hz.
            bandwidth_hz: Signal bandwidth in Hz.

        Returns:
            Theoretical capacity in bits per second.
        """
        # C/N [dB] = C/N0 [dB-Hz] - 10·log10(B)
        cn_db = calculate_carrier_to_noise_ratio(cn0_dbhz, bandwidth_hz)
        snr_linear = db_to_linear(cn_db)
        return bandwidth_hz * math.log2(1.0 + max(0.0, snr_linear))


class ModCodCapacityStrategy:
    r"""DVB-S2X MODCOD-based capacity.

    Selects the best MODCOD that fits the available
    :math:`C_{sat}/(N_0 \cdot R_s)` and returns the corresponding capacity.
    """

    def __init__(
        self,
        rolloff_factor: float = 0.25,
        implementation_margin_db: float = 0.0,
        use_linear_es_n0: bool = False,
    ):
        if (
            isinstance(rolloff_factor, bool)
            or not isinstance(rolloff_factor, (int, float))
            or not math.isfinite(float(rolloff_factor))
            or not (0.0 <= float(rolloff_factor) <= 1.0)
        ):
            raise ValueError(
                f"rolloff_factor must be finite and in [0, 1], got {rolloff_factor!r}"
            )
        if (
            isinstance(implementation_margin_db, bool)
            or not isinstance(implementation_margin_db, (int, float))
            or not math.isfinite(float(implementation_margin_db))
            or float(implementation_margin_db) < 0.0
        ):
            raise ValueError(
                "implementation_margin_db must be finite and non-negative, "
                f"got {implementation_margin_db!r}"
            )
        self.rolloff_factor = float(rolloff_factor)
        self.implementation_margin_db = float(implementation_margin_db)
        self.use_linear_es_n0 = bool(use_linear_es_n0)

    def compute_capacity(self, cn0_dbhz: float, bandwidth_hz: float) -> float:
        """Compute MODCOD-based capacity in bps.

        Args:
            cn0_dbhz: Carrier-to-noise power spectral density in dB-Hz.
            bandwidth_hz: Signal bandwidth in Hz.

        Returns:
            Capacity in bits per second.  Raises :exc:`RuntimeError` when no
            MODCOD can close the link.
        """
        symbol_rate_hz = bandwidth_hz / (1.0 + self.rolloff_factor)
        metric_db = (
            cn0_dbhz - linear_to_db(symbol_rate_hz) - self.implementation_margin_db
        )

        if self.use_linear_es_n0:
            best_modcod = ModCod.best_for_es_n0(metric_db)
        else:
            best_modcod = ModCod.best_for_csat_n0_rs(metric_db)
        if best_modcod is None:
            raise RuntimeError(f"No suitable ModCod for metric {metric_db:.2f} dB")

        return calculate_link_capacity(
            bandwidth_hz=bandwidth_hz,
            rolloff_factor=self.rolloff_factor,
            bits_per_symbol=best_modcod.spectral_efficiency,
        )


class NrMcsCapacityStrategy:
    """5G NR / 5G NTN MCS-based capacity (3GPP TS 38.214).

    Computes per-channel SNR ``C/N = C/N0 - 10*log10(B)`` minus any
    implementation margin, selects the highest-spectral-efficiency MCS from the
    chosen 3GPP TS 38.214 table (``"64qam"``, ``"256qam"``, or ``"64qam_dfts"``),
    and scales capacity by the OFDM usable-resource factor ``(1 - overhead)``.

    Args:
        table: 5G NR MCS table name (``"64qam"``, ``"256qam"``, or
            ``"64qam_dfts"``).
        overhead: Fractional OFDM control/guard/DMRS overhead in ``[0, 1)``.
            Per 3GPP TS 38.306, typical values are ``0.14`` (FR1 DL), ``0.08``
            (FR1 UL), ``0.18`` (FR2/Ka DL), and ``0.10`` (FR2/Ka UL).
        implementation_margin_db: Implementation/back-off margin in dB (>= 0)
            subtracted from SNR before MCS selection.
    """

    def __init__(
        self,
        table: str = "64qam",
        overhead: float = 0.14,
        implementation_margin_db: float = 0.0,
    ):
        # Validate table name eagerly
        NrMcs.get_table(table)
        if (
            isinstance(overhead, bool)
            or not isinstance(overhead, (int, float))
            or not math.isfinite(float(overhead))
            or not (0.0 <= float(overhead) < 1.0)
        ):
            raise ValueError(f"overhead must be finite and in [0, 1), got {overhead!r}")
        if (
            isinstance(implementation_margin_db, bool)
            or not isinstance(implementation_margin_db, (int, float))
            or not math.isfinite(float(implementation_margin_db))
            or float(implementation_margin_db) < 0.0
        ):
            raise ValueError(
                "implementation_margin_db must be finite and non-negative, "
                f"got {implementation_margin_db!r}"
            )
        self.table = table.lower()
        self.overhead = float(overhead)
        self.implementation_margin_db = float(implementation_margin_db)

    def compute_capacity(self, cn0_dbhz: float, bandwidth_hz: float) -> float:
        """Compute 5G NR MCS-based capacity in bps.

        Raises:
            RuntimeError: When no MCS in the selected table can close the link.
        """
        cn_db = calculate_carrier_to_noise_ratio(cn0_dbhz, bandwidth_hz)
        effective_snr_db = cn_db - self.implementation_margin_db

        best_mcs = NrMcs.best_for_snr(effective_snr_db, table=self.table)
        if best_mcs is None:
            raise RuntimeError(
                f"No suitable 5G NR MCS in table {self.table!r} "
                f"for SNR {effective_snr_db:.2f} dB"
            )

        effective_bandwidth_hz = bandwidth_hz * (1.0 - self.overhead)
        return effective_bandwidth_hz * best_mcs.spectral_efficiency
