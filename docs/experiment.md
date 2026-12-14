# Experiments, Telemetry, and the CLI

SatGoNetem ships a small experiment layer on top of the Python API: a YAML
scenario, a runner that writes reproducible artifacts, a metrics collector, and
the `satgonetem` command-line tool. The layer is intentionally thin; every
operation still goes through public `TopologyManager` methods.

## CLI

```bash
satgonetem version
satgonetem doctor
satgonetem summary topology_files/test_topology.json
satgonetem create my-scenario
satgonetem edit my-scenario.yaml
satgonetem run scenario.yaml --out runs/001
satgonetem report runs/001
```

- `doctor` checks Python, GoNetEm `ServerGetVersion`, and bundled topology
  data. It exits non-zero when a prerequisite fails.
- `summary` loads a topology without Docker and prints counts and link types.
- `create` starts an interactive scenario shell and creates a file with a
  default `LEO` shell (6 planes × 11 satellites). `edit` opens an existing
  scenario in the same shell (defaults to the last created/edited scenario,
  then `scenario.yaml`). Neither command uses an external editor.
- `run` starts a scenario. `--dry-run` validates the scenario and resolves
  any referenced topology before writing the manifest and empty run artifacts.
  `--offline` loads and samples the topology without starting containers.
- `report` summarizes a run directory and prints the report path.

The console script is declared in `pyproject.toml` and installed as
`satgonetem`.

## Interactive scenario shell

`satgonetem create <filename>` writes a valid starting scenario and opens a
line-oriented shell. `satgonetem edit [filename]` loads an existing scenario
(default: the last created/edited scenario, then `scenario.yaml`). Commands
include:

```text
help
show
shell list
gnd add Berlin 52.52 13.405
gnd add Paris 48.8566 2.3522
traffic add Gnd66 Gnd67 ping start=5 count=10
event add action=impairment at=30 src=Sat0 dst=Sat1 loss=1.5 jitter=2
network set ipv6_enabled true
connectivity on
save
quit
```

`save` validates and writes the scenario. Generated satellites are named
`Sat0`, `Sat1`, ...; ground stations follow them, so with the default 66
satellites the first station is `Gnd66`. Use `gnd list` / `shell list` to see
the planned names. A scenario uses either `topology` or `shells` +
`ground_stations`, never both.

## Scenario format

A scenario can reference a bundled/custom topology:

```yaml
name: leo-handover-study
topology: starlink_topology.json   # bundled name or filesystem path
duration_s: 600
tick_s: 1                          # must be 1 when traffic is present
routing: static
network:                           # optional NetworkConfig overrides
  ipv6_enabled: true
  link_loss_percent: 0.1
traffic:
  - src: Gnd0
    dst: Gnd1
    tool: iperf3
    start_s: 10
    duration_s: 60
    protocol: TCP
events:
  - {at_s: 120, action: link_down, src: Sat12, dst: Sat13, duration_s: 30}
  - {at_s: 200, action: impairment, src: Sat12, dst: Sat13,
     loss_percent: 2.0, jitter_ms: 5}
metrics_interval_s: 1
connectivity: true                # run an all-pairs ping matrix at the end
```

Or it can generate a Walker constellation directly:

```yaml
name: generated-leo
duration_s: 600
tick_s: 1
routing: static
optical_link_model: advanced               # optional: basic (default) or advanced
isl_strategy: intra-shell-static-connectivity  # or inter-shell-sso-priority
shells:
  - identifier: LEO
    planes: 6
    satellites_per_plane: 11
    inclination_deg: 86.4
    revs_per_day: 14.35
    pattern: delta
    addressing_plan: FULL_MESH_WALKER_DELTA  # optional static addressing plan
ground_stations:
  - {name: Berlin, latitude: 52.52, longitude: 13.405, elevation_km: 0.034}
  - {name: Paris, latitude: 48.8566, longitude: 2.3522, elevation_km: 0.035}
```

A ready-to-use optical sample topology is bundled as
`optical_test_topology.json` (6×11 Walker Delta with `advanced` optical ISLs).
When `optical_metrics` is populated on a link, `MetricsCollector.sample()`
includes an `"optical"` dictionary on that link entry.

Generated stations are emulated as `Gnd<N>`, `Gnd<N+1>`, ... where `N` is the
total satellite count.

Validation rejects unknown fields, unsupported traffic tools, malformed event
actions, and traffic with `tick_s != 1`. A link-down event with `duration_s > 0`
schedules a link-up event. Overlapping timed outages on the same link restore
it at the latest end time. An explicit link-up or an indefinite link-down
cancels a pending automatic restoration.

### Event semantics

- `link_down` / `link_up` set the link's local admin state and call
  `NodeSetIfState` on both endpoints. The topology's satcom-derived
  `is_active` flag is left untouched, and `Link.admin_up` prevents later ticks
  from overwriting the interface state. Initialized routing is refreshed
  after each state change.
- `impairment` updates loss/jitter and marks the link for a backend update.
- `node_restart` calls the raw GoNetEm `NodeRestart` RPC and clears the
  cached container/PID. Addresses, routes, and qdiscs must be reconfigured
  before traffic resumes; the runner records this as a known limitation.

### Time base

A live run with traffic defaults to real-time pacing: one tick per `tick_s`
wall-clock seconds, with `update_factor` left at 1.0. Without traffic, the
runner fast-forwards. `tick_s` must be 1 when traffic is present because
`FlowScheduler` and the traffic tools use wall-clock durations. Sub-second ticks
and deterministic replay are not part of this pass.

The runner applies events before starting traffic at the same tick, including
at time zero. Real-time runs wait for each tick's deadline before updating
the topology. A fractional final interval dispatches actions through
`duration_s` against the last full topology tick.

## Run artifacts

Each run gets a new directory. If its requested or generated path already
exists, the runner tries a numbered suffix. Each run directory contains:

| File | Contents |
|---|---|
| `manifest.yaml` | Validated scenario plus run directory and start time; reloadable with `Scenario.from_file()` |
| `metrics.jsonl` | One metrics sample per interval |
| `flows.json` | Serialized ping/iperf3 results and errors |
| `errors.json` | Run, event, flow and teardown errors |
| `connectivity.json` | Optional all-pairs connectivity matrix (`connectivity: true`) |
| `summary.json` | Machine-readable aggregate summary, including topology counts |
| `report.md` | Human-readable report, including topology counts and errors |

Failed flows, event/traffic failures and simulator errors are recorded in
`errors.json`, `summary.json`, `report.md` and `RunResult.errors` rather than
silently dropped. Artifact writes are atomic; a truncated `flows.json` is
reported instead of aborting `satgonetem report`.

## Metrics

`satgonetem.telemetry.MetricsCollector(topology).sample()` returns a dict with:

- UTC timestamp, simulation step, simulation seconds;
- satellite, ground-station, and link counts;
- per-link source/destination, type, active/admin state, delay, capacity,
  loss, jitter, tx, and rx. When `monitor_links()` is available, both tx and rx
  carry the same sampled bidirectional maximum (`max(rx_bps, tx_bps)`) because
  the monitor reports one scalar per interface;
- the most recent simulation error.

`JsonlMetricsWriter` appends samples; `write_json` writes pretty JSON. The
collector never raises because a monitoring file is missing.

## Connectivity matrix

`satgonetem.connectivity.build_connectivity_matrix(nodes, ip_version=4)` pings
every ordered pair (over IPv4 or IPv6 when `ip_version=6`) and returns typed
`ConnectivityResult` objects with reachability, packet loss, and RTT
min/avg/max. `ConnectivityMatrix.to_dict()` and `to_json()` serialize the
result for reports or CI. `TopologyManager.connectivity_matrix(ip_version=4)`
is the convenience wrapper for the current addressable nodes.

`test_connectivity()` remains as a printing wrapper for compatibility. It is
unbounded by default so the legacy API keeps working for large topologies; pass
`max_pairs=` to opt into the safety bound.

## Known limitations

- IPv6 routing is supported by `static`, `dynamic-ospf` (OSPFv3), and
  `dynamic-isis` (IPv6 IS-IS), and IPv6 traffic is supported by `ping` and
  `iperf3` (`ip_version: 6`). `sr-mpls`, `iperf2`, and `hping3` remain
  IPv4-only.
- The scenario runner does not yet use `FlowScheduler`'s shared `t0`; traffic
  therefore requires `tick_s=1` and real-time pacing.
- No deterministic seed/replay, pause/resume, or Prometheus endpoint yet.
- Capture and snapshot are exposed as raw backend controls; they are not
  integrated into the runner.

## Experiment terminal console

Install the optional interface with `uv sync --extra tui` from the checkout
or `pip install 'satgonetem[tui]'` from a distribution. Launch it with
`satgonetem tui [scenario.yaml]`. Open an existing scenario or use
`/new PATH` for the default Walker constellation. The experiment pane
shows a summary above the YAML editor. Use `/validate` to check the draft
and topology reference, then `/save` or Ctrl+S to write it. The editor
preserves the YAML you enter, including comments and relative references.

Enter `/run dry` to validate and write run artifacts without loading the
topology, `/run offline` to load and sample without containers, or `/run live`
to check the host and start GoNetEm. An optional output path follows the
mode. Quote paths containing spaces. Press F1 for commands, Ctrl+P to
focus the command bar, or F6 to switch between experiment and health panes.

The health pane shows the run phase, latest link counts, GoNetEm-reported
running nodes and interface state, address application, and routing
initialization. During a live run use `/node Sat0` for a one-time check of
GoNetEm node state, installed addresses and IPv4 routes. Running nodes
must have the `ip` command available. Inspection uses `ProjectGetStatus`
and `NodeRun` through the active project.
Observation ages reflect when the values were read. Routing initialization
indicates that setup returned successfully. Use installed-route inspection
or the connectivity results to check forwarding separately.

Use `/stop` to request cancellation or `/quit` to stop and then exit.
A stop takes effect between backend operations and wakes paced simulation
waits. An operation already in progress, such as project startup or the
final connectivity matrix, finishes before cleanup can proceed. Review
cleanup or worker errors in the health pane and use `/report` to read the
latest run report.
