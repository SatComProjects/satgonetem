"""Contract checks for the live routing verification scripts."""

import importlib
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest


@pytest.fixture
def verification_scripts(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "scripts"))
    return importlib.import_module("_routing_verify"), importlib.import_module(
        "verify_isis"
    )


def test_verification_stops_when_routing_initialization_fails(
    verification_scripts, monkeypatch
):
    harness, _ = verification_scripts
    topology = Mock()
    topology.init_routing.return_value = -1.0
    monkeypatch.setattr(
        harness,
        "build_chain_topology",
        lambda _: SimpleNamespace(topology=topology, all_nodes=()),
    )
    verify = Mock()

    with pytest.raises(RuntimeError, match="initialization failed"):
        harness.run_routing_verification(
            simulation_name="test",
            routing_method="dynamic-isis",
            transport="grpc",
            convergence_timeout=1,
            verify_control_plane=verify,
        )

    verify.assert_not_called()
    topology.stop_gonetem.assert_called_once_with()


def test_isis_requires_mpls_entries_on_every_node(verification_scripts, monkeypatch):
    _, isis = verification_scripts
    monkeypatch.setattr(isis, "wait_until", lambda _, predicate, timeout: predicate())

    def node(name, mpls):
        outputs = {
            "vtysh -c 'show isis neighbor'": "Sat0 Up\nSat1 Up",
            "vtysh -c 'show ip route isis'": "10.0.0.1",
            "ip -f mpls route show": mpls,
        }
        return SimpleNamespace(
            name=name,
            loopback=SimpleNamespace(ipv4="10.0.0.1"),
            execute_command=outputs.__getitem__,
        )

    forwarding_entry = "16001 via inet 10.0.0.1 dev eth0"
    environment = isis.VerifyTopology(
        topology=None,
        gs0=node("Gnd0", forwarding_entry),
        sat0=node("Sat0", forwarding_entry),
        sat1=node("Sat1", ""),
        gs1=node("Gnd1", forwarding_entry),
    )

    with pytest.raises(RuntimeError, match="Sat1.*MPLS"):
        isis._verify_isis(environment, 1)
