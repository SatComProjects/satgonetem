"""Unit tests for direct FRR service control helpers."""

from __future__ import annotations

import base64
import re
from unittest.mock import MagicMock

import pytest

from satgonetem.models.node import Node
from satgonetem.routing.frr_service import (
    FRR_CONFIG_PATH,
    FRR_INIT_SCRIPT,
    FRR_RELOAD_SCRIPT,
    apply_frr_config,
    frr_supports_isis,
    stop_frr,
)

pytestmark = pytest.mark.unit


def _make_node(name: str = "Sat0") -> Node:
    node = Node(name)
    node.execute_command = MagicMock()
    return node


def test_apply_frr_config_writes_config_and_starts_or_reloads():
    node = _make_node()
    apply_frr_config(node, "frr defaults traditional\n")

    cmd = node.execute_command.call_args[0][0]
    assert FRR_CONFIG_PATH in cmd
    assert FRR_INIT_SCRIPT in cmd
    assert f"{FRR_RELOAD_SCRIPT} --reload {FRR_CONFIG_PATH}" in cmd
    assert f"{FRR_INIT_SCRIPT} start" in cmd
    assert "vtysh -c 'show version'" in cmd
    assert "chown frr:frr" in cmd

    match = re.search(r"printf %s '([^']+)' \| base64 -d", cmd)
    assert match is not None
    assert base64.b64decode(match.group(1)).decode() == "frr defaults traditional\n"


def test_stop_frr_uses_frrinit_stop():
    node = _make_node()
    stop_frr(node)

    node.execute_command.assert_called_once_with(
        f"{FRR_INIT_SCRIPT} stop 2>/dev/null || true"
    )


def test_frr_supports_isis_returns_true_when_probe_succeeds():
    node = _make_node()
    assert frr_supports_isis(node) is True
    cmd = node.execute_command.call_args[0][0]
    assert "vtysh" in cmd
    assert "isisd" in cmd


def test_frr_supports_isis_returns_false_on_error():
    node = _make_node()
    node.execute_command.side_effect = RuntimeError("isisd missing")
    assert frr_supports_isis(node) is False
