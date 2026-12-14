# 0017 — End-to-End IPv6 Routing and Traffic

- Status: Implemented
- Date: 2026-12-14
- Implementation date: 2026-12-14
- Depends on: [0011 — Optional dual-stack IPv6 addressing](0011-ipv6-addressing.md), [0004 — Routing subsystem](0004-routing.md), [0005 — Traffic subsystem](0005-traffic.md), [0010 — Wave 1 experiment platform and link controls](0010-wave1-experiment-platform.md)
- Supersedes: none

## Context

[Spec 0011](0011-ipv6-addressing.md) added optional dual-stack IPv6 ULA
addressing (`NetworkConfig(ipv6_enabled=True)`), allocating `/64` node blocks,
`/128` loopbacks, and `/127` point-to-point link pairs and pushing them to
containers. However, routing daemons, traffic tools, connectivity checks, and
YAML scenarios remain IPv4-only:

- `RoutingEntry` rejects `protocol="ipv6"` and prefixes above `32`.
- `Node` only tracks `ipv4_routing_table` and `ipv4_previous_routing_table`.
- `StaticRoutingDaemon` / `StaticRoutePlanner` only compute and install IPv4
  `/32` loopback routes.
- `OSPFDaemon` and `ISISSRDaemon` only emit IPv4 FRR configurations and only
  push IPv4 addresses via `commands.assign_ips()`.
- `PingConfig`/`PingFlow`/`run_ping`, `Iperf3Config`/`Iperf3Flow`/`run_iperf3_flow`,
  `build_connectivity_matrix`, and `Scenario` `TrafficSpec` only target
  `loopback.ipv4` and IPv4 command flags.

Completing IPv6 routing and traffic turns `ipv6_enabled=True` into a full
end-to-end dual-stack capability while preserving byte-for-byte IPv4 behavior
when IPv6 is disabled.

## Engineering principles

- **KISS**: Extend the existing `RoutingEntry`, `StaticRoutingDaemon`,
  `OSPFDaemon`, `ISISSRDaemon`, `PingConfig`, `Iperf3Config`,
  `build_connectivity_matrix`, and `TrafficSpec` contracts with minimal
  address-family parameters (`protocol="ipv4"|"ipv6"`, `ip_version=4|6`)
  instead of duplicating classes or daemons.
- **DRY**: Compute Dijkstra shortest paths once per tick in
  `StaticRoutePlanner` and derive both IPv4 and IPv6 routing tables from the
  same next-hop map. Centralize loopback IP resolution by `ip_version` in one
  shared helper (`resolve_loopback_ip`) used by `ping`, `iperf3`, and
  connectivity checks.
- **SOLID & Separation of concerns**:
  - `satgonetem/models/` and `satgonetem/utils/ip_utils.py` stay pure domain
    data and validation.
  - `satgonetem/routing/` owns dual-stack route planning, FRR configuration
    generation, and route-batch installation.
  - `satgonetem/traffic/` and `satgonetem/connectivity.py` own command
    construction and address-family resolution without depending on
    `TopologyManager`.
  - `satgonetem/experiment/` validates `ip_version` at the YAML boundary and
    delegates execution to `TopologyManager`.
- **YAGNI**:
  - Deferred: SRv6 / IPv6 MPLS in `SRMPLSDaemon` and `P4Daemon`.
  - Deferred: `iperf2` and `hping3` IPv6 support (`hping3` does not support
    IPv6).
  - Deferred: IPv6-only mode (IPv4 remains always enabled; IPv6 is dual-stack).
  - Deferred: DHCPv6, SLAAC, NDP tuning, or IPv6 multicast routing.

## Requirements

1. **Pure models and IP utilities (`ip_utils.py`, `routing_entry.py`, `node.py`)**:
   - `IPUtils` MUST provide `is_valid_ipv6(ip)` and
     `summarize_ipv6_address(ip_address, prefix)` using `ipaddress`.
   - `RoutingEntry` MUST accept `protocol="ipv4"` (default) and
     `protocol="ipv6"`, validating prefixes `0..32` for IPv4 and `0..128` for
     IPv6, and storing `self.protocol` in both `__init__` and
     `from_validated(..., protocol="ipv4")`.
   - `Node` MUST initialize `ipv6_routing_table: list[RoutingEntry]` and
     `ipv6_previous_routing_table: list[RoutingEntry]`.
2. **Static dual-stack routing (`static_route_ops.py`, `static_route_planner.py`, `static_daemon.py`, `commands.py`)**:
   - When `topology.ipv6_enabled` is `False` (or absent), static routing
     behavior and emitted commands MUST remain unchanged.
   - When `topology.ipv6_enabled` is `True`, `StaticRoutePlanner` MUST compute
     `/128` loopback routes with `protocol="ipv6"` and `interface.peer.ipv6`
     gateways alongside IPv4 `/32` routes, reusing the single Dijkstra pass.
   - Missing IPv6 loopback or peer interface addresses when `ipv6_enabled=True`
     MUST raise a clear `ValueError`.
   - `StaticRoutingDaemon` MUST diff and install both IPv4 and IPv6 routes via
     `RouteInstall` (and via `ip -force -batch -` + `ip -6 -force -batch -` on
     the legacy fallback path), and `remove()` MUST delete and clear both
     tables.
   - `commands.assign_ips(node)` MUST also push IPv6 interface/loopback
     addresses when present on `node`, and `commands.enable_ipv6_forwarding(node)`
     MUST enable `net.ipv6.conf.all.forwarding=1`.
3. **FRR dynamic dual-stack routing (`ospf_daemon.py`, `isis_sr_daemon.py`)**:
   - When `topology.ipv6_enabled` is `False`, generated FRR configs MUST remain
     byte-for-byte identical.
   - When `topology.ipv6_enabled` is `True`:
     - `OSPFDaemon` MUST enable IPv6 forwarding, emit `ipv6 forwarding`,
       `ipv6 ospf6 area` / `ipv6 ospf6 passive` on `lo`, `ipv6 ospf6`
       point-to-point/timer/area directives on transit interfaces, and a
       `router ospf6` block with `ospf6 router-id` and `redistribute connected`.
     - `ISISSRDaemon` MUST enable IPv6 forwarding, emit `ipv6 forwarding`, and
       add `ipv6 router isis <instance>` to `lo` and all transit interfaces.
4. **IPv6 traffic tools and connectivity (`flow.py`, `ping_utils.py`, `iperf3_*.py`, `connectivity.py`, `topology_satcom.py`)**:
   - `PingConfig` and `Iperf3Config` MUST accept `ip_version: int = 4`
     (validated to `4` or `6`, raising `ValueError` otherwise).
   - `PingConfig.build_command()` MUST include `-6` when `ip_version == 6`.
   - `Iperf3Config.build_client_command()` MUST include `-6` when
     `ip_version == 6`.
   - `PingFlow`, `run_ping`, `Iperf3Flow`, and `run_iperf3_flow` MUST bind to
     and target `loopback.ipv6` when `ip_version == 6`, raising `ValueError` if
     an endpoint lacks an IPv6 loopback.
   - `_is_iperf3_server_listening()` MUST bracket IPv6 addresses
     (`[addr]:port`) for `ss -ltn` probing.
   - `build_connectivity_matrix()` and `TopologyManager.connectivity_matrix()`
     MUST accept `ip_version: int = 4` (validated to `4` or `6`).
5. **YAML scenarios and runner (`scenario.py`, `runner.py`)**:
   - `TrafficSpec` MUST accept optional `ip_version: int = 4` (validated to `4`
     or `6`), serialize it when round-tripping, and reject `ip_version: 6` in
     `Scenario` validation when `network.ipv6_enabled` is explicitly `False`.
   - `ExperimentRunner._create_flow()` MUST forward `spec.ip_version` to
     `PingConfig` and `Iperf3Config`.

## Acceptance criteria

- All new unit tests for IPv6 models, static routing, OSPFv3, IS-ISv6, ping,
  iperf3, connectivity matrix, and YAML scenarios pass.
- All existing IPv4 tests pass unchanged.
- `uv run --frozen --extra dev ruff check satgonetem tests` exits 0.
- `uv run --frozen --extra dev ruff format --check satgonetem tests` exits 0.
- `uv run --frozen --extra dev mypy` exits 0.
- `uv run --frozen --extra dev pytest -q --cov=satgonetem --cov-report=term-missing --cov-fail-under=75` exits 0.
- Principle check: no duplicated Dijkstra or loopback-resolution logic, pure
  domain models stay free of I/O, and deferred capabilities remain out of scope.

## Non-goals

- SRv6 / IPv6 MPLS in `SRMPLSDaemon` or `P4Daemon`.
- IPv6 support in `iperf2` or `hping3`.
- IPv6-only addressing without IPv4.
- Modifying GoNetEm server protobufs or upstream `sat_com_topology`.

## Risks and mitigations

- **Legacy `ip -batch` IPv6 handling**: Some iproute2 builds require `-6` for
  IPv6 route lines. Split IPv4 and IPv6 batch lines in `_exec_batch` so IPv4
  uses `ip -force -batch -` and IPv6 uses `ip -6 -force -batch -`.
- **Container IPv6 forwarding**: Linux containers default `net.ipv6.conf.all.forwarding=0`.
  Enable forwarding explicitly in FRR daemons and `StaticRoutingDaemon` when
  `ipv6_enabled=True`.
- **Backwards compatibility of `to_json()` / `to_dict()`**: Keep existing
  IPv4 output shapes compatible with pinned characterization tests.

## Verification

```bash
uv run --frozen --extra dev pytest -q tests/models/test_routing_entry.py tests/routing/ tests/traffic/ tests/test_connectivity.py tests/experiment/
uv run --frozen --extra dev ruff check satgonetem tests
uv run --frozen --extra dev ruff format --check satgonetem tests
uv run --frozen --extra dev mypy
uv run --frozen --extra dev pytest -q --cov=satgonetem --cov-report=term-missing --cov-fail-under=75
```

## Completion report

- **Changed modules:**
  - `satgonetem/utils/ip_utils.py`: added `is_valid_ipv6()` and `summarize_ipv6_address()`.
  - `satgonetem/models/routing_entry.py`, `satgonetem/models/node.py`: added `protocol="ipv6"` (`0..128` prefix validation, `from_validated(..., protocol=...)`) and `Node.ipv6_routing_table` / `Node.ipv6_previous_routing_table`.
  - `satgonetem/routing/commands.py`: added `build_ipv6_batch_command()`, `encode_ipv6_batch()`, `enable_ipv6_forwarding()`, and dual-stack `assign_ips()`.
  - `satgonetem/routing/static_route_ops.py`, `static_route_planner.py`, `static_daemon.py`: dual-stack `/128` IPv6 static routing reusing the single Dijkstra pass, `RouteInstall` + split `ip -force -batch -` / `ip -6 -force -batch -` legacy fallback, and dual-stack teardown.
  - `satgonetem/routing/ospf_daemon.py`, `isis_sr_daemon.py`: optional OSPFv3 (`router ospf6` / `ipv6 ospf6`) and IPv6 IS-IS (`ipv6 router isis`) + IPv6 forwarding when `ipv6_enabled=True`.
  - `satgonetem/traffic/flow.py`, `ping_utils.py`, `iperf3_config.py`, `iperf3_io.py`, `iperf3_runner.py`, `iperf3_flow.py`: shared `validate_ip_version()` / `resolve_loopback_ip()`, `ip_version: int = 4` on `PingConfig` and `Iperf3Config`, `-6` flags, and bracketed IPv6 listener probes (`[addr]:port`).
  - `satgonetem/connectivity.py`, `satgonetem/services/topology_satcom.py`: `ip_version: int = 4` on `build_connectivity_matrix()` and `TopologyManager.connectivity_matrix()`.
  - `satgonetem/experiment/scenario.py`, `runner.py`: `TrafficSpec.ip_version` validation, scenario cross-check against `network.ipv6_enabled: false`, and runner forwarding.
- **Tests:**
  - `tests/models/test_routing_entry_ipv6.py`, `tests/routing/test_ipv6_routing.py`, `tests/traffic/test_ipv6_traffic.py` (36 new tests).
  - Full suite: `uv run --frozen --extra dev pytest -q --cov=satgonetem --cov-report=term-missing --cov-fail-under=75` — 2716 passed, 1 skipped, 20 deselected; 90.58% coverage.
  - Static checks: `ruff check satgonetem tests` (pass), `ruff format --check satgonetem tests` (pass), `mypy` (pass, 148 source files).
- **Documentation:** Updated `README.md`, `docs/addressing.md`, `docs/routing.md`, `docs/traffic.md`, `docs/experiment.md`, and `docs/specs/README.md`.
- **Unverified assumptions:** Live Docker/GoNetEm container execution with OSPFv3 (`ospf6d`), IS-ISv6 (`isisd`), `ping -6`, and `iperf3 -6` was not run in this environment; all behavior is verified via deterministic unit tests.
