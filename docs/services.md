# TopologyManager Internals

`TopologyManager` is assembled from ten mixins, each owning one concern. The
public API is listed in [TopologyManager public API](topology_manager_api.md);
this document explains how the pieces fit together, the order in which they
run, and where to hook in.

Use this page when you need to:

- understand what happens on one simulation tick;
- debug ordering or state-flag problems;
- write a custom routing daemon or connection strategy;
- decide which mixin method to call for a lifecycle operation.

Link identity/diff planning lives in `services.topology_link_plan`; simulation
tick timing lives in `services.simulation_timing`; the `LinkBackend` protocol
in `services.link_backend` lets tests replace the launcher.

`topology_satcom.py` is the public facade. Its leaf collaborators are
`services.network_config` (`NetworkConfig` and config copy helpers),
`services.topology_persistence` (runtime-state/file codec),
`services.satcom_project` (simulation loading and tick validation),
`services.satcom_link_factory` (SatCom/test link construction), and
`services.topology_graph` (graph view and change hashes). Import
`TopologyManager` and `NetworkConfig` from `satgonetem.services.topology_satcom`
as before; the old private method names remain as delegators for compatibility.

## Composition

```python
class TopologyManager(
    TopologySyncMixin,          # initial sync and per-tick topology update
    LinkOpsMixin,               # add/update/delete links + stats
    InterfaceMgrMixin,          # IPv4 + optional IPv6 plans, interfaces, address push
    NetworkLifecycleMixin,      # start/stop/force-stop, fast_start
    SimulationLoopMixin,        # background tick loop, lock, time jumps
    RoutingManagerMixin,        # daemon selection and lifecycle
    TrafficTestingMixin,        # ping/iperf3/hping3 fan-out
    DiagnosticsMixin,           # monitoring, tcpdump, terminals, summaries
    ControllerMixin,            # out-of-band management plane
    BackendControlMixin,        # raw restart/pause/capture/status/snapshot controls
):
    ...
```

All mixins assume they are composed onto an object exposing the shared state
described below. Several use `getattr`/`setdefault`, so lightweight test
harnesses can compose a subset of the mixins without calling
`TopologyManager.__init__`.

## `NetworkConfig`

`NetworkConfig` is a dataclass passed to the constructors. Every field has a
default; `TopologyManager` copies the values onto instance attributes.

```python
from satgonetem.services.topology_satcom import NetworkConfig, TopologyManager

config = NetworkConfig(
    update_time=1,
    routing="static",
    isl_link_capacity=50_000,
    gnd_link_capacity=100_000,
    gonetem_server="localhost:10110",
)
topology = TopologyManager.from_file("topology_files/iridium_topology.json")
```

### General settings

| Field | Default | Meaning |
|---|---|---|
| `project_name` | `None` | Base project name; falls back to the simulation manager's name or `"Constellation"`. A Unix timestamp is appended for uniqueness |
| `update_time` | `5` | Tick interval in seconds |
| `protocol` | `"ipv4"` | Network-layer protocol label |
| `routing` | `"static"` | Default routing method |
| `satellite_image` | `"jariassuarez/sgnt:satellite"` | Satellite container image |
| `network_launcher` | `"GONETEM"` | Backend name resolved through the launcher registry; see [Network Launchers](launchers.md) |
| `gonetem_server` | `"localhost:10110"` | GoNetEm gRPC endpoint |
| `use_budget` | `False` | Enable link-budget capacity computation for ground-station links |

### Link capacities and queues

| Field | Default | Unit |
|---|---|---|
| `gnd_link_capacity` | `100000` | kbps |
| `isl_link_capacity` | `100000` | kbps |
| `ground_object_link_capacity` | `100000` | kbps |
| `link_netem_limit` | `1000` | packets; `0` = server default |
| `link_txqueuelen` | `1000` | packets; `0` = server default |
| `link_loss_percent` | `0.0` | percent, 0–100; default for new links |
| `link_jitter_ms` | `0` | milliseconds; default for new links |

`link_netem_limit` and `link_txqueuelen` are validated in `__post_init__`:
they must be integers (not bools) in `[0, 1_000_000]`. The upper bound matches
the GoNetEm server's `maxQueuePackets`. `link_loss_percent` must be a finite
number in `[0, 100]`; `link_jitter_ms` must be a non-negative integer.

### Data-plane addressing

| Field | Default |
|---|---|
| `ground_station_pool` | `10.0.0.0/10` |
| `satellite_pool` | `10.128.0.0/9` |
| `user_terminal_pool` | `10.64.0.0/10` |
| `ground_station_prefix_len` | `20` |
| `satellite_prefix_len` | `27` |
| `user_terminal_prefix_len` | `20` |

Optional dual-stack IPv6 fields (disabled by default):

| Field | Default |
|---|---|
| `ipv6_enabled` | `False` |
| `ipv6_ground_station_pool` | `fd00:1::/40` |
| `ipv6_satellite_pool` | `fd00:2::/40` |
| `ipv6_user_terminal_pool` | `fd00:3::/40` |
| `ipv6_ground_station_prefix_len` | `64` |
| `ipv6_satellite_prefix_len` | `64` |
| `ipv6_user_terminal_prefix_len` | `64` |

Prefix lengths must be integers in `[0, 128]`; `ipv6_enabled` must be a real
bool. When enabled, the pools are validated by constructing `Ipv6AddressPlan`
in `__post_init__` (address family, private/ULA space, fit, and overlap).
`NetworkConfig.from_mapping(values, base=None)` merges overrides over a base
config and rejects unknown field names; use it for scenario configs.

See [IPv4 and IPv6 Addressing](addressing.md) for allocation rules.

### Controller plane

| Field | Default |
|---|---|
| `controller_veth_host` | `"veth-host"` |
| `controller_veth_peer` | `"veth-controller"` |
| `controller_host_ip` | `"248.0.0.2"` |
| `controller_subnet_prefix` | `16` |
| `controller_bridge_name` | `"Controller"` |
| `controller_node_iface_pattern` | `"eth{node_id}"` |

See [Controller Plane](controller.md) for the full workflow.

> **Launcher selection:** `start_gonetem()` resolves `network_launcher`
> through `satgonetem.launchers.registry.create_launcher`. Register a custom
> backend with `register_launcher()` before starting; `GONETEM` is the default.
> See [Network Launchers](launchers.md).

## Constructors and persistence

| Entry point | Use |
|---|---|
| `TopologyManager.from_satcom(project, network_config=None)` | Build from a `SimulationProperty` in memory (no YAML files) |
| `TopologyManager.from_simulation_manager(sm, network_config=None)` | Wrap an existing `SimulationManager` |
| `TopologyManager.from_file(path)` | Load a JSON file written by `to_file()` |
| `topology.to_file(path, network_config=None)` | Persist a reproducible topology |

`from_satcom()` calls `create_and_load_simulation()` and constructs the
manager, which immediately runs the initial sync. `from_file()` also restores
embedded ground-object CSV files into a temporary directory and rewrites the
`data_file` paths before building the project. Files produced from a live
`SimulationManager` include a `runtime_state` section so programmatically
added satellites, ground stations, user terminals, points of presence and
their links survive a round trip.

### Registering a routing daemon

```python
from satgonetem.routing.base_daemon import RoutingDaemon
from satgonetem.services.topology_satcom import TopologyManager

class MyDaemon(RoutingDaemon):
    def init(self, max_workers=4) -> bool: ...
    def update(self, new_links, max_workers=4) -> None: ...
    def remove(self, node=None, max_workers=4) -> None: ...

TopologyManager.register_routing_daemon("my-method", MyDaemon)
```

Registration is class-wide and must happen before construction. Built-in
names (`static`, `dynamic-ospf`, `dynamic-isis`, `sr-mpls`) cannot be
overridden and raise `ValueError`. A custom name that was already registered
is replaced by the new class. The daemon class must subclass `RoutingDaemon`
or `TypeError` is raised.

## Initialization order

`TopologyManager.__init__` does, in order:

1. Store `simulation_manager`, check that its time manager has a tick action.
2. Apply `NetworkConfig` to instance attributes.
3. Create `NetworkXAdapter`.
4. Initialize empty `satellites`, `ground_stations`, `links`, `interfaces`.
5. Initialize time state, flags, locks, and the routing/strategy registries.
6. Run `init()`:
   1. `_sync_satellites()` — build `Satellite` wrappers in parallel.
   2. `_sync_ground_stations()` — build `GroundStation` wrappers.
   3. `_sync_links()` — build `Link` wrappers and mark stale links.
   4. `_initialize_address_plan()` — build the topology-wide IPv4 plan and,
      when `ipv6_enabled`, the IPv6 plan; assign loopbacks for both families
      and pre-allocate every link slot in both plans before mutating nodes.
   5. `_assign_interfaces_to_nodes()` — create the two interfaces for each
      link and assign IPv4 `/31` (and IPv6 `/127` when enabled) addresses.
   6. `_add_loopback_interfaces_to_list()` — add loopbacks to `interfaces`.
   7. `check_for_updates()` — seed the change-detection hashes.

The plan is built before containers start. No command is sent to a container
during initialization; `set_ip_addresses()` pushes the planned addresses
later.

## Shared state

| Attribute | Meaning |
|---|---|
| `satellites` | `dict[int, Satellite]` keyed by numeric ID |
| `ground_stations` | `dict[int, GroundStation]` keyed by numeric ID |
| `links` | `dict[frozenset[str], Link]` keyed by the two node names |
| `interfaces` | Flat list of every `Interface`, including loopbacks |
| `interface_version` | Incremented whenever interfaces are added or removed |
| `address_plan` | `Ipv4AddressPlan` or `None` before init |
| `address_plan_v6` | `Ipv6AddressPlan` when IPv6 is enabled, otherwise `None` |
| `status` | Simulation manager is live/usable |
| `gonetem_is_on` | Backend project is open |
| `routing_initiated` | `init_routing()` succeeded and routes are installed |
| `running` | Background simulation loop is active |
| `current_time_step` | Number of ticks applied since the start |
| `initial_sync` | Internal first-sync marker |
| `launcher` | Active `NetworkLauncher` or `None` |
| `hil_manager` | Optional `HILManager` |
| `project_id`, `client`, `request` | Set by the launcher after startup |
| `last_simulation_error` | Most recent loop-tick exception |
| `_simulation_lock` | `RLock` serializing topology mutations |
| `_lifecycle_lock` | `Lock` serializing start/stop |

Status flags are not independent: `stop_gonetem()` clears `status`,
`gonetem_is_on`, and `routing_initiated`, resets `routing_method`, and removes
the routing daemon. `launcher`, `project_id`, `client`, and `request` are
cleared only when project teardown succeeds. If the graceful close fails and
the forced fallback does not report success, they are retained and
`_pending_force_close` is set so the next `stop_gonetem()` retries the forced
close directly.

## Locking model

One reentrant lock, `_simulation_lock`, serializes **every** topology
mutation:

- the background loop tick;
- `next_step()`;
- `move_to_time()`;
- `simulate_link_failure()`;
- `init_routing()` / `delete_routing()`;
- routing-daemon removal in `stop_gonetem()` / `force_stop_gonetem()`.

API mutations block until an in-flight tick finishes; they are not queued or
rejected. The lock is reentrant because `next_step()` and `move_to_time()`
call `update_simulation()`, which acquires it again. It is deliberately
separate from `_lifecycle_lock`, which `stop()` holds while joining the loop
thread; using one lock would deadlock the joining thread.

## Per-tick pipeline

`update_simulation(advance_timestep=True)` is the tick body. It runs while
holding `_simulation_lock`:

1. **Advance time** — call `time_manager.tick(update_time)` and then
   increment `current_time_step` (in a `finally`) only if simulation time
   actually advanced. The sat_com tick updates time before running its
   actions, so a failing action has still consumed that step and the counter
   must reflect it. The sat_com tick action updates the simulation manager's
   objects.
2. **Sync positions** — copy satellite and ground-station positions from
   `satcom_object`.
3. **Sync links** — by default (`NetworkConfig.use_event_bus=False`), one pass
   over `simulation_manager.get_all_links()`:
   - create missing `Link` wrappers;
   - refresh `satcom_object`, `is_active` (respecting both `disabled` and
     optical `temporary_unavailable`), `to_add`/`to_remove`, and optical
     metadata (`optical_metrics`, `temporary_unavailable`, `recovery_time`,
     including `InterSatelliteLinkDirection.INTER_SHELL`);
   - compute distances in a vectorised batch;
   - mark links missing from the simulation manager for removal.

   When `NetworkConfig(use_event_bus=True)` is set (Spec 0015), `TopologyManager`
   wires a `sat_com_application.event_bus.bus.EventBus` and
   `SatComEventBridge` (`satgonetem/services/satcom_event_bridge.py`) before
   loading the simulation. Each tick drains the coalesced `TickDelta` (created,
   updated, removed ISL/GSL/UTL links), reuses event-supplied `distance_km` and
   `elevation_deg`, updates optional `Link` telemetry fields (`elevation_deg`,
   `estimated_duration_s`, `estimated_disconnection_time`,
   `temporary_unavailable`, `recovery_time`), records `last_tick_event_counts`
   (included as `link_events` in `MetricsCollector.sample()`), and notifies
   observers registered via `add_topology_event_listener()`. `use_event_bus`
   defaults to `False` because upstream `sat_com_topology` currently invokes
   `asyncio.run()` per published event (~3x slower per tick than vectorized
   polling on 140–204 links).
4. **Delete stale links first** — HIL handovers reuse bridge/interface names,
   so the old link must be gone before the replacement is created.
5. **Apply additions and updates** — through `bulk_link_operations()` (the
   gRPC backend) and `_perform_local_link_operations()` (interface objects).
6. **Refresh routing** — only when routing was initialized and something
   changed. The daemon's `update()` receives the newly added links.
7. **Sync interface state** — copy each link's `is_active` onto its two peer
   interfaces.

A tick that raises is logged with its traceback, stored in
`last_simulation_error`, and retried on the next tick; the loop does not die.
Read the error with `get_last_simulation_error()`.

`next_step()` is the synchronous equivalent of one loop iteration and returns
the elapsed seconds (or `0.0` for a non-positive measurement).

## Lifecycle

Recommended order:

```python
topology = TopologyManager.from_file("topology_files/iridium_topology.json")
topology.start_gonetem()        # containers + links
topology.set_ip_addresses()     # push planned IPv4 addresses
topology.init_routing("static") # install routes
topology.start()                # background tick loop
...
topology.stop()                 # stop the loop
topology.stop_gonetem()         # close the project
```

`start_gonetem(controller=False)`:

- returns `None` if already started;
- raises `RuntimeError` before creating a new launcher when a previous failed
  stop retained one, instead of silently overwriting it;
- builds a `GoNetEmLauncher`;
- filters HIL-managed nodes and links out of the software launch;
- calls `start_containers()` then `wire_links()` (a no-op for GoNetEm);
- wires HIL links through `hil_manager.wire_links()`;
- sets `status` and `gonetem_is_on`, records `start_time_`.

On failure it force-closes the project, resets the three flags, and re-raises.
The launcher is cleared only when the forced close returns `True`; if it
returns `False`, the launcher is retained, `_pending_force_close` is set, and
`stop_gonetem()` can retry the cleanup.

`stop_gonetem()`:

- stops the loop if running;
- stops active traffic flows with a bounded wait (5 s per live thread). Each
  flow is isolated, so one status or stop error does not abort the rest of
  teardown; flows whose thread is still alive after the wait (or whose
  liveness cannot be checked) stay in `_active_flows` for a later retry;
- removes the routing daemon with `remove()` while the project containers
  still exist, logs a removal error without aborting, then clears
  `routing_daemon` and `routing_initiated`;
- tears down HIL links;
- closes the launcher project. If `close_project()` fails, it logs the error
  and calls `force_close_project()` as a fallback; the fallback counts as
  successful only when it returns `True`;
- when a previous stop retained the launcher, skips the graceful close (its
  client is already gone) and calls `force_close_project()` directly;
- sets `status`, `gonetem_is_on`, and `routing_initiated` to false and clears
  `routing_method`; clears `launcher`, `project_id`, `client`, and `request`
  only when project close succeeded or the force-close fallback returned
  `True`.

It may raise a HIL teardown error after the rest of the teardown has completed,
even when the project close also failed. If both `close_project()` and the
force-close fallback fail (or the fallback does not report success),
`launcher` and the project handles are retained and the close error is raised
after cleanup so the caller can retry `stop_gonetem()`. On that retry only the
forced close runs; if it still does not return `True`, the handles stay
retained, `_pending_force_close` stays set, and a `RuntimeError` is raised.

`force_stop_gonetem()` performs the loop/flow teardown, removes the routing
daemon best-effort, then runs HIL teardown and
`force_close_project()`. It emits a `ResourceWarning` and always clears the
launcher, project handles (`project_id`, `client`, `request`), routing daemon,
and status flags without the close-retry retention. It is meant for recovery.

`set_ip_addresses(satellites=True, ground_stations=True)` requires
`address_plan` to exist. It calls `set_ipv4s_for_all_nodes()`; when
`ipv6_enabled` it also calls `set_ipv6s_for_all_nodes()` with the same flags.
Both families are attempted even if one raises, and failures are re-raised
after both attempts. It returns the elapsed seconds.

`fast_start(routing_method="static")` is `start_gonetem()` +
`set_ip_addresses()` + `init_routing()` in one call. Call `start()` to run the
simulation loop. Fast startup raises if address assignment or routing
initialization fails and attempts to close any GoNetEm project it just opened.

## TopologySyncMixin

Public methods: `init()` and `update_simulation()`.

Internals worth knowing:

- **Link key** is `frozenset({"Sat0", "Gnd1"})`, independent of endpoint
  orientation. `Link.__eq__` uses the same rule.
- **Link activity** comes from the sat_com link's `is_active`, falling back to
  `not disabled`. A change sets `to_add` or `to_remove` accordingly.
- **Removal detection** compares the current key set with `self.links`; keys
  that disappeared are marked `to_remove`.
- **Distance refresh** uses `distance_3d_km_many()` for all real links in one
  batch, then `update_distance_and_delay()`.
- **Initial sync** creates wrappers only. New links are not marked `to_add`
  during the initial pass unless `initial_sync`/`add_anyway` is set; startup
  uses the full active link list instead of the flags.

## InterfaceMgrMixin

Owns the topology-wide address plan and interface construction.

- `_initialize_address_plan()` registers nodes in sorted-ID order, assigns
  loopbacks, and pre-allocates link slots in canonical order. When
  `ipv6_enabled` is set, both plans are validated and fully pre-allocated
  before any node is mutated, so a failure leaves node state untouched.
- `_build_interfaces_from_link()` is idempotent: a link that already has
  peer interfaces returns immediately. Both address families are allocated
  before interfaces are created; a failure rolls back newly allocated slots
  and any partially created interfaces.
- Interface types are inferred from node-name prefixes: `Gnd`–`Gnd` is
  `GroundObjectLink`, one `Gnd` is `GroundStationLink`, otherwise
  `InterSatelliteLink`.
- `set_ipv4s_for_all_nodes()` applies addresses per node in parallel, collects
  all failures, and raises one `RuntimeError` naming the failed nodes after
  every node has been attempted. `set_ipv6s_for_all_nodes()` follows the same
  contract for IPv6.
- `get_all_links_usage()` returns `[]` unless GoNetEm is running and monitor
  files are readable; otherwise it delegates to `monitor_links()`. Idle links
  are explicit zero-valued rows, so an empty result means the monitor is
  unavailable rather than idle.

## LinkOpsMixin

`bulk_link_operations(to_add=True, to_update=True, to_del=True, ...)`
returns a statistics dictionary with these keys:

| Key group | Keys |
|---|---|
| Counts | `added_count`, `updated_count`, `deleted_count`, `update_error_count` |
| Add | `add_time_total`, `add_time_wall`, `add_time_per_link` |
| Update | `update_time_total`, `update_time_wall`, `update_time_per_link` |
| Delete | `delete_time_total`, `delete_time_wall`, `delete_time_per_link` |
| Side output | `links_to_add` |

The add, update, and delete counters track operations selected for processing.
Tick diagnostics label these as attempts and report update failures separately.

Update semantics:

- Non-HIL links go through `LinkUpdateMany` in one batch; the server takes a
  single topology write lock.
- If the launcher lacks `update_links()` or the server reports
  `UNIMPLEMENTED`, updates fall back to per-link `update_link()`.
- Other gRPC errors propagate; a burst is never silently dropped.
- HIL links always use the per-link path and are handled by `HILManager`.

Add/delete run concurrently in a thread pool. After the backend operations,
`_perform_local_link_operations()` updates the local interface objects:
removals run sequentially (shared list mutation), add/update flag work runs in
parallel, and removed links are cleaned from `self.links`, `self.interfaces`,
and both address plans (`address_plan` and, when present, `address_plan_v6`),
so later links can reuse the released slots.

Local helpers such as `_execute_link_add/update/delete` dispatch to
`HILManager` when the link is HIL-managed and otherwise call the launcher.
They catch `RuntimeError`/`OSError` and log rather than raise.

## NetworkLifecycleMixin

Public methods: `start_gonetem`, `stop_gonetem`, `force_stop_gonetem`,
`set_ip_addresses`, `fast_start`.

Private helpers used by teardown:

- `_stop_simulation_loop()` — stop the loop if the thread is alive.
- `_stop_active_flows()` — call `stop()` on every running/pending flow and
  join its thread for at most 5 seconds.

Teardown must not leave stale state: even when stop fails, the
`finally` blocks clear `launcher`, `status`, and `gonetem_is_on`.

## SimulationLoopMixin

Public methods:

| Method | Behaviour |
|---|---|
| `start()` | Create a daemon thread running `_loop`; no-op if already running; raises `RuntimeError` if no project is loaded |
| `stop()` | Set the stop event, clear `running`, join the thread |
| `next_step()` | Acquire the simulation lock and call `update_simulation()`; returns elapsed seconds |
| `speed_up()` / `speed_down()` | Multiply `update_factor` by 0.9 / 1.1, clamped to `[0.01, 10.0]` |
| `set_update_time(seconds)` | Clamp to at least 1 second |
| `move_to_time(new_time)` | Set the time manager, execute actions, recompute `current_time_step`, rebuild routing; all under the lock |
| `rebuild_routing_for_current_timestep()` | Call the active daemon's `update([])` when routing is initialized and the topology is running |
| `simulate_link_failure(links)` | Remove one or more links from the simulation manager, then refresh topology; all under the lock |
| `get_last_simulation_error()` | Return the most recent tick exception or `None` |

The loop period is `update_time × update_factor` seconds. It polls the stop
event in 0.2-second slices, so `stop()` is responsive even with long tick
intervals. A tick failure is recorded and retried; the thread only exits when
the stop event is set.

`simulate_link_failure()` accepts only sat_com link types
`InterSatelliteLink`, `GroundStationLink`, and `UserTerminalLink`; other
types raise `AttributeError`. It is transactional: if a removal or the
follow-up update fails, already-removed links are recreated in reverse order
and a compensating topology update is attempted before the error is re-raised.

## RoutingManagerMixin

- `init_routing(routing_method="", max_workers=MAX_WORKERS)` tears down any
  existing daemon, instantiates the requested one (built-in or registered),
  calls `init()`, and stores it on `routing_daemon`. It returns elapsed
  seconds or `-1.0` on failure. Unknown methods and daemon construction or
  initialization errors are reported as `-1.0` and never leave a
  half-initialized daemon installed.
- `delete_routing()` calls `remove()` and clears the daemon and flags even when
  `remove()` raises; returns `-1.0` if routing was not initialized.
- Both lifecycle methods hold the simulation lock, so they serialize with the
  simulation loop tick and API-driven topology mutations.
- `get_path_between_nodes(source, target)` runs `networkx.shortest_path()` on
  `get_current_graph()` using the `weight` attribute. Endpoints must be
  `GroundStation` or `Satellite` instances (subclasses included); nodes missing
  from the graph or disconnected return an empty path. It is a diagnostic
  helper, not the active daemon's forwarding table.
- `get_allowed_routing_methods()` returns the built-ins plus registered names.

`get_current_graph()` rebuilds a NetworkX graph from the simulation manager,
drops edges whose link is inactive or whose sat_com link is disabled, and
assigns weights according to `self.preference`:

| Preference | Edge weight |
|---|---|
| `hops_prefer_ISLs` | 1, or 0.5 for ISLs |
| `hops_no_preference` | 1 |
| `latency_prefer_ISLs` (default) | distance in km, ×0.1 for ISLs |
| `latency_no_preference` | distance in km |

Unknown preferences fall back to `latency_no_preference` with a warning.

See [Routing](routing.md) for the daemon interface and built-in methods.

## TrafficTestingMixin

`ping()`, `run_iperf3()`, and `run_hping3()` accept one node or a list for
each endpoint, create the Cartesian product of flows, start each in its own
thread, and return immediately. Every flow is appended to `_active_flows`
*before* it is started, so a startup failure cannot orphan an already-running
flow from `stop_gonetem()`'s bounded cleanup.

The flows must be joined or polled by the caller:

```python
flows = topology.ping(topology.get_ground_stations(), topology.get_satellites()[:2])
for flow in flows:
    flow.join()
    print(flow.results())
```

See [Traffic Utilities](traffic.md) for configuration and result parsing.

## Diagnostics

`DiagnosticsMixin` provides the operational surface:

| Method | Purpose |
|---|---|
| `get_topology_summary()` | Counts of satellites, ground stations, and links |
| `get_node_by_name(name)` / `get_node_by_id(id)` | Node lookup; `None` when absent |
| `get_node_ip_addresses(name)` / `get_node_ifaces(name)` | Planned addresses and named interfaces |
| `execute_command_on(node, command)` | Run a command and return `{"output", "error"}` |
| `monitor_links(debug=False)` | Read `/tmp/interfaces/<project>.<SatN>` JSONL samples and return per-link usage |
| `get_all_links_usage()` | `monitor_links()` when GoNetEm is running, else `[]` |
| `enable_tcpdump_on_satellites(...)` | Start `tcpdump -s 96 -w <dump_dir>/<sat>_<iface>.pcap` per interface |
| `disable_tcpdump_on_satellites(...)` | `pkill tcpdump` in the selected satellites |
| `is_running_tcpdump()` | Probe `pgrep tcpdump` on satellites with containers |
| `open_bash_terminal(node)` | Spawn a local terminal running the NodeExec bridge |
| `get_coverage_percentage(...)` | Delegates to `coverage_percentage_fast()` over current satellites |

`start_gonetem()` starts one Bash usage sampler inside every launched
satellite container, after the links are wired, and `stop_gonetem()` /
`force_stop_gonetem()` stop the samplers before the project is closed. A
sampler failure is logged and skipped; it never aborts network startup.
Samplers write one file per satellite under `/tmp/interfaces/`, named
`<project_name>.<SatN>`. The monitor reads the latest sample via `NodeRun`.
The tcpdump directory and capture files also live inside each node. Use
`capture_interface` for a bounded capture streamed back to the client.

Each file is JSON Lines: every line is one sample, and the **last line** is the
current state. For example:

```json
{"eth1": 272974304, "eth2": 0}
```

Values are bits per second and represent `max(rx_bps, tx_bps)` for that
interface over the interval. The sampler reports every `eth*` interface,
including idle ones as `0`, emits an initial all-zero sample immediately, then
samples once per second. Startup truncates the file and stops any previous
sampler for the same satellite, so restarts do not append stale samples or
leave duplicate processes.

`monitor_links()` maps each `ethN` key to its peer through the satellite's
interface model, with a fallback for legacy `<project>.SatX` / `<project>.GndX`
keys, keeps the maximum value seen for each link, sets both `link.tx` and
`link.rx` to that aggregate, and returns:

```python
[
    {"src": "Sat0", "dst": "Sat1", "value": 272974304,
     "type": "InterSatelliteLink"},
    ...
]
```

The link key is direction-independent and the sampler reports one scalar per
interface, so `link.tx` and `link.rx` carry the same bidirectional maximum;
per-direction rates are not distinguished. Missing files are ignored and
malformed JSON is logged and skipped, so an empty result means the monitor is
unavailable while a zero-valued row means the link is idle.

`debug=True` additionally logs the top 20 links by usage.

`open_bash_terminal()` requires `project_id` (set by the launcher) and one of
`gnome-terminal`, `xterm`, `konsole`, `alacritty`, or `kitty`. The bridge
module is documented in [Utilities](utils.md#interactive-terminal-bridge).

## BackendControlMixin

`BackendControlMixin` exposes optional GoNetEm control RPCs without extending
the `NetworkLauncher` abstract contract. Each method feature-detects the
launcher and raises a clear `RuntimeError` when the backend lacks the
capability.

| Method | Purpose |
|---|---|
| `restart_node(node_name)` | Restart one container and clear its stale handle |
| `stop_all_nodes()` / `start_all_nodes()` | Stop the loop, then bulk node lifecycle |
| `set_interface_state(node_name, interface, up)` | Bring one interface up/down |
| `set_link_state(link, up)` | Both endpoints plus `link.admin_up` |
| `capture_interface(node_name, interface, output=None)` | Capture bytes, atomically write optional output |
| `get_backend_status()` | JSON-serializable node/interface status |
| `save_snapshot(path)` | Atomic project archive snapshot |
| `set_link_impairment(link, loss_percent=None, jitter_ms=None)` | Update loss/jitter and push a verified link update |

`restart_node`, `stop_all_nodes`, `start_all_nodes`, `set_interface_state`,
`set_link_state` and `set_link_impairment` serialize their state/backend
mutation with `_simulation_lock`; `stop_all_nodes` deliberately releases the
lock while the loop thread is joined and reacquires it only for the backend
call. A restarted or restarted-after-stop container returns without addresses,
routes, or qdiscs; reapply them before resuming traffic. `capture_interface` assumes
GoNetEm frames pcap bytes in `CaptureSrvMsg.STDOUT` and always applies a
deadline. See [Network Launchers](launchers.md#backend-controls) for the
backend-level contract and unverified server semantics.

`set_link_state()` refreshes initialized routing after committing the interface
state. If the refresh raises, the new interface state remains applied.

`link.admin_up` and the persisted `disabled`/`is_active` flags survive a
runtime-state save and are applied to the manager and its interfaces on load.
`LinkAdd` has no admin flag, so a link restored with `admin_up=False` still
comes up in the emulator until the first topology tick or explicit
`set_link_state()` pushes the down state. Treat startup admin state as
manager-local until that push happens.

## ControllerMixin

The controller plane is an out-of-band management network and is independent
of the data-plane address plan. The mixin provides:

| Method | Purpose |
|---|---|
| `setup_controller_connection()` | Create the host↔OVS veth pair and attach the peer to `Controller` |
| `setup_controller_addressing()` | Assign controller-plane management addresses to every node |
| `build_controller_ip(node_id)` | Build a management IP from a node ID |
| `build_satellite_ip(id)` | Deprecated alias |
| `get_management_ip(node_id)` | Read back the planned IP |
| `get_management_interface(node_id)` | Read back the interface name |
| `cleanup_controller_connection()` | Delete the veth and OVS port |

The controller helpers run through the injected `CommandRunner` (`sudo ip` and
`docker`/`ovs-vsctl`); they require a running OVS container and host
privileges. See
[Controller Plane](controller.md) for the complete workflow.

## Extension points

| Need | Mechanism |
|---|---|
| New routing protocol | Subclass `RoutingDaemon`, then `TopologyManager.register_routing_daemon()` |
| New ground-to-space selection policy | Register a sat_com connection strategy; see [Utilities](utils.md#custom-connection-strategies) |
| New network backend | Subclass `NetworkLauncher`, register it with `launchers.registry.register_launcher()`, and set `network_launcher` |
| New diagnostics | Add a mixin with access to the shared state, or call `execute_command_on()` / `open_bash_terminal()` |
| Custom link capacity | Set `Link.peer1_capacity` / `peer2_capacity`, enable the link budget, or inject `CapacityStrategy` objects |

## Failure and cleanup rules

- A failed `start_gonetem()` force-closes the project and resets all startup
  flags. The launcher is retained when the forced close returns `False`, so
  `stop_gonetem()` can retry the cleanup instead of silently dropping the
  handle.
- A failed `stop_gonetem()` still resets the status flags and clears
  `routing_method`; it re-raises the HIL teardown error after cleanup. The
  launcher and project handles are cleared when project close succeeds or the
  force-close fallback returns `True`, and retained when that fallback fails
  or does not report success. A retained launcher sets `_pending_force_close`,
  so the next `stop_gonetem()` retries `force_close_project()` directly and
  clears the handles only if it returns `True`.
- `start_gonetem()` refuses to overwrite a launcher retained by a failed stop:
  it raises `RuntimeError` and leaves the retained handles intact. Retry
  `stop_gonetem()` first.
- A failed routing init removes the partially initialized daemon and returns
  `-1.0`.
- A failed tick is recorded and retried; it does not stop the loop.
- A failed address push raises after all nodes have been attempted.
- Link add/update/delete errors are logged and counted; they do not abort the
  tick.

Tests that exercise these paths live under `tests/services/`, especially
`test_simulation_loop*.py`, `test_link_ops.py`,
`test_network_lifecycle*.py`, and `test_routing_mgr_core08.py`.

## Related documentation

- [TopologyManager public API](topology_manager_api.md)
- [Data Model Layer](models.md)
- [IPv4 Addressing](addressing.md)
- [Routing](routing.md)
- [Traffic Utilities](traffic.md)
- [Network Launchers](launchers.md)
- [Controller Plane](controller.md)
- [Hardware-in-the-Loop Manager](hil_manager.md)
