# Step-by-Step Guide: Using the Link Budget Module

This guide walks through the exact sequence of steps to run a SatGoNetem emulation with dynamic RF link-budget capacities enabled, from loading a simulation file to stepping through `update_simulation()` and shutting down.

> For API details, see [link_budget.md](link_budget.md).  
> For 5G NR MCS and DVB-S2/S2X MODCOD tables, see [link_budget_modcod.md](link_budget_modcod.md).  
> For the RF physics behind every calculation, see [link_budget_physics.md](link_budget_physics.md).

---

## Prerequisites

1. **Install the optional `itur` extra** (required for ITU-R atmospheric attenuation; without it, links silently fall back to `gnd_link_capacity`):
   ```bash
   pip install "satgonetem[extra]"
   # or, in a uv checkout:
   uv sync --extra extra
   ```
2. **GoNetEm server running** (default `localhost:10110`) and Docker available.
3. **A saved simulation/topology JSON file** (for example one of the bundled files in `satgonetem/data/topology_files/`, such as `test_topology.json` or `starlink_topology.json`).

---

## Step-by-Step Workflow

### Step 1: Load the simulation file with `use_budget=True`

Bundled topology JSON files have `"use_budget": false` by default. Load the file's persisted `network_config`, flip `use_budget` to `True`, and pass it to `TopologyManager.from_file(...)`:

```python
import json
from satgonetem.services.network_config import NetworkConfig
from satgonetem.services.topology_satcom import TopologyManager

sim_file = "satgonetem/data/topology_files/test_topology.json"

with open(sim_file, encoding="utf-8") as fh:
    saved_net_cfg = json.load(fh)["network_config"]

net_cfg = NetworkConfig.from_mapping(
    {
        "use_budget": True,
        "gnd_link_capacity": 100_000,  # fallback in kbps if a budget fails
    },
    base=NetworkConfig(**saved_net_cfg),
)

topology = TopologyManager.from_file(sim_file, network_config=net_cfg)
```

> **Why `from_mapping(..., base=...)`?** Passing `NetworkConfig(use_budget=True)` directly replaces the entire persisted `network_config` (including `update_time`, `routing`, `isl_link_capacity`, etc.). Merging over the saved config preserves those fields.

*(If you are building a project in memory instead of loading a file, use `TopologyManager.from_satcom(project, NetworkConfig(use_budget=True))`.)*

---

### Step 2: Configure RF frequencies and bandwidths

Create a `LinkBudgetConfig` and apply it **before** starting GoNetEm. Use a band-consistent frequency pair (e.g., Ka-band 19.0 / 29.0 GHz or Ku-band 12.0 / 14.25 GHz):

```python
from satgonetem.link_budget.config import LinkBudgetConfig

rf_cfg = LinkBudgetConfig(
    downlink_freq_ghz=19.0,          # Ka-band satellite -> ground (GHz)
    uplink_freq_ghz=29.0,            # Ka-band ground -> satellite (GHz)
    bandwidth_hz_downlink=250e6,     # 250 MHz downlink channel
    bandwidth_hz_uplink=250e6,       # 250 MHz uplink channel
    # 5G NR MCS is the default (64QAM DL, DFT-s-OFDM 64QAM UL).
    # Switch to 256QAM or DVB-S2/S2X if needed:
    # nr_mcs_table_downlink="256qam",
    # nr_mcs_table_uplink="256qam",
    # modcod_scheme="dvb-s2x",
)

topology.set_link_budget_config(rf_cfg)
```

This stores the config on `topology` and propagates it to all existing and future links.

---

### Step 3: Attach antennas to satellites and ground stations

Define an `AntennaConfig` for your satellites and one for your ground stations, then attach them with `set_antenna(...)`:

```python
from satgonetem.link_budget.config import AntennaConfig

# Note: sspa_output_power_db is in dBW (10 dBW = 10 W, 20 dBW = 100 W).
sat_antenna = AntennaConfig(
    diameter=0.5,              # metres
    efficiency=0.6,            # aperture efficiency (0..1]
    sspa_output_power_db=10.0, # 10 dBW (10 W)
    losses_db=1.0,             # TX feeder/waveguide losses (dB)
)

gnd_antenna = AntennaConfig(
    diameter=1.2,              # metres
    efficiency=0.6,
    sspa_output_power_db=15.0, # 15 dBW (~31.6 W)
    losses_db=1.0,
)

topology.set_antenna(topology.get_satellites(), sat_antenna)
topology.set_antenna(topology.get_ground_stations(), gnd_antenna)
```

As soon as both endpoints of a `GroundStationLink` have antennas, `set_antenna()` immediately recalculates `peer1_capacity` and `peer2_capacity` on all existing ground-station links.

> **Important:** Call `set_link_budget_config()` and `set_antenna()` **before** `start_gonetem()` so the initial GoNetEm links are created with the computed capacities. If you call them after `start_gonetem()`, the new rates are only pushed to GoNetEm on the next `update_simulation()` call.

---

### Step 4: (Optional) Verify initial capacities before launching containers

Check that your `GroundStationLink` capacities were computed (and did not fall back to `gnd_link_capacity`):

```python
for link in topology.get_links():
    if link.type == "GroundStationLink":
        print(
            f"{link.source.name} <-> {link.target.name} | "
            f"dist={link.distance / 1000:.1f} km | "
            f"peer1={link.peer1_capacity} kbps, peer2={link.peer2_capacity} kbps"
        )
```

*(Only `GroundStationLink` links use the link budget; `InterSatelliteLink` links keep `isl_link_capacity`.)*

---

### Step 5: Start GoNetEm (containers and links)

```python
container_time, link_time = topology.start_gonetem()
print(f"GoNetEm started (containers: {container_time:.2f}s, links: {link_time:.2f}s)")
```

GoNetEm wires every active link with its per-direction `peer1_capacity` and `peer2_capacity` (in kbps) and propagation `delay` (in ms).

---

### Step 6: Assign IP addresses

Push the pre-planned IPv4 (and IPv6, if `ipv6_enabled=True`) addresses into all containers:

```python
ip_time = topology.set_ip_addresses()
print(f"IP addresses assigned in {ip_time:.2f}s")
```

---

### Step 7: Initialize routing

Start your chosen routing method (`"static"`, `"dynamic-ospf"`, `"dynamic-isis"`, or `"sr-mpls"`):

```python
# Optional: make satellites reachable by IP if you want to ping/target them
# topology.set_addressable_satellites(topology.get_satellites())

routing_time = topology.init_routing(routing_method="static")
print(f"Routing initialized in {routing_time:.2f}s")
```

---

### Step 8: Step the simulation with `update_simulation()`

Each call to `topology.update_simulation()` (or `topology.next_step()`, which wraps `update_simulation()` under the simulation lock):

1. Advances the simulation clock by `update_time` seconds.
2. Updates satellite positions from `sat_com_model`.
3. Recomputes link distances and propagation delays.
4. For every `GroundStationLink` whose distance changed (and for any newly created GSL), automatically recomputes the downlink and uplink budgets (`refresh_link_capacities()`).
5. Pushes link additions, deletions, and QoS updates (new delay + new `peer1_capacity` / `peer2_capacity`) to GoNetEm.
6. Updates routing if links changed.

```python
for step in range(5):
    topology.update_simulation()
    print(f"--- Step {topology.get_current_time_step()} ({topology.get_current_time()}) ---")
    for link in topology.get_links():
        if link.type == "GroundStationLink" and link.is_active:
            print(
                f"  {link.source.name} <-> {link.target.name}: "
                f"delay={link.delay} ms, "
                f"peer1={link.peer1_capacity} kbps, peer2={link.peer2_capacity} kbps"
            )
```

*(Alternatively, for continuous real-time execution in a background thread, call `topology.start()` and later `topology.stop()`.)*

---

### Step 9: Tear down cleanly

Always stop the simulation loop (if started) and close GoNetEm when done:

```python
topology.stop()          # safe no-op if background loop was not started
topology.stop_gonetem()  # removes routing, stops containers, closes project
```

---

## Quick Checklist of Key Details

- **`sspa_output_power_db` is in dBW**, not dBm (`10 dBW = 10 W = 40 dBm`).
- **`LinkBudgetConfig` and `Antenna` are not persisted** by `to_file()`, so always re-apply Steps 2 and 3 after `TopologyManager.from_file()`.
- **Both downlink and uplink default to 5G NR / NTN MCS** (3GPP TS 38.214: `"64qam"` DL with 14% overhead, `"64qam_dfts"` UL with 8% overhead) and realistic receiver noise temperatures (`rx_tsys_k_downlink=150 K` + rain sky noise, `rx_tsys_k_uplink=550 K`). You can switch to 256QAM (`nr_mcs_table_downlink="256qam"`, `nr_mcs_table_uplink="256qam"`), DVB-S2/S2X (`modcod_scheme="dvb-s2x"`), or Shannon (`modcod_scheme="shannon"`), or configure `min_elevation_deg`, `c_over_i_db`, `residual_doppler_hz`, and pluggable dynamic rain-fade models (`DynamicRainFadeModel`, `TracePropagationModel`). See [link_budget_modcod.md](link_budget_modcod.md) and [link_budget_physics.md](link_budget_physics.md).
- **Keep `diameter > 0`** on ground-station antennas even if you also set `gain_db`, because ITU-R scintillation uses the dish diameter.

---

## Complete End-to-End Example

```python
"""End-to-end example: running SatGoNetem with dynamic link budgets."""

import json
import logging

from satgonetem.link_budget.config import AntennaConfig, LinkBudgetConfig
from satgonetem.services.network_config import NetworkConfig
from satgonetem.services.topology_satcom import TopologyManager

logging.basicConfig(level=logging.INFO)

SIM_FILE = "satgonetem/data/topology_files/test_topology.json"
NUM_STEPS = 5


def print_gsl_capacities(topology: TopologyManager, label: str) -> None:
    print(f"\n=== {label} (t={topology.get_current_time()}) ===")
    for link in topology.get_links():
        if link.type == "GroundStationLink" and link.is_active:
            print(
                f"  {link.source.name} <-> {link.target.name} | "
                f"dist={link.distance / 1000:.1f} km | "
                f"delay={link.delay} ms | "
                f"peer1={link.peer1_capacity} kbps | "
                f"peer2={link.peer2_capacity} kbps"
            )


def main() -> None:
    # 1. Load simulation file with use_budget enabled
    with open(SIM_FILE, encoding="utf-8") as fh:
        saved_net_cfg = json.load(fh)["network_config"]

    net_cfg = NetworkConfig.from_mapping(
        {
            "use_budget": True,
            "gnd_link_capacity": 100_000,  # fallback in kbps
        },
        base=NetworkConfig(**saved_net_cfg),
    )
    topology = TopologyManager.from_file(SIM_FILE, network_config=net_cfg)

    # 2. Configure RF frequencies and bandwidths (Ka-band example)
    topology.set_link_budget_config(
        LinkBudgetConfig(
            downlink_freq_ghz=19.0,
            uplink_freq_ghz=29.0,
            bandwidth_hz_downlink=250e6,
            bandwidth_hz_uplink=250e6,
        )
    )

    # 3. Attach antennas to satellites and ground stations
    topology.set_antenna(
        topology.get_satellites(),
        AntennaConfig(
            diameter=0.5,
            efficiency=0.6,
            sspa_output_power_db=10.0,  # 10 dBW = 10 W
            losses_db=1.0,
        ),
    )
    topology.set_antenna(
        topology.get_ground_stations(),
        AntennaConfig(
            diameter=1.2,
            efficiency=0.6,
            sspa_output_power_db=15.0,  # 15 dBW ~= 31.6 W
            losses_db=1.0,
        ),
    )

    print_gsl_capacities(topology, "Initial (t=0, before start_gonetem)")

    try:
        # 4. Start GoNetEm containers and wire initial links
        topology.start_gonetem()

        # 5. Assign IP addresses to all containers
        topology.set_ip_addresses()

        # 6. Initialize routing
        topology.init_routing(routing_method="static")

        # 7. Advance the simulation step by step; GSL capacities update automatically
        for step in range(1, NUM_STEPS + 1):
            topology.update_simulation()
            print_gsl_capacities(topology, f"After update_simulation #{step}")

    finally:
        # 8. Always tear down cleanly
        topology.stop()
        topology.stop_gonetem()


if __name__ == "__main__":
    main()
```
