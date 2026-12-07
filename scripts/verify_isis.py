#!/usr/bin/env python3
"""End-to-end verification script for FRR IS-IS SR-MPLS routing (`dynamic-isis`).

Builds a 4-node chain (Paris -- Sat0 -- Sat1 -- Madrid), starts GoNetEm,
initializes `dynamic-isis` via FRR, waits for IS-IS neighbor adjacencies,
Segment Routing MPLS labels, and IPv4 routes, then verifies ICMP reachability.

Examples:
    .venv/bin/python scripts/verify_isis.py
    .venv/bin/python scripts/verify_isis.py --transport docker
"""

from __future__ import annotations

from _routing_verify import (
    VerifyTopology,
    parse_args,
    run_routing_verification,
    wait_until,
)

from satgonetem.routing.isis_sr_daemon import SR_GLOBAL_BLOCK_HIGH, SR_GLOBAL_BLOCK_LOW


def _verify_isis(env: VerifyTopology, timeout: float) -> None:
    mpls_counts: dict[str, int] = {}

    def _converged() -> bool:
        for node in (env.sat0, env.sat1):
            neighbors = node.execute_command("vtysh -c 'show isis neighbor'")
            if neighbors.count("Up") < 2:
                return False
        gs0_routes = env.gs0.execute_command("vtysh -c 'show ip route isis'")
        gs1_routes = env.gs1.execute_command("vtysh -c 'show ip route isis'")
        if not (
            env.gs1.loopback.ipv4 in gs0_routes and env.gs0.loopback.ipv4 in gs1_routes
        ):
            return False
        for node in env.all_nodes:
            mpls = node.execute_command("ip -f mpls route show")
            labels = [line.split()[0] for line in mpls.splitlines() if line.strip()]
            count = sum(
                label.isdecimal()
                and SR_GLOBAL_BLOCK_LOW <= int(label) <= SR_GLOBAL_BLOCK_HIGH
                for label in labels
            )
            if count == 0:
                raise RuntimeError(
                    f"{node.name}: no Segment Routing MPLS forwarding entries"
                )
            mpls_counts[node.name] = count
        return True

    wait_until(
        "IS-IS adjacencies, loopback routes, and MPLS labels", _converged, timeout
    )

    for node in env.all_nodes:
        neighbors = node.execute_command("vtysh -c 'show isis neighbor'")
        print(f"  {node.name} IS-IS neighbors:\n{neighbors.strip()}", flush=True)
        print(
            f"  {node.name} Segment Routing MPLS routes ({mpls_counts[node.name]} entries)",
            flush=True,
        )


def main() -> int:
    args = parse_args(__doc__ or "Verify FRR IS-IS SR-MPLS routing")
    return run_routing_verification(
        simulation_name="VerifyISIS",
        routing_method="dynamic-isis",
        transport=args.transport,
        convergence_timeout=args.convergence_timeout,
        verify_control_plane=_verify_isis,
    )


if __name__ == "__main__":
    raise SystemExit(main())
