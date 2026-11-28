"""Tests for Ruscker endpoint, naming, and image validation helpers."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from satgonetem.launchers.ruscker_client import (
    DEFAULT_RUSCKER_IMAGE,
    RusckerClientMixin,
)
from tests.support.ruscker import (
    FakeRusckerClientFactory,
    FakeRusckerConnection,
    FakeRusckerImageService,
)

pytestmark = pytest.mark.unit


class _Client(RusckerClientMixin):
    def __init__(self, connection: FakeRusckerConnection | None = None) -> None:
        self._connection = connection
        self._client_factory = FakeRusckerClientFactory(
            connection or FakeRusckerConnection()
        )
        self._server_address = "unix:///tmp/ruscker.sock"
        self._project_name = "Constellation_1699999999"
        self.isl_capacity_kbps = 100
        self.gnd_capacity_kbps = 200
        self.ground_object_capacity_kbps = 300
        self._default_image = DEFAULT_RUSCKER_IMAGE


def test_project_scoped_node_names_are_stable_and_bounded():
    client = _Client()

    first = client._ruscker_name("Sat0")
    second = client._ruscker_name("Sat0")

    assert first == second
    assert first.endswith(".Sat0")
    assert len(first) <= 64
    assert first.startswith(client._ruscker_name_prefix())


def test_node_name_rejects_invalid_characters():
    client = _Client()

    with pytest.raises(ValueError, match="invalid characters"):
        client._ruscker_name("Sat 0")


def test_node_name_rejects_names_that_exceed_ruscker_limit():
    client = _Client()

    with pytest.raises(ValueError, match="longer than"):
        client._ruscker_name("S" * 60)


@pytest.mark.parametrize(
    ("reference", "expected"),
    [
        ("alpine", "alpine:latest"),
        ("alpine:3.24", "alpine:3.24"),
        ("satgonetem-ruscker:latest", "satgonetem-ruscker:latest"),
    ],
)
def test_canonical_image_ref(reference, expected):
    assert RusckerClientMixin._canonical_image_ref(reference) == expected


@pytest.mark.parametrize(
    "reference",
    ["", "repo/image:tag", "image:tag:extra", "image:", ":tag", "im age:tag"],
)
def test_canonical_image_ref_rejects_invalid_values(reference):
    with pytest.raises((ValueError, TypeError)):
        RusckerClientMixin._canonical_image_ref(reference)


def test_image_for_node_prefers_node_image():
    client = _Client()
    node = SimpleNamespace(image="custom:1")

    assert client._image_for_node(node) == "custom:1"


def test_verify_images_accepts_present_image():
    connection = FakeRusckerConnection()
    client = _Client(connection)

    client._verify_images([SimpleNamespace(image="")])


def test_verify_images_fails_with_actionable_message():
    connection = FakeRusckerConnection(image=FakeRusckerImageService(images=[]))
    client = _Client(connection)

    with pytest.raises(RuntimeError, match="ruscker/build-ruscker-images.sh"):
        client._verify_images([SimpleNamespace(image="")])


def test_verify_images_wraps_list_failure():
    connection = FakeRusckerConnection()
    connection.image.fail = True
    client = _Client(connection)

    with pytest.raises(RuntimeError, match="cannot list images"):
        client._verify_images([SimpleNamespace(image="")])


def test_connection_is_lazy_and_closed():
    connection = FakeRusckerConnection()
    client = _Client(connection)
    client._connection = None

    assert client._get_connection() is connection
    client._close_transport()

    assert connection.closed is True
    assert client._connection is None
