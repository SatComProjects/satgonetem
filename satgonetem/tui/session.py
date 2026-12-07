"""Process adapter for one experiment console run."""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from subprocess import DEVNULL
from tempfile import TemporaryDirectory
from typing import Any, Literal

from satgonetem.ports import ProcessRunner, default_runner
from satgonetem.telemetry.writers import write_text_atomic

RunMode = Literal["live", "offline", "dry"]
RUN_MODES: tuple[RunMode, ...] = ("live", "offline", "dry")


class RunSession:
    """Own a worker and its private status files for the lifetime of a run."""

    def __init__(
        self,
        source: Path,
        yaml_text: str,
        mode: RunMode,
        output_dir: Path | None = None,
        *,
        runner: ProcessRunner = default_runner,
    ) -> None:
        self._directory = TemporaryDirectory(prefix="satgonetem-tui-")
        self.directory = Path(self._directory.name)
        self._log_offset = 0
        self._log_tail = ""
        command = [
            sys.executable,
            "-u",
            "-m",
            "satgonetem.tui.worker",
            str(self.directory),
            str(source),
            mode,
        ]
        if output_dir is not None:
            command.append(str(output_dir))
        try:
            write_text_atomic(self.directory / "scenario.yaml", yaml_text)
            with (self.directory / "activity.log").open("wb") as stream:
                self.process = runner.popen(
                    command,
                    stdout=stream,
                    stderr=stream,
                    stdin=DEVNULL,
                    start_new_session=True,
                )
        except BaseException:
            self._directory.cleanup()
            raise

    def stop(self) -> None:
        """Request stop even if the worker has yet to initialize."""
        (self.directory / "stop").touch()

    def inspect(self, node: str) -> None:
        write_text_atomic(self.directory / "node", f"{node}\n{time.monotonic_ns()}")

    def snapshot(self, name: Literal["status", "backend"]) -> dict[str, Any]:
        try:
            return json.loads(
                (self.directory / f"{name}.json").read_text(encoding="utf-8")
            )
        except FileNotFoundError:
            return {}

    def activity(self, *, finished: bool) -> list[str]:
        """Read a bounded batch of activity without replaying old output."""
        with (self.directory / "activity.log").open("rb") as stream:
            stream.seek(0, 2)
            end = stream.tell()
            if end - self._log_offset > 64 * 1024:
                self._log_offset = end - 64 * 1024
                self._log_tail = ""
            stream.seek(self._log_offset)
            chunk = stream.read(64 * 1024)
            self._log_offset = stream.tell()
        text = self._log_tail + chunk.decode("utf-8", errors="replace")
        lines = text.split("\n")
        self._log_tail = lines.pop()[-4096:]
        if finished and self._log_tail:
            lines.append(self._log_tail)
            self._log_tail = ""
        return lines[-100:]

    def close(self) -> None:
        if self.process.poll() is None:
            raise RuntimeError("The experiment is still running")
        self._directory.cleanup()
