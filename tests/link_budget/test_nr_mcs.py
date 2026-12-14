"""Tests for satgonetem.link_budget.nr_mcs (3GPP TS 38.214 5G NR MCS tables)."""

import math

import pytest

from satgonetem.link_budget.nr_mcs import NrMcs, NrMcsEntry


class TestNrMcsTables:
    @pytest.mark.parametrize("table", ["64qam", "256qam", "64qam_dfts"])
    def test_table_entries_are_valid_and_above_shannon_limit(self, table: str):
        entries = NrMcs.get_table(table)
        assert len(entries) >= 28
        for entry in entries:
            assert isinstance(entry, NrMcsEntry)
            assert entry.spectral_efficiency > 0.0
            assert entry.modulation_order in (1, 2, 4, 6, 8)
            assert entry.code_rate_x1024 > 0.0
            shannon_snr_db = 10.0 * math.log10(2.0**entry.spectral_efficiency - 1.0)
            # Real LDPC MCS thresholds must sit strictly above the Shannon limit
            assert entry.snr_threshold_db > shannon_snr_db

    def test_256qam_reaches_higher_peak_efficiency_than_64qam(self):
        peak_64 = max(e.spectral_efficiency for e in NrMcs.get_table("64qam"))
        peak_256 = max(e.spectral_efficiency for e in NrMcs.get_table("256qam"))
        assert peak_256 > peak_64
        assert peak_256 == pytest.approx(7.4063, abs=1e-3)
        assert peak_64 == pytest.approx(5.5547, abs=1e-3)

    def test_dfts_ul_includes_pi2_bpsk(self):
        entries = NrMcs.get_table("64qam_dfts")
        assert entries[0].modulation == "pi/2-BPSK"
        assert entries[0].modulation_order == 1

    def test_unknown_table_raises_value_error(self):
        with pytest.raises(ValueError, match="Unknown 5G NR MCS table"):
            NrMcs.get_table("1024qam")


class TestNrMcsSelection:
    def test_very_low_snr_returns_none(self):
        assert NrMcs.best_for_snr(-50.0, table="64qam") is None
        assert NrMcs.best_for_snr(-50.0, table="256qam") is None
        assert NrMcs.best_for_snr(-50.0, table="64qam_dfts") is None

    def test_high_snr_selects_highest_entry(self):
        best_64 = NrMcs.best_for_snr(40.0, table="64qam")
        best_256 = NrMcs.best_for_snr(40.0, table="256qam")
        assert best_64 is not None and best_64.modulation == "64QAM"
        assert best_256 is not None and best_256.modulation == "256QAM"
        assert best_256.spectral_efficiency > best_64.spectral_efficiency

    def test_monotonic_efficiency_with_snr(self):
        prev_se = 0.0
        for snr_db in (-5.0, 0.0, 5.0, 10.0, 15.0, 20.0, 26.0):
            mcs = NrMcs.best_for_snr(snr_db, table="256qam")
            assert mcs is not None
            assert mcs.spectral_efficiency >= prev_se
            prev_se = mcs.spectral_efficiency
