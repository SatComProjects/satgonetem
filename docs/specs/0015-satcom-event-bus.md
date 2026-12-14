# 0015 — SatComTopology Event Bus Integration

- Status: Implemented
- Date: 2026-12-14
- Depends on: [0006 — Services and TopologyManager](0006-services.md), [0013 — Decompose the four largest classes](0013-god-class-decomposition.md)
- Supersedes: None

## Context

`sat_com_topology` v5.0.5 (`2aaef29b604a1cc1d0a373e21557d2807ec2234a`) provides an
`EventBus` (`sat_com_application.event_bus.bus.EventBus`) that publishes typed
lifecycle events (`ISL_*`, `GSL_*`, `UTL_*`, `TO_CREATED`, `TO_REMOVED`) during
simulation load, per-tick updates, and link removals.

Currently, `SatGoNetem` polls `SimulationManager.get_all_links()` every tick in
`TopologySyncMixin._sync_links()`, rebuilds every link key, diffs removed keys,
recomputes all 3-D distances in `refresh_link_distances()`, and recomputes
elevation angles in `Link._compute_elevation_angle()`. Meanwhile, `sat_com_topology`
v5 already computes `distance_km`, `elevation_above_horizon_angle`,
`estimated_link_duration`, `estimated_disconnection_time`, and optical ISL
unavailability (`temporary_unavailable`, `recovery_time`) and emits them on the
bus.

Integrating the event bus enables incremental per-tick link synchronization,
eliminates redundant geometry computation, exposes v5 predictive/optical link
metadata, and provides handover/link-change telemetry in `MetricsCollector`.

## Engineering principles

- **KISS**: Buffer per-tick events synchronously in a single leaf collaborator
  (`satgonetem/services/satcom_event_bridge.py`) and drain one `TickDelta` per
  `update_simulation()` call. Do not introduce background async loops or brokers.
- **DRY**: Normalize upstream event payload differences (e.g., `elevation_angle`
  vs `elevation_above_horizon_angle`, `estimated_duration` vs
  `estimated_link_duration`) in one place inside `satcom_event_bridge.py`.
- **SOLID & Separation of concerns**:
  - `satgonetem/models/` stays pure: no `EventBus` or `sat_com_application`
    imports.
  - `satgonetem/services/satcom_event_bridge.py` is a leaf collaborator keeping
    `satgonetem/services/topology_satcom.py` within the 650-line cap (Spec 0013).
  - `TopologySyncMixin` consumes `TickDelta` through a narrow contract and keeps
    `_sync_links()` as the fallback when no event bus is attached.
- **YAGNI**:
  - Deferred: replacing `SatGoNetem`'s `Satellite`/`GroundStation` wrappers with
    `satComTopology` `TopologyObjectFactories`.
  - Deferred: custom `EventFactories` subclassing unless needed.
  - Deferred: async/cross-process pub-sub runtimes.

## Requirements

1. **Upstream pin**: `pyproject.toml` and `uv.lock` MUST target
   `sat_com_topology` commit `2aaef29b604a1cc1d0a373e21557d2807ec2234a` (v5.0.5).
2. **Event bridge (`satgonetem/services/satcom_event_bridge.py`)**:
   - MUST define `NormalizedLinkEvent`, `TickDelta`, and `SatComEventBridge`.
   - MUST subscribe to `ISL_CREATED`, `ISL_UPDATED`, `ISL_REMOVED`,
     `GSL_CREATED`, `GSL_UPDATED`, `GSL_REMOVED`, `UTL_CREATED`, `UTL_UPDATED`,
     `UTL_REMOVED` on a supplied `EventBus`.
   - MUST normalize field names across event types, reject invalid/incomplete
     events safely (logging and skipping without crashing a tick), and coalesce
     same-tick transitions per direction-independent link key:
     - `created` + `updated` → `created` (latest metrics)
     - `created` + `removed` → no-op
     - `removed` + `created` → `created`
     - `updated` + `removed` → `removed`
   - MUST support thread-safe `drain() -> TickDelta`, `clear()`, and read-only
     observer callbacks (`add_listener(callback)` / `remove_listener(callback)`),
     catching and logging observer exceptions so one bad observer cannot abort a
     tick.
   - MUST validate boundary inputs (`event_bus` non-None with `subscribe`,
     callable listeners).
3. **Configuration & wiring**:
   - `NetworkConfig` MUST expose `use_event_bus: bool` (default decided by
     Phase 5 benchmark: `False` if upstream per-event `asyncio.run()` is slower
     than vectorized polling on large topologies, `True` otherwise).
   - `DictConfigurationManager`, `create_and_load_simulation`, and
     `load_simulation` MUST accept optional `event_bus` and `event_factories`
     keyword arguments while remaining backwards compatible.
   - `TopologyManager.from_satcom()` MUST construct `EventBus` and
     `SatComEventBridge` before `load_simulation()` when `use_event_bus=True`.
   - `TopologyManager.from_simulation_manager()` MUST attach a bridge if the
     supplied manager already has an `event_bus`, or attach a new `EventBus` +
     bridge when `use_event_bus=True`.
4. **Incremental sync (`TopologySyncMixin`)**:
   - `init()` MUST perform the initial full sync (covering `GroundObjectLink`s,
     which upstream does not publish) and then clear the initial creation buffer.
   - `update_simulation()` MUST drain `TickDelta` and apply incremental link
     adds/updates/removals when `event_bridge` is active, falling back to
     `_sync_links()` when `event_bridge` is `None`.
   - `reset_simulation()` and `move_to_time()` MUST keep `self.links` consistent
     with `simulation_manager` (clearing stale events and resyncing cleanly).
   - `Link.update_distance_and_delay()` MUST accept an optional
     `elevation_deg: float | None = None` so link-budget computation reuses
     event-supplied elevation when present and falls back to geometric
     calculation otherwise.
5. **Telemetry & metadata**:
   - `Link` MUST expose optional telemetry attributes (`elevation_deg`,
     `estimated_duration_s`, `estimated_disconnection_time`,
     `temporary_unavailable`, `recovery_time`) updated from events.
   - `TopologyManager` MUST record `last_tick_event_counts` (created/updated/removed
     counts) and expose `add_topology_event_listener` /
     `remove_topology_event_listener`.
   - `MetricsCollector.sample()` MUST include `link_events` counters when
     exposed by the topology, while remaining backwards compatible with minimal
     test doubles.

## Acceptance criteria

- `uv lock --check` exits 0.
- `uv run --frozen --extra dev ruff check satgonetem tests` exits 0.
- `uv run --frozen --extra dev ruff format --check satgonetem tests` exits 0.
- `uv run --frozen --extra dev mypy` exits 0.
- `uv run --frozen --extra dev pytest -q --cov=satgonetem --cov-report=term-missing --cov-fail-under=75` exits 0.
- Multi-tick parity tests pass showing identical link keys, delays, capacities,
  active states, and operation counters between `use_event_bus=False` and
  `use_event_bus=True` across GSL, ISL, `simulate_link_failure`, `move_to_time`,
  and `reset_simulation`.
- Benchmark test runs and documents per-tick latency for both modes.
- Principle check: no `EventBus` imports in `satgonetem/models/`, `topology_satcom.py`
  stays ≤ 650 lines, no duplicated normalization logic, explicit error handling.

## Non-goals

- Replacing `Satellite` / `GroundStation` wrappers via `TopologyObjectFactories`.
- Changing upstream `sat_com_topology` source code in this repository.
- Modifying GoNetEm gRPC protobufs or container launchers.

## Risks and mitigations

- **Per-event `asyncio.run()` overhead**: Upstream `SimulationManager.__publish_event`
  runs `asyncio.run()` per event when no asyncio loop is running. Mitigated by
  benchmarking in Phase 5 and keeping `use_event_bus=False` as opt-in if polling
  is faster on large topologies.
- **Active asyncio loop on calling thread**: Upstream uses `loop.create_task()`
  if a loop is running on the calling thread, deferring delivery past `tick()`.
  Mitigated by documenting worker-thread execution and warning if an active loop
  is detected during `drain()`.
- **`GroundObjectLink` not published upstream**: Mitigated by initial full sync
  and keeping `_sync_links()` fallback.

## Verification

```bash
uv lock --check
uv run --frozen --extra dev ruff check satgonetem tests
uv run --frozen --extra dev ruff format --check satgonetem tests
uv run --frozen --extra dev mypy
uv run --frozen --extra dev pytest -q --cov=satgonetem --cov-report=term-missing --cov-fail-under=75
uv run --frozen --extra dev pytest -m benchmark tests/services/test_event_bus_benchmark.py -v
```

## Completion report

- **Implemented**:
  - Upgraded `sat_com_topology` pin in `pyproject.toml` and `uv.lock` from `e263872f` (v5.0.4) to `2aaef29b` (v5.0.5).
  - Added leaf collaborator `satgonetem/services/satcom_event_bridge.py` (`NormalizedLinkEvent`, `TickDelta`, `normalize_satcom_event`, `SatComEventBridge`).
  - Wired optional `event_bus` / `event_factories` through `satgonetem/utils/project_builder.py`, `satgonetem/services/satcom_project.py`, `satgonetem/services/network_config.py` (`use_event_bus: bool = False`), and `satgonetem/services/topology_satcom.py` (with `add_topology_event_listener` / `remove_topology_event_listener` and `last_tick_event_counts`).
  - Added event-driven incremental sync (`_sync_links_from_events`) and shared DRY helpers (`_apply_link_active_state`, `_collect_pending_link_ops`) in `satgonetem/services/mixins/topology_sync.py`.
  - Extended `satgonetem/models/link.py` with optional telemetry metadata (`elevation_deg`, `estimated_duration_s`, `estimated_disconnection_time`, `temporary_unavailable`, `recovery_time`) and `update_distance_and_delay(..., elevation_deg=...)` while keeping zero-arg `_compute_budget_capacity()` compatibility.
  - Extended `satgonetem/telemetry/collector.py` to emit `link_events` counters and optional per-link `elevation_deg` / `estimated_duration_s` when populated.
  - Updated bundled `*_topology.json` fixtures and `docs/services.md`.
- **Verification**:
  - `uv lock --check` — exit 0.
  - `uv run --frozen --extra dev ruff check satgonetem tests` — exit 0 (`All checks passed!`).
  - `uv run --frozen --extra dev ruff format --check satgonetem tests` — exit 0 (`348 files already formatted`).
  - `uv run --frozen --extra dev mypy` — exit 0 (`Success: no issues found in 148 source files`).
  - `uvx pip-audit@2.9.0 --path .venv/lib/python3.12/site-packages` — exit 0 (`No known vulnerabilities found`; git/local packages `sat-com-topology` and `satgonetem` skipped as expected).
  - `uv run --frozen --extra dev pytest -q --cov=satgonetem --cov-report=term-missing --cov-fail-under=75` — exit 0 (`2679 passed, 1 skipped, 20 deselected`, coverage **90.48%**).
  - `uv run --frozen --extra dev pytest -m benchmark tests/services/test_event_bus_benchmark.py -v -s` — exit 0:
    - `test_topology.json` (140 links): polling median **4.92 ms** vs event_bus median **15.70 ms** (**3.19x**).
    - `iridium_topology.json` (204 links): polling median **7.66 ms** vs event_bus median **23.62 ms** (**3.08x**).
- **Tradeoffs & known limitations**:
  - `NetworkConfig.use_event_bus` remains `False` by default because upstream `sat_com_topology` invokes `asyncio.run()` per event (~3x slower per tick than vectorized polling). Flipping the default should wait for upstream synchronous or batched event dispatch.
  - Docker / root GoNetEm integration tests (`-m integration`) were not run in this environment.
  - `GroundObjectLink` events (`GOL_*`) and `TO_UPDATED` are not published by upstream `sat_com_topology` v5.0.5; initial sync and `_sync_node_positions()` cover them.
