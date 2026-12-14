# 0016 — Optical Inter-Satellite Links (`sat_com_topology` v5.0.5)

- Status: Implemented
- Date: 2026-12-14
- Depends on: [0006 — Services and TopologyManager](0006-services.md), [0015 — SatComTopology event bus integration](0015-satcom-event-bus.md)
- Supersedes: None

## Context

`sat_com_topology` v5.0.5 (`2aaef29b604a1cc1d0a373e21557d2807ec2234a`, already
pinned in `pyproject.toml`) provides an Optical Inter-Satellite Link (OISL)
model with `BASIC` vs `ADVANCED` optical link computation, per-terminal
pointing/FOV/range/angular-velocity/LOS constraints, `INTER_SHELL` links
(`inter-shell-sso-priority`), and temporary link unavailability
(`temporary_unavailable`, `recovery_time`) during grace windows.

Prior to this spec, `SatGoNetem`:
- mapped `InterSatelliteLinkDirection.INTER_SHELL` to `"Undefined"` in the link
  factory and dropped it on runtime-state restore;
- ignored `temporary_unavailable` in polling sync (`_sync_links()`) and link
  creation (`create_link_from_satcom_link()`), leaving unavailable optical ISLs
  active in GoNetEm and causing repeated `LinkDel` calls in event-bus mode;
- dropped optical geometry metrics (`optical_link_model`, terminal IDs,
  azimuth/elevation/angular velocity, `range_rate`, `los_min_altitude_km`) in
  both polling and event-bus paths and in `MetricsCollector`;
- did not expose `optical_link_model`, `isl_strategy`, or `addressing_plan` in
  YAML `Scenario` / `build_scenario_topology()`.

## Engineering principles

- **KISS**: Represent optical ISL geometry with two small frozen dataclasses
  (`OpticalEndpointMetrics`, `OpticalLinkMetrics`) in `satgonetem/models/link.py`.
- **DRY**: Centralize ISL direction mapping, active-state evaluation
  (`is_satcom_link_active()`), and optical metadata extraction in
  `satgonetem/services/satcom_link_factory.py` and reuse `OpticalLinkMetrics.to_dict()`
  in `MetricsCollector`.
- **SOLID & Separation of concerns**:
  - `satgonetem/models/` stays pure domain data (no `sat_com_application` or
    `OpticalConstraint` imports).
  - `satgonetem/services/` translates `sat_com_model` links and `EventBus`
    payloads into `Link` state and GoNetEm link operations.
  - `satgonetem/experiment/` validates scenario inputs at the boundary and
    delegates topology construction to `sat_com_builder`.
  - `satgonetem/telemetry/` serializes read-only link attributes.
- **YAGNI**:
  - Deferred: physical-layer FSO/laser link-budget capacity calculation in
    `satgonetem/link_budget/` (optical ISLs continue using
    `NetworkConfig.isl_link_capacity`).
  - Deferred: mirroring full `OpticalTerminalInstallationProperty` /
    `DawnDuskSunSynchronousOrbitShellProperty` schemas in YAML `Scenario`
    (supported directly via `SimulationProperty` / JSON).

## Requirements

1. **Pure domain model (`satgonetem/models/link.py`)**:
   - MUST define frozen dataclasses `OpticalEndpointMetrics` and
     `OpticalLinkMetrics` with `to_dict()` omitting `None` fields and
     `is_advanced`.
   - `Link` MUST expose `optical_metrics: OpticalLinkMetrics | None = None` and
     `has_optical_metrics: bool`.
2. **Link factory & polling sync (`satcom_link_factory.py`, `topology_sync.py`)**:
   - MUST map `InterSatelliteLinkDirection.INTER_SHELL` to `"InterShell"`.
   - `is_satcom_link_active()` MUST treat `temporary_unavailable=True` as
     inactive (`False`) in both link creation and polling sync.
   - Polling sync MUST refresh `optical_metrics`, `temporary_unavailable`, and
     `recovery_time` on every tick and MUST NOT emit spurious add/remove ops
     while a link remains temporarily unavailable.
3. **Event bus & parity (`satcom_event_bridge.py`, `topology_sync.py`)**:
   - `NormalizedLinkEvent` MUST capture `optical_metrics` from ISL events
     (preserving signed finite floats for angles and `range_rate`).
   - Multi-tick parity between `use_event_bus=False` and `use_event_bus=True`
     MUST hold under `OpticalInterSatelliteLinkModel.ADVANCED`.
4. **Persistence & rollback (`topology_persistence.py`, `simulation_loop.py`)**:
   - `serialize_runtime_state()` / `restore_runtime_state()` MUST round-trip
     `INTER_SHELL` and `optical_link_model`.
   - `_LINK_STATE_ATTRIBUTES` MUST include `optical_link_model`,
     `temporary_unavailable`, and `recovery_time`.
5. **Scenarios & builder (`scenario.py`, `builder.py`)**:
   - `Scenario` MUST accept and validate optional `optical_link_model`
     (`"basic"` | `"advanced"`) and `isl_strategy`
     (`"intra-shell-static-connectivity"` | `"inter-shell-sso-priority"`).
   - `ShellSpec` MUST accept and validate optional `addressing_plan`.
   - `build_scenario_topology()` MUST wire these into `SimulationProperty`
     without emitting `FutureWarning`s for deprecated v4 parameters.
6. **Telemetry & bundled sample (`collector.py`, `optical_test_topology.json`)**:
   - `MetricsCollector.sample()` MUST emit an `"optical"` dict on links whose
     `optical_metrics` is populated while remaining backwards compatible when
     unset.
   - A small `optical_test_topology.json` (6×11 Walker Delta, `advanced` optical
     ISLs) MUST be bundled in both `satgonetem/data/topology_files/` and
     `topology_files/`.

## Acceptance criteria

- `uv run --frozen --extra dev ruff check satgonetem tests` exits 0.
- `uv run --frozen --extra dev ruff format --check satgonetem tests` exits 0.
- `uv run --frozen --extra dev mypy` exits 0.
- `uv run --frozen --extra dev pytest -q --cov=satgonetem --cov-report=term-missing --cov-fail-under=75` exits 0.
- Multi-tick `ADVANCED` optical parity test passes for `use_event_bus=False` vs
  `use_event_bus=True`.
- `optical_test_topology.json` loads with zero `FutureWarning`s and emits
  optical metrics in `MetricsCollector.sample()`.

## Non-goals

- FSO/laser physical-layer link-budget modeling in `satgonetem/link_budget/`.
- Modifying upstream `sat_com_topology` source code or GoNetEm protobufs.
- Mirroring full optical terminal / Dawn-Dusk SSO schemas in YAML `Scenario`.

## Verification

```bash
uv run --frozen --extra dev ruff check satgonetem tests
uv run --frozen --extra dev ruff format --check satgonetem tests
uv run --frozen --extra dev mypy
uv run --frozen --extra dev pytest -q --cov=satgonetem --cov-report=term-missing --cov-fail-under=75
```

## Completion report

- **Implemented**:
  - Added `OpticalEndpointMetrics`, `OpticalLinkMetrics`, `Link.optical_metrics`, and `Link.has_optical_metrics` in `satgonetem/models/link.py` (re-exported in `satgonetem/models/__init__.py`).
  - Added `is_satcom_link_active()`, `extract_optical_metrics_from_satcom_link()`, `apply_satcom_optical_state()`, and `InterSatelliteLinkDirection.INTER_SHELL -> "InterShell"` in `satgonetem/services/satcom_link_factory.py`; wired into `satgonetem/services/mixins/topology_sync.py`.
  - Extended `NormalizedLinkEvent` and `normalize_satcom_event()` in `satgonetem/services/satcom_event_bridge.py` to preserve all optical ISL geometry fields and clear `recovery_time` upon recovery in `_apply_event_metadata()`.
  - Updated `satgonetem/services/topology_persistence.py` and `satgonetem/services/mixins/simulation_loop.py` to preserve `INTER_SHELL`, `optical_link_model`, `temporary_unavailable`, and `recovery_time`.
  - Extended `Scenario`, `ShellSpec`, and `build_scenario_topology()` in `satgonetem/experiment/scenario.py` and `satgonetem/experiment/builder.py` with `optical_link_model`, `isl_strategy`, and `addressing_plan`, removing deprecated v4 parameters.
  - Extended `MetricsCollector.sample()` in `satgonetem/telemetry/collector.py` to emit `"optical"` telemetry when populated.
  - Added bundled sample `optical_test_topology.json` in `satgonetem/data/topology_files/` and `topology_files/`.
  - Updated `docs/models.md`, `docs/services.md`, `docs/experiment.md`, and `docs/specs/README.md`.
- **Verification**:
  - `uv run --frozen --extra dev ruff check satgonetem tests` — exit 0 (`All checks passed!`).
  - `uv run --frozen --extra dev ruff format --check satgonetem tests` — exit 0 (`353 files already formatted`).
  - `uv run --frozen --extra dev mypy` — exit 0 (`Success: no issues found in 148 source files`).
  - `uv run --frozen --extra dev pytest -q --cov=satgonetem --cov-report=term-missing --cov-fail-under=75` — exit 0 (`2700 passed, 1 skipped, 20 deselected`, coverage **90.67%**).
- **Tradeoffs & known limitations**:
  - Optical ISL emulated capacity remains fixed at `NetworkConfig.isl_link_capacity` (FSO link-budget physics deferred to a dedicated spec).
  - Live Docker / root GoNetEm integration tests (`-m integration`) were not run in this environment.
