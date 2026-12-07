"""Exercise the private worker through its real subprocess entry point."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from satgonetem.tui.session import RunSession


@pytest.mark.parametrize("mode", ["dry", "offline"])
def test_worker_uses_saved_snapshot_and_writes_run_artifacts(tmp_path, mode):
    topology = Path(__file__).resolve().parents[2] / "topology_files/test_topology.json"
    (tmp_path / "study").mkdir()
    source = tmp_path / "study" / "scenario.yaml"
    source.write_text("changed on disk after opening")
    yaml_text = f"name: demo\ntopology: {topology}\nduration_s: 1\ntick_s: 1\n"
    out = tmp_path / "run"
    session = RunSession(source, yaml_text, mode, out)
    try:
        code = session.process.wait(timeout=45)
        status = session.snapshot("status")
        assert code == 0, (status, session.activity(finished=True))
        assert status["phase"] == "completed"
        assert status["run_dir"] == str(out)
        assert (out / "report.md").is_file()
        assert json.loads((out / "errors.json").read_text()) == []
        metrics = (out / "metrics.jsonl").read_text().splitlines()
        if mode == "dry":
            assert not metrics
        else:
            assert len(metrics) == 2
            assert status["links_total"] == len(json.loads(metrics[-1])["links"])
            assert status["metrics_time_s"] == 1
    finally:
        session.stop()
        session.process.wait(timeout=45)
        session.close()


def test_worker_rejects_missing_relative_topology_before_creating_run(tmp_path):
    source = tmp_path / "scenario.yaml"
    out = tmp_path / "run"
    session = RunSession(
        source, "name: demo\ntopology: absent/missing.json\nduration_s: 1\n", "dry", out
    )
    try:
        assert session.process.wait(timeout=20) == 1
        status = session.snapshot("status")
        assert status["phase"] == "failed"
        assert "missing.json" in status["errors"][0]
        assert not out.exists()
    finally:
        session.process.wait(timeout=20)
        session.close()
