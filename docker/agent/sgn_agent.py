#!/usr/bin/env python3
"""Command agent for SatGoNetEm nodes running under ruscker.

Ruscker v0.4.0 executes ``NodeService.Exec`` processes with a fixed capability
set that does not include ``CAP_NET_ADMIN``. SatGoNetEm configures addresses,
routes, qdiscs, and routing daemons inside the node, so the node PID 1 must
hold those capabilities. This process runs as PID 1 (created with
``--cap-add NET_ADMIN``) and executes commands on behalf of
``/usr/local/bin/sgn-exec``, which is invoked through ``NodeService.Exec``.

Wire protocol: one JSON object per line over a Unix stream socket.

    {"command": ["sh", "-c", "..."], "detach": false}
    {"ping": true}

Response:

    {"exit_code": 0, "stdout_b64": "...", "stderr_b64": "...", "error": ""}
"""

from __future__ import annotations

import base64
import contextlib
import json
import os
import signal
import socketserver
import subprocess
import sys
import threading
import time

SOCKET_DIR = "/run/sgn"
SOCKET_PATH = os.path.join(SOCKET_DIR, "agent.sock")
DEFAULT_PATH = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
_REAP_INTERVAL_S = 1.0

_detached: list[subprocess.Popen] = []
_detached_lock = threading.Lock()


def _reaper() -> None:
    """Reap detached children so PID 1 does not accumulate zombies."""
    while True:
        time.sleep(_REAP_INTERVAL_S)
        with _detached_lock:
            alive: list[subprocess.Popen] = []
            for process in _detached:
                if process.poll() is None:
                    alive.append(process)
            _detached[:] = alive


def _run(request: dict) -> dict:
    if request.get("ping"):
        return {"exit_code": 0, "stdout_b64": "", "stderr_b64": "", "error": "pong"}

    raw_command = request.get("command") or []
    if not isinstance(raw_command, list) or not raw_command:
        return {
            "exit_code": 127,
            "stdout_b64": "",
            "stderr_b64": "",
            "error": "command must be a non-empty argument vector",
        }
    command = [str(part) for part in raw_command]
    env = dict(os.environ)
    env.setdefault("PATH", DEFAULT_PATH)

    if request.get("detach"):
        try:
            process = subprocess.Popen(
                command,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                env=env,
                start_new_session=True,
            )
        except OSError as exc:
            return {
                "exit_code": 127,
                "stdout_b64": "",
                "stderr_b64": "",
                "error": f"could not start command: {exc}",
            }
        with _detached_lock:
            _detached.append(process)
        return {"exit_code": 0, "stdout_b64": "", "stderr_b64": "", "error": ""}

    try:
        completed = subprocess.run(
            command,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            env=env,
            check=False,
        )
    except OSError as exc:
        return {
            "exit_code": 127,
            "stdout_b64": "",
            "stderr_b64": base64.b64encode(str(exc).encode()).decode("ascii"),
            "error": f"could not execute command: {exc}",
        }
    return {
        "exit_code": int(completed.returncode),
        "stdout_b64": base64.b64encode(completed.stdout).decode("ascii"),
        "stderr_b64": base64.b64encode(completed.stderr).decode("ascii"),
        "error": "",
    }


class _Handler(socketserver.StreamRequestHandler):
    def handle(self) -> None:
        try:
            line = self.rfile.readline()
            if not line:
                return
            request = json.loads(line)
            response = _run(request if isinstance(request, dict) else {})
        except Exception as exc:  # noqa: BLE001 - report to the client
            response = {
                "exit_code": 1,
                "stdout_b64": "",
                "stderr_b64": "",
                "error": f"agent error: {exc}",
            }
        try:
            self.wfile.write((json.dumps(response) + "\n").encode("utf-8"))
            self.wfile.flush()
        except OSError:
            pass


class _Server(socketserver.ThreadingUnixStreamServer):
    daemon_threads = True
    allow_reuse_address = True
    request_queue_size = 128


def main() -> int:
    os.makedirs(SOCKET_DIR, exist_ok=True)
    with contextlib.suppress(FileNotFoundError):
        os.unlink(SOCKET_PATH)
    threading.Thread(target=_reaper, name="sgn-reaper", daemon=True).start()
    server = _Server(SOCKET_PATH, _Handler)
    os.chmod(SOCKET_PATH, 0o600)

    def _terminate(_signum: int, _frame: object) -> None:
        # PID 1 exiting kills the rest of the PID namespace; avoid
        # shutdown() here because it would wait for serve_forever() while the
        # signal handler is interrupting it in the same thread.
        os._exit(0)

    signal.signal(signal.SIGTERM, _terminate)
    signal.signal(signal.SIGINT, _terminate)
    print(f"sgn-agent listening on {SOCKET_PATH}", file=sys.stderr, flush=True)
    try:
        server.serve_forever(poll_interval=0.2)
    finally:
        server.server_close()
        with contextlib.suppress(FileNotFoundError):
            os.unlink(SOCKET_PATH)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
