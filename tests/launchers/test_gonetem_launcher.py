"""Tests for GoNetEmLauncher project-scoped container cleanup."""

import subprocess
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from satgonetem.launchers.gonetem_cleanup import FORCE_CLOSE_TIMEOUT_SECONDS
from satgonetem.launchers.gonetem_launcher import (
    LINK_UPDATE_CHUNK_SIZE,
    GoNetEmLauncher,
    _tbf_qos,
)
from satgonetem.proto import netem_pb2


def _completed(command, returncode=0, stdout="", stderr=""):
    return subprocess.CompletedProcess(command, returncode, stdout, stderr)


class FakeLink:
    """Minimal link object for topology serialization tests."""

    def __init__(self, source, target, delay=10, capacity=1000, is_active=True):
        self.source = source
        self.target = target
        self.delay = delay
        self.capacity = capacity
        self.is_active = is_active

    def get_capacity(self):
        return self.capacity


@pytest.fixture
def topology_with_hil():
    sat = SimpleNamespace(id=0, name="Sat0", image="satellite-image")
    gnd = SimpleNamespace(id=0, name="Gnd0", image="gnd-image", type="GroundStation")
    hil_gnd = SimpleNamespace(
        id=1, name="Gnd1", image="hil-image", type="GroundStation"
    )
    sat_to_gnd = FakeLink(sat, gnd)
    sat_to_hil = FakeLink(sat, hil_gnd)

    topology_manager = MagicMock()
    topology_manager.satellites = {sat.id: sat}
    topology_manager.ground_stations = {
        gnd.id: gnd,
        hil_gnd.id: hil_gnd,
    }
    topology_manager.links = {
        frozenset(("Sat0", "Gnd0")): sat_to_gnd,
        frozenset(("Sat0", "Gnd1")): sat_to_hil,
    }
    return topology_manager, sat, gnd, hil_gnd, sat_to_gnd, sat_to_hil


@pytest.fixture
def launcher():
    instance = GoNetEmLauncher(
        topology_manager=MagicMock(),
        server_address="localhost:10110",
        project_name="test-project",
    )
    instance._client = MagicMock()
    instance._request = SimpleNamespace(id="abc123")
    instance._channel = MagicMock()
    instance._command_runner = MagicMock()
    return instance


def test_parse_project_containers_matches_exact_prefix():
    stdout = (
        "id1\tntmabc123.Sat0\n"
        "id2\tntmabc123.Controller\n"
        "id3\tntmabcdef.Sat0\n"
        "id4\tother-ntmabc123\n"
    )

    assert GoNetEmLauncher._parse_project_containers(stdout, "abc123") == ["id1", "id2"]


def test_force_close_only_stops_and_removes_scoped_containers(launcher):
    ps_result = _completed(
        ["docker", "ps"],
        stdout=(
            "id1\tntmabc123.Sat0\n"
            "id2\tntmabc123.Gnd0\n"
            "id3\tntmabcdef.Sat0\n"
            "id4\tunrelated-ntm-container\n"
        ),
    )
    docker_calls = []

    def fake_run(command, **kwargs):
        if command[:3] == ["docker", "ps", "-a"]:
            return ps_result
        docker_calls.append(command)
        return _completed(command)

    client = launcher._client
    channel = launcher._channel

    mock_run = launcher._command_runner.run
    mock_run.side_effect = fake_run
    launcher.force_close_project()

    ps_command = mock_run.call_args_list[0].args[0]
    assert ps_command == ["docker", "ps", "-a", "--format", "{{.ID}}\t{{.Names}}"]
    assert "name=ntm" not in ps_command

    assert ["docker", "stop", "-t", "0", "id1"] in docker_calls
    assert ["docker", "stop", "-t", "0", "id2"] in docker_calls
    assert ["docker", "rm", "id1"] in docker_calls
    assert ["docker", "rm", "id2"] in docker_calls
    assert all(
        "id3" not in command and "id4" not in command for command in docker_calls
    )

    client.ProjectClose.assert_called_once_with(
        launcher._request, timeout=FORCE_CLOSE_TIMEOUT_SECONDS
    )
    channel.close.assert_called_once()
    assert launcher._client is None
    assert launcher._channel is None


def test_force_close_skips_docker_when_project_id_is_empty(launcher):
    launcher._request.id = ""
    client = launcher._client
    channel = launcher._channel

    mock_run = launcher._command_runner.run
    assert launcher.force_close_project() is False

    mock_run.assert_not_called()
    client.ProjectClose.assert_not_called()
    channel.close.assert_called_once()


def test_force_close_cleans_containers_without_a_client(launcher):
    """A raised ProjectClose leaves no client; Docker cleanup must still run."""
    launcher._client = None
    launcher._request = SimpleNamespace(id="abc123")
    ps_result = _completed(["docker", "ps"], stdout="id1\tntmabc123.Sat0\n")
    docker_calls = []

    def fake_run(command, **kwargs):
        if command[:3] == ["docker", "ps", "-a"]:
            return ps_result
        docker_calls.append(command)
        return _completed(command)

    launcher._command_runner.run.side_effect = fake_run
    connection = launcher._connection = MagicMock()

    assert launcher.force_close_project() is True

    assert ["docker", "stop", "-t", "0", "id1"] in docker_calls
    assert ["docker", "rm", "id1"] in docker_calls
    connection.close.assert_called_once()
    assert launcher._connection is None
    assert launcher._client is None


def test_force_close_reports_true_when_there_is_nothing_to_clean(launcher):
    launcher._client = None
    launcher._request = None
    launcher._command_runner = MagicMock()
    connection = launcher._connection = MagicMock()

    assert launcher.force_close_project() is True

    launcher._command_runner.run.assert_not_called()
    connection.close.assert_called_once()


def test_force_close_still_closes_project_when_docker_ps_fails(launcher):
    ps_result = _completed(["docker", "ps"], returncode=1, stderr="docker unavailable")
    client = launcher._client
    channel = launcher._channel

    mock_run = launcher._command_runner.run
    mock_run.return_value = ps_result
    assert launcher.force_close_project() is False

    assert mock_run.call_count == 1
    client.ProjectClose.assert_called_once_with(
        launcher._request, timeout=FORCE_CLOSE_TIMEOUT_SECONDS
    )
    channel.close.assert_called_once()


def test_start_containers_raises_runtime_error_when_server_unreachable(launcher):
    launcher._request = None
    client = launcher._client
    client.ServerGetVersion.side_effect = RuntimeError("connection refused")
    channel = launcher._channel

    with patch.object(launcher, "_get_client", return_value=client):
        with pytest.raises(RuntimeError, match="cannot reach server"):
            launcher.start_containers([])

    channel.close.assert_called_once()
    assert launcher._client is None
    assert launcher._channel is None


def test_start_containers_topology_failure_raises_and_cleans_up(launcher, tmp_path):
    launcher._request = None
    project_file = tmp_path / "project.gnet"
    project_file.write_bytes(b"fake-project")
    client = launcher._client
    client.ServerGetVersion.return_value.version = "test"
    client.ProjectOpen.return_value.id = "abc123"
    client.TopologyRun.side_effect = RuntimeError("topology exploded")
    channel = launcher._channel

    with (
        patch.object(launcher, "_get_client", return_value=client),
        patch.object(launcher, "generate_project", return_value=str(project_file)),
        patch.object(launcher, "_list_project_containers", return_value=[]),
    ):
        with pytest.raises(RuntimeError, match="TopologyRun failed"):
            launcher.start_containers([])

    client.ProjectClose.assert_called_once()
    channel.close.assert_called_once()
    assert not project_file.exists()
    assert launcher._request is None
    assert launcher._client is None
    assert launcher._channel is None


def test_start_containers_rejects_empty_project_id_and_cleans_up(launcher, tmp_path):
    launcher._request = None
    project_file = tmp_path / "project.gnet"
    project_file.write_bytes(b"fake-project")
    client = launcher._client
    client.ServerGetVersion.return_value.version = "test"
    client.ProjectOpen.return_value.id = ""
    channel = launcher._channel

    with (
        patch.object(launcher, "_get_client", return_value=client),
        patch.object(launcher, "generate_project", return_value=str(project_file)),
        pytest.raises(RuntimeError, match="empty project id"),
    ):
        launcher.start_containers([])

    client.ProjectClose.assert_not_called()
    channel.close.assert_called_once()
    assert not project_file.exists()
    assert launcher._request is None


def test_force_close_attempts_remove_even_when_stop_fails(launcher):
    ps_result = _completed(["docker", "ps"], stdout="id1\tntmabc123.Sat0\n")
    docker_calls = []

    def fake_run(command, **kwargs):
        if command[:3] == ["docker", "ps", "-a"]:
            return ps_result
        docker_calls.append(command)
        if command[1] == "stop":
            return _completed(command, returncode=1, stderr="stop failed")
        return _completed(command)

    launcher._command_runner.run.side_effect = fake_run
    assert launcher.force_close_project() is False

    assert ["docker", "stop", "-t", "0", "id1"] in docker_calls
    assert ["docker", "rm", "id1"] in docker_calls


def test_topology_omits_hil_nodes_and_links(topology_with_hil):
    topology_manager, sat, gnd, _hil_gnd, sat_to_gnd, _sat_to_hil = topology_with_hil
    launcher = GoNetEmLauncher(topology_manager, "localhost:10110", "test")

    yaml = launcher.get_gonetem_topology(nodes=[sat, gnd], links=[sat_to_gnd])

    assert "Sat0:" in yaml
    assert "Gnd0:" in yaml
    assert "Gnd1" not in yaml
    assert "Sat0.0" in yaml
    assert "Sat0.1" not in yaml
    assert "type: docker.gndstation" in yaml
    assert "image: gnd-image" in yaml


def test_topology_skips_inactive_links(topology_with_hil):
    topology_manager, sat, gnd, hil_gnd, sat_to_gnd, sat_to_hil = topology_with_hil
    sat_to_hil.is_active = False
    launcher = GoNetEmLauncher(topology_manager, "localhost:10110", "test")

    yaml = launcher.get_gonetem_topology(
        nodes=[sat, gnd, hil_gnd],
        links=[sat_to_gnd, sat_to_hil],
    )

    assert "Sat0.0" in yaml
    assert "Sat0.1" not in yaml


def test_ground_station_defaults_to_ground_station_image(topology_with_hil):
    topology_manager, sat, gnd, _hil_gnd, sat_to_gnd, _sat_to_hil = topology_with_hil
    gnd.image = ""
    launcher = GoNetEmLauncher(topology_manager, "localhost:10110", "test")

    yaml = launcher.get_gonetem_topology(nodes=[sat, gnd], links=[sat_to_gnd])

    assert "type: docker.gndstation" in yaml
    assert "image: jariassuarez/sgnt:ground-station" in yaml


def test_fallback_uses_docker_host_for_ground_stations(topology_with_hil):
    topology_manager, sat, gnd, _hil_gnd, sat_to_gnd, _sat_to_hil = topology_with_hil
    launcher = GoNetEmLauncher(topology_manager, "localhost:10110", "test")

    yaml = launcher.get_gonetem_topology(
        fallback=True, nodes=[sat, gnd], links=[sat_to_gnd]
    )

    assert yaml.count("type: docker.host") == 2
    assert "docker.gndstation" not in yaml


def test_topology_endpoint_filter_drops_links_to_unselected_nodes(topology_with_hil):
    topology_manager, sat, gnd, _hil_gnd, _sat_to_gnd, _sat_to_hil = topology_with_hil
    launcher = GoNetEmLauncher(topology_manager, "localhost:10110", "test")

    yaml = launcher.get_gonetem_topology(nodes=[sat, gnd])

    assert "Gnd1" not in yaml
    assert "Sat0.1" not in yaml
    assert "Gnd0.0" in yaml


def test_set_link_capacities_updates_existing_non_budget_links(launcher):
    isl = SimpleNamespace(
        type="InterSatelliteLink",
        use_budget=False,
        default_capacity_kbps=1,
        peer1_capacity=1,
        peer2_capacity=1,
    )
    gsl = SimpleNamespace(
        type="GroundStationLink",
        use_budget=False,
        default_capacity_kbps=1,
        peer1_capacity=1,
        peer2_capacity=1,
    )
    ground_object = SimpleNamespace(
        type="GroundObjectLink",
        use_budget=False,
        default_capacity_kbps=1,
        peer1_capacity=1,
        peer2_capacity=1,
    )
    budgeted = SimpleNamespace(
        type="GroundStationLink",
        use_budget=True,
        default_capacity_kbps=1,
        peer1_capacity=111,
        peer2_capacity=222,
    )
    launcher.update_link = MagicMock()

    launcher.set_link_capacities(500, 300, [isl, gsl, ground_object, budgeted])

    assert (isl.peer1_capacity, isl.peer2_capacity) == (500, 500)
    assert (gsl.peer1_capacity, gsl.peer2_capacity) == (300, 300)
    assert (
        ground_object.peer1_capacity,
        ground_object.peer2_capacity,
    ) == (launcher.ground_object_capacity_kbps, launcher.ground_object_capacity_kbps)
    assert (budgeted.peer1_capacity, budgeted.peer2_capacity) == (111, 222)
    assert launcher.update_link.call_count == 4


def test_generate_project_forwards_filtered_sets(topology_with_hil, tmp_path):
    topology_manager, sat, _gnd, _hil_gnd, _sat_to_gnd, _sat_to_hil = topology_with_hil
    launcher = GoNetEmLauncher(topology_manager, "localhost:10110", "test")

    with patch.object(
        launcher,
        "get_gonetem_topology",
        return_value="nodes: \nlinks: \n",
    ) as mock_topology:
        project_file = launcher.generate_project(str(tmp_path), nodes=[sat], links=[])

    mock_topology.assert_called_once_with(controller=False, nodes=[sat], links=[])
    assert project_file.endswith(".gnet")


def test_start_containers_passes_filtered_sets_to_project_generation(
    launcher, tmp_path
):
    launcher._request = None
    project_file = tmp_path / "project.gnet"
    project_file.write_bytes(b"fake-project")
    client = launcher._client
    client.ServerGetVersion.return_value.version = "test"
    client.ProjectOpen.return_value.id = "abc123"
    client.TopologyRun.return_value = []
    nodes = [SimpleNamespace(name="Sat0")]
    links = [SimpleNamespace(source=nodes[0], target=nodes[0])]

    with (
        patch.object(launcher, "_get_client", return_value=client),
        patch.object(
            launcher, "generate_project", return_value=str(project_file)
        ) as mock_generate,
        patch.object(launcher, "_attach_containers"),
    ):
        launcher.start_containers(nodes, links=links)

    mock_generate.assert_called_once_with(
        launcher._temp_path,
        controller=False,
        nodes=nodes,
        links=links,
    )


def test_tbf_qos_uses_burst_plus_bdp():
    burst, buffer = _tbf_qos(100_000, 1)

    assert burst == 51_514
    assert pytest.approx(buffer) == 5.12112

    limit = int(buffer * 100_000 * 1 / 8)
    assert limit == burst + 12_500
    assert _tbf_qos(0, 1) == (0, 0.0)


def test_write_links_uses_corrected_tbf_values(topology_with_hil):
    topology_manager, sat, gnd, _hil_gnd, _sat_to_gnd, _sat_to_hil = topology_with_hil
    launcher = GoNetEmLauncher(topology_manager, "localhost:10110", "test")

    yaml = launcher.get_gonetem_topology(nodes=[sat, gnd])

    assert "burst: 2014" in yaml
    assert "buffer: 2.6112" in yaml


def test_write_links_uses_default_queue_length(topology_with_hil):
    topology_manager, sat, gnd, _hil_gnd, _sat_to_gnd, _sat_to_hil = topology_with_hil
    launcher = GoNetEmLauncher(topology_manager, "localhost:10110", "test")

    yaml = launcher.get_gonetem_topology(nodes=[sat, gnd])

    # Defaults preserving the server behaviour: 1000 packets on both bounds,
    # emitted once per direction.
    assert yaml.count("limit: 1000") == 2
    assert yaml.count("txqueuelen: 1000") == 2


def test_write_links_uses_configured_queue_length(topology_with_hil):
    topology_manager, sat, gnd, _hil_gnd, _sat_to_gnd, _sat_to_hil = topology_with_hil
    launcher = GoNetEmLauncher(
        topology_manager,
        "localhost:10110",
        "test",
        netem_limit=5000,
        txqueuelen=8000,
    )

    yaml = launcher.get_gonetem_topology(nodes=[sat, gnd])

    assert "limit: 5000" in yaml
    assert "txqueuelen: 8000" in yaml
    assert "limit: 1000" not in yaml


def test_link_request_includes_corrected_tbf_values(launcher):
    link = SimpleNamespace(
        source=SimpleNamespace(name="Sat0", id=0),
        target=SimpleNamespace(name="Gnd0", id=1),
        delay=10,
        loss=0,
        jitter=0,
        type="GroundStationLink",
        peer1_capacity=1000,
        peer2_capacity=1000,
    )

    request = launcher._link_request(link)

    assert request.link.peer1qos.burst == 2014
    assert request.link.peer1qos.buffer == pytest.approx(2.6112)
    assert request.link.peer2qos.burst == 2014


def test_link_request_includes_configured_queue_length(launcher):
    launcher.netem_limit = 5000
    launcher.txqueuelen = 8000
    link = SimpleNamespace(
        source=SimpleNamespace(name="Sat0", id=0),
        target=SimpleNamespace(name="Gnd0", id=1),
        delay=10,
        loss=0,
        jitter=0,
        type="GroundStationLink",
        peer1_capacity=1000,
        peer2_capacity=1000,
    )

    request = launcher._link_request(link)

    for qos in (request.link.peer1qos, request.link.peer2qos):
        assert qos.limit == 5000
        assert qos.txqueuelen == 8000


def _link_update_response(request):
    response = netem_pb2.LinkUpdateManyResponse(
        status=netem_pb2.Status(code=netem_pb2.OK)
    )
    for link_cfg in request.links:
        response.results.add(
            status=netem_pb2.Status(code=netem_pb2.OK),
            peer1=link_cfg.peer1,
            peer2=link_cfg.peer2,
        )
    response.updated = len(request.links)
    return response


def test_update_links_chunks_and_merges_responses(launcher):
    links = [
        FakeLink(
            SimpleNamespace(id=i, name=f"Sat{i}"),
            SimpleNamespace(id=i + 1, name=f"Sat{i + 1}"),
        )
        for i in range(LINK_UPDATE_CHUNK_SIZE + 1)
    ]
    launcher._client.LinkUpdateMany.side_effect = _link_update_response

    response = launcher.update_links(links)

    requests = [call.args[0] for call in launcher._client.LinkUpdateMany.call_args_list]
    assert [len(request.links) for request in requests] == [
        LINK_UPDATE_CHUNK_SIZE,
        1,
    ]
    assert all(request.prjId == "abc123" for request in requests)
    assert all(request.sync is False for request in requests)
    assert len(response.results) == len(links)
    assert response.updated == len(links)
    assert response.status.code == netem_pb2.OK


def test_update_links_returns_empty_response_for_empty_burst(launcher):
    response = launcher.update_links([])

    launcher._client.LinkUpdateMany.assert_not_called()
    assert len(response.results) == 0
    assert response.updated == 0
    assert response.status.code == netem_pb2.OK


def test_update_links_requires_open_project(launcher):
    launcher._client = None

    with pytest.raises(RuntimeError, match="before project is open"):
        launcher.update_links([])


def test_update_links_rejects_missing_results(launcher):
    links = [
        FakeLink(
            SimpleNamespace(id=i, name=f"Sat{i}"),
            SimpleNamespace(id=i + 1, name=f"Sat{i + 1}"),
        )
        for i in range(2)
    ]
    launcher._client.LinkUpdateMany.return_value = netem_pb2.LinkUpdateManyResponse(
        status=netem_pb2.Status(code=netem_pb2.OK)
    )
    launcher._client.LinkUpdateMany.return_value.results.add(
        status=netem_pb2.Status(code=netem_pb2.OK)
    )

    with pytest.raises(RuntimeError, match="1 result"):
        launcher.update_links(links)


def test_get_client_uses_injected_grpc_factory():
    channel = MagicMock()
    client = MagicMock()
    connection = SimpleNamespace(channel=channel, client=client)
    factory = MagicMock()
    factory.connect.return_value = connection

    launcher = GoNetEmLauncher(
        topology_manager=MagicMock(),
        server_address="localhost:10110",
        project_name="test-project",
        client_factory=factory,
    )

    assert launcher._get_client() is client
    factory.connect.assert_called_once_with("localhost:10110")
    assert launcher._channel is channel
    assert launcher._connection is connection


def test_attach_containers_uses_injected_container_runtime():
    runtime = MagicMock()
    container = SimpleNamespace(attrs={"State": {"Pid": "4321"}})
    runtime.get.return_value = container
    node = SimpleNamespace(name="Sat0", container=None, container_pid=None)

    launcher = GoNetEmLauncher(
        topology_manager=MagicMock(),
        server_address="localhost:10110",
        project_name="test-project",
        container_runtime=runtime,
    )
    launcher._attach_containers([node], "project-1")

    runtime.get.assert_called_once_with("ntmproject-1.Sat0")
    assert node.container is container
    assert node.container_pid == 4321
    assert node.grpc_client is launcher._client
    assert node.project_id == "project-1"
    assert node.container_runtime is runtime
