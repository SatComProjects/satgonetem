"""Read only nodes reported by ProjectGetStatus."""

from unittest.mock import MagicMock

import pytest

from satgonetem.launchers.gonetem_inspection import inspect_project_node


def test_inspect_running_node():
    run = MagicMock(side_effect=["eth0 UP", "default dev eth0"])
    project = {"id": "test", "nodes": [{"name": "Sat0", "running": True}]}
    assert inspect_project_node(project, "Sat0", run=run) == {
        "node": "Sat0",
        "node_state": "running",
        "addresses": "eth0 UP",
        "ipv4_routes": "default dev eth0",
    }
    assert [c.args for c in run.call_args_list] == [
        (["ip", "-brief", "address", "show"],),
        (["ip", "-4", "route", "show"],),
    ]
    assert all(c.kwargs == {"timeout_s": 2.0} for c in run.call_args_list)


def test_inspect_stopped_or_unknown_node():
    run = MagicMock()
    project = {"id": "test", "nodes": [{"name": "Sat0", "running": False}]}
    assert inspect_project_node(project, "Sat0", run=run) == {
        "node": "Sat0",
        "node_state": "stopped",
    }
    with pytest.raises(ValueError, match="not a node"):
        inspect_project_node(project, "unknown", run=run)
    run.assert_not_called()
