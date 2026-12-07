"""Tests for HIL-aware GoNetEm startup filtering."""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from satgonetem.services.mixins.network_lifecycle import NetworkLifecycleMixin
from satgonetem.utils.constants import MAX_WORKERS


class DummyTopology(NetworkLifecycleMixin):
    def __init__(self):
        self.gonetem_server = "localhost:10110"
        self.project_name = "test"
        self.isl_link_capacity = 100_000
        self.gnd_link_capacity = 100_000
        self.ground_object_link_capacity = 100_000
        self.link_netem_limit = 2048
        self.link_txqueuelen = 4096
        self.status = False
        self.gonetem_status = False
        self.launcher = None
        self.running = False
        self._sim_thread = None
        self._active_flows = []
        self.hil_manager = None
        self.routing_method = "static"

    def get_gonetem_status(self):
        return self.gonetem_status

    def get_running(self):
        return self.running

    def set_status(self, value):
        self.status = value

    def set_gonetem_status(self, value):
        self.gonetem_status = value

    def set_routing_initiated(self, value):
        self.routing_initiated = value


def test_start_gonetem_passes_only_non_hil_nodes_and_active_links():
    topology = DummyTopology()
    sat = SimpleNamespace(name="Sat0")
    gnd = SimpleNamespace(name="Gnd0")
    hil_gnd = SimpleNamespace(name="Gnd1")
    active_link = SimpleNamespace(source=sat, target=gnd, is_active=True)
    hil_link = SimpleNamespace(source=sat, target=hil_gnd, is_active=True)
    inactive_link = SimpleNamespace(source=sat, target=gnd, is_active=False)

    topology.satellites = {sat.name: sat}
    topology.ground_stations = {gnd.name: gnd, hil_gnd.name: hil_gnd}
    topology.links = {
        "active": active_link,
        "hil": hil_link,
        "inactive": inactive_link,
    }

    hil_manager = MagicMock()
    hil_manager.is_hil_node.side_effect = lambda name: name == hil_gnd.name
    hil_manager.is_hil_link.side_effect = lambda link: (
        hil_gnd.name
        in (
            link.source.name,
            link.target.name,
        )
    )
    topology.hil_manager = hil_manager

    fake_launcher = MagicMock()
    fake_launcher.start_containers.return_value = (1.0, 2.0)

    with patch(
        "satgonetem.launchers.gonetem_launcher.GoNetEmLauncher",
        return_value=fake_launcher,
    ) as mock_launcher_cls:
        topology.start_gonetem()

    assert mock_launcher_cls.call_args.kwargs["netem_limit"] == 2048
    assert mock_launcher_cls.call_args.kwargs["txqueuelen"] == 4096
    fake_launcher.start_containers.assert_called_once_with(
        [sat, gnd],
        MAX_WORKERS,
        controller=False,
        links=[active_link],
    )
    fake_launcher.wire_links.assert_called_once_with([active_link], MAX_WORKERS)
    hil_manager.wire_links.assert_called_once_with([hil_link])
    assert topology.launcher is fake_launcher
    assert topology.status is True
    assert topology.gonetem_status is True


def test_start_gonetem_starts_the_link_monitor_on_each_satellite():
    topology = DummyTopology()
    sat = SimpleNamespace(
        name="Sat0",
        container=object(),
        start_net_logger=MagicMock(),
    )
    gnd = SimpleNamespace(name="Gnd0", container=object())
    topology.satellites = {0: sat}
    topology.ground_stations = {0: gnd}
    topology.links = {}

    fake_launcher = MagicMock()
    fake_launcher.start_containers.return_value = (1.0, 2.0)

    with patch(
        "satgonetem.launchers.gonetem_launcher.GoNetEmLauncher",
        return_value=fake_launcher,
    ):
        topology.start_gonetem()

    sat.start_net_logger.assert_called_once_with("test")
    assert not hasattr(gnd, "start_net_logger")


def test_start_gonetem_continues_when_a_link_monitor_fails():
    topology = DummyTopology()
    sat = SimpleNamespace(
        name="Sat0",
        container=object(),
        start_net_logger=MagicMock(side_effect=RuntimeError("docker unavailable")),
    )
    topology.satellites = {0: sat}
    topology.ground_stations = {}
    topology.links = {}

    fake_launcher = MagicMock()
    fake_launcher.start_containers.return_value = (1.0, 2.0)

    with patch(
        "satgonetem.launchers.gonetem_launcher.GoNetEmLauncher",
        return_value=fake_launcher,
    ):
        topology.start_gonetem()

    assert topology.gonetem_status is True


def test_stop_gonetem_stops_monitors_before_closing_the_project():
    topology = DummyTopology()
    calls = []
    sat = SimpleNamespace(
        name="Sat0",
        container=object(),
        stop_net_logger=lambda project: calls.append(("stop", project)),
    )
    topology.satellites = {0: sat}
    topology.gonetem_status = True
    launcher = MagicMock()
    launcher.close_project.side_effect = lambda: calls.append(("close", None))
    topology.launcher = launcher

    topology.stop_gonetem()

    assert calls == [("stop", "test"), ("close", None)]


def test_force_stop_gonetem_stops_monitors_before_force_closing():
    topology = DummyTopology()
    calls = []
    sat = SimpleNamespace(
        name="Sat0",
        container=object(),
        stop_net_logger=lambda project: calls.append(("stop", project)),
    )
    topology.satellites = {0: sat}
    launcher = MagicMock()
    launcher.force_close_project.side_effect = lambda: calls.append(("force", None))
    topology.launcher = launcher

    with pytest.warns(ResourceWarning):
        topology.force_stop_gonetem()

    assert calls == [("stop", "test"), ("force", None)]


def test_stop_gonetem_stops_flows_and_clears_tracking():
    topology = DummyTopology()
    flow = MagicMock()
    flow.status.return_value = SimpleNamespace(name="RUNNING")
    thread = MagicMock()
    # The thread reports alive before join() and stopped afterwards.
    thread.is_alive.side_effect = [True, False]
    flow._thread = thread
    topology._active_flows = [flow]

    topology.stop_gonetem()

    flow.stop.assert_called_once()
    thread.join.assert_called_once()
    assert "timeout" in thread.join.call_args.kwargs
    assert topology._active_flows == []


def test_stop_gonetem_continues_when_flow_stop_fails():
    topology = DummyTopology()
    flow = MagicMock()
    flow.status.return_value = SimpleNamespace(name="PENDING")
    flow.stop.side_effect = RuntimeError("cannot stop")
    flow._thread = None
    topology._active_flows = [flow]

    topology.stop_gonetem()

    assert topology._active_flows == []
    assert topology.gonetem_status is False


def test_stop_gonetem_retains_launcher_when_close_project_fails():
    topology = DummyTopology()
    topology.gonetem_status = True
    topology.routing_initiated = True
    topology.routing_method = "static"

    class FailingLauncher:
        def close_project(self):
            raise RuntimeError("ProjectClose failed")

    launcher = FailingLauncher()
    topology.launcher = launcher

    with pytest.raises(RuntimeError, match="ProjectClose failed"):
        topology.stop_gonetem()

    assert topology.gonetem_status is False
    assert topology.launcher is launcher
    assert topology.routing_initiated is False
    assert topology.routing_method is None


def test_stop_gonetem_closes_project_when_hil_teardown_fails():
    topology = DummyTopology()
    topology.gonetem_status = True
    topology.hil_manager = MagicMock()
    topology.hil_manager.teardown_all.side_effect = RuntimeError("HIL teardown failed")
    launcher = MagicMock()
    topology.launcher = launcher

    with pytest.raises(RuntimeError, match="HIL teardown failed"):
        topology.stop_gonetem()

    launcher.close_project.assert_called_once()
    assert topology.gonetem_status is False
    assert topology.launcher is None


def test_stop_gonetem_clears_backend_link_tracking_and_node_runtime_handles():
    topology = DummyTopology()
    sat = SimpleNamespace(
        name="Sat0",
        container=object(),
        container_pid=1234,
        grpc_client=object(),
        project_id="proj-1",
    )
    gnd = SimpleNamespace(
        name="Gnd0",
        container=object(),
        container_pid=5678,
        grpc_client=object(),
        project_id="proj-1",
    )
    topology.satellites = {0: sat}
    topology.ground_stations = {0: gnd}
    topology._backend_link_adds = {frozenset(("Sat0", "Gnd0"))}
    topology._failed_link_adds = {frozenset(("Sat0", "Sat1"))}
    topology._failed_link_updates = {frozenset(("Sat0", "Sat2"))}
    topology._link_update_many_unavailable = True
    topology.gonetem_status = True
    topology.launcher = MagicMock()

    topology.stop_gonetem()

    assert topology._backend_link_adds == set()
    assert topology._failed_link_adds == set()
    assert topology._failed_link_updates == set()
    assert topology._link_update_many_unavailable is False
    for node in (sat, gnd):
        assert node.container is None
        assert node.container_pid is None
        assert node.grpc_client is None
        assert node.project_id is None


def test_force_stop_gonetem_clears_backend_link_tracking_and_node_runtime_handles():
    topology = DummyTopology()
    sat = SimpleNamespace(
        name="Sat0",
        container=object(),
        container_pid=1234,
        grpc_client=object(),
        project_id="proj-1",
    )
    gnd = SimpleNamespace(
        name="Gnd0",
        container=object(),
        container_pid=5678,
        grpc_client=object(),
        project_id="proj-1",
    )
    topology.satellites = {0: sat}
    topology.ground_stations = {0: gnd}
    topology._backend_link_adds = {frozenset(("Sat0", "Gnd0"))}
    topology._failed_link_adds = {frozenset(("Sat0", "Sat1"))}
    topology._failed_link_updates = {frozenset(("Sat0", "Sat2"))}
    topology._link_update_many_unavailable = True
    topology.launcher = MagicMock()

    with pytest.warns(ResourceWarning):
        topology.force_stop_gonetem()

    assert topology._backend_link_adds == set()
    assert topology._failed_link_adds == set()
    assert topology._failed_link_updates == set()
    assert topology._link_update_many_unavailable is False
    for node in (sat, gnd):
        assert node.container is None
        assert node.container_pid is None
        assert node.grpc_client is None
        assert node.project_id is None


def test_start_gonetem_clears_stale_backend_link_tracking():
    topology = DummyTopology()
    topology.satellites = {}
    topology.ground_stations = {}
    topology.links = {}
    topology._backend_link_adds = {frozenset(("Sat0", "Gnd0"))}
    topology._failed_link_adds = {frozenset(("Sat0", "Sat1"))}
    topology._failed_link_updates = {frozenset(("Sat0", "Sat2"))}
    topology._link_update_many_unavailable = True

    fake_launcher = MagicMock()
    fake_launcher.start_containers.return_value = (1.0, 2.0)

    with patch(
        "satgonetem.launchers.gonetem_launcher.GoNetEmLauncher",
        return_value=fake_launcher,
    ):
        topology.start_gonetem()

    assert topology._backend_link_adds == set()
    assert topology._failed_link_adds == set()
    assert topology._failed_link_updates == set()
    assert topology._link_update_many_unavailable is False


def test_start_gonetem_records_initially_wired_links_in_backend_link_adds():
    topology = DummyTopology()
    sat = SimpleNamespace(name="Sat0")
    gnd = SimpleNamespace(name="Gnd0")
    active_link = SimpleNamespace(source=sat, target=gnd, is_active=True)
    topology.satellites = {0: sat}
    topology.ground_stations = {0: gnd}
    topology.links = {frozenset(("Sat0", "Gnd0")): active_link}
    topology._backend_link_adds = set()
    topology._link_backend_adds = lambda: topology._backend_link_adds
    topology._build_link_key = lambda a, b: frozenset((a.name, b.name))

    fake_launcher = MagicMock()
    fake_launcher.start_containers.return_value = (1.0, 2.0)

    with patch(
        "satgonetem.launchers.gonetem_launcher.GoNetEmLauncher",
        return_value=fake_launcher,
    ):
        topology.start_gonetem()

    assert frozenset(("Sat0", "Gnd0")) in topology._backend_link_adds


def test_failed_start_gonetem_clears_runtime_handles_when_force_close_succeeds():
    topology = DummyTopology()
    sat = SimpleNamespace(
        name="Sat0",
        container=object(),
        container_pid=1234,
        grpc_client=object(),
        project_id="proj-1",
    )
    topology.satellites = {0: sat}
    topology.ground_stations = {}
    topology.links = {}
    topology.project_id = "proj-1"
    topology.client = object()
    topology.request = object()

    fake_launcher = MagicMock()
    fake_launcher.start_containers.return_value = (1.0, 2.0)
    fake_launcher.wire_links.side_effect = RuntimeError("wire boom")
    fake_launcher.force_close_project.return_value = True

    with (
        patch(
            "satgonetem.launchers.gonetem_launcher.GoNetEmLauncher",
            return_value=fake_launcher,
        ),
        pytest.raises(RuntimeError, match="wire boom"),
    ):
        topology.start_gonetem()

    assert topology.launcher is None
    assert topology.project_id is None
    assert topology.client is None
    assert topology.request is None
    assert sat.container is None
    assert sat.container_pid is None
    assert sat.grpc_client is None
    assert sat.project_id is None


@pytest.mark.parametrize("start_result", [(1.0, 2.0), None])
def test_fast_start_raises_and_closes_only_new_backend_when_routing_fails(start_result):
    topology = DummyTopology()
    topology.start_gonetem = MagicMock(return_value=start_result)
    topology.set_ip_addresses = MagicMock()
    topology.init_routing = MagicMock(return_value=-1.0)
    topology.stop_gonetem = MagicMock()

    with pytest.raises(RuntimeError, match="Routing initialization failed"):
        topology.fast_start("static")

    assert topology.stop_gonetem.call_count == int(start_result is not None)
