"""Unit tests verifying Docker image definitions and Makefile targets."""

from __future__ import annotations

import json
import os
import py_compile
import shutil
import subprocess
import time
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


def test_dockerfile_builds_and_installs_c_net_logger():
    source = DOCKER_DIR / "src" / "net_logger.c"
    assert source.is_file(), "Missing C sampler source docker/src/net_logger.c"

    dockerfile = (DOCKER_DIR / "Dockerfile").read_text(encoding="utf-8")
    assert "src/net_logger.c" in dockerfile
    assert "/usr/local/bin/sgnl-net-logger" in dockerfile
    assert "COPY --from=" in dockerfile


def _write_sysfs_counters(sysfs_net: Path, iface: str, rx: int, tx: int) -> None:
    stats = sysfs_net / iface / "statistics"
    stats.mkdir(parents=True, exist_ok=True)
    (stats / "rx_bytes").write_text(str(rx), encoding="utf-8")
    (stats / "tx_bytes").write_text(str(tx), encoding="utf-8")


def _wait_for_lines(
    path: Path, count: int, timeout: float = 2.0, predicate=None
) -> list[str]:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if path.exists():
            lines = [
                line for line in path.read_text(encoding="utf-8").splitlines() if line
            ]
            if len(lines) >= count and (predicate is None or predicate(lines)):
                return lines
        time.sleep(0.01)
    raise AssertionError(f"{path} did not reach {count} line(s) within {timeout}s")


def test_c_net_logger_compiles_and_samples_eth_counters(tmp_path: Path):
    compiler = shutil.which("cc") or shutil.which("gcc")
    assert compiler is not None, "C compiler (cc/gcc) is required to test net_logger.c"

    source = DOCKER_DIR / "src" / "net_logger.c"
    assert source.is_file(), "Missing C sampler source docker/src/net_logger.c"

    binary = tmp_path / "sgnl-net-logger"
    compile_result = subprocess.run(
        [
            compiler,
            "-std=c11",
            "-O2",
            "-Wall",
            "-Wextra",
            "-Werror",
            str(source),
            "-o",
            str(binary),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert compile_result.returncode == 0, compile_result.stderr

    # Invalid arguments must exit non-zero.
    bad = subprocess.run([str(binary)], capture_output=True, text=True, check=False)
    assert bad.returncode != 0
    bad_interval = subprocess.run(
        [str(binary), str(tmp_path / "bad.out"), "0", "sgnl-test"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert bad_interval.returncode != 0

    sysfs_net = tmp_path / "sysfs"
    _write_sysfs_counters(sysfs_net, "eth0", 1000, 2000)
    _write_sysfs_counters(sysfs_net, "lo", 5000, 5000)

    output = tmp_path / "nested" / "dir" / "proj.Sat0"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text('{"stale": 99}\n', encoding="utf-8")

    env = dict(os.environ, SGNL_SYSFS_NET=str(sysfs_net))
    proc = subprocess.Popen(
        [str(binary), str(output), "0.05", "sgnl-test"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        env=env,
    )
    try:
        # 1. Truncates stale output, ignores lo, emits 0 on initial sample.
        lines = _wait_for_lines(
            output, 1, predicate=lambda rows: "stale" not in "\n".join(rows)
        )
        first = json.loads(lines[0])
        assert first == {"eth0": 0}

        # 2. Reports nonzero max(rx_bps, tx_bps) after counter growth.
        _write_sysfs_counters(sysfs_net, "eth0", 1000, 12000)
        lines = _wait_for_lines(
            output, 2, predicate=lambda rows: json.loads(rows[-1]).get("eth0", 0) > 0
        )
        assert json.loads(lines[-1])["eth0"] > 0

        # 3. Clamps counter reset to 0 instead of underflowing.
        _write_sysfs_counters(sysfs_net, "eth0", 0, 0)
        lines = _wait_for_lines(
            output, 3, predicate=lambda rows: json.loads(rows[-1]).get("eth0") == 0
        )
        assert json.loads(lines[-1]) == {"eth0": 0}
    finally:
        proc.terminate()
        rc = proc.wait(timeout=2)
    assert rc == 0
