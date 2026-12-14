"""DVB-S2 and DVB-S2X MODCOD definitions and selection logic.

Spectral efficiency values (bits/symbol), linear AWGN ``Es/N0`` thresholds
(dB), and non-linear hard-limiter ``C_sat/(N0*Rs)`` thresholds (dB) are taken
from:

* **ETSI EN 302 307-1** Table 13 (DVB-S2 base MODCODs, normal FECFRAME,
  pilots off), and
* **ETSI EN 302 307-2 V1.3.1 (2021-07)** Table 20a (DVB-S2X extension MODCODs,
  normal FECFRAME).
"""

from enum import Enum
from typing import Optional


class ModCod(Enum):
    """DVB-S2 / DVB-S2X modulation and coding schemes.

    Each member stores:
      * ``spectral_efficiency`` - bits per symbol
      * ``csat_n0_rs`` - ideal ``C_sat/(N_0 * R_s)`` threshold in dB for a
        non-linear hard-limiter channel (includes HPA output back-off)
      * ``es_n0_db`` - ideal linear AWGN ``E_s/N_0`` threshold in dB
        (for already-backed-off / linear EIRP budgets)
    """

    # --- QPSK (DVB-S2 base + DVB-S2X extensions) ---
    QPSK_2_9 = (0.434841, -2.45, -2.85)
    QPSK_1_4 = (0.490243, -1.95, -2.35)
    QPSK_13_45 = (0.567805, -1.60, -2.03)
    QPSK_1_3 = (0.656448, -0.84, -1.24)
    QPSK_2_5 = (0.789412, 0.10, -0.30)
    QPSK_9_20 = (0.889135, 0.69, 0.22)
    QPSK_1_2 = (0.988858, 1.40, 1.00)
    QPSK_11_20 = (1.088581, 1.97, 1.45)
    QPSK_3_5 = (1.188304, 2.63, 2.23)
    QPSK_2_3 = (1.322253, 3.50, 3.10)
    QPSK_3_4 = (1.487473, 4.43, 4.03)
    QPSK_4_5 = (1.587196, 5.08, 4.68)
    QPSK_5_6 = (1.654663, 5.58, 5.18)
    QPSK_8_9 = (1.766451, 6.60, 6.20)
    QPSK_9_10 = (1.788612, 6.82, 6.42)

    # --- 8APSK / 8PSK (DVB-S2 base + DVB-S2X extensions) ---
    APSK8_5_9_L = (1.647211, 5.95, 4.73)
    APSK8_26_45_L = (1.713601, 6.35, 5.13)
    PSK8_3_5 = (1.779991, 5.95, 5.50)
    PSK8_23_36 = (1.896173, 6.96, 6.12)
    PSK8_2_3 = (1.980636, 7.07, 6.62)
    PSK8_25_36 = (2.062148, 7.93, 7.02)
    PSK8_13_18 = (2.145136, 8.42, 7.49)
    PSK8_3_4 = (2.228124, 8.36, 7.91)
    PSK8_5_6 = (2.478562, 9.80, 9.35)
    PSK8_8_9 = (2.646012, 11.14, 10.69)
    PSK8_9_10 = (2.679207, 11.43, 10.98)

    # --- 16APSK (DVB-S2 base + DVB-S2X extensions) ---
    APSK16_1_2_L = (1.972253, 8.40, 5.97)
    APSK16_8_15_L = (2.104850, 9.00, 6.55)
    APSK16_5_9_L = (2.193247, 9.35, 6.84)
    APSK16_26_45 = (2.281645, 9.17, 7.51)
    APSK16_3_5 = (2.370043, 9.38, 7.80)
    APSK16_3_5_L = (2.370043, 9.94, 7.41)
    APSK16_28_45 = (2.458441, 9.76, 8.10)
    APSK16_23_36 = (2.524739, 10.04, 8.38)
    APSK16_2_3_L = (2.635236, 11.06, 8.43)
    APSK16_2_3 = (2.637201, 10.57, 8.97)
    APSK16_25_36 = (2.745734, 11.04, 9.27)
    APSK16_13_18 = (2.856231, 11.52, 9.71)
    APSK16_3_4 = (2.966728, 11.81, 10.21)
    APSK16_7_9 = (3.077225, 12.50, 10.65)
    APSK16_4_5 = (3.165623, 12.63, 11.03)
    APSK16_5_6 = (3.300184, 13.21, 11.61)
    APSK16_77_90 = (3.386618, 14.00, 11.99)
    APSK16_8_9 = (3.523143, 14.49, 12.89)
    APSK16_9_10 = (3.567342, 14.73, 13.13)

    # --- 32APSK (DVB-S2 base + DVB-S2X extensions) ---
    APSK32_2_3_L = (3.291954, 13.81, 11.10)
    APSK32_32_45 = (3.510192, 14.50, 11.75)
    APSK32_11_15 = (3.620536, 14.91, 12.17)
    APSK32_3_4 = (3.703295, 15.23, 12.73)
    APSK32_7_9 = (3.841226, 15.84, 13.05)
    APSK32_4_5 = (3.951571, 16.14, 13.64)
    APSK32_5_6 = (4.119540, 16.78, 14.28)
    APSK32_8_9 = (4.397854, 18.19, 15.69)
    APSK32_9_10 = (4.453027, 18.55, 16.05)

    # --- 64APSK (DVB-S2X) ---
    APSK64_32_45_L = (4.206428, 17.70, 13.98)
    APSK64_11_15 = (4.338659, 17.97, 14.81)
    APSK64_7_9 = (4.603122, 19.10, 15.47)
    APSK64_4_5 = (4.735354, 19.54, 15.87)
    APSK64_5_6 = (4.936639, 20.44, 16.55)

    # --- 128APSK (DVB-S2X) ---
    APSK128_3_4 = (5.163248, 21.43, 17.73)
    APSK128_7_9 = (5.355556, 22.21, 18.53)

    # --- 256APSK (DVB-S2X) ---
    APSK256_29_45_L = (5.065690, 21.60, 16.98)
    APSK256_2_3_L = (5.241514, 21.89, 17.24)
    APSK256_31_45_L = (5.417338, 22.90, 18.10)
    APSK256_32_45 = (5.593162, 22.91, 18.59)
    APSK256_11_15_L = (5.768987, 23.80, 18.84)
    APSK256_3_4 = (5.900855, 24.02, 19.57)

    def __init__(
        self,
        spectral_efficiency: float,
        csat_n0_rs: float,
        es_n0_db: float,
    ):
        self.spectral_efficiency = spectral_efficiency
        self.csat_n0_rs = csat_n0_rs
        self.es_n0_db = es_n0_db

    @classmethod
    def list_modcods(cls) -> list["ModCod"]:
        """Return a list of all defined MODCODs."""
        return list(cls)

    @classmethod
    def best_for_csat_n0_rs(cls, available_csat_n0_rs: float) -> Optional["ModCod"]:
        r"""Select the highest-spectral-efficiency MODCOD that fits the link
        under the non-linear :math:`C_{sat}/(N_0 \cdot R_s)` threshold.

        Args:
            available_csat_n0_rs: Available :math:`C_{sat}/(N_0 \cdot R_s)` in dB.

        Returns:
            The best qualifying :class:`ModCod`, or *None* if none qualify.
        """
        eligible = [m for m in cls if m.csat_n0_rs <= available_csat_n0_rs]
        if not eligible:
            return None
        return max(eligible, key=lambda m: m.spectral_efficiency)

    @classmethod
    def best_for_es_n0(cls, available_es_n0_db: float) -> Optional["ModCod"]:
        r"""Select the highest-spectral-efficiency MODCOD that fits the link
        under the linear AWGN :math:`E_s/N_0` threshold.

        Args:
            available_es_n0_db: Available :math:`E_s/N_0` in dB.

        Returns:
            The best qualifying :class:`ModCod`, or *None* if none qualify.
        """
        eligible = [m for m in cls if m.es_n0_db <= available_es_n0_db]
        if not eligible:
            return None
        return max(eligible, key=lambda m: m.spectral_efficiency)
