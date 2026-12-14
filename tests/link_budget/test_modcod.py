"""Tests for satgonetem.link_budget.modcod."""

from satgonetem.link_budget.modcod import ModCod


class TestModCodEnum:
    def test_all_members_have_spectral_efficiency(self):
        for mc in ModCod:
            assert isinstance(mc.spectral_efficiency, float)
            assert mc.spectral_efficiency > 0.0

    def test_all_members_have_csat_n0_rs(self):
        for mc in ModCod:
            assert isinstance(mc.csat_n0_rs, float)

    def test_all_members_have_es_n0_db(self):
        for mc in ModCod:
            assert isinstance(mc.es_n0_db, float)
            assert mc.es_n0_db <= mc.csat_n0_rs

    def test_list_modcods(self):
        modcods = ModCod.list_modcods()
        assert len(modcods) == len(ModCod)
        assert all(isinstance(m, ModCod) for m in modcods)


class TestBestForCsatN0Rs:
    def test_very_low_metric_returns_none(self):
        assert ModCod.best_for_csat_n0_rs(-100.0) is None

    def test_high_metric_returns_highest_efficiency(self):
        best = ModCod.best_for_csat_n0_rs(100.0)
        assert best is not None
        assert best == max(ModCod, key=lambda m: m.spectral_efficiency)

    def test_selects_appropriate_modcod(self):
        # With DVB-S2 base MODCODs present, 5.0 dB selects QPSK 3/4 (4.43 dB),
        # closing the former 2-6 dB gap that got stuck at QPSK 11/20.
        best = ModCod.best_for_csat_n0_rs(5.0)
        assert best is not None
        assert best == ModCod.QPSK_3_4

    def test_exact_threshold(self):
        # Exactly at a threshold should still qualify
        target = ModCod.APSK16_26_45
        best = ModCod.best_for_csat_n0_rs(target.csat_n0_rs)
        assert best is not None
        assert best.spectral_efficiency >= target.spectral_efficiency


class TestBestForEsN0:
    def test_very_low_es_n0_returns_none(self):
        assert ModCod.best_for_es_n0(-100.0) is None

    def test_selects_dvb_s2_modcod_in_mid_snr_region(self):
        best = ModCod.best_for_es_n0(4.1)
        assert best is not None
        assert best == ModCod.QPSK_3_4

    def test_linear_es_n0_achieves_higher_or_equal_modcod_than_csat(self):
        # For the same numeric dB value, linear AWGN Es/N0 has no baked-in OBO
        best_lin = ModCod.best_for_es_n0(12.0)
        best_nl = ModCod.best_for_csat_n0_rs(12.0)
        assert best_lin is not None and best_nl is not None
        assert best_lin.spectral_efficiency >= best_nl.spectral_efficiency
