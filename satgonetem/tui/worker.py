"""Private subprocess entry point for the experiment console."""

from __future__ import annotations

import argparse
import logging
import time
from datetime import datetime
from pathlib import Path
from subprocess import SubprocessError
from threading import Event, Thread
from typing import Any

from satgonetem.cli.main import doctor_checks
from satgonetem.experiment import ExperimentRunner, Scenario
from satgonetem.experiment.progress import BackendStatusSource, RunProgress
from satgonetem.launchers.gonetem_inspection import inspect_project_node
from satgonetem.telemetry.writers import write_json
from satgonetem.tui.session import RUN_MODES, RunMode


def _check_host(server: str) -> None:
    checks = doctor_checks(server)
    for check in checks:
        print(f"{check.name} {'OK' if check.ok else 'failed'} · {check.detail}")
    if any(not check.ok for check in checks):
        raise RuntimeError("Live prerequisites failed. See the activity pane.")


def _watch_stop(directory: Path, stop: Event, done: Event) -> None:
    while not done.is_set():
        if (directory / "stop").exists():
            stop.set()
            return
        done.wait(0.1)


def _sample_backend(backend: BackendStatusSource, directory: Path, done: Event) -> None:
    last_selection = ""
    detail: dict[str, str] = {}
    while not done.is_set():
        observed: dict[str, Any] = {"observed_at": time.time()}
        try:
            project = backend.get_backend_status(timeout_s=2.0)
        except (RuntimeError, ValueError, OSError) as exc:
            observed["error"] = str(exc)
        else:
            observed.update(
                project_id=project["id"],
                project_running=project["running"],
                nodes_running=sum(node["running"] for node in project["nodes"]),
                nodes_total=len(project["nodes"]),
                interfaces_up=sum(
                    interface["up"]
                    for node in project["nodes"]
                    for interface in node["interfaces"]
                ),
                interfaces_total=sum(
                    len(node["interfaces"]) for node in project["nodes"]
                ),
            )
            request = directory / "node"
            if request.is_file():
                selection = request.read_text(encoding="utf-8")
                if selection != last_selection:
                    node = selection.split("\n", 1)[0]
                    try:
                        detail = inspect_project_node(project, node)
                    except (ValueError, OSError, SubprocessError) as exc:
                        detail = {"node": node, "error": str(exc)}
                    detail["observed_at"] = str(time.time())
                    last_selection = selection
            observed["detail"] = detail
        write_json(directory / "backend.json", observed)
        done.wait(2.0)


class _ProgressWriter:
    def __init__(self, directory: Path, scenario: Scenario, mode: RunMode) -> None:
        self.directory = directory
        self.state: dict[str, Any] = {
            "phase": "preparing",
            "mode": mode,
            "duration_s": scenario.duration_s,
            "routing": scenario.routing,
        }
        self._last_phase = ""
        self._last_write = 0.0
        self._done = Event()
        self._backend_thread: Thread | None = None

    def update(self, progress: RunProgress) -> None:
        if progress.phase == "finalizing":
            self._done.set()
        if progress.backend is not None and self._backend_thread is None:
            self._backend_thread = Thread(
                target=_sample_backend,
                args=(progress.backend, self.directory, self._done),
                daemon=True,
            )
            self._backend_thread.start()

        now = time.monotonic()
        if progress.phase == self._last_phase and now - self._last_write < 0.25:
            return
        if progress.phase != self._last_phase:
            print(progress.phase.capitalize(), flush=True)
        self._last_phase, self._last_write = progress.phase, now
        self.state.update(
            phase=progress.phase,
            run_dir=str(progress.run_dir.resolve()),
            sim_time_s=progress.sim_time_s,
        )
        if progress.phase in {"routing", "running"} and self.state["mode"] == "live":
            self.state["addresses"] = "IPv4 + IPv6" if progress.ipv6_enabled else "IPv4"
        if progress.phase == "running" and self.state["mode"] == "live":
            self.state["routing_initialized"] = bool(self.state["routing"])
        if progress.sample is not None:
            links = progress.sample.get("links", [])
            self.state.update(
                satellites=progress.sample["topology"]["satellites"],
                ground_stations=progress.sample["topology"]["ground_stations"],
                links_total=len(links),
                links_up=sum(link["active"] for link in links),
                metrics_time_s=progress.sample.get("sim_time_s", 0.0),
                sampled_at=datetime.fromisoformat(
                    progress.sample["timestamp_utc"]
                ).timestamp(),
            )
        self.publish()

    def publish(self, **fields: Any) -> None:
        self.state.update(fields)
        write_json(self.directory / "status.json", self.state)

    def close(self) -> None:
        self._done.set()
        if self._backend_thread is not None:
            self._backend_thread.join()


def run_worker(
    directory: Path, source: Path, mode: RunMode, output_dir: Path | None
) -> int:
    stop, done = Event(), Event()
    if (directory / "stop").exists():
        stop.set()
    watch = Thread(target=_watch_stop, args=(directory, stop, done), daemon=True)
    watch.start()
    progress = None
    try:
        scenario = Scenario.from_yaml(
            (directory / "scenario.yaml").read_text(encoding="utf-8"), source
        )
        runner = ExperimentRunner(scenario)
        progress = _ProgressWriter(directory, scenario, mode)
        progress.publish()
        runner.validate()
        result = runner.run(
            output_dir,
            live=mode == "live",
            dry_run=mode == "dry",
            on_progress=progress.update,
            stop=stop,
            before_start=_check_host if mode == "live" else None,
        )
        phase = (
            "failed"
            if result.errors
            else "cancelled"
            if result.cancelled
            else "completed"
        )
        progress.publish(phase=phase, errors=result.errors)
        return int(bool(result.errors))
    except (OSError, ValueError, RuntimeError) as exc:
        if progress is None:
            write_json(
                directory / "status.json", {"phase": "failed", "errors": [str(exc)]}
            )
        else:
            progress.publish(phase="failed", errors=[str(exc)])
        logging.error("%s", exc)
        return 1
    finally:
        if progress is not None:
            progress.close()
        done.set()
        watch.join()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("source", type=Path)
    parser.add_argument("mode", choices=RUN_MODES)
    parser.add_argument("output_dir", type=Path, nargs="?")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s · %(message)s")
    return run_worker(args.directory, args.source, args.mode, args.output_dir)


if __name__ == "__main__":
    raise SystemExit(main())
