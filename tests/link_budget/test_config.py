"""Tests for satgonetem.link_budget.config."""

import pytest

from satgonetem.link_budget.antenna import Antenna
from satgonetem.link_budget.config import AntennaConfig, LinkBudgetConfig
from satgonetem.link_budget.strategies import (
    ModCodCapacityStrategy,
    NrMcsCapacityStrategy,
    ShannonCapacityStrategy,
)


class TestLinkBudgetConfig:
    def test_default_values(self):
        cfg = LinkBudgetConfig()
        assert cfg.downlink_freq_ghz == 19.0
        assert cfg.uplink_freq_ghz == 29.0
        assert cfg.bandwidth_hz_downlink == 500e6
        assert cfg.bandwidth_hz_uplink == 500e6
        assert cfg.rx_tsys_k_downlink == 150.0
        assert cfg.rx_tsys_k_uplink == 550.0
        assert cfg.unavailability_percent == 0.1
        assert cfg.rolloff_factor == 0.25
        assert cfg.pointing_loss_db == 0.0
        assert cfg.implementation_margin_db == 0.0
        assert cfg.include_sky_noise_downlink is True
        assert cfg.use_linear_es_n0 is False
        assert cfg.modcod_scheme == "5g-nr"
        assert cfg.nr_mcs_table_downlink == "64qam"
        assert cfg.nr_mcs_table_uplink == "64qam_dfts"
        assert cfg.nr_overhead_downlink == 0.14
        assert cfg.nr_overhead_uplink == 0.08
        assert cfg.downlink_strategy is None
        assert cfg.uplink_strategy is None
        dl_strat = cfg.build_downlink_strategy()
        ul_strat = cfg.build_uplink_strategy()
        assert isinstance(dl_strat, NrMcsCapacityStrategy)
        assert dl_strat.table == "64qam"
        assert isinstance(ul_strat, NrMcsCapacityStrategy)
        assert ul_strat.table == "64qam_dfts"

    def test_switchable_5g_tables_and_dvb_s2x_scheme(self):
        cfg_256 = LinkBudgetConfig(
            nr_mcs_table_downlink="256qam",
            nr_mcs_table_uplink="256qam",
        )
        dl_256 = cfg_256.build_downlink_strategy()
        ul_256 = cfg_256.build_uplink_strategy()
        assert isinstance(dl_256, NrMcsCapacityStrategy) and dl_256.table == "256qam"
        assert isinstance(ul_256, NrMcsCapacityStrategy) and ul_256.table == "256qam"

        cfg_dvb = LinkBudgetConfig(modcod_scheme="dvb-s2x")
        assert isinstance(cfg_dvb.build_downlink_strategy(), ModCodCapacityStrategy)
        assert isinstance(cfg_dvb.build_uplink_strategy(), ModCodCapacityStrategy)

    def test_custom_values(self):
        ul_strat = ShannonCapacityStrategy()
        cfg = LinkBudgetConfig(
            downlink_freq_ghz=12.0,
            uplink_freq_ghz=14.25,
            bandwidth_hz_downlink=250e6,
            bandwidth_hz_uplink=100e6,
            rx_tsys_k_downlink=120.0,
            rx_tsys_k_uplink=600.0,
            unavailability_percent=0.5,
            rolloff_factor=0.2,
            pointing_loss_db=1.0,
            implementation_margin_db=1.5,
            include_sky_noise_downlink=False,
            use_linear_es_n0=True,
            uplink_strategy=ul_strat,
        )
        assert cfg.downlink_freq_ghz == 12.0
        assert cfg.uplink_freq_ghz == 14.25
        assert cfg.bandwidth_hz_downlink == 250e6
        assert cfg.bandwidth_hz_uplink == 100e6
        assert cfg.rx_tsys_k_downlink == 120.0
        assert cfg.rx_tsys_k_uplink == 600.0
        assert isinstance(cfg.build_downlink_strategy(), NrMcsCapacityStrategy)
        assert cfg.build_uplink_strategy() is ul_strat

    @pytest.mark.parametrize(
        "kwargs",
        [
            {"downlink_freq_ghz": 0.0},
            {"uplink_freq_ghz": -1.0},
            {"bandwidth_hz_downlink": 0.0},
            {"bandwidth_hz_uplink": -10.0},
            {"rx_tsys_k_downlink": 0.0},
            {"rx_tsys_k_uplink": -100.0},
            {"unavailability_percent": 0.0},
            {"unavailability_percent": 101.0},
            {"rolloff_factor": -0.1},
            {"rolloff_factor": 1.5},
            {"pointing_loss_db": -0.5},
            {"implementation_margin_db": -1.0},
            {"modcod_scheme": "invalid-scheme"},
            {"nr_mcs_table_downlink": "1024qam"},
            {"nr_mcs_table_uplink": "bogus"},
            {"nr_overhead_downlink": 1.0},
            {"nr_overhead_uplink": -0.1},
        ],
    )
    def test_invalid_values_raise_value_error(self, kwargs):
        with pytest.raises(ValueError):
            LinkBudgetConfig(**kwargs)


class TestAntennaConfig:
    def test_default_values(self):
        cfg = AntennaConfig()
        assert cfg.diameter == 0.0
        assert cfg.efficiency == 0.6
        assert cfg.sspa_output_power_db == 0.0
        assert cfg.losses_db == 0.0
        assert cfg.eirp_db is None
        assert cfg.gain_db is None

    def test_to_antenna(self):
        cfg = AntennaConfig(
            diameter=1.5,
            efficiency=0.65,
            sspa_output_power_db=30.0,
            losses_db=1.0,
            eirp_db=50.0,
            gain_db=40.0,
        )
        ant = cfg.to_antenna()
        assert isinstance(ant, Antenna)
        assert ant.diameter == 1.5
        assert ant.efficiency == 0.65
        assert ant.sspa_output_power_db == 30.0
        assert ant.losses_db == 1.0
        assert ant.eirp_db == 50.0
        assert ant.gain_db == 40.0
