#!/usr/bin/env python3
"""Forward one command to the SatGoNetEm node agent.

``sgn-agent`` (PID 1) holds ``NET_ADMIN``; Ruscker's ``NodeService.Exec``
processes do not. The launcher invokes this client through
``NodeService.Exec`` with a base64-encoded JSON request:

    sgn-exec <base64-json>

The request is ``{"command": [...], "detach": false}``. The agent response is
replayed on stdout/stderr and its exit code becomes this process exit code.
"""

from __future__ import annotations

import base64
import json
import socket
import sys

SOCKET_PATH = "/run/sgn/agent.sock"


def _exchange(request: dict) -> dict:
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
        client.settimeout(600.0)
        client.connect(SOCKET_PATH)
        client.sendall((json.dumps(request) + "\n").encode("utf-8"))
        chunks = bytearray()
        while True:
            chunk = client.recv(65536)
            if not chunk:
                break
            chunks.extend(chunk)
            if b"\n" in chunk:
                break
    line = bytes(chunks).split(b"\n", 1)[0]
    if not line:
        raise RuntimeError("agent closed the connection without a response")
    response = json.loads(line)
    if not isinstance(response, dict):
        raise RuntimeError("agent returned a non-object response")
    return response


def _fail(message: str, code: int = 3) -> int:
    sys.stderr.write(f"sgn-exec: {message}\n")
    return code


def main(argv: list[str]) -> int:
    if len(argv) == 2 and argv[1] == "--ping":
        request = {"ping": True}
    elif len(argv) == 2:
        try:
            request = json.loads(base64.b64decode(argv[1]).decode("utf-8"))
        except (ValueError, UnicodeDecodeError) as exc:
            return _fail(f"invalid request payload: {exc}", code=2)
        if not isinstance(request, dict):
            return _fail("request payload must be a JSON object", code=2)
    else:
        return _fail("usage: sgn-exec <base64-json> | --ping", code=2)

    try:
        response = _exchange(request)
    except (OSError, RuntimeError, json.JSONDecodeError) as exc:
        return _fail(f"cannot reach {SOCKET_PATH}: {exc}")

    error = response.get("error") or ""
    if request.get("ping"):
        return 0 if error == "pong" else _fail(error or "agent did not answer ping")

    try:
        stdout = base64.b64decode(response.get("stdout_b64") or "")
        stderr = base64.b64decode(response.get("stderr_b64") or "")
    except (ValueError, TypeError) as exc:
        return _fail(f"invalid agent response: {exc}", code=4)

    if stdout:
        sys.stdout.buffer.write(stdout)
        sys.stdout.buffer.flush()
    if stderr:
        sys.stderr.buffer.write(stderr)
        sys.stderr.buffer.flush()
    if error:
        sys.stderr.write(f"sgn-exec: {error}\n")
        sys.stderr.flush()
        if not stderr:
            return 4
    try:
        return int(response.get("exit_code", 1))
    except (TypeError, ValueError):
        return 4


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
