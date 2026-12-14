"""Tests for satgonetem.link_budget.doppler."""

import pytest

from satgonetem.link_budget.doppler import (
    calculate_doppler_shift_hz,
    calculate_ofdm_ici_penalty_db,
)


class TestCalculateDopplerShiftHz:
    def test_approaching_satellite_gives_positive_shift(self):
        # Approaching at 6000 m/s at 20 GHz -> +400.28 kHz
        fd = calculate_doppler_shift_hz(-6000.0, 20.0)
        assert fd == pytest.approx(400_276.9, rel=1e-3)

    def test_zero_velocity_gives_zero_shift(self):
        assert calculate_doppler_shift_hz(0.0, 19.0) == 0.0

    def test_invalid_frequency_raises(self):
        with pytest.raises(ValueError, match="frequency_ghz"):
            calculate_doppler_shift_hz(1000.0, 0.0)


class TestCalculateOfdmIciPenaltyDb:
    def test_zero_offset_gives_zero_penalty(self):
        assert calculate_ofdm_ici_penalty_db(0.0, 30_000.0, 15.0) == 0.0

    def test_larger_offset_gives_larger_penalty(self):
        p_small = calculate_ofdm_ici_penalty_db(300.0, 30_000.0, 20.0)
        p_large = calculate_ofdm_ici_penalty_db(3000.0, 30_000.0, 20.0)
        assert p_large > p_small > 0.0

    def test_wider_subcarrier_spacing_reduces_penalty(self):
        p_15k = calculate_ofdm_ici_penalty_db(1500.0, 15_000.0, 15.0)
        p_60k = calculate_ofdm_ici_penalty_db(1500.0, 60_000.0, 15.0)
        assert p_60k < p_15k
