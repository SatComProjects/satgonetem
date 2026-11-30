"""Unit tests verifying Docker image definitions and Makefile targets."""

from __future__ import annotations

import py_compile
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parents[1]
DOCKER_DIR = REPO_ROOT / "docker"
MAKEFILE = REPO_ROOT / "Makefile"


def test_dockerfile_defines_satellite_and_ground_station_with_frr():
    dockerfile = (DOCKER_DIR / "Dockerfile").read_text(encoding="utf-8")

    assert "AS base" in dockerfile
    assert "FROM base AS satellite" in dockerfile
    assert "FROM base AS ground-station" in dockerfile

    for pkg in (
        "bash",
        "coreutils",
        "dnsutils",
        "frr",
        "frr-pythontools",
        "hping3",
        "iperf3",
        "iperf",
        "iproute2",
        "iputils-ping",
        "kmod",
        "nmap",
        "procps",
        "python3-scapy",
        "tcpdump",
    ):
        assert pkg in dockerfile, f"Missing required package {pkg!r} in Dockerfile"

    non_comment_lines = [
        line.lower()
        for line in dockerfile.splitlines()
        if not line.lstrip().startswith("#")
    ]
    assert all("bird" not in line for line in non_comment_lines)


def test_frr_daemons_config_enables_required_daemons():
    daemons = (DOCKER_DIR / "frr" / "daemons").read_text(encoding="utf-8")

    for setting in (
        "zebra=yes",
        "ospfd=yes",
        "isisd=yes",
        "bfdd=yes",
        "staticd=yes",
        "vtysh_enable=yes",
    ):
        assert setting in daemons, f"Missing {setting!r} in docker/frr/daemons"


def test_frr_default_config_enables_integrated_vtysh():
    frr_conf = (DOCKER_DIR / "frr" / "frr.conf").read_text(encoding="utf-8")
    assert "service integrated-vtysh-config" in frr_conf


def test_iinit_script_compiles():
    script = DOCKER_DIR / "scripts" / "iinit.py"
    assert script.is_file()
    py_compile.compile(str(script), doraise=True)


def test_makefile_defines_docker_build_targets_and_default_images():
    makefile = MAKEFILE.read_text(encoding="utf-8")

    assert "IMAGE_REPO ?= jariassuarez/sgnt" in makefile
    assert "SATELLITE_TAG ?= satellite" in makefile
    assert "GROUND_STATION_TAG ?= ground-station" in makefile
    assert "docker-images:" in makefile
    assert "docker-satellite:" in makefile
    assert "docker-ground-station:" in makefile
    assert "--target satellite" in makefile
    assert "--target ground-station" in makefile
