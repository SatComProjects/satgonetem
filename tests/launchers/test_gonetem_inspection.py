"""Run project-scoped container diagnostics through an injected command port."""

from subprocess import CompletedProcess

import pytest

from satgonetem.launchers.gonetem_inspection import inspect_project_node


def test_inspect_node_checks_docker_and_installed_addresses_routes():
    class Runner:
        def __init__(self):
            self.commands = []

        def run(self, args, **kwargs):
            self.commands.append(args)
            assert kwargs == {"check": True, "timeout": 2.0}
            outputs = ("running", "eth0 UP 10.1.0.2/31", "10.1.0.0/31 dev eth0")
            return CompletedProcess(args, 0, outputs[len(self.commands) - 1], "")

    runner = Runner()
    result = inspect_project_node(
        {"id": "test", "nodes": [{"name": "Sat0"}]}, "Sat0", runner=runner
    )
    assert result == {
        "node": "Sat0",
        "docker_state": "running",
        "addresses": "eth0 UP 10.1.0.2/31",
        "ipv4_routes": "10.1.0.0/31 dev eth0",
    }
    assert all("ntmtest.Sat0" in cmd for cmd in runner.commands)
    assert runner.commands[1][3:] == ["ip", "-brief", "address", "show"]
    assert runner.commands[2][3:] == ["ip", "-4", "route", "show"]


def test_inspect_node_rejects_names_outside_active_project():
    class NoCommands:
        def run(self, args, **kwargs):
            pytest.fail(f"unexpected command: {args}")

    with pytest.raises(ValueError, match="not a node in the active project"):
        inspect_project_node(
            {"id": "test", "nodes": [{"name": "Sat0"}]}, "unknown", runner=NoCommands()
        )
