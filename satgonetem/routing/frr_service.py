"""Direct FRR service control shared by the dynamic routing daemons.

The SatGoNetEm node images ship FRR without an init system, so the daemons
write an integrated ``/etc/frr/frr.conf`` inside each container and manage
the FRR lifecycle directly via ``/usr/lib/frr/frrinit.sh`` and ``vtysh``.
"""

from __future__ import annotations

import base64
import logging
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from satgonetem.models.node import Node

FRR_CONFIG_PATH = "/etc/frr/frr.conf"
FRR_INIT_SCRIPT = "/usr/lib/frr/frrinit.sh"
FRR_RELOAD_SCRIPT = "/usr/lib/frr/frr-reload.py"
FRR_ISISD_PATH = "/usr/lib/frr/isisd"


def apply_frr_config(node: Node, config: str) -> None:
    """Install *config* and start or reload FRR inside *node*'s container.

    The integrated configuration is written to ``/etc/frr/frr.conf``. If FRR
    is already running (``zebra`` active), ``frr-reload.py --reload`` applies
    the delta directly via ``vtysh``; otherwise ``frrinit.sh start`` boots the
    enabled daemons and loads the configuration. Finally,
    ``vtysh -c 'show version'`` verifies that FRR is responsive.

    Args:
        node: The node whose container runs FRR.
        config: Complete integrated FRR configuration as a string.
    """
    payload = base64.b64encode(config.encode("utf-8")).decode("ascii")
    node.execute_command(
        f"mkdir -p /etc/frr /run/frr /var/log/frr && "
        f"chown frr:frr /run/frr /var/log/frr && "
        f"printf %s '{payload}' | base64 -d > {FRR_CONFIG_PATH} && "
        f"chown frr:frr {FRR_CONFIG_PATH} && chmod 0640 {FRR_CONFIG_PATH} && "
        f"if pgrep -x zebra >/dev/null 2>&1; then "
        f"{FRR_RELOAD_SCRIPT} --reload {FRR_CONFIG_PATH} </dev/null >/var/log/frr/frrinit.log 2>&1 "
        f"|| {{ cat /var/log/frr/frrinit.log; exit 1; }}; "
        f"else {FRR_INIT_SCRIPT} start </dev/null >/var/log/frr/frrinit.log 2>&1 "
        f"|| {{ cat /var/log/frr/frrinit.log; exit 1; }}; fi && "
        f"vtysh -c 'show version' >/dev/null"
    )


def stop_frr(node: Node) -> None:
    """Stop FRR inside *node*'s container.

    A daemon that is not running is not an error: ``frrinit.sh stop`` errors
    are ignored so teardown stays idempotent.

    Args:
        node: The node whose FRR daemons should stop.
    """
    node.execute_command(f"{FRR_INIT_SCRIPT} stop 2>/dev/null || true")


def frr_supports_isis(node: Node) -> bool:
    """Return whether *node*'s container has FRR with ``isisd`` and ``vtysh``.

    Args:
        node: Node whose container should be probed.

    Returns:
        True when both ``vtysh`` and ``/usr/lib/frr/isisd`` are available.
    """
    try:
        node.execute_command(
            f"command -v vtysh >/dev/null 2>&1 && test -x {FRR_ISISD_PATH}"
        )
    except Exception as exc:
        logging.debug("FRR IS-IS capability probe failed: %s", exc)
        return False
    return True
