# Routing

## Architecture

Every routing protocol in satgonetem is implemented as a **RoutingDaemon** subclass.
The topology manager holds a single active daemon in `self.routing_daemon` and drives
it through three lifecycle methods: `init`, `update`, and `remove`.

```
TopologyManager
    |
    +-- routing_daemon: RoutingDaemon  (one of the classes below, or a custom one)
            |
            +-- StaticRoutingDaemon    ("static")
            +-- OSPFDaemon             ("dynamic-ospf")
            +-- ISISSRDaemon           ("dynamic-isis")
            +-- SRMPLSDaemon           ("sr-mpls")
            +-- <YourDaemon>           ("your-method-name")
```

The topology manager knows nothing about the internal routing logic. All state
(label tables, routing tables, graph snapshots) lives inside the daemon itself.

The two largest built-ins are facades over leaf collaborators:

- `StaticRoutingDaemon` (`static_daemon.py`) delegates graph/table planning to
  `static_route_planner.py`, interface resolution to `peer_interface_index.py`,
  RouteInstall/legacy batching to `route_batch_installer.py`, and pure diff
  helpers to `static_route_ops.py`.
- `SRMPLSDaemon` (`srmpls_daemon.py`) delegates path/label-stack planning to
  `srmpls_planner.py`, command installation to `srmpls_installer.py`, teardown
  to `srmpls_teardown.py`, and command identity/diff helpers to
  `srmpls_route_ops.py`; `srmpls_label_manager.py` remains the SID owner.

Daemon lifecycle methods and the documented public APIs are unchanged.

---

## Built-in routing methods

| Config name       | Daemon class          | Description                                               |
|-------------------|-----------------------|-----------------------------------------------------------|
| `static`          | `StaticRoutingDaemon` | Dijkstra shortest-path, IPv4 `/32` + optional IPv6 `/128` |
| `dynamic-ospf`    | `OSPFDaemon`          | FRR OSPF v2 (and OSPFv3 when `ipv6_enabled=True`)         |
| `dynamic-isis`    | `ISISSRDaemon`        | FRR IS-IS with SR-MPLS (and IPv6 IS-IS when enabled)      |
| `sr-mpls`         | `SRMPLSDaemon`        | Segment Routing with MPLS label stacks (IPv4)             |

The active method is selected by `routing_method` in `config.yaml`, or by passing
`routing_method` to `topology.init_routing()`.

---

## Addressable satellites

By default satellites are **not** addressable; they act as pure transit nodes.
Only satellites explicitly marked as addressable are treated as routing
destinations by the built-in daemons (`static`, `sr-mpls`, etc.).

Mark satellites as addressable before calling `init_routing()`:

```python
topology.set_addressable_satellites([sat_a, sat_b])
```

Effects:

* **Static routing** — routes are installed to addressable satellites from every
  ground station and every other addressable satellite. Non-addressable
  satellites are never destinations, only next-hops.
* **SR-MPLS** — label bindings and destination entries are built only for
  addressable satellites (plus all ground stations). See the SR-MPLS ingress
  section below for which nodes act as sources.
* **Test connectivity** — `topology.test_connectivity()` pings only ground
  stations and addressable satellites.

If no satellites are marked addressable, routing still works between ground
stations; satellites simply forward packets without being reachable themselves.

### SR-MPLS ingress routes and statistics

Every ground station and every addressable satellite is an **ingress source**:
`SRMPLSDaemon` installs a label-stack route from that source to every other
destination (ground stations plus addressable satellites). A satellite
therefore owns both its O(degree) SID and per-neighbour forward rules and an
O(N) ingress table. The ingress table is rebuilt on every update; non-addressable
satellites are never ingress sources or destinations.

`SRMPLSDaemon.get_sr_statistics()` reports `nodes_with_routes` for every LFIB
source and `ground_stations_with_routes` for the ground-station subset only.

---

## Daemon interface

Every daemon must extend `satgonetem.routing.base_daemon.RoutingDaemon` and
implement three methods:

```python
from satgonetem.routing.base_daemon import RoutingDaemon

class MyDaemon(RoutingDaemon):

    def init(self, max_workers: int = 4) -> bool:
        """Called once when routing is enabled.

        Install initial routes on all nodes. Return True on success, False on
        failure (the topology manager will abort and return -1.0 to the caller).
        """

    def update(self, new_links: list, max_workers: int = 4) -> None:
        """Called every simulation time step and after link changes.

        Recompute and re-apply routes as needed. new_links contains any links
        that were added since the last call; the topology graph can be fetched
        via self.topology.get_current_graph().
        """

    def remove(self, node=None, max_workers: int = 4) -> None:
        """Called when routing is torn down.

        Delete all installed routes. If node is not None, remove routes only
        from that node; otherwise clean up all nodes.
        """
```

`self.topology` is set automatically by the base class and points to the
`TopologyManager` instance. Use it to access satellites, ground stations, and
the current graph - but do not store routing state on it; keep all state on
the daemon itself.

### Useful topology accessors

```python
self.topology.satellites          # Dict[int, Satellite]
self.topology.ground_stations     # Dict[int, GroundStation]
self.topology.get_current_graph() # networkx Graph with weight edges
self.topology.get_satellites()    # Iterator over Satellite objects
self.topology.get_ground_stations() # Iterator over GroundStation objects
self.topology.status              # True once TopologyManager has loaded (SimulationManager is live)
self.topology.gonetem_is_on       # True once containers are running (GoNetEm is active)
```

---

## Adding a custom routing method

No library modifications are required. Register your daemon class before
constructing `TopologyManager`:

```python
from satgonetem.routing.base_daemon import RoutingDaemon
from satgonetem.services.topology_satcom import TopologyManager


class GreedyDaemon(RoutingDaemon):
    """Example: install routes greedily based on link capacity."""

    def init(self, max_workers: int = 4) -> bool:
        self._install_all_routes()
        return True

    def update(self, new_links: list, max_workers: int = 4) -> None:
        self._install_all_routes()

    def remove(self, node=None, max_workers: int = 4) -> None:
        targets = (
            [node]
            if node is not None
            else list(self.topology.satellites.values())
                + list(self.topology.ground_stations.values())
        )
        for n in targets:
            if n.container:
                n.execute_command(
                    ["sh", "-lc", "ip route flush table main 2>/dev/null; true"]
                )

    def _install_all_routes(self) -> None:
        graph = self.topology.get_current_graph()
        # ... compute and apply routes


# Register before constructing the manager
TopologyManager.register_routing_daemon("greedy", GreedyDaemon)

# Now "greedy" can be used as the routing method
topology = TopologyManager(project_path=my_path)
topology.init_routing(routing_method="greedy")
```

Alternatively, set `routing_method: greedy` in `config.yaml` and call
`topology.init_routing()` without arguments - the registered daemon will be
picked up automatically.

### Registration rules

- The name must not conflict with any built-in method name.
- The class must be a direct or indirect subclass of `RoutingDaemon`.
- Registration must happen before `TopologyManager.__init__` is called (or before
  `init_routing()` is called if the topology is already constructed).
- `register_routing_daemon` is a class method, so it affects all future instances.
- Built-in factories live in `satgonetem.routing.registry`; the manager uses a
  registry lookup, so adding a method does not require editing the dispatch
  code.
- `P4Daemon` is experimental and is **not** a registered routing method: its
  constructor requires a P4 controller directory. Instantiate it directly only
  for experiments. `start_p4_controller()` returns `True` only after the
  controller process is running and a readiness probe succeeds within the
  timeout. The default probe opens a TCP connection to `127.0.0.1:9559` (the
  P4Runtime port); override `controller_host`/`controller_port`, or pass a
  `readiness_probe` callable for a different health check. On startup failure
  the daemon stops the controller, drains the background output readers, and
  logs the collected stderr so early-exit diagnostics are preserved.
  `remove()` without a node stops the controller and releases the shared graph
  segment. Per-node removal is unsupported because P4 uses one controller and
  one global segment; `remove(node)` logs a warning and is a no-op.

---

## Lifecycle sequence

```
TopologyManager.__init__()
    -> routing_daemon = None

init_routing(routing_method="X")
    -> routing_daemon = XDaemon(topology)
    -> routing_daemon.init(max_workers)        # installs initial routes
    -> routing_initiated = True

[simulation runs, topology changes happen]

update_routing(new_links, max_workers)
    -> routing_daemon.update(new_links, max_workers)  # recomputes routes

rebuild_routing_for_current_timestep()
    -> routing_daemon.update([], max_workers)  # called every time step

delete_routing()
    -> routing_daemon.remove(max_workers=...)  # removes all routes
    -> routing_daemon = None
    -> routing_initiated = False
```

---

## Example: minimal latency-aware daemon

```python
import networkx as nx
from satgonetem.routing.base_daemon import RoutingDaemon
from satgonetem.services.topology_satcom import TopologyManager


class LatencyDaemon(RoutingDaemon):
    """Install shortest-latency IP routes using a custom weight function."""

    def init(self, max_workers: int = 4) -> bool:
        try:
            self._apply_routes()
            return True
        except Exception as e:
            import logging
            logging.error(f"LatencyDaemon init failed: {e}")
            return False

    def update(self, new_links: list, max_workers: int = 4) -> None:
        self._apply_routes()

    def remove(self, node=None, max_workers: int = 4) -> None:
        targets = (
            [node] if node is not None
            else list(self.topology.satellites.values())
                + list(self.topology.ground_stations.values())
        )
        for n in targets:
            if n.container:
                n.execute_command(["ip", "route", "flush", "table", "main"])

    def _apply_routes(self) -> None:
        graph = self.topology.get_current_graph()
        for gs_dst in self.topology.get_ground_stations():
            paths = nx.single_source_dijkstra_path(
                graph, gs_dst.id, weight="latency"
            )
            for src_id, path in paths.items():
                if src_id == gs_dst.id or len(path) < 2:
                    continue
                # resolve interface and install route ...


TopologyManager.register_routing_daemon("latency", LatencyDaemon)
```

## Related documentation

- [TopologyManager Internals](services.md) — routing-daemon lifecycle and graph preferences
- [Data Model Layer](models.md) — `RoutingEntry`, `MPLSConfig`, and SR entries
- [GoNetEm gRPC Protocol](proto.md) — `RouteInstall` and `NodeRun` fallback
