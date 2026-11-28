# 0014 — Ruscker launcher backend

- Status: Implemented
- Date: 2026-11-28
- Depends on: 0003 (external boundaries), 0006 (services), 0007 (launchers)

## Context

`NetworkConfig.network_launcher` already selects a launcher through
`satgonetem.launchers.registry`, but only `GONETEM` has a concrete
implementation. The ruscker project (`jariassuarez/ruscker`, tag `v0.4.0`)
exposes a versioned gRPC control plane (`NodeService`, `ImageService`,
`LinkService`) that can create nodes, wire container-to-container `veth`
links, apply `tc netem` impairment, and execute commands inside nodes.

This specification adds a second, opt-in backend that talks to `rusckerd`
directly over gRPC. GoNetEm remains the default; no GoNetEm code path changes
behaviour.

## Engineering principles

- **KISS:** one launcher class composed from small mixins, mirroring the
  existing GoNetEm structure; no new runtime dependency (the checked-in
  generated stubs use the already declared `grpcio`/`protobuf`).
- **DRY:** link-capacity selection moves to one shared helper used by both
  backends; `ContainerRuntime`/`NetworkLauncher` contracts are reused.
- **SOLID / separation of concerns:** gRPC transport lives in the launcher
  layer behind an injectable factory; `TopologyManager` selects the backend by
  name only and does not import Ruscker types.
- **YAGNI:** no Ruscker-based routing daemon, no TLS/mTLS configuration, no
  per-direction impairment, no batch link updates, and no changes to the
  existing BIRD routing daemons. These are explicit non-goals.

## Requirements

### Configuration and selection

- `NetworkConfig.network_launcher` keeps the default `"GONETEM"`.
  `"RUSCKER"` MUST select the new backend through
  `satgonetem.launchers.registry.create_launcher`.
- `NetworkConfig.ruscker_endpoint` (default
  `unix:///run/ruscker/rusckerd.sock`) MUST be copied to `TopologyManager` by
  `apply_config` and passed as the launcher server address when
  `network_launcher == "RUSCKER"`.
- `NetworkConfig.ruscker_image` (default `satgonetem-ruscker:latest`) MUST be
  used for every node whose `node.image` is empty; a non-empty `node.image`
  overrides it.
- The endpoint MUST accept `unix:///path`, bare absolute paths, `http://host:port`,
  and `https://host:port` (system roots only). Invalid strings raise
  `ValueError` before any RPC.

### gRPC usage

`RusckerLauncher` MUST call the generated stubs directly for:

- `ImageService.ListImages` — fail with an actionable error when a required
  image is absent.
- `NodeService.CreateNode` + `StartNode` — one node per topology node, with
  `hostname` set to the topology name, the configured image, a `/tmp:/tmp`
  bind mount, and `NET_ADMIN` added so the node-side command agent can apply
  addresses, routes, and qdiscs.
- `NodeService.Exec` — every `Node.execute_command` call, including detached
  commands. Ruscker v0.4.0 applies a fixed capability profile to `Exec`
  processes that excludes `NET_ADMIN`, so the launcher runs a small command
  client inside the node image; the client forwards the command to the
  node-side agent (PID 1, which does hold `NET_ADMIN`). The transport is still
  `NodeService.Exec`.
- `LinkService.CreateLink`, `UpdateLink`, `DeleteLink`, `ListLinks` — link
  lifecycle and impairment.
- `BatchRemoveNodes` and `BatchDeleteLinks` — teardown, with per-item
  fallback to `RemoveNode(force=true)`/`DeleteLink`.

### Lifecycle contract

- `start_containers` creates and starts nodes, attaches
  `node.container`, `node.container_pid`, and a Ruscker `ContainerRuntime`,
  waits for the command agent, and reports `NODE_COUNT`/`NODE_START`/`COMPLETED`
  progress. It returns `(container_time, 0.0)`.
- `wire_links` creates every link with stable `eth<peer-id>` interface names
  and applies the initial impairment; it reports
  `LINK_COUNT`/`LINK_SETUP`.
- `update_link`, `add_link`, and `delete_link` raise on backend failure so
  `LinkOpsMixin` retains its retry flags. `add_link` rolls back a link whose
  impairment cannot be applied.
- Ruscker v0.4.0 has no batch link-update RPC; `LinkOpsMixin` uses its
  sequential per-link fallback. This is a documented scaling limitation.
- Ruscker v0.4.0 applies one impairment profile to both directions. The
  launcher uses the smaller peer capacity (conservative) when both are
  positive; if either direction is non-positive the whole link gets the 1 kbit
  unclosable profile. A delay of
  `max(int(link.delay), 1)` ms, and forwards loss/jitter unchanged. Queue-limit
  and `txqueuelen` settings are not representable and are ignored.
- `close_project` deletes tracked links, force-removes nodes, and closes the
  channel. `force_close_project` re-lists nodes whose names carry this
  launcher's project prefix, deletes their links, force-removes the nodes, and
  returns `True` only when cleanup is confirmed. Ruscker has no project
  namespace, so names are prefixed with `sgn<sha1(project_name)[:8]>.`.
- `controller=True` is not supported and raises a clear `NotImplementedError`.

### Images

- `ruscker/` MUST contain a build recipe (`Dockerfile`) that assembles a
  Ruscker-importable rootfs
  with **FRR** (not BIRD) and the tools SatGoNetEm shells out to: `iproute2`,
  `iputils-ping`, `iperf3`, `iperf`, `hping3`, `tcpdump`, `procps`, `kmod`,
  `net-tools`, `ethtool`, `traceroute`, `python3`, `bash`, and `coreutils`.
- It MUST install the node-side agent and client used to transport privileged
  commands.
- `ruscker/build-ruscker-images.sh` MUST assemble the rootfs with Docker,
  export it, and import it into `rusckerd` through the `ruscker` CLI, accepting
  `IMAGE` and `RUSCKER_ENDPOINT` overrides. It must run on the daemon host
  because the daemon reads the exported tarball from its own filesystem.
- The daemon host MUST provide `tc` and `ip`: ruscker v0.4.0 shells out to
  `tc` from `rusckerd` (not from the node image) for `UpdateLink`.
- The images intentionally contain FRR instead of BIRD. SatGoNetEm's
  `dynamic-ospf`/`dynamic-isis` daemons shell out to `bird`/`birdc`, so those
  methods are unavailable with these images; `static` and `sr-mpls` remain
  usable. This is documented rather than silently failing.

### Documentation

- `docs/launchers.md`, `docs/proto.md`, `docs/services.md`,
  `docs/project_creation.md`, `README.md`, and `satgonetem/launchers/README.md`
  MUST describe selection, configuration, prerequisites, and limitations.
- The generated protobuf modules MUST be marked as generated and excluded from
  Ruff, matching `netem_pb2*`.

## Acceptance criteria

- `NetworkConfig(network_launcher="RUSCKER").network_launcher == "RUSCKER"`;
  default remains `GONETEM`.
- `create_launcher("RUSCKER", server_address=..., project_name=...)` returns a
  `RusckerLauncher`.
- Unit tests with fake stubs cover: image verification, node creation and
  handles, command transport, link create/update/delete, capacity defaults,
  close/force-close, progress events, endpoint parsing, and registry
  resolution.
- `uv run --frozen --extra dev ruff check satgonetem tests`,
  `ruff format --check`, `mypy`, and the full `pytest -q` suite pass.
- The Dockerfile builds and the resulting image contains `vtysh`,
  `frr` daemons, `ip`, `tc`, `ping`, `iperf3`, and the agent scripts; import
  into `rusckerd` is exercised when a privileged daemon is available, and the
  result is reported as verified or unverified.

## Non-goals

- Replacing GoNetEm or changing its default.
- An FRR-based `RoutingDaemon` implementation.
- TLS/mTLS client credentials for Ruscker.
- Per-direction impairment, queue limits, `txqueuelen`, or controller/OVS
  support.
- A production packaging path for the images or pushing them to a registry.
- Hardware-in-the-loop changes.

## Risks and mitigations

| Risk | Mitigation |
|---|---|
| Ruscker `Exec` drops `NET_ADMIN` | Node agent in the image, invoked through `NodeService.Exec`; documented |
| Ruscker has no project namespace | Prefix node names with a project-derived hash; force-close by prefix |
| Asymmetric capacities are flattened | Use the smaller peer capacity, or 1 kbit when either direction is non-positive; document the limitation |
| FRR images cannot run BIRD daemons | Document the supported routing methods; no silent fallback |
| Overlayfs/privileged requirements | Keep live checks integration-only; report unverified environments explicitly |

## Verification

```bash
uv run --frozen --extra dev ruff check satgonetem tests
uv run --frozen --extra dev ruff format --check satgonetem tests
uv run --frozen --extra dev mypy
uv run --frozen --extra dev pytest -q
uv run --frozen --extra dev pytest -q --cov=satgonetem --cov-fail-under=75
docker build -f ruscker/Dockerfile -t satgonetem-ruscker:latest ruscker
```

## Implementation record (2026-11-28)

- Ruscker v0.4.0 `.proto` files and generated stubs are vendored under
  `satgonetem/proto/ruscker/v1/`; generation used `grpcio-tools==1.80.0`
  (matching the GoNetEm stubs' runtime bounds).
- `NetworkConfig` gained `ruscker_endpoint` and `ruscker_image`;
  `RUSCKER` is a built-in registry backend and GoNetEm remains the default.
- Image build/import was verified: `docker build` produced the FRR image,
  the export/import script imported it into a privileged rusckerd v0.4.0
  daemon, and the live `tests/integration/test_ruscker_backend.py` passed
  (two nodes, command agent, P2P link, 50 ms/100 ms netem delay, teardown).
- A 71-node / 136-link `test_topology.json` run succeeded through
  `TopologyManager.fast_start(routing_method="static")` with planned IPv4
  addresses and static routes applied via the node command agent.
- Static analysis: Ruff check/format and mypy pass. Full suite:
  2602 passed, 1 skipped, 18 deselected; coverage 91.27% (threshold 75%).
- Not verified automatically: TLS/mTLS, a remote daemon with a separate
  filesystem, and FRR-backed dynamic routing (no FRR `RoutingDaemon` exists
  yet). The image contains FRR but not BIRD, so `dynamic-ospf`/`dynamic-isis`
  remain unavailable by design.
