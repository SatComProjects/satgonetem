"""Tests for satgonetem.link_budget.propagation."""

import pytest

from satgonetem.link_budget.propagation import (
    calculate_atmospheric_attenuation_dB,
    calculate_free_space_loss_db,
)


class TestCalculateFreeSpaceLossDb:
    def test_increases_with_distance(self):
        fsl_100 = calculate_free_space_loss_db(14.0, 100.0)
        fsl_200 = calculate_free_space_loss_db(14.0, 200.0)
        assert fsl_200 > fsl_100

    def test_increases_with_frequency(self):
        fsl_low = calculate_free_space_loss_db(10.0, 1000.0)
        fsl_high = calculate_free_space_loss_db(20.0, 1000.0)
        assert fsl_high > fsl_low

    def test_known_value(self):
        # FSPL at 1 GHz, 1 km should be ~92.45 dB
        fsl = calculate_free_space_loss_db(1.0, 1.0)
        assert fsl == pytest.approx(92.45, abs=0.1)


class TestCalculateAtmosphericAttenuationDb:
    def test_input_validation_unavailability(self):
        with pytest.raises(ValueError, match="Unavailability"):
            calculate_atmospheric_attenuation_dB(
                lat_GS=0.0,
                lon_GS=0.0,
                frequency_ghz=14.0,
                elevation_angle=45.0,
                unavailability=-1.0,
                antenna_diameter=2.0,
            )

    def test_input_validation_elevation(self):
        with pytest.raises(ValueError, match="Elevation angle"):
            calculate_atmospheric_attenuation_dB(
                lat_GS=0.0,
                lon_GS=0.0,
                frequency_ghz=14.0,
                elevation_angle=95.0,
                unavailability=0.1,
                antenna_diameter=2.0,
            )

    def test_input_validation_zero_elevation_rejected(self):
        with pytest.raises(ValueError, match="Elevation angle"):
            calculate_atmospheric_attenuation_dB(
                lat_GS=0.0,
                lon_GS=0.0,
                frequency_ghz=14.0,
                elevation_angle=0.0,
                unavailability=0.1,
                antenna_diameter=2.0,
            )

    def test_input_validation_zero_unavailability_rejected(self):
        with pytest.raises(ValueError, match="Unavailability"):
            calculate_atmospheric_attenuation_dB(
                lat_GS=0.0,
                lon_GS=0.0,
                frequency_ghz=14.0,
                elevation_angle=30.0,
                unavailability=0.0,
                antenna_diameter=2.0,
            )

    def test_input_validation_frequency(self):
        with pytest.raises(ValueError, match="Frequency"):
            calculate_atmospheric_attenuation_dB(
                lat_GS=0.0,
                lon_GS=0.0,
                frequency_ghz=2000.0,
                elevation_angle=45.0,
                unavailability=0.1,
                antenna_diameter=2.0,
            )

    def test_returns_tuple_when_itur_available(self):
        pytest.importorskip("itur")
        result = calculate_atmospheric_attenuation_dB(
            lat_GS=43.6,
            lon_GS=1.44,
            frequency_ghz=19.0,
            elevation_angle=30.0,
            unavailability=0.1,
            antenna_diameter=1.2,
        )
        assert isinstance(result, tuple)
        assert len(result) == 5
        total, gaseous, cloud, rain, scintillation = result
        assert total >= 0.0
        assert isinstance(total, float)

    def test_quantized_cache_avoids_redundant_itur_calls(self):
        pytest.importorskip("itur")
        from unittest.mock import patch

        from satgonetem.link_budget.propagation import (
            clear_atmospheric_attenuation_cache,
        )

        clear_atmospheric_attenuation_cache()
        with patch(
            "itur.atmospheric_attenuation_slant_path",
            wraps=__import__("itur").atmospheric_attenuation_slant_path,
        ) as spy:
            first = calculate_atmospheric_attenuation_dB(
                lat_GS=43.601,
                lon_GS=1.441,
                frequency_ghz=19.0,
                elevation_angle=30.01,
                unavailability=0.1,
                antenna_diameter=1.2,
            )
            second = calculate_atmospheric_attenuation_dB(
                lat_GS=43.602,
                lon_GS=1.442,
                frequency_ghz=19.0,
                elevation_angle=30.02,
                unavailability=0.1,
                antenna_diameter=1.2,
            )

        assert first == second
        assert spy.call_count == 1


class TestPluggablePropagationModels:
    def test_dynamic_rain_fade_is_deterministic_and_elevation_sensitive(self):
        from satgonetem.link_budget.propagation import DynamicRainFadeModel

        m1 = DynamicRainFadeModel(seed=7)
        m2 = DynamicRainFadeModel(seed=7)
        a_high_1 = m1.compute_attenuation_db(
            lat_gs=43.6,
            lon_gs=1.44,
            frequency_ghz=19.0,
            elevation_angle=60.0,
            unavailability=0.1,
            antenna_diameter=1.2,
            time_step=5,
        )
        a_high_2 = m2.compute_attenuation_db(
            lat_gs=43.6,
            lon_gs=1.44,
            frequency_ghz=19.0,
            elevation_angle=60.0,
            unavailability=0.1,
            antenna_diameter=1.2,
            time_step=5,
        )
        a_low = m1.compute_attenuation_db(
            lat_gs=43.6,
            lon_gs=1.44,
            frequency_ghz=19.0,
            elevation_angle=15.0,
            unavailability=0.1,
            antenna_diameter=1.2,
            time_step=5,
        )
        assert a_high_1 == pytest.approx(a_high_2)
        assert a_low > a_high_1 > 0.0

    def test_trace_propagation_model_tracks_time_step(self):
        from satgonetem.link_budget.propagation import TracePropagationModel

        model = TracePropagationModel([0.5, 2.5, 8.0])
        kwargs = dict(
            lat_gs=43.6,
            lon_gs=1.44,
            frequency_ghz=19.0,
            elevation_angle=45.0,
            unavailability=0.1,
            antenna_diameter=1.2,
        )
        assert model.compute_attenuation_db(**kwargs, time_step=0) == 0.5
        assert model.compute_attenuation_db(**kwargs, time_step=1) == 2.5
        assert model.compute_attenuation_db(**kwargs, time_step=99) == 8.0
