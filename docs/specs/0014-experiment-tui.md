# 0014 — Experiment terminal console

- **Status:** Implemented
- **Date:** 2026-12-07
- **Depends on:** 0010, 0011, 0012

## Context

Operators can edit YAML with the scenario shell and run it with the CLI.
The console puts scenario editing on the left and experiment health on the
right, with a command bar and activity area available throughout a run.

## Engineering principles

Reuse the YAML schema, defaults, doctor checks, experiment runner, artifact
writers, and ports. Keep widget state in the TUI, lifecycle and cancellation
in the runner, and status sampling and container reads behind their existing
service and adapter boundaries. A local child process isolates backend
output and blocking work. A private status file carries the latest snapshot
and a private stop marker carries a cooperative cancellation request.

## Requirements

- Provide `satgonetem tui [scenario.yaml]` with the optional `tui` extra.
  Other CLI entry points must work without the extra. Keep Python 3.10 support.
- Open or create a scenario, edit its YAML, show a structured summary, validate
  and save with the existing schema, and preserve the original source folder
  for relative topology paths. Invalid YAML and unsaved edits block run
  startup. Protect unsaved edits on open, new, and quit.
- Run in dry-run, offline, or live mode with one active run per console.
  Validate the referenced topology path on dry-run and run existing doctor
  checks before a live start. Use the existing runner and its artifacts.
- Show the current phase, simulation progress, last observed link state,
  backend-reported running nodes and interfaces, address application, and
  routing initialization. Show a timestamp or age and label missing or
  expired observations. Inspect a selected running project node with bounded
  read-only Docker checks for its state, addresses, and IPv4 routes.
- Stop and quit must request cleanup and wait for the worker. Cancellation
  skips pending connectivity work and actions at the next safe checkpoint.
  Surface worker, cleanup, and validation errors while keeping the terminal
  usable. Existing blocking backend calls must finish before the runner can
  honor a stop. Preserve existing CLI behavior for callers without monitoring.
- Keep the run directory, latest health, and report accessible after the
  worker exits. Show both main panes in a wide terminal and support switching
  focus between them at narrow widths.

## Acceptance criteria

- Headless tests cover editing, validation, unsaved edits, and responsive
  pane selection. Subprocess tests cover a dry-run and offline artifacts.
- Runner tests cover phase order, cooperative stop during startup and a paced
  run, skipping optional connectivity, and teardown failure reporting.
- Scope all reads to the active project and validate selected node names.
  Observations and their failures must leave the experiment outcome governed
  by the runner. Docker and GoNetEm are injectable boundaries for unit tests.
- The regular CLI shares validation and execution. There is no duplicated
  network behavior or new dependency in the base installation.

## Non-goals

Per-field editors, live mutation, routing convergence, IPv6 routing,
concurrent runs, attach/detach, and background execution after quitting
are deferred.

## Risks and mitigations

Use atomic snapshots and a bounded activity view. Keep the saved input
immutable for the worker. Treat GoNetEm project counts, address application,
and route initialization as distinct observations. A failed cleanup takes
precedence over a successful stop. Abrupt termination may require operator
cleanup. Live verification requires a working GoNetEm and Docker setup.

## Verification

Run the focused TUI and runner tests, the full suite with the coverage gate,
Ruff lint and format checks, mypy, the dependency audit, and the package build.
Run a small live scenario when GoNetEm and Docker are available.

## Completion report

The console uses the existing scenario and experiment APIs. The worker
keeps backend output out of the terminal and reports lifecycle checkpoints
without moving network behavior into Textual.

The parser, cooperative stop, and RPC deadline regressions failed before
implementation. The focused run of console, runner, CLI, backend control,
link-operation, and routing-verifier tests passed all 187 tests. Ruff lint
and formatting, mypy, `uv lock --check`, the dependency audit, and the 0.5.0
package build exited successfully. The audit could not check packages
installed from the Git source or the local project.

The Docker and GoNetEm prerequisite checks passed. The live smoke test
found a running GoNetEm container and exited before opening a project.
Live counts, node inspection, and cleanup remain unverified against the
shared host. Dry and offline subprocess tests exercised artifact creation.
