# SatGoNetem Research Features Roadmap

- **Status:** Proposal / roadmap (not an approved specification)
- **Date:** 2026-11-26
- **Basis:** Full documentation and telemetry/experiment review after Specs `0001`–`0013`
- **Purpose:** Catalog 10 high-impact features for satellite networking / NTN researchers, define a phased implementation plan, and establish engineering guardrails.

> Each feature below must have its own accepted specification under `docs/specs/` (and an ADR under `docs/adr/` where architecture or external boundaries change) before implementation starts, as required by [AGENTS.md](AGENTS.md).

---

## Feature Overview

| ID | Feature | Primary Packages | Complexity | Wave |
|---|---|---|---|---|
| **F1** | Full User-Terminal (UT) emulation & mobile trajectories | `services/`, `models/`, `utils/`, `experiment/` | M–L | Wave 3 |
| **F2** | Declarative parameter sweeps & comparative reports | `experiment/`, `telemetry/`, `cli/` | M | Wave 2 |
| **F3** | Handover, installed-path & routing-convergence telemetry | `telemetry/`, `services/`, `routing/` | M | Wave 2 |
| **F4** | Sub-ms delay, asymmetric initial QoS & time-varying channel models | `models/`, `link_budget/`, `launchers/`, `proto/` | M–L | Wave 3 |
| **F5** | Directional link counters, qdisc drop telemetry & scenario captures | `services/`, `telemetry/`, `experiment/`, `launchers/` | S–M | Wave 2 |
| **F6** | End-to-end IPv6 routing/traffic & inter-domain (BGP / ECMP) routing | `routing/`, `traffic/`, `addressing/` | L | Wave 4 |
| **F7** | Richer YAML `TrafficSpec` & modern transport/background generators | `traffic/`, `experiment/` | M | Wave 3 |
| **F8** | First-class programmable data-plane / SDN support (P4 + Controller) | `routing/`, `services/mixins/controller.py`, `utils/` | L | Wave 4 |
| **F9** | Reproducibility provenance, shared-`t0`, tick-drift audit & replay | `experiment/`, `telemetry/`, `services/`, `cli/` | M | Wave 2 |
| **F10** | Resilience primitives, full post-restart recovery & MBB HIL handovers | `services/`, `launchers/hil_manager.py`, `experiment/` | M–L | Wave 3 |

---

## Detailed Features

### F1 — Full User-Terminal (UT) Emulation & Mobile Trajectories
- **Current gap:** `Ipv4AddressPlan` and `Ipv6AddressPlan` already reserve dedicated pools for user terminals (`10.64.0.0/10`, `fd00:3::/40`), and `project_builder` supports `type="user_terminal"`, but `TopologySyncMixin` skips UT nodes and UT links (`docs/addressing.md`). All ground nodes are also fixed-coordinate.
- **Research value:** Unlocks end-to-end 3GPP NTN access-network studies (`UT → Satellite → ISL → Ground Station / PoP`) and mobile platform evaluations (aviation, maritime, vehicular, UAV) with dynamic elevation angles and frequent handovers.
- **Proposed scope:**
  - Add `UserTerminal` model (or unified ground-object specialization) and wire UT node/link synchronization in `TopologySyncMixin` and `InterfaceMgrMixin`.
  - Support time-indexed trajectory inputs (CSV/GPX waypoints) that update UT coordinates on each simulation tick and trigger sat_com GSL/UT-link recomputation.
  - Expose `user_terminals:` (including optional `trajectory:` file) in YAML scenarios.
- **Non-goals (YAGNI):** Full 3GPP RAN/MAC-layer scheduling or beamforming physics inside SatGoNetem.

### F2 — Declarative Parameter Sweeps & Multi-Run Comparative Reports
- **Current gap:** `satgonetem run` executes one YAML scenario and generates single-run `summary.json` / `report.md` artifacts (`satgonetem/telemetry/report.py`).
- **Research value:** Researchers routinely compare routing protocols, handover strategies, congestion controls, queue limits, or loss levels across multiple seeds/replicates. Automated sweeps with statistical aggregation produce paper-ready tables and datasets.
- **Proposed scope:**
  - Add a `matrix:` / sweep specification (e.g., `satgonetem sweep sweep.yaml --out runs/study-01`) that expands parameter grids over `routing`, `network` overrides, traffic parameters, or connection strategies, plus `replicates: N`.
  - Run variants sequentially with strict teardown verification between runs (zero leftover `ntm*` containers).
  - Aggregate across runs into `comparison.json`, `comparison.csv` (and optional Parquet), and `comparison.md` with mean, median, p95/p99, standard deviation, and confidence intervals.
- **Non-goals (YAGNI):** Distributed multi-host orchestration or concurrent GoNetEm projects on one host (GoNetEm/Docker state is host-global).

### F3 — Handover, Installed-Path & Routing-Convergence Telemetry
- **Current gap:** `MetricsCollector` records topology counts and per-link state (`satgonetem/telemetry/collector.py`), while `TopologyManager.get_path_between_nodes()` only reports the theoretical NetworkX shortest path, not the actual installed kernel forwarding path (`docs/services.md`).
- **Research value:** Directly links flow throughput dips and RTT spikes in `flows.json` to orbital handovers, route churn, suboptimal path stretch, and routing-protocol convergence/blackhole windows.
- **Proposed scope:**
  - Emit structured handover events (`gnd`, `old_sat`, `new_sat`, `sim_time_s`, `step`) whenever a ground-station or UT serving link changes.
  - Add optional tracked `(src, dst)` path probes that record both optimal graph path and actual installed forwarding path (hop count, path stretch ratio, path-change count).
  - Record per-tick routing update latency and diff counts (`routes_added`, `routes_deleted`) from active routing daemons.
- **Non-goals (YAGNI):** Replacing the active routing daemon's internal state or running continuous all-pairs traceroutes on every tick.

### F4 — Sub-Millisecond Delay, Asymmetric Initial QoS & Time-Varying Channel Models
- **Current gap:** `Link.delay` truncates propagation delay to integer milliseconds (`int(distance_m / c * 1000)`), `GoNetEmLauncher` clamps it to `>= 1 ms` and initializes both directions to `peer1_capacity` in `network.yml` until the first dynamic update (`docs/launchers.md`), and `link_budget` only applies static/statistical `itur` unavailability to `GroundStationLink` (`docs/link_budget.md`).
- **Research value:** Enables accurate Ka/Q/V-band rain-fade, Adaptive Coding and Modulation (ACM), and cross-layer PHY-to-transport studies.
- **Proposed scope:**
  - Support fractional-millisecond delay (`float` ms, e.g., `0.1 ms` resolution) in `Link` and GoNetEm QoS messages (with graceful integer fallback on older GoNetEm servers).
  - Emit per-direction (`peer1_capacity` / `peer2_capacity`) rates and impairments in initial `network.yml` so asymmetric links are accurate from tick 0.
  - Support time-series atmospheric/rain-fade traces per ground station and correlated burst loss (`netem loss gemodel`) where supported by the backend.
  - Persist link-budget decisions (`cn0_dbhz`, `elevation_deg`, `atmospheric_loss_db`, selected `modcod`, outage state) on `Link` and surface them in `MetricsCollector`.
- **Non-goals (YAGNI):** Full waveform/symbol-level RF simulation or custom meteorological simulation engines.

### F5 — Directional Link Counters, Queue-Drop Telemetry & Scenario-Integrated Captures
- **Current gap:** The per-satellite Bash usage sampler in `/tmp/interfaces/` emits a single scalar `max(rx_bps, tx_bps)` per interface (`docs/services.md`), making `tx_bps` and `rx_bps` identical, and packet capture (`capture_interface` / `enable_tcpdump_on_satellites`) is not integrated into YAML scenarios (`docs/experiment.md`).
- **Research value:** Allows researchers to diagnose asymmetric congestion, queue buildup, bufferbloat, and TCP retransmissions during handovers without custom wrapper scripts.
- **Proposed scope:**
  - Extend the interface sampler to report directional `tx_bps`, `rx_bps`, `tx_drops`, `rx_drops`, and optional `tc -s qdisc` backlog/dropped packet counters.
  - Add a declarative `captures:` section to YAML scenarios (`node`, `interface`, `start_s`, `duration_s`, optional BPF filter) writing `.pcap` artifacts directly into the run directory.
  - Maintain backward compatibility when reading legacy single-scalar `/tmp/interfaces/` files.
- **Non-goals (YAGNI):** Deep packet inspection or full PCAP dissection inside the runner.

### F6 — End-to-End IPv6 Routing/Traffic & Inter-Domain (BGP / ECMP) Routing
- **Current gap:** Spec `0011` added optional dual-stack IPv6 addressing (`fd00:1::/40`, `/127` links, `/128` loopbacks), but IPv6 routing and traffic are explicitly unimplemented (`docs/addressing.md`, `docs/specs/0011-ipv6-addressing.md`), and built-in routing only covers single-domain IGP/SR.
- **Research value:** Enables next-generation 5G/6G NTN, SRv6, IPv6-only transport, multi-shell (`LEO+MEO+GEO`) peering, and terrestrial-AS inter-domain routing research.
- **Proposed scope:**
  - Add IPv6 route installation to `StaticRoutingDaemon` (and `RouteInstall` where supported) plus `OSPFv3` / `IS-ISv6` templates in Bird2 daemons.
  - Add IPv6 target selection in `PingFlow`, `Iperf3Flow`, `Hping3Flow`, and `connectivity_matrix()`.
  - Add a `BGPDaemon` (Bird2 eBGP/iBGP) and optional ECMP multi-path support in `StaticRoutingDaemon`.
- **Non-goals (YAGNI):** DHCPv6, SLAAC, NAT66, or public internet BGP route tables.

### F7 — Richer YAML `TrafficSpec` & Modern Transport/Background Generators
- **Current gap:** `TrafficSpec` in YAML scenarios only exposes `ping` and a minimal subset of `iperf3` (`satgonetem/experiment/scenario.py`), omitting `hping3`, `congestion_control`, `bidir`, `parallel`, and `window_size`. Built-in traffic tools lack QUIC/HTTP3, MPTCP, RTP/video, and background cross-traffic matrices.
- **Research value:** Lets researchers evaluate modern transports (QUIC, HTTP/3, MPTCP) and realistic competing cross-traffic directly from reproducible YAML scenarios.
- **Proposed scope:**
  - Expose full `Iperf3Config` options (`congestion_control`, `bidir`, `parallel`, `window_size`, `reverse`, `ipv6`) and `hping3` in YAML `TrafficSpec`.
  - Add pluggable `Flow` implementations for QUIC/HTTP3, `tcpreplay` trace replay, and synthetic background traffic matrices (Poisson/Pareto flow generators between node groups).
  - Keep optional heavy dependencies lazy-imported or behind optional extras.
- **Non-goals (YAGNI):** Building a custom QUIC/TCP stack in Python; wrap standard CLI/container tools behind the `Flow` protocol.

### F8 — First-Class Programmable Data-Plane / SDN Support (P4 + Controller Plane)
- **Current gap:** SatGoNetem already ships an out-of-band OVS `Controller` plane (`docs/controller.md`), zero-JSON `GraphSharedMemory` (`docs/utils.md`), `SRMPLSDaemon.set_sr_custom_path()`, and an experimental, unregistered `P4Daemon` (`docs/routing.md`).
- **Research value:** Turns SatGoNetem into a reproducible testbed for P4/BMv2 programmable LEO networks, in-network telemetry (INT), and centralized SDN traffic engineering.
- **Proposed scope:**
  - Promote `P4Daemon` from experimental to a registered, documented routing backend with validated P4Runtime container image support and scenario configuration.
  - Provide a clean, typed controller hook API combining the `Controller` management plane and `GraphSharedMemory.read_snapshot()` so external SDN controllers or RL agents can subscribe to topology updates and push forwarding rules.
  - Stabilize `SRMPLSDaemon.set_sr_custom_path()` error reporting and synchronous application semantics.
- **Non-goals (YAGNI):** Shipping a full-blown SDN controller framework (e.g., ONOS/Ryu); expose narrow interfaces so researchers can plug in their own controllers.

### F9 — Reproducibility Provenance, Shared-`t0` Scheduling, Tick-Drift Audit & Replay
- **Current gap:** Traffic scenarios require `tick_s=1` and wall-clock pacing without `FlowScheduler`'s shared `t0` (`docs/experiment.md`), there is no host-load / tick-drift warning when large constellations overload the host, and there is no live metrics endpoint or replay viewer.
- **Research value:** Guarantees that published emulation results are valid (not distorted by host CPU saturation) and strictly reproducible, while accelerating debugging of 70+ container runs.
- **Proposed scope:**
  - Record environment provenance in `manifest.yaml`: SatGoNetem version/git SHA, Docker image digests, GoNetEm server version, host kernel, relevant sysctls, and experiment RNG seed.
  - Wire `FlowScheduler`'s shared `t0` into the experiment runner and record per-tick wall-clock vs. simulation-time drift plus host CPU/memory headroom in `metrics.jsonl` and `summary.json` (flagging drift above a configurable threshold).
  - Add interactive `pause` / `step` / `resume` controls on `TopologyManager`, an optional lightweight Prometheus `/metrics` exporter (FastAPI is already a dependency), and an offline HTML replay report generated from `metrics.jsonl` + `flows.json`.
- **Non-goals (YAGNI):** Replacing Linux wall-clock time dilation in the kernel (full virtual-time kernel patches are out of scope).

### F10 — Resilience Primitives, Full Post-Restart Recovery & Make-Before-Break HIL Handovers
- **Current gap:** `node_restart` leaves restarted containers without IP addresses, routes, or qdiscs (`docs/experiment.md`), fault events only target individual links, and `HILManager` deletes the old Linux bridge before creating the new one, forcing break-before-make handovers (`docs/hil_manager.md`).
- **Research value:** Makes SatGoNetem a strong testbed for space-weather/outage resilience, security/DoS studies, and hardware-in-the-loop modem handover research.
- **Proposed scope:**
  - Add full post-restart node recovery (`restart_node(..., recover=True)`) that re-attaches the container/PID and reapplies planned IPv4/IPv6 addresses, link qdiscs, and routing state.
  - Add group fault actions in YAML scenarios: orbital-plane outage, regional ground-station blackout, and asymmetric link degradation.
  - Support configurable make-before-break vs. break-before-make handover modes in `HILManager` (where hardware/interface topology allows) and apply link-budget/impairment updates consistently to HIL links.
- **Non-goals (YAGNI):** Physical RF switching hardware drivers outside standard Linux network interfaces/bridges.

---

## Phased Implementation Plan

The sequence below minimizes rework by landing observability and experiment foundations first, then physical/access-layer realism, and finally multi-protocol routing and programmable data planes.

### Wave 2 — Observability, Reproducibility & Experiment Scale
*Goal: Make every experiment richer to measure, auditable for timing validity, and repeatable across parameter sweeps.*

1. **Spec 0014 — F5 (Directional Link Counters, Qdisc Drops & Scenario Captures)**
   - Update satellite interface sampler + `monitor_links()` + `MetricsCollector` for directional `tx`/`rx` and qdisc drops.
   - Add `captures:` to `Scenario` and `ExperimentRunner`.
2. **Spec 0015 — F3 (Handover, Installed-Path & Convergence Telemetry)**
   - Emit handover events in `TopologySyncMixin`, add optional path-probe sampling and daemon diff metrics in `MetricsCollector`.
3. **Spec 0016 — F9 (Provenance, Shared-`t0`, Tick-Drift Audit, Pause/Step & Replay)**
   - Enrich `manifest.yaml` provenance, integrate shared-`t0` `FlowScheduler`, add tick-drift/host-load warnings, add `pause`/`step`/`resume`, optional Prometheus exporter, and offline HTML replay generator.
4. **Spec 0017 — F2 (Parameter Sweeps & Comparative Reports)**
   - Add `satgonetem sweep` CLI, sequential grid runner with strict cleanup verification, and multi-run comparative CSV/JSON/Markdown report builder.

### Wave 3 — Physical Fidelity, Traffic Realism & Access Network
*Goal: Close the gap between emulated links/nodes and real LEO/NTN access networks.*

5. **Spec 0018 — F4 (Sub-ms Delay, Asymmetric Initial QoS & Time-Varying Channel Models)**
   - Coordinate optional GoNetEm proto/server enhancements (fractional delay, `gemodel`) with `UNIMPLEMENTED`/version fallback.
   - Emit asymmetric initial QoS in `gonetem_project.py`, add time-series rain-fade profiles, and expose ModCod/C/N₀ in telemetry.
6. **Spec 0019 — F7 (Full YAML `TrafficSpec` & Modern/Background Traffic Flows)**
   - Expand `TrafficSpec` to cover `hping3` and full `iperf3` options.
   - Add QUIC/HTTP3, `tcpreplay`, and synthetic background traffic-matrix `Flow` implementations.
7. **Spec 0020 — F1 (Full User-Terminal Emulation & Mobile Trajectories)**
   - Enable UT node/link sync in `TopologySyncMixin` and `InterfaceMgrMixin` using existing `user_terminal` address pools.
   - Add trajectory loader and per-tick position updates for mobile UTs.
8. **Spec 0021 — F10 (Group Faults, Post-Restart Recovery & HIL Handover Modes)**
   - Implement transactional post-restart node recovery, group fault actions in `Scenario`, and configurable HIL handover/impairment behavior.

### Wave 4 — Next-Gen Routing & Programmable Data Planes
*Goal: Support multi-orbit, IPv6/SRv6, and programmable SDN/P4 research.*

9. **Spec 0022 — F6 (End-to-End IPv6 Routing/Traffic & BGP/ECMP)**
   - Extend static and Bird2 daemons for IPv6, add IPv6 traffic support, and introduce `BGPDaemon` + ECMP.
10. **Spec 0023 — F8 (First-Class P4 / SDN Controller Integration)**
    - Register and harden `P4Daemon`, document/provide P4 container image contract, and expose typed controller hooks over `ControllerMixin` + `GraphSharedMemory`.

---

## Implementation Guardrails

Every feature in this roadmap must obey the guardrails below (derived from [AGENTS.md](AGENTS.md) and [docs/specs/README.md](docs/specs/README.md)):

### 1. Specification & Architecture Discipline
- **Spec before code:** Open a numbered spec (`docs/specs/NNNN-<topic>.md`) with testable acceptance criteria, edge cases, risks, and explicit non-goals before writing production code.
- **ADR for boundary changes:** Any change to layer boundaries, `NetworkLauncher` / `RoutingDaemon` / `Flow` contracts, `netem.proto`, or on-disk artifact schemas requires an ADR in `docs/adr/`.
- **One concern per PR:** Never mix feature behavior, refactors, formatting churn, and dependency updates in the same pull request. Branch from `develop` using `feat/<topic>` and target `develop`.

### 2. Engineering Principles & Layer Boundaries
- **KISS & YAGNI:** Implement only what the spec asks for; do not add speculative plugin systems, registries, or abstractions before a concrete second use case (rule of three).
- **DRY:** Reuse existing validators (`NetworkConfig.from_mapping`, `Scenario`), address planners (`Ipv4AddressPlan`, `Ipv6AddressPlan`), ports (`satgonetem/ports.py`), and test fakes (`tests/support/`).
- **Separation of concerns:**
  - `satgonetem/cli/` and `satgonetem/experiment/` validate inputs and delegate through public `TopologyManager` APIs; never embed emulation logic in CLI handlers.
  - `satgonetem/models/` must remain pure domain state/behavior; do not add new Docker, subprocess, gRPC, or filesystem dependencies there.
  - External systems (Docker, gRPC, `tc`/`ip`, netns, external traffic tools) must stay behind injectable ports/adapters (`satgonetem/ports.py`).
- **Open/Closed:** New routing methods must be `RoutingDaemon` subclasses registered via `TopologyManager.register_routing_daemon()`; new traffic tools must implement `satgonetem.traffic.flow.Flow`; new link-budget models must implement `CapacityStrategy`.

### 3. Backward Compatibility & Backend Safety
- **Preserve existing APIs:** Existing `TopologyManager` methods, `NetworkConfig` defaults, `to_file()`/`from_file()` JSON topologies, and default IPv4-only generated `network.yml` files must remain backward-compatible unless explicitly versioned.
- **GoNetEm protocol compatibility:** Never hand-edit `satgonetem/proto/netem_pb2*.py`; update `netem.proto` and regenerate. Always feature-detect newer RPCs/fields via `UNIMPLEMENTED` fallback so older `gonetem-server` builds continue to work.
- **Explicit error handling:** Never swallow backend/RPC/subprocess errors or report success when an operation failed. Validate all CLI, YAML, trajectory, and trace inputs at the boundary with typed errors (`ScenarioError`, `ValueError`, `RuntimeError`).
- **Atomic writes & cleanup:** Write all run artifacts, captures, and snapshots atomically (temp file + `os.replace`). Sweeps and failed runs must guarantee container/veth/bridge teardown and never leave orphaned `ntm*` containers.

### 4. Testing, Quality & Security Gates
- **Strict TDD:** Start every feature or bug fix with a failing test (RED), confirm it fails for the expected reason, implement the smallest passing change (GREEN), then refactor with tests green.
- **No weakened tests or silent skips:** Unit tests must be deterministic and mock only at external boundaries (`tests/support/`). Live Docker/GoNetEm/root tests belong under `tests/integration/` with explicit prerequisite checks that fail loudly when absent—never `pytest.skip` to hide missing prerequisites.
- **Required local & CI checks:** Every PR must pass:
  - `uv run --frozen --extra dev ruff check satgonetem tests` (never narrow Ruff's `select` ratchet)
  - `uv run --frozen --extra dev ruff format --check satgonetem tests`
  - `uv run --frozen --extra dev mypy`
  - `uv run --frozen --extra dev pytest -q --cov=satgonetem --cov-report=term-missing --cov-fail-under=75`
  - `uv lock --check` and `pip-audit` whenever dependencies change
- **Dependency & secret hygiene:** Do not add runtime dependencies without documented justification (prefer optional extras for heavy/niche research tools, and keep CLI/telemetry imports free of Docker/matplotlib/pandas at import time). Never hardcode secrets, tokens, or credentials.
- **Honest verification reporting:** Explicitly state any unverified live assumptions (Docker, GoNetEm server version, root netns, physical HIL hardware) in the spec completion report and PR description.
