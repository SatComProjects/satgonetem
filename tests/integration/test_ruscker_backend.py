"""Live Ruscker backend smoke test.

Prerequisites (hard failure, never a silent skip):

- a privileged ``rusckerd`` (ruscker v0.4.0) reachable at ``RUSCKER_ENDPOINT``
  (default ``unix:///run/ruscker/rusckerd.sock``);
- the ``satgonetem-ruscker:latest`` image imported into it
  (``ruscker/build-ruscker-images.sh``);
- the daemon host has ``tc`` and ``ip`` on ``PATH`` for netem impairment.

Run with::

    RUSCKER_ENDPOINT=unix:///run/ruscker/rusckerd.sock \\
        uv run --frozen --extra dev pytest -q -m "integration and ruscker" \\
        tests/integration/test_ruscker_backend.py
"""

from __future__ import annotations

import os
import re
import time
from collections.abc import Iterator
from types import SimpleNamespace

import pytest

from satgonetem.launchers.ruscker_launcher import RusckerLauncher
from satgonetem.ports import GrpcRusckerClientFactory
from satgonetem.proto.ruscker.v1 import image_pb2

pytestmark = [pytest.mark.integration, pytest.mark.ruscker]

_DEFAULT_ENDPOINT = "unix:///run/ruscker/rusckerd.sock"
_DEFAULT_IMAGE = "satgonetem-ruscker:latest"
_BUILD_HINT = (
    "Build and import the image with ruscker/build-ruscker-images.sh, then "
    "set RUSCKER_IMAGE if you used a different tag."
)


@pytest.fixture(scope="module")
def ruscker_env() -> Iterator[tuple[str, str]]:
    """Verify the live daemon/image prerequisites and return them."""
    endpoint = os.environ.get("RUSCKER_ENDPOINT", _DEFAULT_ENDPOINT)
    image = os.environ.get("RUSCKER_IMAGE", _DEFAULT_IMAGE)
    factory = GrpcRusckerClientFactory()
    try:
        connection = factory.connect(endpoint)
        response = connection.image.ListImages(image_pb2.ListImagesRequest())
    except Exception as exc:  # noqa: BLE001 - prerequisite report
        pytest.fail(
            f"Ruscker daemon is not reachable at {endpoint}: {exc}. "
            "Start rusckerd and set RUSCKER_ENDPOINT.",
            pytrace=False,
        )
    available = {
        f"{summary.name}:{summary.tag or 'latest'}" for summary in response.images
    }
    if image not in available:
        connection.close()
        pytest.fail(
            f"Ruscker image {image!r} is not present at {endpoint}. " + _BUILD_HINT,
            pytrace=False,
        )
    try:
        yield endpoint, image
    finally:
        connection.close()


def _ping(node, destination: str) -> str:
    code, output = node.container_runtime.exec(
        node.container, ["ping", "-c", "2", "-W", "2", destination]
    )
    text = output.decode("utf-8", errors="replace")
    assert code == 0, text
    return text


def test_ruscker_runs_a_two_node_link_and_impairment(ruscker_env):
    endpoint, image = ruscker_env
    launcher = RusckerLauncher(
        topology_manager=SimpleNamespace(ruscker_image=image),
        server_address=endpoint,
        project_name=f"ruscker_it_{os.getpid()}_{int(time.time())}",
    )
    nodes = [
        SimpleNamespace(
            name=f"Sat{index}",
            id=index,
            image="",
            container=None,
            container_pid=None,
            container_runtime=None,
        )
        for index in range(2)
    ]
    link = SimpleNamespace(
        source=nodes[0],
        target=nodes[1],
        delay=50,
        loss=0.0,
        jitter=0,
        type="InterSatelliteLink",
        capacity=100_000,
        default_capacity_kbps=100_000,
        peer1_capacity=100_000,
        peer2_capacity=100_000,
        use_budget=False,
    )
    cleanup_ok = False
    try:
        launcher.start_containers(nodes, workers=2)
        assert all(node.container is not None for node in nodes)
        assert all(node.container_pid for node in nodes)
        launcher.wire_links([link])
        assert frozenset(("Sat0", "Sat1")) in launcher._link_ids

        for node, ifname, address in (
            (nodes[0], "eth1", "10.99.250.1/30"),
            (nodes[1], "eth0", "10.99.250.2/30"),
        ):
            code, output = node.container_runtime.exec(
                node.container, ["ip", "addr", "add", address, "dev", ifname]
            )
            assert code == 0, output

        output = _ping(nodes[0], "10.99.250.2")
        rtts = [float(value) for value in re.findall(r"time=([0-9.]+) ms", output)]
        assert rtts and min(rtts) >= 80.0, output

        link.delay = 100
        launcher.update_link(link)
        output = _ping(nodes[0], "10.99.250.2")
        rtts = [float(value) for value in re.findall(r"time=([0-9.]+) ms", output)]
        assert rtts and min(rtts) >= 180.0, output
    finally:
        cleanup_ok = launcher.force_close_project()

    assert cleanup_ok is True
