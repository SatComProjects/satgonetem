# Link Budget

The link budget module computes satellite-ground link capacities from physical RF parameters instead of using static defaults. When enabled, every `GroundStationLink` gets its `peer1_capacity` (downlink) and `peer2_capacity` (uplink) recalculated from antenna gains, free-space loss, atmospheric attenuation, and a chosen capacity strategy.

## Architecture

```
TopologyManager
    |
    +-- link_budget_config: LinkBudgetConfig
    |
    +-- set_antenna(nodes, AntennaConfig)
            |
            +-- node.antenna = Antenna(...)
    |
    +-- Link (GroundStationLink)
            |
            +-- update_link_capacities()
                    |
                    +-- _compute_budget_capacity()
                            |
                            +-- LinkBudgetService
                                    |
                                    +-- Transmitter EIRP
                                    +-- Receiver G/T
                                    +-- Free-space loss
                                    +-- Atmospheric attenuation (itur)
                                    +-- CapacityStrategy
                                            |
                                            +-- NrMcsCapacityStrategy   (5G NR default, DL & UL)
                                            +-- ModCodCapacityStrategy  (DVB-S2/S2X optional)
                                            +-- ShannonCapacityStrategy (theoretical upper bound)
```

The calculation follows the classic chain: **EIRP → FSL + Atmospheric → C/N₀ → Strategy → Capacity**.

Atmospheric attenuation requires the optional `itur` package. Install it with:

```bash
pip install satgonetem[extra]
```

Without `itur`, budget computation falls back to the default static capacity.

---

## Enabling link budget

Set `use_budget=True` on the `TopologyManager` or in `NetworkConfig` before construction:

```python
from satgonetem.services.topology_satcom import TopologyManager, NetworkConfig

net_cfg = NetworkConfig(
    use_budget=True,
    gnd_link_capacity=100000,  # fallback when budget is unavailable
)

topology = TopologyManager.from_satcom(project, net_cfg)
```

Only `GroundStationLink` objects are affected. ISLs always keep their static `isl_link_capacity`.

---

## Configuration classes

### LinkBudgetConfig

`LinkBudgetConfig` holds the carrier frequencies and bandwidths used for downlink (satellite → ground) and uplink (ground → satellite). It is stored on the `TopologyManager` and passed automatically to every new `Link`.

```python
from satgonetem.link_budget.config import LinkBudgetConfig

cfg = LinkBudgetConfig(
    downlink_freq_ghz=19.0,          # Ka-band satellite -> ground (GHz)
    uplink_freq_ghz=29.0,            # Ka-band ground -> satellite (GHz)
    bandwidth_hz_downlink=500e6,     # downlink bandwidth in Hz
    bandwidth_hz_uplink=500e6,       # uplink bandwidth in Hz
    rx_tsys_k_downlink=150.0,        # ground-station clear-sky T_sys (K)
    rx_tsys_k_uplink=550.0,          # satellite warm-Earth T_sys (K)
    unavailability_percent=0.1,      # ITU-R atmospheric unavailability (%)
    modcod_scheme="5g-nr",           # "5g-nr" (default), "dvb-s2x", or "shannon"
    nr_mcs_table_downlink="64qam",   # "64qam", "256qam", or "64qam_dfts"
    nr_mcs_table_uplink="64qam_dfts",# "64qam_dfts", "64qam", or "256qam"
    nr_overhead_downlink=0.14,       # 3GPP TS 38.306 DL overhead
    nr_overhead_uplink=0.08,         # 3GPP TS 38.306 UL overhead
    pointing_loss_db=0.0,            # extra pointing/polarization loss (dB)
    implementation_margin_db=0.0,    # modem implementation margin (dB)
    include_sky_noise_downlink=True, # add rain/atmospheric sky noise on DL
)
```

**Fields**

| Field | Type | Default | Description |
|---|---|---|---|
| `downlink_freq_ghz` | `float` | `19.0` | Downlink carrier frequency in GHz (Ka-band default) |
| `uplink_freq_ghz` | `float` | `29.0` | Uplink carrier frequency in GHz (Ka-band default) |
| `bandwidth_hz_downlink` | `float` | `500e6` | Downlink signal bandwidth in Hz |
| `bandwidth_hz_uplink` | `float` | `500e6` | Uplink signal bandwidth in Hz |
| `rx_tsys_k_downlink` | `float` | `150.0` | Ground-station clear-sky noise temperature in K |
| `rx_tsys_k_uplink` | `float` | `550.0` | Satellite receiver noise temperature in K |
| `unavailability_percent` | `float` | `0.1` | Atmospheric unavailability in `(0, 100]` % |
| `modcod_scheme` | `str` | `"5g-nr"` | Capacity scheme: `"5g-nr"`, `"dvb-s2x"`, or `"shannon"` |
| `nr_mcs_table_downlink` | `str` | `"64qam"` | 5G NR MCS table for downlink (`"64qam"`, `"256qam"`, `"64qam_dfts"`) |
| `nr_mcs_table_uplink` | `str` | `"64qam_dfts"` | 5G NR MCS table for uplink (`"64qam_dfts"`, `"64qam"`, `"256qam"`) |
| `nr_overhead_downlink` | `float` | `0.14` | 5G NR OFDM downlink overhead in `[0, 1)` |
| `nr_overhead_uplink` | `float` | `0.08` | 5G NR OFDM uplink overhead in `[0, 1)` |
| `rolloff_factor` | `float` | `0.25` | RRC roll-off factor in `[0, 1]` (used when `modcod_scheme="dvb-s2x"`) |
| `pointing_loss_db` | `float` | `0.0` | Additional pointing/polarization losses in dB |
| `implementation_margin_db` | `float` | `0.0` | Implementation margin in dB subtracted before MCS/MODCOD selection |
| `include_sky_noise_downlink` | `bool` | `True` | Add atmospheric/rain sky noise to downlink `rx_tsys_k_downlink` |
| `use_linear_es_n0` | `bool` | `False` | Use linear AWGN `Es/N0` thresholds when `modcod_scheme="dvb-s2x"` |
| `min_elevation_deg` | `float` | `5.0` | Minimum elevation mask in degrees (`[0, 90)`); links below are unclosable |
| `c_over_i_db` | `float or None` | `None` | Optional aggregate `C/I` interference ratio in dB |
| `residual_doppler_hz` | `float` | `0.0` | Residual uncompensated Doppler offset in Hz for OFDM ICI penalty |
| `subcarrier_spacing_hz` | `float` | `30000.0` | OFDM subcarrier spacing in Hz used for Doppler ICI calculation |
| `propagation_model` | `PropagationModel or None` | `None` | Optional pluggable propagation model (`IturPropagationModel`, `DynamicRainFadeModel`, `TracePropagationModel`) |
| `downlink_strategy` | `CapacityStrategy or None` | `None` | Optional override for downlink capacity strategy |
| `uplink_strategy` | `CapacityStrategy or None` | `None` | Optional override for uplink capacity strategy |

Apply it to the topology manager with `set_link_budget_config`:

```python
topology.set_link_budget_config(cfg)
```

This stores the config on the manager and propagates it to all existing links. New links created afterwards inherit it automatically.

---

### AntennaConfig

`AntennaConfig` is a plain dataclass that describes an antenna. It is converted into an `Antenna` object by `TopologyManager.set_antenna`.

```python
from satgonetem.link_budget.config import AntennaConfig

gnd_antenna_conf = AntennaConfig(
    diameter=1.2,
    efficiency=0.6,
    sspa_output_power_db=15.0,  # 15 dBW (~31.6 W)
    losses_db=1.0,
)

sat_antenna_conf = AntennaConfig(
    diameter=0.5,
    efficiency=0.6,
    sspa_output_power_db=10.0,  # 10 dBW (10 W)
    losses_db=1.0,
)
```

**Fields**

| Field | Type | Default | Description |
|---|---|---|---|
| `diameter` | `float` | `0.0` | Aperture diameter in metres |
| `efficiency` | `float` | `0.6` | Aperture efficiency, 0 … 1 |
| `sspa_output_power_db` | `float` | `0.0` | SSPA output power in dBW |
| `losses_db` | `float` | `0.0` | Transmit / receive losses in dB |
| `eirp_db` | `float or None` | `None` | Optional pre-computed EIRP in dBW |
| `gain_db` | `float or None` | `None` | Optional pre-computed gain in dBi |

When `gain_db` is `None`, gain is computed from `diameter` and `efficiency` at the link frequency. When `eirp_db` is `None`, EIRP is derived from `sspa_output_power_db + gain_db - losses_db`.

---

## TopologyManager methods

### `set_link_budget_config(config: LinkBudgetConfig) -> None`

Apply a link-budget configuration to the manager and all existing links.

```python
from satgonetem.link_budget.config import LinkBudgetConfig

topology.set_link_budget_config(
    LinkBudgetConfig(downlink_freq_ghz=20.0, uplink_freq_ghz=15.0)
)
```

Existing `GroundStationLink` objects with `use_budget=True` have their capacities recomputed immediately. Links created after this call receive the config automatically.

---

### `set_antenna(nodes: list[Node], config: AntennaConfig) -> None`

Create an `Antenna` from `config` and attach it to every node in `nodes`.

```python
from satgonetem.link_budget.config import AntennaConfig

gnd_antenna_conf = AntennaConfig(diameter=2.0, efficiency=0.6)
sat_antenna_conf = AntennaConfig(diameter=1.0, efficiency=0.6, sspa_output_power_db=40.0)

topology.set_antenna(list(topology.ground_stations.values()), gnd_antenna_conf)
topology.set_antenna(list(topology.satellites.values()), sat_antenna_conf)
```

All nodes in the list share the same `Antenna` instance. If you need distinct instances, call `set_antenna` with single-node lists or build `Antenna` objects manually and assign them to `node.antenna` directly.

---

## Complete example

```python
from satgonetem.services.topology_satcom import TopologyManager, NetworkConfig
from satgonetem.link_budget.config import LinkBudgetConfig, AntennaConfig
from satgonetem.utils.project_builder import create_test_project

# Build a test constellation
project = create_test_project()

# Enable link budget
net_cfg = NetworkConfig(use_budget=True)
topology = TopologyManager.from_satcom(project, net_cfg)

# Set RF frequencies (Ka-band pair)
topology.set_link_budget_config(
    LinkBudgetConfig(downlink_freq_ghz=19.0, uplink_freq_ghz=29.0)
)

# Assign antennas (sspa_output_power_db is in dBW)
topology.set_antenna(
    list(topology.ground_stations.values()),
    AntennaConfig(diameter=1.2, efficiency=0.6, sspa_output_power_db=15.0, losses_db=1.0),
)
topology.set_antenna(
    list(topology.satellites.values()),
    AntennaConfig(diameter=0.5, efficiency=0.6, sspa_output_power_db=10.0, losses_db=1.0),
)

# Start the emulator - GSL capacities are now computed from the budget
topology.start_gonetem()
```

---

## Low-level API

For custom scripts or plugins, the same primitives used internally are available directly.

### LinkBudgetService

`LinkBudgetService` is the high-level orchestrator. It takes `LinkBudgetInputs` and a `CapacityStrategy`, then returns a capacity in kbps.

```python
from satgonetem.link_budget import (
    LinkBudgetInputs,
    LinkBudgetService,
    ModCodCapacityStrategy,
    ShannonCapacityStrategy,
)

inputs = LinkBudgetInputs(
    tx_antenna=sat.antenna,
    rx_antenna=gs.antenna,
    frequency_ghz=19.0,
    distance_km=1000.0,
    elevation_angle=45.0,
    gs_lat=43.6,
    gs_lon=1.44,
    gs_diameter=1.2,
    bandwidth_hz=500e6,
    rx_tsys_k=100.0,
    unavailability_percent=0.1,
)

service = LinkBudgetService(capacity_strategy=ModCodCapacityStrategy())
capacity_kbps = service.compute_one_way(inputs)
```

**LinkBudgetInputs fields**

| Field | Type | Default | Description |
|---|---|---|---|
| `tx_antenna` | `Antenna` | required | Transmitting antenna |
| `rx_antenna` | `Antenna` | required | Receiving antenna |
| `frequency_ghz` | `float` | required | Carrier frequency in GHz |
| `distance_km` | `float` | required | Slant range in kilometres |
| `elevation_angle` | `float` | required | Elevation angle in degrees |
| `gs_lat` | `float` | required | Ground-station latitude |
| `gs_lon` | `float` | required | Ground-station longitude |
| `gs_diameter` | `float` | required | Ground-station antenna diameter in metres |
| `bandwidth_hz` | `float` | required | Signal bandwidth in Hz |
| `rx_tsys_k` | `float` | `100.0` | Receiver system noise temperature in K |
| `unavailability_percent` | `float` | `0.1` | Time percentage of unavailability in % |

---

### Capacity strategies

| Strategy | Description | Typical use |
|---|---|---|
| `NrMcsCapacityStrategy` | 3GPP TS 38.214 5G NR MCS (`64qam`, `256qam`, `64qam_dfts`) | Default for both downlink and uplink (5G NTN) |
| `ModCodCapacityStrategy` | ETSI EN 302 307-1/-2 DVB-S2/S2X MODCOD selection | Gateway/feeder links and HTS broadband |
| `ShannonCapacityStrategy` | Shannon theoretical limit | Theoretical upper-bound benchmarks |

Both implement the `CapacityStrategy` protocol:

```python
class CapacityStrategy(Protocol):
    def compute_capacity(self, cn0_dbhz: float, bandwidth_hz: float) -> float:
        ...  # returns capacity in bps
```

`ModCodCapacityStrategy` accepts an optional `rolloff_factor` (default `0.25`).

---

### LinkBudgetCalculator

`LinkBudgetCalculator` is a convenience class that bundles frequencies, bandwidths, and thresholds into a single object with helper methods.

```python
from satgonetem.link_budget import LinkBudgetCalculator

calc = LinkBudgetCalculator(
    frequency_ghz_downlink=19.0,
    frequency_ghz_uplink=14.25,
    bandwidth_hz_downlink=500e6,
    bandwidth_hz_uplink=500e6,
    rolloff_factor=0.25,
    unavailability_percent=0.1,
    rx_tsys_k=100.0,
)

result = calc.compute_downlink_modcod(
    sat_node=sat,
    gnd_node=gs,
    distance_km=1000.0,
    gs_lat=43.6,
    gs_lon=1.44,
    gs_diameter=1.2,
)

print(result.capacity_kbps)        # int or None
print(result.elevation_angle)      # float
print(result.atmospheric_attenuation_db)  # float
```

`LinkBudgetResult` exposes every intermediate value so you can inspect the budget step by step.

`compute_downlink_modcod()` raises `ValueError` for non-finite or non-positive
distance, downlink frequency, downlink bandwidth, antenna diameter or roll-off
factor, and for missing node positions, antennas or EIRP. The
`LinkBudgetService.compute_one_way()` wrapper returns `0` for the same invalid
inputs instead of raising.

---

## Fallback behaviour

If any of the following conditions are met, a link falls back to its `default_capacity_kbps`:

- `use_budget` is `False`
- The link type is not `"GroundStationLink"`
- Either endpoint has no `antenna` set
- The `itur` package is missing and atmospheric attenuation cannot be computed
- EIRP or G/T computation fails

This makes link budget safe to enable globally: links that cannot be computed simply keep their static capacity.

---

## Running tests

```bash
pytest tests/link_budget/ -v
pytest tests/models/test_link.py -v
pytest tests/services/test_topology_satcom.py -v
```

## Related documentation

- [Step-by-Step Link Budget Guide](link_budget_guide.md) — end-to-end walkthrough from loading a simulation file through `update_simulation()`
- [MODCOD & 5G NR MCS Reference](link_budget_modcod.md) — 3GPP TS 38.214 5G NR MCS tables (DL & UL) and DVB-S2/S2X MODCOD tables
- [Link Budget Physics](link_budget_physics.md) — full RF equations, sky noise, and modeling assumptions
- [Data Model Layer](models.md) — `Link.update_link_capacities()` and antenna fields
- [TopologyManager Internals](services.md) — `set_link_budget_config()` and `set_antenna()`
- [Network Launchers](launchers.md) — how per-direction capacities reach the backend
