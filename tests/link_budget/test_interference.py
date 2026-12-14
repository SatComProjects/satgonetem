"""Tests for satgonetem.link_budget.interference."""

import pytest

from satgonetem.link_budget.antenna import Antenna
from satgonetem.link_budget.interference import (
    InterfererSource,
    calculate_cochannel_ci_db,
    compute_constellation_ci_db,
    itur_s465_off_axis_gain_dbi,
)
from satgonetem.link_budget.receiver import combine_cn0_and_ci, combine_cn_and_ci


class TestIturS465OffAxisGain:
    def test_boresight_returns_max_gain(self):
        assert itur_s465_off_axis_gain_dbi(0.0, 42.0, 1.2, 19.0) == 42.0

    def test_gain_decreases_with_off_axis_angle(self):
        g_0 = itur_s465_off_axis_gain_dbi(0.0, 42.0, 1.2, 19.0)
        g_2 = itur_s465_off_axis_gain_dbi(2.0, 42.0, 1.2, 19.0)
        g_10 = itur_s465_off_axis_gain_dbi(10.0, 42.0, 1.2, 19.0)
        g_50 = itur_s465_off_axis_gain_dbi(50.0, 42.0, 1.2, 19.0)
        assert g_0 > g_2 > g_10 > g_50
        assert g_50 == pytest.approx(-10.0)

    def test_negative_angle_raises(self):
        with pytest.raises(ValueError, match="off_axis_angle_deg"):
            itur_s465_off_axis_gain_dbi(-1.0, 40.0, 1.2, 19.0)


class TestCalculateCochannelCiDb:
    def test_empty_interferers_returns_none(self):
        assert calculate_cochannel_ci_db(-100.0, []) is None

    def test_two_equal_interferers_reduce_ci_by_3_db(self):
        ci_one = calculate_cochannel_ci_db(-100.0, [-120.0])
        ci_two = calculate_cochannel_ci_db(-100.0, [-120.0, -120.0])
        assert ci_one == pytest.approx(20.0)
        assert ci_two == pytest.approx(16.9897, abs=1e-3)


class TestComputeConstellationCiDb:
    def test_far_off_axis_interferer_gives_high_ci(self):
        tx_ant = Antenna(diameter=0.5, efficiency=0.6, sspa_output_power_db=10.0)
        rx_ant = Antenna(diameter=1.2, efficiency=0.6)
        ci_db = compute_constellation_ci_db(
            rx_position=(45.0, 2.0, 0.0),
            tx_position=(45.0, 2.0, 550.0),
            tx_antenna=tx_ant,
            rx_antenna=rx_ant,
            frequency_ghz=19.0,
            desired_extra_losses_db=1.0,
            interferers=[
                InterfererSource(
                    position=(45.0, 12.0, 550.0),
                    antenna=tx_ant,
                    extra_losses_db=1.0,
                )
            ],
        )
        assert ci_db is not None
        assert ci_db > 30.0


class TestCombineCnAndCi:
    def test_none_ci_returns_cn_unchanged(self):
        assert combine_cn_and_ci(15.0, None) == 15.0
        assert combine_cn0_and_ci(90.0, 1e6, None) == 90.0

    def test_equal_cn_and_ci_drops_sinr_by_3_db(self):
        assert combine_cn_and_ci(10.0, 10.0) == pytest.approx(6.9897, abs=1e-3)
