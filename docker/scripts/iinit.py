#!/usr/bin/python3
"""Minimal PID 1 keepalive and zombie reaper for SatGoNetEm containers."""

import os
import signal
import time

if __name__ == "__main__":
    is_running = True

    def _shutdown(*_args: object) -> None:
        global is_running
        is_running = False

    def _reap_children(*_args: object) -> None:
        while True:
            try:
                pid, _ = os.waitpid(-1, os.WNOHANG)
                if pid == 0:
                    break
            except ChildProcessError:
                break

    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, _shutdown)
    signal.signal(signal.SIGCHLD, _reap_children)

    while is_running:
        time.sleep(0.5)
