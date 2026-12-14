"""5G NR / 5G NTN Modulation and Coding Scheme (MCS) tables and selection.

Implements the standardized 3GPP TS 38.214 MCS tables used in 5G NR and
3GPP Release 17+ Non-Terrestrial Networks (NTN):

* ``"64qam"`` — **3GPP TS 38.214 Table 5.1.3.1-1** (DL and CP-OFDM UL,
  QPSK to 64QAM, 29 indices).
* ``"256qam"`` — **3GPP TS 38.214 Table 5.1.3.1-2** (DL and CP-OFDM UL,
  QPSK to 256QAM, 28 indices).
* ``"64qam_dfts"`` — **3GPP TS 38.214 Table 6.1.4.1-1** (DFT-s-OFDM UL with
  transform precoding, ``pi/2-BPSK`` to 64QAM, 28 indices).

AWGN SNR thresholds (dB) correspond to calibrated 10% BLER LDPC link-level
operating points (typically 1.1–2.7 dB above the AWGN Shannon limit).
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class NrMcsEntry:
    """Single row of a 3GPP TS 38.214 5G NR MCS table."""

    index: int
    """MCS index (I_MCS)."""

    modulation: str
    """Modulation scheme name (e.g. 'pi/2-BPSK', 'QPSK', '16QAM', '64QAM', '256QAM')."""

    modulation_order: int
    """Bits per modulation symbol Q_m (1, 2, 4, 6, or 8)."""

    code_rate_x1024: float
    """Target code rate multiplied by 1024 (per 3GPP TS 38.214)."""

    spectral_efficiency: float
    """Spectral efficiency in bits per resource element (Q_m * R)."""

    snr_threshold_db: float
    """Required AWGN SNR in dB (10% BLER LDPC operating point)."""


# 3GPP TS 38.214 Table 5.1.3.1-1: 64QAM MCS table (DL and CP-OFDM UL)
_TABLE_64QAM: tuple[NrMcsEntry, ...] = (
    NrMcsEntry(0, "QPSK", 2, 120.0, 0.2344, -6.0),
    NrMcsEntry(1, "QPSK", 2, 157.0, 0.3066, -4.8),
    NrMcsEntry(2, "QPSK", 2, 193.0, 0.3770, -3.8),
    NrMcsEntry(3, "QPSK", 2, 251.0, 0.4902, -2.5),
    NrMcsEntry(4, "QPSK", 2, 308.0, 0.6016, -1.4),
    NrMcsEntry(5, "QPSK", 2, 379.0, 0.7402, -0.3),
    NrMcsEntry(6, "QPSK", 2, 449.0, 0.8770, 0.7),
    NrMcsEntry(7, "QPSK", 2, 526.0, 1.0273, 1.6),
    NrMcsEntry(8, "QPSK", 2, 602.0, 1.1758, 2.5),
    NrMcsEntry(9, "QPSK", 2, 679.0, 1.3262, 3.3),
    NrMcsEntry(10, "16QAM", 4, 340.0, 1.3281, 3.6),
    NrMcsEntry(11, "16QAM", 4, 378.0, 1.4766, 4.3),
    NrMcsEntry(12, "16QAM", 4, 434.0, 1.6953, 5.2),
    NrMcsEntry(13, "16QAM", 4, 490.0, 1.9141, 6.1),
    NrMcsEntry(14, "16QAM", 4, 553.0, 2.1602, 7.1),
    NrMcsEntry(15, "16QAM", 4, 616.0, 2.4063, 8.0),
    NrMcsEntry(16, "16QAM", 4, 658.0, 2.5703, 8.6),
    NrMcsEntry(17, "64QAM", 6, 438.0, 2.5664, 9.0),
    NrMcsEntry(18, "64QAM", 6, 466.0, 2.7305, 9.5),
    NrMcsEntry(19, "64QAM", 6, 517.0, 3.0293, 10.6),
    NrMcsEntry(20, "64QAM", 6, 567.0, 3.3223, 11.6),
    NrMcsEntry(21, "64QAM", 6, 616.0, 3.6094, 12.6),
    NrMcsEntry(22, "64QAM", 6, 666.0, 3.9023, 13.6),
    NrMcsEntry(23, "64QAM", 6, 719.0, 4.2129, 14.6),
    NrMcsEntry(24, "64QAM", 6, 772.0, 4.5234, 15.6),
    NrMcsEntry(25, "64QAM", 6, 822.0, 4.8164, 16.5),
    NrMcsEntry(26, "64QAM", 6, 873.0, 5.1152, 17.5),
    NrMcsEntry(27, "64QAM", 6, 910.0, 5.3320, 18.2),
    NrMcsEntry(28, "64QAM", 6, 948.0, 5.5547, 18.9),
)

# 3GPP TS 38.214 Table 5.1.3.1-2: 256QAM MCS table (DL and CP-OFDM UL)
_TABLE_256QAM: tuple[NrMcsEntry, ...] = (
    NrMcsEntry(0, "QPSK", 2, 120.0, 0.2344, -6.0),
    NrMcsEntry(1, "QPSK", 2, 193.0, 0.3770, -3.8),
    NrMcsEntry(2, "QPSK", 2, 308.0, 0.6016, -1.4),
    NrMcsEntry(3, "QPSK", 2, 449.0, 0.8770, 0.7),
    NrMcsEntry(4, "QPSK", 2, 602.0, 1.1758, 2.5),
    NrMcsEntry(5, "16QAM", 4, 378.0, 1.4766, 4.3),
    NrMcsEntry(6, "16QAM", 4, 434.0, 1.6953, 5.2),
    NrMcsEntry(7, "16QAM", 4, 490.0, 1.9141, 6.1),
    NrMcsEntry(8, "16QAM", 4, 553.0, 2.1602, 7.1),
    NrMcsEntry(9, "16QAM", 4, 616.0, 2.4063, 8.0),
    NrMcsEntry(10, "16QAM", 4, 658.0, 2.5703, 8.6),
    NrMcsEntry(11, "64QAM", 6, 466.0, 2.7305, 9.5),
    NrMcsEntry(12, "64QAM", 6, 517.0, 3.0293, 10.6),
    NrMcsEntry(13, "64QAM", 6, 567.0, 3.3223, 11.6),
    NrMcsEntry(14, "64QAM", 6, 616.0, 3.6094, 12.6),
    NrMcsEntry(15, "64QAM", 6, 666.0, 3.9023, 13.6),
    NrMcsEntry(16, "64QAM", 6, 719.0, 4.2129, 14.6),
    NrMcsEntry(17, "64QAM", 6, 772.0, 4.5234, 15.6),
    NrMcsEntry(18, "64QAM", 6, 822.0, 4.8164, 16.5),
    NrMcsEntry(19, "64QAM", 6, 873.0, 5.1152, 17.5),
    NrMcsEntry(20, "256QAM", 8, 682.5, 5.3320, 18.6),
    NrMcsEntry(21, "256QAM", 8, 711.0, 5.5547, 19.3),
    NrMcsEntry(22, "256QAM", 8, 754.0, 5.8906, 20.4),
    NrMcsEntry(23, "256QAM", 8, 797.0, 6.2266, 21.4),
    NrMcsEntry(24, "256QAM", 8, 841.0, 6.5703, 22.5),
    NrMcsEntry(25, "256QAM", 8, 885.0, 6.9141, 23.5),
    NrMcsEntry(26, "256QAM", 8, 916.5, 7.1602, 24.3),
    NrMcsEntry(27, "256QAM", 8, 948.0, 7.4063, 25.0),
)

# 3GPP TS 38.214 Table 6.1.4.1-1: 64QAM with transform precoding (DFT-s-OFDM UL)
_TABLE_64QAM_DFTS: tuple[NrMcsEntry, ...] = (
    NrMcsEntry(0, "pi/2-BPSK", 1, 240.0, 0.2344, -6.2),
    NrMcsEntry(1, "pi/2-BPSK", 1, 314.0, 0.3066, -5.0),
    *_TABLE_64QAM[2:28],
    NrMcsEntry(27, "64QAM", 6, 948.0, 5.5547, 18.9),
)

_NR_MCS_TABLES: dict[str, tuple[NrMcsEntry, ...]] = {
    "64qam": _TABLE_64QAM,
    "256qam": _TABLE_256QAM,
    "64qam_dfts": _TABLE_64QAM_DFTS,
}


class NrMcs:
    """Registry and selection helper for 3GPP TS 38.214 5G NR MCS tables."""

    @classmethod
    def available_tables(cls) -> tuple[str, ...]:
        """Return all supported 5G NR MCS table names."""
        return tuple(_NR_MCS_TABLES.keys())

    @classmethod
    def get_table(cls, table: str = "64qam") -> tuple[NrMcsEntry, ...]:
        """Return the ordered tuple of :class:`NrMcsEntry` rows for *table*.

        Args:
            table: One of ``"64qam"``, ``"256qam"``, or ``"64qam_dfts"``.

        Raises:
            ValueError: If *table* is not a known 5G NR MCS table name.
        """
        key = table.lower() if isinstance(table, str) else ""
        if key not in _NR_MCS_TABLES:
            valid = ", ".join(sorted(_NR_MCS_TABLES))
            raise ValueError(
                f"Unknown 5G NR MCS table {table!r}; expected one of: {valid}"
            )
        return _NR_MCS_TABLES[key]

    @classmethod
    def best_for_snr(
        cls,
        available_snr_db: float,
        table: str = "64qam",
    ) -> NrMcsEntry | None:
        """Select the highest-spectral-efficiency MCS that closes at *available_snr_db*.

        Args:
            available_snr_db: Effective available SNR in dB.
            table: 5G NR MCS table name (``"64qam"``, ``"256qam"``, or
                ``"64qam_dfts"``).

        Returns:
            The best qualifying :class:`NrMcsEntry`, or ``None`` if none qualify.
        """
        entries = cls.get_table(table)
        eligible = [e for e in entries if e.snr_threshold_db <= available_snr_db]
        if not eligible:
            return None
        return max(eligible, key=lambda e: e.spectral_efficiency)
