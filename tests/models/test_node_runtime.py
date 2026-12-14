"""GoNetEm command execution without a host Docker daemon."""

import shlex
from unittest.mock import MagicMock

import pytest

from satgonetem.proto import netem_pb2
from tests.support import make_satellite


pytestmark = pytest.mark.unit


@pytest.fixture
def node():
    sat = make_satellite("Sat0")
    sat.grpc_client = MagicMock()
    sat.project_id = "abc"
    sat.grpc_client.NodeRun.return_value = netem_pb2.NodeRunResponse(stdout=b"ok\n")
    return sat


def test_attachment_requires_both_handles(node):
    assert node.is_attached
    node.project_id = ""
    assert not node.is_attached
    with pytest.raises(RuntimeError, match="not attached"):
        node.execute_command("uptime")
    node.grpc_client.NodeRun.assert_not_called()
    node.project_id = "abc"
    node.grpc_client = None
    assert not node.is_attached


def test_node_run(node):
    assert node.execute_command("uptime") == "ok"
    node.grpc_client.NodeRun.assert_called_once_with(
        netem_pb2.NodeRunRequest(prjId="abc", node="Sat0", cmd=["sh", "-c", "uptime"])
    )
    node.grpc_client.NodeRun.return_value = netem_pb2.NodeRunResponse(
        exitCode=2, stderr=b"bad"
    )
    with pytest.raises(RuntimeError, match="exit 2.*bad"):
        node.execute_command("false")


@pytest.mark.parametrize("command", ["echo 'a b' && sleep 1", ["echo", "a'; exit 1"]])
def test_detach_uses_node_run(node, command):
    assert node.execute_command(command, detach=True) == ""
    request = node.grpc_client.NodeRun.call_args.args[0]
    assert request.prjId == "abc" and request.node == "Sat0"
    assert request.cmd[:2] == ["sh", "-c"]
    argv = ["sh", "-c", command] if isinstance(command, str) else command
    assert request.cmd[2] == f"nohup {shlex.join(argv)} </dev/null >/dev/null 2>&1 &"


def test_create_dummy_interface(node):
    node.create_dummy_interface("dummy0")
    assert node.grpc_client.NodeRun.call_args.args[0].cmd == [
        "sh",
        "-c",
        "ip link add dummy0 type dummy && ip link set dummy0 up",
    ]


def test_explicit_local_veth_uses_injected_pid_lookup(node):
    target = make_satellite("Sat1")
    target.project_id = node.project_id
    node.network_namespace = MagicMock()
    lookup = MagicMock(side_effect=[10, 11])
    node.connect_to(target, "eth0", "eth1", pid_resolver=lookup)
    assert [c.args for c in lookup.call_args_list] == [("abc", "Sat0"), ("abc", "Sat1")]
    node.network_namespace.create_veth.assert_called_once_with(10, 11, "eth0", "eth1")
