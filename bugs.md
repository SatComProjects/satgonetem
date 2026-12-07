# SatGoNetem code review

Reviewed the Python project and staged routing verification scripts on `develop` at `436bb5b`. Findings are ordered by impact. Local probes used the repository's Python 3.12 environment and simulated external calls where noted.

The working tree includes fixes for all findings below. Item 7 was a diagnostics issue. Spec 0006 defines the public counters as attempts, and the tick log now uses that wording and shows update failures separately. The observations and line references below describe the reviewed checkout.

## High impact

### 1. Real-time experiments advance the topology one tick early

The runner advances the topology, applies events, starts scheduled traffic, and collects metrics before sleeping until that tick's wall-clock deadline. With fast updates, the event scheduled for simulation second 1 runs almost immediately, and later events can run nearly a full tick early. A local probe confirmed that the first topology update preceded the first pacing wait. At time zero, the runner also starts traffic before applying time-zero events, so the first packets can see the pre-event network state. [Experiment runner](satgonetem/experiment/runner.py#L525)

### 2. Static routes can keep sending traffic over an administratively disabled link

`set_link_state()` changes both backend interfaces and the wrapper's admin state, but it does not request a routing update. The graph excludes the disabled edge immediately, while installed graph-based static routes are recomputed only when the simulation reports link operations. In a stable topology with an alternate path, traffic can continue using the disabled interface until an unrelated link change triggers recomputation. Bringing a link back up has the same refresh gap. Verified by tracing the state change, graph filter, and routing update trigger. [Link state control](satgonetem/services/mixins/backend_control.py#L252) · [Graph filter](satgonetem/services/topology_graph.py#L135) · [Routing update trigger](satgonetem/services/mixins/topology_sync.py#L416) · [Static route update](satgonetem/routing/static_daemon.py#L143)

### 3. Startup callers ignore routing initialization failures

`init_routing()` returns elapsed time on success and `-1.0` on failure. `fast_start()` discards the result, so it returns normally after starting GoNetEm and assigning addresses even when routing setup fails. The shared OSPF, IS-IS, and SR-MPLS verification harness uses a truthiness check, so the same failure value passes its startup gate. Local probes confirmed both behaviors with a backend returning `-1.0`. [Return contract](satgonetem/services/mixins/routing_mgr.py#L60) · [Fast startup](satgonetem/services/mixins/network_lifecycle.py#L566) · [Verification harness](scripts/_routing_verify.py#L168)

### 4. A staged gitlink has no submodule mapping

The index records `gonetem` as a mode-`160000` gitlink, but the parent repository has no `.gitmodules` entry for it. `git submodule status` exited 128 with `fatal: no submodule mapping found in .gitmodules for path 'gonetem'`. If this staged state is committed, consumers cannot initialize the pinned dependency through the parent repository's normal submodule workflow.

## Medium impact

### 5. Experiments execute actions outside the configured duration

The stop condition checks the time before advancing, then the runner dispatches events and traffic using the new time without checking the configured end. A run with `duration_s=1.5` and one-second ticks executed a restart scheduled for `1.75` at simulation second 2 and returned no error in a local probe. A traffic start between the configured end and the next tick can also launch a flow that the runner then waits for during finalization. [Experiment loop](satgonetem/experiment/runner.py#L535) · [Flow finalization](satgonetem/experiment/runner.py#L382)

### 6. Overlapping timed outages re-enable a link too early

Each timed `link_down` independently schedules an unconditional `link_up`. For outages on the same link starting at seconds 2 and 4 with durations of 5 seconds each, the first generated event brings the link up at second 7 even though the second outage lasts through second 9. The event dispatcher applies each state change directly. [Event expansion](satgonetem/experiment/runner.py#L92) · [Event dispatch](satgonetem/experiment/runner.py#L186)

### 7. Failed link operations inflate completion counters

The bulk operation code initializes `added_count`, `updated_count`, and `deleted_count` from work queued. For batch updates it discards the actual success count, and add/delete failures also leave their completion counters unchanged. A local probe injected a batch outcome of zero successful updates and one error and observed `updated_count=1`. The counters propagate to tick diagnostics, which can report changes the backend never made. [Counter initialization](satgonetem/services/mixins/link_ops.py#L156) · [Batch result handling](satgonetem/services/mixins/link_ops.py#L191) · [Tick diagnostics](satgonetem/services/mixins/topology_sync.py#L410)

### 8. Cached addressing results return the wrong endpoint order

Both allocators cache an address pair by link key and return the cached object before checking the endpoint IDs. Allocate a link for source A and target B, then request the same key with source B and target A. The returned `source` field still belongs to A. Local probes reproduced the stale ordering for IPv4 and IPv6. Reusing the key with a different endpoint also silently returns the original pair. [IPv4 allocator](satgonetem/addressing/ipv4.py#L379) · [IPv6 allocator](satgonetem/addressing/ipv6.py#L350)

### 9. iperf3 error output can become a successful zero-throughput result

The result parser accepts any JSON object without checking iperf3's top-level `error` field. A local probe passed an error-only object and obtained a normal result with zero average throughput. When such JSON reaches the parser, including through the peer-file fallback, the caller can record a failed measurement as a successful flow. [Result parser](satgonetem/traffic/iperf3_results.py#L47) · [Threaded flow result handling](satgonetem/traffic/iperf3_flow.py#L289)

### 10. Run directory selection can mix artifacts from concurrent runs

The runner checks for a free directory and then creates it with `exist_ok=True`. Two runs with the same output path can both select the same directory before either creates it. They then append to the same metrics file and replace each other's manifest and summaries. The generated default name has only second-level precision. The suffix search also falls back to the original populated directory when all 9,999 candidates exist. [Run directory selection](satgonetem/experiment/runner.py#L146) · [Metrics writer](satgonetem/telemetry/writers.py#L13)

### 11. Dry-run validation succeeds for a missing topology file

The dry-run branch writes artifacts and returns before topology resolution. A local probe with an absolute path to a nonexistent file returned an empty error list, which maps to exit status 0 in the CLI. The corresponding real run reaches topology resolution and fails during preparation. Checking that a referenced topology exists only requires resolving its path. [Dry-run branch](satgonetem/experiment/runner.py#L460) · [Topology resolution](satgonetem/experiment/runner.py#L108) · [CLI exit status](satgonetem/cli/main.py#L151)

### 12. IS-IS verification can pass with empty MPLS forwarding tables

The verification script requires IS-IS neighbors and ordinary IPv4 routes, then prints the MPLS route count without checking it. Its subsequent ICMP checks can pass with plain IP forwarding. A run with zero MPLS entries can therefore pass a script that advertises checking Segment Routing label installation. [IS-IS verification](scripts/verify_isis.py#L23) · [Shared reachability checks](scripts/_routing_verify.py#L185)

## Validation and limits

| Command | Exit | Result |
| --- | ---: | --- |
| `.venv/bin/python -m pytest -q` | 0 | 2,521 passed, 1 skipped, 17 deselected |
| `.venv/bin/ruff check satgonetem tests` | 0 | All checks passed |
| `.venv/bin/ruff format --check satgonetem tests` | 0 | 324 files already formatted |
| `.venv/bin/mypy` | 0 | No issues in 136 source files |
| `git submodule status` | 128 | Missing mapping for the staged `gonetem` gitlink |
| `docker info --format '{{.ServerVersion}}'` | 1 | Permission denied on `/var/run/docker.sock` |

Live GoNetEm, FRR, and Docker behavior remains unverified. The default pytest selection excludes slow, benchmark, and integration tests. The nested GoNetEm repository's implementation was outside this review.

## Fix validation

The regression tests reproduced the startup, timing, link-state, diagnostics, addressing, iperf3, and script failures against the original code. The regression-focused run passed 203 tests after the fixes. A separate local submodule checkout resolved the existing gitlink to `2a2d7a33f801dc85474d4282cacf5365d87ffee2`.

The following checks exited 0 using the existing Python 3.12 environment. The full suite passed 2,536 tests with 1 skipped, 17 deselected, and 91.57% coverage. The link-operation suite passed 32 tests.

```bash
UV_CACHE_DIR=/tmp/sgn-uv-cache COVERAGE_FILE=/tmp/sgn-final.coverage uv run --frozen --no-sync --extra dev pytest -q --cov=satgonetem --cov-report=term-missing --cov-fail-under=75
UV_CACHE_DIR=/tmp/sgn-uv-cache uv run --frozen --no-sync --extra dev pytest -q tests/services/test_link_ops.py
UV_CACHE_DIR=/tmp/sgn-uv-cache uv run --frozen --no-sync --extra dev ruff check satgonetem tests scripts/_routing_verify.py scripts/verify_isis.py
UV_CACHE_DIR=/tmp/sgn-uv-cache uv run --frozen --no-sync --extra dev ruff format --check satgonetem tests scripts/_routing_verify.py scripts/verify_isis.py
UV_CACHE_DIR=/tmp/sgn-uv-cache uv run --frozen --no-sync --extra dev mypy
git diff --check
```
