"""Verify what the console claims from live and stale health observations."""

from satgonetem.tui.health import health_text


def test_live_health_distinguishes_backend_status_and_installed_routes(monkeypatch):
    monkeypatch.setattr("satgonetem.tui.health.time.time", lambda: 100.0)
    status = {
        "phase": "running",
        "mode": "live",
        "duration_s": 90,
        "sim_time_s": 10,
        "routing": "static",
        "routing_initialized": True,
    }
    backend = {
        "observed_at": 95.0,
        "project_running": True,
        "nodes_running": 4,
        "nodes_total": 5,
        "interfaces_up": 6,
        "interfaces_total": 8,
        "detail": {
            "node": "Sat0",
            "observed_at": 88.0,
            "docker_state": "running",
            "addresses": "eth0 UP 10.1.0.2/31",
            "ipv4_routes": "10.1.0.0/31 dev eth0",
        },
    }

    text = health_text(status, backend, stopping=False, selected_node="Sat0")

    assert "Running nodes (GoNetEm)  4 / 5" in text
    assert "Address setup  Unconfirmed" in text
    assert "Routing  static · initialized" in text
    assert "Node  Sat0 · 12 s ago · stale" in text
    assert "Docker state  running" in text
    assert "Installed IPv4 routes\n10.1.0.0/31 dev eth0" in text
