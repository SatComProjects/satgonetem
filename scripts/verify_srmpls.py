#!/usr/bin/env python3
"""End-to-end verification script for static SR-MPLS routing (`sr-mpls`).

Builds a 4-node chain (Paris -- Sat0 -- Sat1 -- Madrid), starts GoNetEm,
initializes `sr-mpls`, verifies kernel MPLS LFIB entries on transit satellites
and `encap mpls` ingress routes on ground stations, then verifies ICMP
reachability across all hops.

Examples:
    .venv/bin/python scripts/verify_srmpls.py
    .venv/bin/python scripts/verify_srmpls.py --transport docker
"""

from __future__ import annotations

from _routing_verify import (
    VerifyTopology,
    parse_args,
    run_routing_verification,
)


def _verify_srmpls(env: VerifyTopology, _timeout: float) -> None:
    for sat in (env.sat0, env.sat1):
        mpls_table = sat.execute_command("ip -f mpls route show").strip()
        print(f"  {sat.name} MPLS LFIB:\n{mpls_table}", flush=True)
        if not mpls_table:
            raise RuntimeError(f"{sat.name}: empty MPLS forwarding table")

    for gs, remote in ((env.gs0, env.gs1), (env.gs1, env.gs0)):
        routes = gs.execute_command("ip route show").strip()
        if "encap mpls" not in routes or remote.loopback.ipv4 not in routes:
            raise RuntimeError(
                f"{gs.name}: missing SR-MPLS ingress route to {remote.loopback.ipv4}\n{routes}"
            )
        print(
            f"  {gs.name}: verified encap mpls route to {remote.loopback.ipv4}",
            flush=True,
        )


def main() -> int:
    args = parse_args(__doc__ or "Verify static SR-MPLS routing")
    return run_routing_verification(
        simulation_name="VerifySRMPLS",
        routing_method="sr-mpls",
        transport=args.transport,
        convergence_timeout=args.convergence_timeout,
        verify_control_plane=_verify_srmpls,
    )


if __name__ == "__main__":
    raise SystemExit(main())
