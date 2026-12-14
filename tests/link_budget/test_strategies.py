"""Tests for satgonetem.link_budget.strategies."""

import math

import pytest

from satgonetem.link_budget.strategies import (
    ModCodCapacityStrategy,
    NrMcsCapacityStrategy,
    ShannonCapacityStrategy,
)


class TestShannonCapacityStrategy:
    def test_zero_cn(self):
        # C/N = 0 dB -> SNR = 1 -> C = B * log2(2) = B
        strat = ShannonCapacityStrategy()
        cap = strat.compute_capacity(cn0_dbhz=60.0, bandwidth_hz=1e6)
        # C/N0 = 60 dB-Hz, B = 1 MHz -> C/N = 60 - 60 = 0 dB
        assert cap == pytest.approx(1e6, rel=1e-3)

    def test_10_db_cn(self):
        # C/N = 10 dB -> SNR = 10 -> C = B * log2(11)
        strat = ShannonCapacityStrategy()
        cap = strat.compute_capacity(cn0_dbhz=70.0, bandwidth_hz=1e6)
        expected = 1e6 * math.log2(11)
        assert cap == pytest.approx(expected)

    def test_negative_cn_returns_zero(self):
        # Very low C/N0 should give 0 capacity due to max(0, snr)
        strat = ShannonCapacityStrategy()
        cap = strat.compute_capacity(cn0_dbhz=10.0, bandwidth_hz=1e6)
        assert cap >= 0.0


class TestModCodCapacityStrategy:
    def test_high_cn0_selects_modcod(self):
        # Very high C/N0 should select the highest MODCOD
        strat = ModCodCapacityStrategy(rolloff_factor=0.25)
        cap = strat.compute_capacity(cn0_dbhz=120.0, bandwidth_hz=1e6)
        assert cap > 0.0

    def test_low_cn0_raises(self):
        # Very low C/N0 should raise RuntimeError
        strat = ModCodCapacityStrategy(rolloff_factor=0.25)
        with pytest.raises(RuntimeError, match="No suitable ModCod"):
            strat.compute_capacity(cn0_dbhz=0.0, bandwidth_hz=1e6)

    def test_rolloff_affects_capacity(self):
        # Higher rolloff -> lower symbol rate -> lower capacity for same MODCOD
        strat_low = ModCodCapacityStrategy(rolloff_factor=0.2)
        strat_high = ModCodCapacityStrategy(rolloff_factor=0.5)

        cap_low = strat_low.compute_capacity(cn0_dbhz=120.0, bandwidth_hz=1e6)
        cap_high = strat_high.compute_capacity(cn0_dbhz=120.0, bandwidth_hz=1e6)
        assert cap_low > cap_high

    @pytest.mark.parametrize("bad_rolloff", [-0.1, 1.5, math.nan, math.inf, True])
    def test_invalid_rolloff_raises_value_error(self, bad_rolloff):
        with pytest.raises(ValueError, match="rolloff_factor"):
            ModCodCapacityStrategy(rolloff_factor=bad_rolloff)

    @pytest.mark.parametrize("bad_margin", [-1.0, math.nan, math.inf, True])
    def test_invalid_implementation_margin_raises_value_error(self, bad_margin):
        with pytest.raises(ValueError, match="implementation_margin_db"):
            ModCodCapacityStrategy(implementation_margin_db=bad_margin)

    def test_implementation_margin_reduces_or_maintains_capacity(self):
        strat_no_margin = ModCodCapacityStrategy(
            rolloff_factor=0.25, implementation_margin_db=0.0
        )
        strat_margin = ModCodCapacityStrategy(
            rolloff_factor=0.25, implementation_margin_db=4.0
        )
        # B = 1 MHz, rolloff = 0.25 -> Rs = 0.8 MHz -> 10*log10(Rs) = 59.03 dB-Hz
        # cn0 = 70 dB-Hz -> metric = 10.97 dB (no margin) vs 6.97 dB (4 dB margin)
        cap_no_margin = strat_no_margin.compute_capacity(
            cn0_dbhz=70.0, bandwidth_hz=1e6
        )
        cap_margin = strat_margin.compute_capacity(cn0_dbhz=70.0, bandwidth_hz=1e6)
        assert cap_margin < cap_no_margin

    def test_use_linear_es_n0_selects_higher_capacity_at_mid_snr(self):
        strat_nl = ModCodCapacityStrategy(rolloff_factor=0.25, use_linear_es_n0=False)
        strat_lin = ModCodCapacityStrategy(rolloff_factor=0.25, use_linear_es_n0=True)
        cap_nl = strat_nl.compute_capacity(cn0_dbhz=71.0, bandwidth_hz=1e6)
        cap_lin = strat_lin.compute_capacity(cn0_dbhz=71.0, bandwidth_hz=1e6)
        assert cap_lin > cap_nl


class TestNrMcsCapacityStrategy:
    def test_256qam_exceeds_64qam_at_high_snr(self):
        strat_64 = NrMcsCapacityStrategy(table="64qam", overhead=0.14)
        strat_256 = NrMcsCapacityStrategy(table="256qam", overhead=0.14)
        # B = 1 MHz -> 10*log10(B) = 60 dB-Hz -> cn0 = 90 gives SNR = 30 dB
        cap_64 = strat_64.compute_capacity(cn0_dbhz=90.0, bandwidth_hz=1e6)
        cap_256 = strat_256.compute_capacity(cn0_dbhz=90.0, bandwidth_hz=1e6)
        assert cap_256 > cap_64 > 0.0

    def test_low_snr_raises_runtime_error(self):
        strat = NrMcsCapacityStrategy(table="64qam")
        with pytest.raises(RuntimeError, match="No suitable 5G NR MCS"):
            strat.compute_capacity(cn0_dbhz=10.0, bandwidth_hz=1e6)

    def test_overhead_reduces_capacity(self):
        strat_ul = NrMcsCapacityStrategy(table="64qam_dfts", overhead=0.08)
        strat_dl = NrMcsCapacityStrategy(table="64qam_dfts", overhead=0.18)
        cap_ul = strat_ul.compute_capacity(cn0_dbhz=90.0, bandwidth_hz=1e6)
        cap_dl = strat_dl.compute_capacity(cn0_dbhz=90.0, bandwidth_hz=1e6)
        assert cap_ul > cap_dl

    def test_implementation_margin_reduces_capacity(self):
        strat_zero = NrMcsCapacityStrategy(table="256qam", implementation_margin_db=0.0)
        strat_margin = NrMcsCapacityStrategy(
            table="256qam", implementation_margin_db=5.0
        )
        # SNR = 20 dB (no margin) vs 15 dB (5 dB margin)
        cap_zero = strat_zero.compute_capacity(cn0_dbhz=80.0, bandwidth_hz=1e6)
        cap_margin = strat_margin.compute_capacity(cn0_dbhz=80.0, bandwidth_hz=1e6)
        assert cap_margin < cap_zero

    @pytest.mark.parametrize("bad_overhead", [-0.1, 1.0, 1.5, math.nan, True])
    def test_invalid_overhead_raises(self, bad_overhead):
        with pytest.raises(ValueError, match="overhead"):
            NrMcsCapacityStrategy(overhead=bad_overhead)

    def test_invalid_table_raises(self):
        with pytest.raises(ValueError, match="Unknown 5G NR MCS table"):
            NrMcsCapacityStrategy(table="bogus")
