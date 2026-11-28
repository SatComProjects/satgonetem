"""Ruscker gRPC connection, naming, and image verification."""

from __future__ import annotations

import hashlib
import logging
import re
from typing import Any

from satgonetem.ports import RusckerClientFactory
from satgonetem.proto.ruscker.v1 import image_pb2

DEFAULT_RUSCKER_ENDPOINT = "unix:///run/ruscker/rusckerd.sock"
DEFAULT_RUSCKER_IMAGE = "satgonetem-ruscker:latest"
MAX_RUSCKER_NAME_LEN = 64
MAX_IMAGE_PART_LEN = 64

_IMAGE_PART_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")


class RusckerClientMixin:
    """Shared connection and naming helpers for the Ruscker backend."""

    _connection: Any
    _client_factory: RusckerClientFactory
    _server_address: str
    _project_name: str

    def _get_connection(self) -> Any:
        """Return the lazily created Ruscker gRPC connection."""
        if self._connection is None:
            try:
                self._connection = self._client_factory.connect(self._server_address)
            except Exception as exc:  # noqa: BLE001 - boundary translation
                raise RuntimeError(
                    f"RusckerLauncher: cannot connect to {self._server_address}: {exc}"
                ) from exc
        return self._connection

    @property
    def _node_service(self) -> Any:
        return self._get_connection().node

    @property
    def _link_service(self) -> Any:
        return self._get_connection().link

    @property
    def _image_service(self) -> Any:
        return self._get_connection().image

    def _close_transport(self) -> None:
        """Close the gRPC channel and drop cached stubs."""
        if self._connection is None:
            return
        try:
            self._connection.close()
        except Exception as exc:  # noqa: BLE001 - best-effort close
            logging.warning("RusckerLauncher: failed to close gRPC connection: %s", exc)
        self._connection = None

    def _project_token(self) -> str:
        """Return the stable project discriminator used in node names."""
        token = getattr(self, "_cached_project_token", None)
        if token is None:
            digest = hashlib.sha1(
                self._project_name.encode("utf-8"), usedforsecurity=False
            ).hexdigest()[:8]
            token = f"sgn{digest}"
            self._cached_project_token = token
        return token

    @staticmethod
    def _validate_node_name(name: str) -> str:
        """Return *name* if Ruscker accepts it as a node name."""
        if not isinstance(name, str) or not name:
            raise ValueError(
                f"Ruscker node name must be a non-empty string, got {name!r}"
            )
        if len(name) > MAX_RUSCKER_NAME_LEN:
            raise ValueError(
                f"Ruscker node name {name!r} is longer than "
                f"{MAX_RUSCKER_NAME_LEN} characters"
            )
        if not _IMAGE_PART_RE.fullmatch(name) or ".." in name:
            raise ValueError(f"Ruscker node name {name!r} contains invalid characters")
        return name

    def _ruscker_name(self, node_name: str) -> str:
        """Return the project-scoped Ruscker name for a topology node."""
        self._validate_node_name(node_name)
        name = f"{self._project_token()}.{node_name}"
        return self._validate_node_name(name)

    def _ruscker_name_prefix(self) -> str:
        """Return the prefix shared by every node created by this launcher."""
        return self._project_token() + "."

    @staticmethod
    def _canonical_image_ref(reference: str) -> str:
        """Validate and canonicalize a ``name[:tag]`` Ruscker image reference.

        Ruscker image refs are local store keys, not registry references: a
        slash is rejected by ``parse_image_ref`` on the daemon side.
        """
        if not isinstance(reference, str):
            raise TypeError(f"Ruscker image must be a string, got {reference!r}")
        value = reference.strip()
        if not value:
            raise ValueError("Ruscker image must not be empty")
        parts = value.split(":")
        if len(parts) > 2:
            raise ValueError(
                f"Ruscker image {reference!r} has too many ':' separators; "
                "expected name[:tag]"
            )
        name = parts[0]
        tag = parts[1] if len(parts) == 2 else "latest"
        for part, label in ((name, "name"), (tag, "tag")):
            if len(part) > MAX_IMAGE_PART_LEN:
                raise ValueError(
                    f"Ruscker image {label} {part!r} is longer than "
                    f"{MAX_IMAGE_PART_LEN} characters"
                )
            if not _IMAGE_PART_RE.fullmatch(part) or ".." in part:
                raise ValueError(
                    f"Ruscker image {label} {part!r} contains invalid "
                    "characters; Ruscker images are local <name>:<tag> keys, "
                    "not registry references"
                )
        return f"{name}:{tag}"

    def _image_for_node(self, node: Any) -> str:
        """Return the canonical image reference for *node*."""
        image = getattr(node, "image", "") or getattr(
            self, "_default_image", DEFAULT_RUSCKER_IMAGE
        )
        return self._canonical_image_ref(image)

    def _verify_images(self, nodes: list[Any]) -> None:
        """Fail early when a required image is missing from the daemon.

        Raises:
            RuntimeError: If the daemon is unreachable or an image is absent.
        """
        required = {self._image_for_node(node) for node in nodes}
        if not required:
            return
        try:
            response = self._image_service.ListImages(image_pb2.ListImagesRequest())
        except Exception as exc:  # noqa: BLE001 - boundary translation
            raise RuntimeError(
                f"RusckerLauncher: cannot list images on {self._server_address}: {exc}"
            ) from exc
        available = {
            f"{image.name}:{image.tag or 'latest'}" for image in response.images
        }
        missing = sorted(required - available)
        if missing:
            raise RuntimeError(
                "RusckerLauncher: missing Ruscker image(s) "
                + ", ".join(missing)
                + f" on {self._server_address}. Build and import the custom "
                "images with ruscker/build-ruscker-images.sh (or 'ruscker image "
                "pull <ref>')."
            )
