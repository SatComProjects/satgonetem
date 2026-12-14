# External Boundaries and Ports

The ports in `satgonetem/ports.py` isolate external systems from orchestration
and domain code. They are intentionally small; adapters wrap the real library
and tests substitute fakes.

| Port | Default adapter | Consumers |
|---|---|---|
| `CommandRunner` | `SubprocessRunner.run` | controller, diagnostics, HIL |
| `ProcessRunner` | `SubprocessRunner.popen` | diagnostics terminal launch, P4 controller |
| `GrpcClientFactory` | `GoNetEmGrpcClientFactory` | GoNetEm launcher |
| `pid_resolver` | `local_container_pid` | Optional host-local HIL and veth wiring |

## Injection

- `GoNetEmLauncher(..., client_factory=...)`
- `P4Daemon(..., process_runner=...)`
- `HILManager(..., command_runner=..., pid_resolver=...)`
- `ControllerMixin` / `DiagnosticsMixin`: set `command_runner` or
  `process_runner` on the composed `TopologyManager`; otherwise the default
  adapter is used.
- Traits use `default_runner` only when no runner is injected, so existing
  constructors and scripts keep working.

Protocols return normal `subprocess.CompletedProcess`/`Popen` objects so
callers retain familiar error types (`CalledProcessError`, `TimeoutExpired`).
Adapters stay thin: no topology knowledge, no retries, no business logic.

## Remaining boundaries

- `models/node.py` uses the launcher's gRPC client for NodeRun. Explicit
  local veth operations use an injectable PID resolver and `NetworkNamespace`.
- `satgonetem/cli/node_terminal_bridge.py` is itself a CLI adapter and owns its
  gRPC stream; `utils/node_terminal_bridge.py` is a compatibility alias.
- Generated protobuf code remains generated and is not edited.
