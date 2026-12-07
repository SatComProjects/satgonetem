#!/usr/bin/env python3
"""End-to-end verification script for FRR OSPF routing (`dynamic-ospf`).

Builds a 4-node chain (Paris -- Sat0 -- Sat1 -- Madrid), starts GoNetEm,
initializes `dynamic-ospf` via FRR, waits for OSPF neighbor convergence and
route installation, and verifies ICMP reachability across all hops.

Examples:
    .venv/bin/python scripts/verify_ospf.py
    .venv/bin/python scripts/verify_ospf.py --transport docker
"""

from __future__ import annotations

from _routing_verify import (
    VerifyTopology,
    parse_args,
    run_routing_verification,
    wait_until,
)


def _verify_ospf(env: VerifyTopology, timeout: float) -> None:
    def _converged() -> bool:
        for node in (env.sat0, env.sat1):
            neighbors = node.execute_command("vtysh -c 'show ip ospf neighbor'")
            if neighbors.count("Full/") < 2:
                return False
        gs0_routes = env.gs0.execute_command("vtysh -c 'show ip route ospf'")
        gs1_routes = env.gs1.execute_command("vtysh -c 'show ip route ospf'")
        return (
            env.gs1.loopback.ipv4 in gs0_routes and env.gs0.loopback.ipv4 in gs1_routes
        )

    wait_until("OSPF Full adjacencies and loopback routes", _converged, timeout)

    for node in (env.gs0, env.sat0, env.sat1, env.gs1):
        summary = node.execute_command("vtysh -c 'show ip ospf neighbor'")
        print(f"  {node.name} OSPF neighbors:\n{summary.strip()}", flush=True)


def main() -> int:
    args = parse_args(__doc__ or "Verify FRR OSPF routing")
    return run_routing_verification(
        simulation_name="VerifyOSPF",
        routing_method="dynamic-ospf",
        transport=args.transport,
        convergence_timeout=args.convergence_timeout,
        verify_control_plane=_verify_ospf,
    )


if __name__ == "__main__":
    raise SystemExit(main())
