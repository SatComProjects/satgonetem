"""Tests for the Ruscker launcher lifecycle and link mapping."""

from __future__ import annotations

from types import SimpleNamespace

import grpc
import pytest

from satgonetem.launchers.ruscker_client import DEFAULT_RUSCKER_IMAGE
from satgonetem.launchers.ruscker_launcher import RusckerLauncher
from satgonetem.launchers.ruscker_runtime import AGENT_COMMAND
from tests.support.ruscker import (
    FakeRpcError,
    FakeRusckerClientFactory,
    FakeRusckerConnection,
    FakeRusckerImageService,
    FakeRusckerLinkService,
    FakeRusckerNodeService,
    make_link,
    make_node,
)

pytestmark = pytest.mark.unit


class _Context:
    def __init__(self, nodes=None, images=None):
        self.image_service = FakeRusckerImageService(images=images)
        self.node_service = FakeRusckerNodeService(self.image_service)
        self.link_service = FakeRusckerLinkService()
        self.connection = FakeRusckerConnection(
            node=self.node_service,
            link=self.link_service,
            image=self.image_service,
        )
        self.factory = FakeRusckerClientFactory(self.connection)
        self.topology = SimpleNamespace(ruscker_image=DEFAULT_RUSCKER_IMAGE)
        self.launcher = RusckerLauncher(
            topology_manager=self.topology,
            server_address="unix:///tmp/ruscker.sock",
            project_name="Constellation_1699999999",
            client_factory=self.factory,
            agent_ready_timeout=0.2,
        )
        self.nodes = [make_node("Sat0"), make_node("Sat1")] if nodes is None else nodes


def test_start_containers_creates_nodes_and_attaches_handles():
    context = _Context()
    progress: list[tuple[str, int, int]] = []

    container_time, link_time = context.launcher.start_containers(
        context.nodes, progress_cb=lambda *event: progress.append(event)
    )

    assert container_time >= 0.0
    assert link_time == 0.0
    assert len(context.node_service.created) == 2
    request = context.node_service.created[0]
    assert request.name.endswith(".Sat0")
    assert request.hostname == "Sat0"
    assert request.image == DEFAULT_RUSCKER_IMAGE
    assert list(request.command) == [AGENT_COMMAND]
    assert request.mounts[0].source == "/tmp"
    assert request.mounts[0].target == "/tmp"
    assert list(request.security.cap_add) == ["NET_ADMIN"]
    for node in context.nodes:
        assert node.container is not None
        assert node.container_pid == 1000 + node.id
        assert node.container_runtime is context.launcher._container_runtime
    assert [event[0] for event in progress] == [
        "NODE_COUNT",
        "NODE_START",
        "NODE_START",
        "COMPLETED",
    ]
    assert context.connection.closed is False


def test_start_containers_honours_node_image_override():
    context = _Context(images=[DEFAULT_RUSCKER_IMAGE, "custom:1"])
    context.nodes[0].image = "custom:1"

    context.launcher.start_containers(context.nodes)

    assert context.node_service.created[0].image == "custom:1"
    assert context.node_service.created[1].image == DEFAULT_RUSCKER_IMAGE


def test_start_containers_rejects_controller_switch():
    context = _Context()

    with pytest.raises(NotImplementedError, match="controller"):
        context.launcher.start_containers(context.nodes, controller=True)


def test_start_containers_missing_image_raises_actionable_error():
    context = _Context(images=[])

    with pytest.raises(RuntimeError, match="ruscker/build-ruscker-images.sh"):
        context.launcher.start_containers(context.nodes)


def test_start_containers_cleans_up_after_partial_start_failure():
    context = _Context()
    context.node_service.fail_start_for = {"node-1"}

    with pytest.raises(RuntimeError, match="started 1 of 2"):
        context.launcher.start_containers(context.nodes)

    assert context.node_service.removed == ["node-0", "node-1"]
    assert context.connection.closed is True


def test_start_containers_cleans_up_when_agent_is_missing():
    context = _Context()
    context.node_service.agent_missing = True

    with pytest.raises(RuntimeError, match="command agent|ruscker/Dockerfile"):
        context.launcher.start_containers(context.nodes)

    assert set(context.node_service.removed) == {"node-0", "node-1"}
    assert context.connection.closed is True


def test_wire_links_creates_interfaces_and_initial_impairment():
    context = _Context()
    context.launcher.start_containers(context.nodes)
    link = make_link(
        context.nodes[0],
        context.nodes[1],
        delay=12,
        jitter=3,
        loss=1.5,
        capacity=1000,
    )
    progress: list[tuple[str, int, int]] = []

    context.launcher.wire_links(
        [link], workers=2, progress_cb=lambda *event: progress.append(event)
    )

    request = context.link_service.created[0]
    assert request.if_a == "eth1"
    assert request.if_b == "eth0"
    impairment = context.link_service.updated[0].impairment
    assert impairment.delay_ms == 12.0
    assert impairment.jitter_ms == 3.0
    assert impairment.loss_percent == 1.5
    assert impairment.rate_kbit == 1000
    assert context.launcher._link_ids[frozenset(("Sat0", "Sat1"))] == "link-0"
    assert [event[0] for event in progress] == ["LINK_COUNT", "LINK_SETUP"]


def test_impairment_uses_conservative_capacity_for_asymmetric_links():
    context = _Context()
    link = make_link(
        context.nodes[0],
        context.nodes[1],
        use_budget=True,
        peer1_capacity=1000,
        peer2_capacity=200,
    )

    impairment = context.launcher._impairment_for(link)

    assert impairment.rate_kbit == 200


def test_impairment_uses_one_kbit_for_zero_capacity_links():
    context = _Context()
    link = make_link(
        context.nodes[0],
        context.nodes[1],
        use_budget=True,
        peer1_capacity=0,
        peer2_capacity=0,
    )

    assert context.launcher._impairment_for(link).rate_kbit == 1


def test_add_link_creates_and_updates_once():
    context = _Context()
    context.launcher.start_containers(context.nodes)
    link = make_link(context.nodes[0], context.nodes[1])

    context.launcher.add_link(link)
    context.launcher.add_link(link)

    assert len(context.link_service.created) == 1
    assert len(context.link_service.updated) == 1
    assert frozenset(("Sat0", "Sat1")) in context.launcher._link_ids


def test_add_link_rolls_back_when_impairment_fails():
    context = _Context()
    context.launcher.start_containers(context.nodes)
    context.link_service.fail_update = True
    link = make_link(context.nodes[0], context.nodes[1])

    with pytest.raises(RuntimeError, match="update failed"):
        context.launcher.add_link(link)

    assert context.link_service.deleted == ["link-0"]
    assert frozenset(("Sat0", "Sat1")) not in context.launcher._link_ids


def test_update_link_pushes_new_delay():
    context = _Context()
    context.launcher.start_containers(context.nodes)
    link = make_link(context.nodes[0], context.nodes[1], delay=12)
    context.launcher.wire_links([link])
    link.delay = 40

    context.launcher.update_link(link)

    assert context.link_service.updated[-1].impairment.delay_ms == 40.0


def test_update_link_unknown_link_raises():
    context = _Context()
    link = make_link(context.nodes[0], context.nodes[1])

    with pytest.raises(RuntimeError, match="unknown link"):
        context.launcher.update_link(link)


def test_delete_link_removes_tracked_link():
    context = _Context()
    context.launcher.start_containers(context.nodes)
    link = make_link(context.nodes[0], context.nodes[1])
    context.launcher.wire_links([link])

    context.launcher.delete_link(link)

    assert context.link_service.deleted == ["link-0"]
    assert not context.launcher._link_ids


def test_delete_link_finds_untracked_link_through_list_links():
    context = _Context()
    context.launcher.start_containers(context.nodes)
    link = make_link(context.nodes[0], context.nodes[1])
    context.launcher.wire_links([link])
    context.launcher._link_ids.clear()

    context.launcher.delete_link(link)

    assert context.link_service.deleted == ["link-0"]


def test_delete_link_missing_is_idempotent():
    context = _Context()
    link = make_link(context.nodes[0], context.nodes[1])

    context.launcher.delete_link(link)

    assert context.link_service.deleted == []


def test_set_link_capacities_updates_non_budget_links_only():
    context = _Context()
    context.nodes.extend([make_node("Sat2"), make_node("Sat3")])
    context.launcher.start_containers(context.nodes)
    static_link = make_link(
        context.nodes[0],
        context.nodes[1],
        link_type="InterSatelliteLink",
        capacity=1000,
    )
    budget_link = make_link(
        context.nodes[2],
        context.nodes[3],
        link_type="GroundStationLink",
        use_budget=True,
        peer1_capacity=111,
        peer2_capacity=222,
    )
    context.launcher.wire_links([static_link, budget_link])

    context.launcher.set_link_capacities(5000, 9000, [static_link, budget_link])

    assert static_link.default_capacity_kbps == 5000
    assert static_link.peer1_capacity == 5000
    assert static_link.peer2_capacity == 5000
    assert budget_link.default_capacity_kbps == 1000
    assert budget_link.peer1_capacity == 111
    assert budget_link.peer2_capacity == 222
    assert len(context.link_service.updated) == 4


def test_close_project_removes_links_nodes_and_closes_channel():
    context = _Context()
    context.launcher.start_containers(context.nodes)
    link = make_link(context.nodes[0], context.nodes[1])
    context.launcher.wire_links([link])
    progress: list[tuple[str, int, int]] = []

    context.launcher.close_project(progress_cb=lambda *event: progress.append(event))

    assert context.link_service.deleted == ["link-0"]
    assert set(context.node_service.removed) == {"node-0", "node-1"}
    assert context.connection.closed is True
    assert not context.launcher._node_ids
    assert not context.launcher._link_ids
    assert progress[-1][0] == "CLOSE_COMPLETED"


def test_close_project_is_noop_when_nothing_was_started():
    context = _Context()

    context.launcher.close_project()

    assert context.connection.closed is False


def test_close_project_failure_retains_transport_for_force_close():
    context = _Context()
    context.launcher.start_containers(context.nodes)
    link = make_link(context.nodes[0], context.nodes[1])
    context.launcher.wire_links([link])
    context.link_service.fail_delete = True

    with pytest.raises(RuntimeError, match="close_project did not complete"):
        context.launcher.close_project()

    assert context.connection.closed is False
    assert context.launcher._link_ids


def test_force_close_project_cleans_project_nodes_and_links():
    context = _Context()
    context.launcher.start_containers(context.nodes)
    link = make_link(context.nodes[0], context.nodes[1])
    context.launcher.wire_links([link])

    assert context.launcher.force_close_project() is True

    assert set(context.node_service.removed) == {"node-0", "node-1"}
    assert context.connection.closed is True
    assert not context.launcher._node_ids


def test_force_close_project_reports_unconfirmed_cleanup():
    context = _Context()
    context.launcher.start_containers(context.nodes)
    context.node_service.fail_remove_for = {"node-0", "node-1"}

    assert context.launcher.force_close_project() is False
    assert context.connection.closed is False

    context.node_service.fail_remove_for.clear()
    assert context.launcher.force_close_project() is True
    assert context.connection.closed is True


def test_start_containers_with_no_nodes_is_a_noop():
    context = _Context(nodes=[])

    container_time, link_time = context.launcher.start_containers([])

    assert container_time >= 0.0
    assert link_time == 0.0
    assert context.node_service.created == []


def test_wire_links_rolls_back_link_on_impairment_failure():
    context = _Context()
    context.launcher.start_containers(context.nodes)
    context.link_service.fail_update = True
    link = make_link(context.nodes[0], context.nodes[1])

    with pytest.raises(RuntimeError, match="set up 0 of 1"):
        context.launcher.wire_links([link])

    assert context.link_service.deleted == ["link-0"]
    assert not context.launcher._link_ids


def test_force_close_uses_tracked_handles_when_list_nodes_fails():
    context = _Context()
    context.launcher.start_containers(context.nodes)

    def fail_list(_request):
        raise RuntimeError("list failed")

    context.node_service.ListNodes = fail_list  # type: ignore[method-assign]

    assert context.launcher.force_close_project() is False
    assert set(context.node_service.removed) == {"node-0", "node-1"}
    assert context.connection.closed is False


def test_force_close_falls_back_to_remove_node_when_batch_fails():
    context = _Context()
    context.launcher.start_containers(context.nodes)

    def fail_batch(_request):
        raise RuntimeError("batch failed")

    context.node_service.BatchRemoveNodes = fail_batch  # type: ignore[method-assign]

    assert context.launcher.force_close_project() is True
    assert set(context.node_service.removed) == {"node-0", "node-1"}
    assert context.connection.closed is True


def test_force_close_falls_back_to_delete_link_when_batch_fails():
    context = _Context()
    context.launcher.start_containers(context.nodes)
    link = make_link(context.nodes[0], context.nodes[1])
    context.launcher.wire_links([link])

    def fail_batch(_request):
        raise RuntimeError("batch failed")

    context.link_service.BatchDeleteLinks = fail_batch  # type: ignore[method-assign]

    assert context.launcher.force_close_project() is True
    assert context.link_service.deleted == ["link-0"]
    assert context.connection.closed is True


def test_close_project_retains_transport_when_list_links_fails():
    context = _Context()
    context.launcher.start_containers(context.nodes)
    link = make_link(context.nodes[0], context.nodes[1])
    context.launcher.wire_links([link])

    def fail_list(_request):
        raise RuntimeError("list failed")

    context.link_service.ListLinks = fail_list  # type: ignore[method-assign]

    with pytest.raises(RuntimeError, match="close_project did not complete"):
        context.launcher.close_project()

    assert context.connection.closed is False


def test_create_link_without_summary_raises_runtime_error():
    context = _Context()
    context.launcher.start_containers(context.nodes)
    context.link_service.CreateLink = lambda _request: SimpleNamespace()
    link = make_link(context.nodes[0], context.nodes[1])

    with pytest.raises(RuntimeError, match="no link id"):
        context.launcher.add_link(link)

    assert not context.launcher._link_ids


def test_delete_link_tolerates_not_found():
    context = _Context()
    context.launcher.start_containers(context.nodes)
    link = make_link(context.nodes[0], context.nodes[1])
    context.launcher.wire_links([link])
    code = grpc.StatusCode.NOT_FOUND
    context.link_service.DeleteLink = lambda _request: (_ for _ in ()).throw(
        FakeRpcError(code, "gone")
    )

    context.launcher.delete_link(link)

    assert not context.launcher._link_ids


def test_update_link_wraps_rpc_errors():
    context = _Context()
    context.launcher.start_containers(context.nodes)
    link = make_link(context.nodes[0], context.nodes[1])
    context.launcher.wire_links([link])
    code = grpc.StatusCode.UNAVAILABLE
    context.link_service.UpdateLink = lambda _request: (_ for _ in ()).throw(
        FakeRpcError(code, "daemon down")
    )

    with pytest.raises(RuntimeError, match="UpdateLink failed"):
        context.launcher.update_link(link)


def test_force_close_treats_not_found_node_removal_as_success():
    context = _Context()
    context.launcher.start_containers(context.nodes)

    def fail_batch(_request):
        raise RuntimeError("batch unavailable")

    code = grpc.StatusCode.NOT_FOUND
    context.node_service.BatchRemoveNodes = fail_batch  # type: ignore[method-assign]
    context.node_service.RemoveNode = lambda _request: (_ for _ in ()).throw(
        FakeRpcError(code, "gone")
    )

    assert context.launcher.force_close_project() is True
    assert context.connection.closed is True


def test_impairment_treats_one_sided_zero_capacity_as_unclosable():
    context = _Context()
    link = make_link(
        context.nodes[0],
        context.nodes[1],
        use_budget=True,
        peer1_capacity=1000,
        peer2_capacity=0,
    )

    assert context.launcher._impairment_for(link).rate_kbit == 1


def test_force_close_falls_back_after_per_item_batch_errors():
    context = _Context()
    context.launcher.start_containers(context.nodes)
    link = make_link(context.nodes[0], context.nodes[1])
    context.launcher.wire_links([link])

    def batch_remove(request):
        return SimpleNamespace(
            results=[
                SimpleNamespace(node_id=node_id, error="batch error")
                for node_id in request.node_ids
            ]
        )

    def batch_delete(request):
        return SimpleNamespace(
            results=[
                SimpleNamespace(link_id=link_id, error="batch error")
                for link_id in request.link_ids
            ]
        )

    context.node_service.BatchRemoveNodes = batch_remove  # type: ignore[method-assign]
    context.link_service.BatchDeleteLinks = batch_delete  # type: ignore[method-assign]

    assert context.launcher.force_close_project() is True
    assert set(context.node_service.removed) == {"node-0", "node-1"}
    assert context.link_service.deleted == ["link-0"]
    assert context.connection.closed is True
