"""Execute a declarative scenario against a topology."""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from threading import Event
from typing import Any

import yaml

from satgonetem.data import resolve_topology
from satgonetem.telemetry import (
    JsonlMetricsWriter,
    MetricsCollector,
    build_report,
    write_json,
)
from satgonetem.telemetry.writers import write_text_atomic

from .progress import RunPhase, RunProgress
from .scenario import EventSpec, Scenario, TrafficSpec

__all__ = ["ExperimentRunner", "RunResult"]


class _RunCancelled(Exception):
    """The supervisor requested a stop at a safe checkpoint."""


@dataclass
class RunResult:
    """Outcome of one scenario run."""

    run_dir: Path
    summary: dict[str, Any]
    samples: list[dict[str, Any]] = field(default_factory=list)
    flows: list[dict[str, Any]] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    cancelled: bool = False


class ExperimentRunner:
    """Load a scenario, drive the topology, and write run artifacts.

    The runner is deliberately thin: all topology operations go through
    public ``TopologyManager`` methods, so the same code works with a test
    double. A live run requires Docker and GoNetEm; ``live=False`` is for
    validation and offline sampling.
    """

    def __init__(
        self,
        scenario: Scenario,
        *,
        topology_factory: Callable[[Path | None, Any], Any] | None = None,
        collector_factory: Callable[[Any], Any] | None = None,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self.scenario = scenario
        self._topology_factory = topology_factory
        self._collector_factory = collector_factory or MetricsCollector
        self._now = now or (lambda: datetime.now(timezone.utc))
        self._events = self._expand_events(scenario.events)
        self._event_index = 0
        self._started_traffic: set[int] = set()
        self._flows: list[Any] = []
        self._errors: list[str] = []
        self._started_backend = False

    # ------------------------------------------------------------------
    # Scenario helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _expand_events(events: tuple[EventSpec, ...]) -> list[EventSpec]:
        expanded: list[EventSpec] = []
        pending_up: dict[frozenset[str | None], EventSpec] = {}
        for event in sorted(events, key=lambda value: value.at_s):
            expanded.append(event)
            if event.action not in {"link_down", "link_up"}:
                continue
            key = frozenset((event.src, event.dst))
            previous = pending_up.pop(key, None)
            if previous is not None and previous.at_s < event.at_s:
                expanded.append(previous)
                previous = None
            if event.action == "link_down" and event.duration_s > 0:
                end = event.at_s + event.duration_s
                if previous is not None:
                    end = max(end, previous.at_s)
                pending_up[key] = EventSpec(
                    at_s=end,
                    action="link_up",
                    src=event.src,
                    dst=event.dst,
                )
        expanded.extend(pending_up.values())
        return sorted(expanded, key=lambda value: value.at_s)

    def _resolve_topology(self) -> Path:
        topology = self.scenario.topology
        if topology is None:
            raise RuntimeError("scenario has no topology path")
        raw = Path(topology)
        candidates = [raw]
        if not raw.is_absolute():
            candidates.insert(0, Path(self.scenario.base_dir) / raw)
        for candidate in candidates:
            if candidate.is_file():
                return candidate
        if raw.name != topology:
            raise FileNotFoundError(f"Topology file not found: {topology}")
        return Path(resolve_topology(topology))

    def validate(self) -> None:
        """Resolve the scenario's topology reference without loading it."""
        if self.scenario.topology is not None:
            self._resolve_topology()

    def _load_topology(self) -> Any:
        from satgonetem.services.topology_satcom import NetworkConfig, TopologyManager

        if self.scenario.topology is None:
            config = (
                NetworkConfig.from_mapping(dict(self.scenario.network))
                if self.scenario.network
                else None
            )
            if self._topology_factory is not None:
                return self._topology_factory(None, config)
            from satgonetem.experiment.builder import build_scenario_topology

            return build_scenario_topology(self.scenario, config)

        topology_path = self._resolve_topology()
        config = None
        if self.scenario.network:
            payload = json.loads(topology_path.read_text(encoding="utf-8"))
            base = NetworkConfig(**payload.get("network_config", {}))
            config = NetworkConfig.from_mapping(self.scenario.network, base=base)
        if self._topology_factory is not None:
            return self._topology_factory(topology_path, config)
        return TopologyManager.from_file(str(topology_path), network_config=config)

    def _output_dir(self, output_dir: str | Path | None) -> Path:
        if output_dir is not None:
            root = Path(output_dir)
        elif self.scenario.output_dir:
            root = Path(self.scenario.output_dir)
        else:
            stamp = self._now().strftime("%Y%m%dT%H%M%SZ")
            root = Path("runs") / f"{self.scenario.name}_{stamp}"
        for index in range(10_000):
            candidate = root if index == 0 else root.with_name(f"{root.name}_{index}")
            try:
                candidate.mkdir(parents=True)
            except FileExistsError:
                continue
            return candidate
        raise FileExistsError(f"No unused run directory available for {root}")

    @staticmethod
    def _sim_time(topology: Any, tick_s: int) -> float:
        step = int(getattr(topology, "current_time_step", 0) or 0)
        tick = getattr(topology, "update_time", tick_s) or tick_s
        return float(step) * float(tick)

    # ------------------------------------------------------------------
    # Runtime actions
    # ------------------------------------------------------------------

    def _find_link(self, topology: Any, source: str | None, target: str | None) -> Any:
        if not source or not target:
            raise RuntimeError("Link event requires src and dst")
        wanted = {source, target}
        for link in getattr(topology, "links", {}).values():
            names = {
                getattr(getattr(link, "source", None), "name", ""),
                getattr(getattr(link, "target", None), "name", ""),
            }
            if names == wanted:
                return link
        raise RuntimeError(f"Link {source}--{target} is not in the topology")

    def _apply_events(self, topology: Any, sim_s: float) -> None:
        while self._event_index < len(self._events):
            event = self._events[self._event_index]
            if event.at_s > sim_s:
                break
            self._event_index += 1
            try:
                self._apply_event(topology, event)
            except Exception as exc:  # noqa: BLE001 - record and continue
                message = f"event {event.action} at {event.at_s}s failed: {exc}"
                logging.error(message)
                self._errors.append(message)

    def _apply_event(self, topology: Any, event: EventSpec) -> None:
        if event.action == "node_restart":
            topology.restart_node(event.src)
            return

        link = self._find_link(topology, event.src, event.dst)
        if event.action == "link_down":
            set_state = getattr(topology, "set_link_state", None)
            if callable(set_state):
                set_state(link, up=False)
            else:
                topology.simulate_link_failure([link])
        elif event.action == "link_up":
            set_state = getattr(topology, "set_link_state", None)
            if not callable(set_state):
                raise RuntimeError("link_up requires set_link_state support")
            set_state(link, up=True)
        elif event.action == "impairment":
            set_impairment = getattr(topology, "set_link_impairment", None)
            if not callable(set_impairment):
                raise RuntimeError("impairment events require set_link_impairment")
            set_impairment(
                link,
                loss_percent=event.loss_percent,
                jitter_ms=event.jitter_ms,
            )
        else:
            raise RuntimeError(f"Unsupported event action {event.action!r}")

    def _start_traffic(self, topology: Any, sim_s: float, live: bool) -> None:
        if not live:
            return
        for index, spec in enumerate(self.scenario.traffic):
            if index in self._started_traffic or spec.start_s > sim_s:
                continue
            self._started_traffic.add(index)
            try:
                self._flows.extend(self._create_flow(topology, spec))
            except Exception as exc:  # noqa: BLE001 - record and continue
                message = f"traffic {spec.src}->{spec.dst} failed: {exc}"
                logging.error(message)
                self._errors.append(message)

    def _create_flow(self, topology: Any, spec: TrafficSpec) -> list[Any]:
        source = topology.get_node_by_name(spec.src)
        destination = topology.get_node_by_name(spec.dst)
        if source is None:
            raise RuntimeError(f"Unknown source node {spec.src!r}")
        if destination is None:
            raise RuntimeError(f"Unknown destination node {spec.dst!r}")

        if spec.tool == "ping":
            from satgonetem.traffic import PingConfig

            return list(
                topology.ping(
                    source,
                    destination,
                    PingConfig(count=spec.count, ip_version=spec.ip_version),
                )
            )

        from satgonetem.traffic import Iperf3Config

        return list(
            topology.run_iperf3(
                source,
                destination,
                Iperf3Config(
                    protocol=spec.protocol,
                    duration=max(1, int(round(spec.duration_s))),
                    bandwidth_mbps=spec.bandwidth_mbps,
                    ip_version=spec.ip_version,
                ),
            )
        )

    def _record_error(self, message: str) -> None:
        logging.error(message)
        self._errors.append(message)

    def _collect_flows(
        self,
        timeout_s: float = 300.0,
        *,
        interrupted: bool = False,
        stop: Event | None = None,
    ) -> list[dict[str, Any]]:
        collected: list[dict[str, Any]] = []
        for flow in self._flows:
            source = getattr(getattr(flow, "source", None), "name", "")
            destination = getattr(getattr(flow, "destination", None), "name", "")
            entry: dict[str, Any] = {
                "source": source,
                "destination": destination,
                "tool": type(flow).__name__,
                "error": None,
            }
            stop_handler = getattr(flow, "stop", None)
            stopped = False

            def stop_flow(stop_handler: Any = stop_handler) -> None:
                nonlocal stopped
                if stopped or not callable(stop_handler):
                    return
                stopped = True
                stop_handler()

            cancelled_flow = False
            try:
                is_alive = getattr(flow, "is_alive", lambda: False)
                join = getattr(flow, "join", None)
                if not interrupted and callable(join):
                    if stop is None:
                        join(timeout=timeout_s)
                    else:
                        deadline = time.monotonic() + timeout_s
                        while not stop.is_set():
                            remaining = deadline - time.monotonic()
                            if remaining <= 0:
                                break
                            join(timeout=min(remaining, 0.2))
                            if not is_alive():
                                break

                if is_alive():
                    cancelled_flow = stop is not None and stop.is_set()
                    stop_flow()
                    if cancelled_flow:
                        entry["error"] = "flow stopped on request"
                    elif interrupted:
                        entry["error"] = "flow stopped due to interruption"
                    else:
                        entry["error"] = "flow did not finish before the timeout"
                else:
                    result = flow.results()
                    to_json = getattr(result, "to_json", None)
                    entry["result"] = to_json() if callable(to_json) else repr(result)
            except Exception as exc:  # noqa: BLE001 - one flow must not abort
                cancelled_flow = False
                entry["error"] = str(exc)
            finally:
                # A failed join still leaves a command/thread that must be
                # stopped before the backend goes away.
                if entry["error"] is not None:
                    try:
                        stop_flow()
                    except Exception as exc:  # noqa: BLE001 - record and continue
                        stop_error = f"stopping flow failed: {exc}"
                        logging.warning(stop_error)
                        entry["stop_error"] = stop_error
                        entry["error"] = f"{entry['error']}; {stop_error}"
            if entry["error"] and not cancelled_flow:
                self._record_error(
                    f"flow {entry['source']}->{entry['destination']}: {entry['error']}"
                )
            collected.append(entry)
        return collected

    def _stop_backend(self, topology: Any) -> None:
        if not self._started_backend:
            return
        self._started_backend = False
        try:
            stop = getattr(topology, "stop", None)
            if callable(stop):
                stop()
        except Exception as exc:  # noqa: BLE001 - best-effort cleanup
            message = f"stopping the simulation loop failed: {exc}"
            logging.warning(message)
            self._errors.append(message)
        try:
            topology.stop_gonetem()
        except Exception as exc:  # noqa: BLE001 - preserve primary error
            message = f"stopping GoNetEm failed: {exc}"
            logging.warning(message)
            self._errors.append(message)

    def _sample(
        self,
        collector: Any,
        writer: JsonlMetricsWriter,
        samples: list[dict[str, Any]],
    ) -> None:
        try:
            sample = collector.sample()
        except Exception as exc:  # noqa: BLE001 - sampling must not lose artifacts
            self._record_error(f"metrics sampling failed: {exc}")
            return
        samples.append(sample)
        writer.write(sample)

    def _finalize_run(
        self,
        run_dir: Path,
        topology: Any,
        live: bool,
        *,
        interrupted: bool = False,
        stop: Event | None = None,
    ) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        try:
            flows = self._collect_flows(interrupted=interrupted, stop=stop)
        except Exception as exc:  # noqa: BLE001 - artifacts must still be written
            self._record_error(f"collecting flow results failed: {exc}")
            flows = []
        try:
            write_json(run_dir / "flows.json", flows)
        except Exception as exc:  # noqa: BLE001 - report what can be written
            self._record_error(f"writing flows.json failed: {exc}")
        if (
            live
            and topology is not None
            and self.scenario.connectivity
            and not interrupted
            and (stop is None or not stop.is_set())
        ):
            try:
                matrix = topology.connectivity_matrix()
                write_json(run_dir / "connectivity.json", matrix.to_dict())
            except Exception as exc:  # noqa: BLE001 - report and continue
                self._record_error(f"connectivity matrix failed: {exc}")
        self._stop_backend(topology)
        try:
            write_json(run_dir / "errors.json", self._errors)
        except Exception as exc:  # noqa: BLE001 - report cannot always be written
            logging.error("Writing errors.json failed: %s", exc)
        try:
            summary = build_report(run_dir)
        except Exception as exc:  # noqa: BLE001 - keep the run result useful
            message = f"building the run report failed: {exc}"
            logging.error(message)
            self._errors.append(message)
            summary = {
                "errors": list(self._errors),
                "flows": {
                    "count": len(flows),
                    "errors": len([flow for flow in flows if flow.get("error")]),
                    "results": flows,
                },
            }
        return flows, summary

    # ------------------------------------------------------------------
    # Main entry point
    # ------------------------------------------------------------------

    def run(
        self,
        output_dir: str | Path | None = None,
        *,
        live: bool = True,
        dry_run: bool = False,
        realtime: bool | None = None,
        on_progress: Callable[[RunProgress], None] | None = None,
        stop: Event | None = None,
        before_start: Callable[[str], None] | None = None,
    ) -> RunResult:
        """Run the scenario and write artifacts.

        Args:
            output_dir: Explicit run directory. Defaults to the scenario's
                ``output_dir`` or ``runs/<name>_<UTC timestamp>``.
            live: Start GoNetEm and run traffic. ``False`` loads the topology
                and samples it without starting containers.
            dry_run: Validate and write the manifest without loading the
                topology.
            realtime: Pace ticks at ``tick_s`` wall-clock seconds. Defaults to
                True for a live run with traffic, so flow durations and
                simulation ticks share a time base. Tests pass False.
            on_progress: Observe lifecycle phases and completed simulation ticks.
            stop: Request cooperative cancellation between backend operations.
            before_start: Check live prerequisites for the effective GoNetEm endpoint.
        """
        if realtime is None:
            realtime = bool(live and self.scenario.traffic)

        # A runner instance may be reused; per-run state must not leak into
        # the next run.
        self._events = self._expand_events(self.scenario.events)
        self._event_index = 0
        self._started_traffic.clear()
        self._flows = []
        self._errors = []
        self._started_backend = False

        if dry_run:
            self.validate()
        run_dir = self._output_dir(output_dir)
        manifest = self.scenario.to_dict()
        topology_value = manifest.get("topology")
        if topology_value:
            topology_path = Path(str(topology_value))
            if topology_path.is_absolute():
                manifest["topology"] = str(topology_path)
            else:
                candidate = (Path(self.scenario.base_dir) / topology_path).resolve()
                if candidate.is_file():
                    manifest["topology"] = str(candidate)
        manifest["run_dir"] = str(run_dir)
        manifest["started_at"] = self._now().isoformat()
        write_text_atomic(
            run_dir / "manifest.yaml",
            yaml.safe_dump(manifest, sort_keys=False),
        )

        def notify(
            phase: RunPhase, sim_s: float = 0.0, *, sample: dict | None = None
        ) -> None:
            if on_progress is not None:
                try:
                    on_progress(
                        RunProgress(
                            phase,
                            run_dir,
                            sim_s,
                            sample,
                            backend=(
                                topology
                                if live
                                and phase in {"addressing", "routing", "running"}
                                else None
                            ),
                            ipv6_enabled=bool(getattr(topology, "ipv6_enabled", False)),
                        )
                    )
                except Exception:
                    logging.exception("Run progress observer failed")

        def check_stop() -> None:
            if stop is not None and stop.is_set():
                raise _RunCancelled

        topology = None
        notify("preparing")
        if dry_run:
            (run_dir / "metrics.jsonl").write_text("", encoding="utf-8")
            write_json(run_dir / "flows.json", [])
            write_json(run_dir / "errors.json", self._errors)
            summary = build_report(run_dir)
            return RunResult(
                run_dir=run_dir,
                summary=summary,
                errors=list(self._errors),
                cancelled=stop is not None and stop.is_set(),
            )

        samples: list[dict[str, Any]] = []
        flows: list[dict[str, Any]] = []
        try:
            check_stop()
            topology = self._load_topology()
            topology.update_time = self.scenario.tick_s
            if hasattr(topology, "update_factor"):
                topology.update_factor = 1.0
            collector = self._collector_factory(topology)
        except Exception as exc:  # noqa: BLE001 - persist a failed preparation
            cancelled = isinstance(exc, _RunCancelled)
            if not cancelled:
                self._record_error(f"preparing the topology failed: {exc}")
            (run_dir / "metrics.jsonl").write_text("", encoding="utf-8")
            notify("finalizing")
            flows, summary = self._finalize_run(run_dir, None, live)
            return RunResult(
                run_dir=run_dir,
                summary=summary,
                flows=flows,
                errors=list(self._errors),
                cancelled=cancelled,
            )

        interrupted: BaseException | None = None
        cancelled = False
        sim_s = 0.0
        try:
            check_stop()
            if live:
                if before_start is not None:
                    before_start(topology.gonetem_server)
                check_stop()
                notify("starting")
                check_stop()
                # Mark the backend as started before the call so a startup
                # failure still reaches _stop_backend() and retries any
                # launcher retained by the lifecycle mixin.
                self._started_backend = True
                topology.start_gonetem()
                check_stop()
                notify("addressing")
                check_stop()
                topology.set_ip_addresses()
                check_stop()
                if self.scenario.routing:
                    notify("routing")
                    check_stop()
                    result = topology.init_routing(self.scenario.routing)
                    if isinstance(result, (int, float)) and result < 0:
                        raise RuntimeError(
                            f"Routing initialization failed for "
                            f"{self.scenario.routing!r}"
                        )

            with JsonlMetricsWriter(run_dir / "metrics.jsonl") as writer:
                self._sample(collector, writer, samples)
                last_sample_s = 0.0
                notify("running", sample=samples[-1] if samples else None)
                check_stop()

                t0 = time.monotonic()
                if live:
                    self._apply_events(topology, 0.0)
                self._start_traffic(topology, 0.0, live)
                sim_s = self._sim_time(topology, self.scenario.tick_s)
                initial_sim_s = sim_s
                end_s = self.scenario.duration_s

                while sim_s < end_s:
                    check_stop()
                    next_tick_s = sim_s + self.scenario.tick_s
                    deadline_s = min(next_tick_s, end_s)
                    if realtime:
                        target = t0 + (deadline_s - initial_sim_s)
                        delay = target - time.monotonic()
                        if delay > 0:
                            if stop is None:
                                time.sleep(delay)
                            else:
                                stop.wait(delay)
                    check_stop()
                    if next_tick_s <= end_s:
                        topology.next_step()
                        updated_s = self._sim_time(topology, self.scenario.tick_s)
                        if updated_s <= sim_s:
                            raise RuntimeError("Simulation tick did not advance time")
                        sim_s = min(updated_s, end_s)
                    else:
                        sim_s = end_s
                    check_stop()
                    if live:
                        self._apply_events(topology, sim_s)
                    self._start_traffic(topology, sim_s, live)
                    if (
                        next_tick_s <= end_s
                        and sim_s - last_sample_s >= self.scenario.metrics_interval_s
                    ):
                        self._sample(collector, writer, samples)
                        last_sample_s = sim_s
                    notify("running", sim_s, sample=samples[-1] if samples else None)
        except _RunCancelled:
            cancelled = True
        except Exception as exc:  # noqa: BLE001 - finalize artifacts first
            self._record_error(f"simulation failed: {exc}")
        except BaseException as exc:  # noqa: BLE001 - finalize before re-raising
            interrupted = exc

        notify("finalizing", sim_s, sample=samples[-1] if samples else None)
        flows, summary = self._finalize_run(
            run_dir, topology, live, interrupted=interrupted is not None, stop=stop
        )
        result = RunResult(
            run_dir=run_dir,
            summary=summary,
            samples=samples,
            flows=flows,
            errors=list(self._errors),
            cancelled=cancelled or (stop is not None and stop.is_set()),
        )
        if interrupted is not None:
            raise interrupted
        return result
