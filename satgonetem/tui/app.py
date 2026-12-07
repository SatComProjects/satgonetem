"""Keyboard-first terminal interface for SatGoNetem experiments."""

from __future__ import annotations

import shlex
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

from textual import events, on
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.timer import Timer
from textual.widgets import Footer, Header, Input, RichLog, Static, TextArea

from satgonetem.experiment import Scenario
from satgonetem.tui.document import ScenarioDocument, summarize
from satgonetem.tui.health import PHASE_LABELS, health_text
from satgonetem.tui.session import RUN_MODES, RunMode, RunSession

COMMAND_HELP = """
/open PATH          Open a YAML scenario
/new PATH           Draft a scenario using the default constellation
/save               Validate and save the draft
/validate           Check YAML, settings, and the topology reference
/discard            Reload saved YAML or discard an unsaved new file
/run [MODE] [OUT]   Start live (default), offline, or dry
/stop               Stop and clean up the current run
/node NAME          Inspect a live project node (for example Sat0)
/report             Read the latest run report
/quit               Stop any active run and close the console

Quote paths containing spaces.
""".strip()


class TextScreen(ModalScreen[None]):
    BINDINGS = [Binding("escape", "dismiss", "Close", priority=True)]

    def __init__(self, title: str, text: str) -> None:
        super().__init__()
        self.title_text = title
        self.text = text

    def compose(self) -> ComposeResult:
        with Vertical(id="modal"):
            yield Static(self.title_text, classes="heading")
            yield TextArea(self.text, read_only=True, soft_wrap=True)
            yield Static("Esc  Close")


class ExperimentApp(App[None]):
    TITLE = "SatGoNetem"
    ENABLE_COMMAND_PALETTE = False
    BINDINGS = [
        Binding("f1", "help", "Commands"),
        Binding("f6", "switch_pane", "Switch pane"),
        Binding("ctrl+p", "command", "Command"),
        Binding("ctrl+s", "save", "Save", priority=True),
        Binding("ctrl+q", "quit", "Quit", priority=True),
    ]
    CSS = """
    #panes { height: 1fr; }
    #experiment, #health-pane { width: 1fr; height: 100%; padding: 0 1; }
    #experiment { border: round $primary; }
    #health-pane { border: round $secondary; }
    .heading { height: 1; text-style: bold; color: $accent; }
    #filename { height: 1; text-overflow: ellipsis; color: $text-muted; }
    #summary-pane { height: auto; max-height: 7; margin-bottom: 1; }
    #editor { height: 1fr; }
    #health-view { height: 1fr; }
    #activity { height: 5; border-top: solid $primary; padding: 0 1; }
    #message { height: auto; max-height: 2; padding: 0 1; }
    #command { height: 3; }
    #modal {
        width: 90%; height: 85%; border: round $accent;
        background: $surface; padding: 1;
    }
    TextScreen { align: center middle; }
    #modal TextArea { height: 1fr; }
    .hidden-pane { display: none; }
    """

    def __init__(
        self,
        scenario_path: Path | None = None,
        *,
        session_factory: Callable[
            [Path, str, RunMode, Path | None], RunSession
        ] = RunSession,
    ) -> None:
        super().__init__()
        self.initial_path = scenario_path
        self._session_factory = session_factory
        self._document: ScenarioDocument | None = None
        self._session: RunSession | None = None
        self._quit_after_run = False
        self._stopping = False
        self._health_selected = False
        self._node: str | None = None
        self._status: dict[str, Any] = {}
        self._backend: dict[str, Any] = {}
        self._rendered_health = ""
        self._summary_timer: Timer | None = None

    def compose(self) -> ComposeResult:
        yield Header()
        with Horizontal(id="panes"):
            with Vertical(id="experiment"):
                yield Static("Experiment", classes="heading")
                yield Static("No scenario", id="filename", markup=False)
                with VerticalScroll(id="summary-pane"):
                    yield Static(
                        "Use /open or /new to begin.", id="summary", markup=False
                    )
                yield TextArea(
                    id="editor", soft_wrap=True, show_line_numbers=True, disabled=True
                )
            with Vertical(id="health-pane"):
                yield Static("Health", classes="heading")
                with VerticalScroll(id="health-view"):
                    yield Static(id="health", markup=False)
        yield RichLog(id="activity", max_lines=250, markup=False, wrap=True)
        yield Static("F1 lists commands", id="message", markup=False)
        yield Input(placeholder="Command  /open  /new  /run  /help", id="command")
        yield Footer()

    @property
    def _editor(self) -> TextArea:
        return self.query_one("#editor", TextArea)

    @property
    def _dirty(self) -> bool:
        return (
            self._document is not None
            and self._editor.text != self._document.saved_text
        )

    def on_mount(self) -> None:
        if self.initial_path is not None:
            self._attempt(self._open, str(self.initial_path))
        self._update_layout()
        self._render_health()
        self.action_command()
        self.set_interval(0.25, self._poll_run)

    def on_resize(self, _event: events.Resize) -> None:
        if self.query("#panes"):
            self._update_layout()

    def _update_layout(self) -> None:
        compact = self.size.width < 84
        self.query_one("#experiment").set_class(
            compact and self._health_selected, "hidden-pane"
        )
        self.query_one("#health-pane").set_class(
            compact and not self._health_selected, "hidden-pane"
        )

    def _message(self, value: str) -> None:
        self.query_one("#message", Static).update(value)

    def _attempt(self, action: Callable[..., None], *args: str) -> None:
        try:
            action(*args)
        except (OSError, ValueError, RuntimeError) as exc:
            self._message(str(exc))

    def action_help(self) -> None:
        self.push_screen(TextScreen("Experiment commands", COMMAND_HELP))

    def action_command(self) -> None:
        self.query_one("#command", Input).focus()

    def action_switch_pane(self) -> None:
        self._health_selected = not self._health_selected
        self._update_layout()
        if self._health_selected:
            self.query_one("#health-view").focus()
        else:
            self._editor.focus()

    def action_save(self) -> None:
        self._attempt(self._save)

    async def action_quit(self) -> None:
        self._attempt(self._quit)

    @on(Input.Submitted, "#command")
    def submit_command(self, event: Input.Submitted) -> None:
        event.input.clear()
        self._attempt(self._dispatch, event.value)

    def _dispatch(self, text: str) -> None:
        parts = shlex.split(text)
        if not parts:
            return
        command, *args = parts
        actions: dict[str, tuple[Callable[..., None], int, int]] = {
            "/open": (self._open, 1, 1),
            "/new": (self._new, 1, 1),
            "/save": (self._save, 0, 0),
            "/validate": (self._validate, 0, 0),
            "/discard": (self._discard, 0, 0),
            "/run": (self._run, 0, 2),
            "/stop": (self._stop, 0, 0),
            "/node": (self._inspect, 1, 1),
            "/report": (self._report, 0, 0),
            "/quit": (self._quit, 0, 0),
            "/help": (self.action_help, 0, 0),
        }
        if command not in actions:
            raise ValueError(f"Unknown command {command!r}. Press F1 for commands.")
        action, minimum, maximum = actions[command]
        if not minimum <= len(args) <= maximum:
            raise ValueError(f"Check the arguments for {command} in F1.")
        action(*args)

    def _require_document(self) -> ScenarioDocument:
        if self._document is None:
            raise ValueError("Open or create a scenario first.")
        return self._document

    def _guard_draft(self) -> None:
        if self._dirty:
            raise ValueError("Unsaved edits. Use /save or /discard.")

    def _load(self, document: ScenarioDocument | None, text: str) -> None:
        self._document = document
        self._editor.disabled = document is None
        self._editor.load_text(text)
        self._refresh_summary()

    def _open(self, path: str) -> None:
        self._guard_draft()
        document = ScenarioDocument.open(Path(path).expanduser())
        self._load(document, document.saved_text or "")
        self._message(f"Opened {document.path}")

    def _new(self, path: str) -> None:
        self._guard_draft()
        document, text = ScenarioDocument.new(Path(path).expanduser())
        self._load(document, text)
        self._message(f"Draft created. Use /save to write {document.path}")

    def _discard(self) -> None:
        document = self._require_document()
        if document.saved_text is None:
            self._load(None, "")
        else:
            document = ScenarioDocument.open(document.path)
            self._load(document, document.saved_text or "")
        self._message("Draft discarded")

    @on(TextArea.Changed, "#editor")
    def editor_changed(self) -> None:
        if self._summary_timer is not None:
            self._summary_timer.stop()
        self._summary_timer = self.set_timer(0.25, self._refresh_summary)

    def _show_summary(self, text: str) -> None:
        filename = str(self._document.path) if self._document else "No scenario"
        if self._dirty:
            filename += "  ·  Unsaved"
        self.query_one("#filename", Static).update(filename)
        self.query_one("#summary", Static).update(text)

    def _refresh_summary(self) -> None:
        if self._document is None:
            self._show_summary("Use /open or /new to begin.")
            return
        try:
            scenario = Scenario.from_yaml(self._editor.text, self._document.path)
        except (OSError, ValueError) as exc:
            self._show_summary(str(exc))
        else:
            self._show_summary(summarize(scenario))

    def _validate(self) -> None:
        scenario = self._require_document().validate(self._editor.text)
        self._show_summary(summarize(scenario))
        self._message("Scenario is valid")

    def _save(self) -> None:
        document = self._require_document()
        scenario = document.save(self._editor.text)
        self._show_summary(summarize(scenario))
        self._message(f"Saved {document.path}")

    def _run(self, mode: str = "live", output_dir: str = "") -> None:
        if self._session is not None:
            raise RuntimeError("An experiment is already running.")
        if mode not in RUN_MODES:
            raise ValueError("Choose live, offline, or dry.")
        document = self._require_document()
        text = self._editor.text
        document.require_saved(text)
        scenario = document.validate(text)
        output = Path(output_dir).expanduser() if output_dir else None
        self._session = self._session_factory(
            document.path, text, cast(RunMode, mode), output
        )
        self._status = {
            "phase": "preparing",
            "mode": mode,
            "duration_s": scenario.duration_s,
        }
        self._backend = {}
        self._node = None
        self._stopping = False
        self.query_one("#activity", RichLog).clear()
        self._message(f"Starting {mode} run · /stop to cancel")
        if self.size.width < 84 and not self._health_selected:
            self.action_switch_pane()
        self._render_health()

    def _stop(self) -> None:
        if self._session is None:
            raise RuntimeError("There is no active experiment.")
        self._session.stop()
        self._stopping = True
        self._message("Stop requested · waiting for the runner to clean up")
        self._render_health()

    def _quit(self) -> None:
        self._guard_draft()
        if self._session is None:
            self.exit()
        else:
            self._stop()
            self._quit_after_run = True

    def _inspect(self, node: str) -> None:
        if (
            self._session is None
            or self._status.get("mode") != "live"
            or self._stopping
        ):
            raise RuntimeError("Node inspection requires an active live run.")
        self._session.inspect(node)
        self._node = node
        self._backend.pop("detail", None)
        self._render_health()

    def _report(self) -> None:
        if "run_dir" not in self._status:
            raise ValueError("There is no run report yet.")
        path = Path(self._status["run_dir"]) / "report.md"
        self.push_screen(TextScreen(str(path), path.read_text(encoding="utf-8")))

    def _render_health(self) -> None:
        rendered = health_text(
            self._status,
            self._backend,
            stopping=self._stopping,
            selected_node=self._node,
        )
        if rendered != self._rendered_health:
            self._rendered_health = rendered
            self.query_one("#health", Static).update(rendered)

    def _poll_run(self) -> None:
        session = self._session
        if session is not None:
            code = session.process.poll()
            try:
                self._status = session.snapshot("status") or self._status
                self._backend = session.snapshot("backend") or self._backend
                for line in session.activity(finished=code is not None):
                    self.query_one("#activity", RichLog).write(line)
            except (OSError, ValueError) as exc:
                self._message(f"Worker status unavailable · {exc}")
            if code is not None:
                self._finish_run(session, code)
        self._render_health()

    def _finish_run(self, session: RunSession, code: int) -> None:
        phase = self._status["phase"]
        if phase not in {"completed", "cancelled", "failed"} or (
            code != 0 and phase != "failed"
        ):
            self._status.update(
                phase="failed",
                errors=[f"Worker exited with code {code} before confirming cleanup."],
            )
            phase = "failed"
        self._session = None
        self._stopping = False
        self._message(f"{PHASE_LABELS[phase]} · /report to view artifacts")
        self._attempt(session.close)
        if self._quit_after_run and phase != "failed" and not self._dirty:
            self.exit()
        self._quit_after_run = False
