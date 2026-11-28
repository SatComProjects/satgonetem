"""Ruscker link lifecycle and impairment mapping."""

from __future__ import annotations

import logging
from typing import Any

import grpc

from satgonetem.launchers.link_capacities import (
    apply_default_link_capacities,
    resolve_link_capacities,
)
from satgonetem.proto.ruscker.v1 import link_pb2

MAX_IFNAME_LEN = 15


class RusckerLinkMixin:
    """Create, update, and delete Ruscker point-to-point links."""

    _link_ids: dict[frozenset[str], str]

    @staticmethod
    def _link_key(link: Any) -> frozenset[str]:
        return frozenset((link.source.name, link.target.name))

    @staticmethod
    def _peer_ifname(peer_id: Any) -> str:
        """Return the ``eth<peer-id>`` interface name for one link end."""
        try:
            value = int(peer_id)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Invalid link peer id {peer_id!r}: {exc}") from exc
        if value < 0:
            raise ValueError(f"Invalid link peer id {peer_id!r}")
        name = f"eth{value}"
        if len(name) > MAX_IFNAME_LEN:
            raise ValueError(
                f"Ruscker interface name {name!r} exceeds {MAX_IFNAME_LEN} characters"
            )
        return name

    def _source_ifname(self, link: Any) -> str:
        return self._peer_ifname(link.target.id)

    def _target_ifname(self, link: Any) -> str:
        return self._peer_ifname(link.source.id)

    def _node_id_for(self, node: Any) -> str:
        node_id = self._node_ids.get(node.name)
        if not node_id:
            raise RuntimeError(
                f"RusckerLauncher: node {node.name!r} was not created by this launcher"
            )
        return node_id

    def _capacity_for_link(self, link: Any) -> int:
        """Return the single Ruscker rate that best represents *link*.

        Ruscker v0.4.0 applies one impairment profile to both directions, so an
        asymmetric budget link is represented by its smaller peer capacity.
        Because a single profile cannot model one unclosable direction, any
        non-positive peer capacity makes the whole link unclosable at 1 kbit,
        so the interface still exists but cannot carry useful traffic.
        """
        peer1, peer2 = resolve_link_capacities(self, link)
        if peer1 <= 0 or peer2 <= 0:
            logging.warning(
                "RusckerLauncher: link %s<->%s has a non-positive peer "
                "capacity (%s, %s); Ruscker applies one profile to both "
                "directions, so the whole link is treated as unclosable at 1 kbit",
                link.source.name,
                link.target.name,
                peer1,
                peer2,
            )
            return 1
        return min(peer1, peer2)

    def _impairment_for(self, link: Any) -> Any:
        """Build the Ruscker netem profile for *link*."""
        return link_pb2.LinkImpairment(
            delay_ms=float(max(int(getattr(link, "delay", 0) or 0), 1)),
            jitter_ms=float(int(getattr(link, "jitter", 0) or 0)),
            loss_percent=float(getattr(link, "loss", 0.0) or 0.0),
            rate_kbit=int(self._capacity_for_link(link)),
        )

    def _apply_impairment(self, link_id: str, link: Any) -> None:
        try:
            self._link_service.UpdateLink(
                link_pb2.UpdateLinkRequest(
                    link_id=link_id,
                    impairment=self._impairment_for(link),
                )
            )
        except grpc.RpcError as exc:
            raise RuntimeError(
                f"RusckerLauncher: UpdateLink failed for "
                f"{link.source.name}<->{link.target.name}: {exc}"
            ) from exc

    def _create_link(self, link: Any) -> str:
        """Create one Ruscker P2P link and return its link id."""
        request = link_pb2.CreateLinkRequest(
            node_a=self._node_id_for(link.source),
            if_a=self._source_ifname(link),
            node_b=self._node_id_for(link.target),
            if_b=self._target_ifname(link),
        )
        try:
            response = self._link_service.CreateLink(request)
        except grpc.RpcError as exc:
            raise RuntimeError(
                f"RusckerLauncher: CreateLink failed for "
                f"{link.source.name}<->{link.target.name}: {exc}"
            ) from exc
        summary = getattr(response, "link", None)
        link_id = getattr(summary, "link_id", "") if summary is not None else ""
        if not link_id:
            raise RuntimeError(
                f"RusckerLauncher: CreateLink returned no link id for "
                f"{link.source.name}<->{link.target.name}"
            )
        return link_id

    def _remember_link(self, link: Any, link_id: str) -> None:
        with self._link_lock:
            self._link_ids[self._link_key(link)] = link_id

    def _find_link_id(self, link: Any) -> str | None:
        """Look up an untracked link through ``LinkService.ListLinks``."""
        source_id = self._node_ids.get(link.source.name)
        if not source_id:
            return None
        try:
            response = self._link_service.ListLinks(
                link_pb2.ListLinksRequest(node_id=source_id)
            )
        except Exception as exc:  # noqa: BLE001 - boundary translation
            raise RuntimeError(
                f"RusckerLauncher: ListLinks failed for {link.source.name}: {exc}"
            ) from exc
        target_id = self._node_ids.get(link.target.name)
        source_if = self._source_ifname(link)
        target_if = self._target_ifname(link)
        for summary in response.links:
            if summary.kind != link_pb2.LINK_KIND_P2P_VETH:
                continue
            direct = (
                summary.node_a == source_id
                and summary.node_b == target_id
                and summary.if_a == source_if
                and summary.if_b == target_if
            )
            reverse = (
                summary.node_a == target_id
                and summary.node_b == source_id
                and summary.if_a == target_if
                and summary.if_b == source_if
            )
            if direct or reverse:
                return summary.link_id or None
        return None

    def _delete_link_by_id(self, link_id: str) -> bool:
        """Delete *link_id*, treating ``NOT_FOUND`` as already deleted."""
        try:
            self._link_service.DeleteLink(link_pb2.DeleteLinkRequest(link_id=link_id))
            return True
        except grpc.RpcError as exc:
            if exc.code() == grpc.StatusCode.NOT_FOUND:
                return True
            raise RuntimeError(
                f"RusckerLauncher: DeleteLink failed for {link_id}: {exc}"
            ) from exc

    # NetworkLauncher contract

    def update_link(self, link: Any) -> None:
        """Push the current impairment of *link* to the backend."""
        key = self._link_key(link)
        with self._link_lock:
            link_id = self._link_ids.get(key)
        if not link_id:
            link_id = self._find_link_id(link)
            if not link_id:
                raise RuntimeError(
                    "RusckerLauncher: update_link called for an unknown link "
                    f"{link.source.name}<->{link.target.name}"
                )
            with self._link_lock:
                self._link_ids[key] = link_id
        self._apply_impairment(link_id, link)

    def add_link(self, link: Any) -> None:
        """Create *link* and apply its initial impairment.

        A link whose impairment cannot be applied is deleted again so the
        caller can retry without leaving a half-configured veth pair behind.
        """
        key = self._link_key(link)
        with self._link_lock:
            if key in self._link_ids:
                logging.debug(
                    "RusckerLauncher: link %s<->%s already exists; skipping add",
                    link.source.name,
                    link.target.name,
                )
                return
            link_id = self._create_link(link)
            self._link_ids[key] = link_id
            try:
                self._apply_impairment(link_id, link)
            except Exception:
                try:
                    self._delete_link_by_id(link_id)
                except Exception as cleanup_exc:  # noqa: BLE001 - preserve primary
                    logging.error(
                        "RusckerLauncher: failed to roll back link %s after "
                        "impairment failure: %s",
                        link_id,
                        cleanup_exc,
                    )
                self._link_ids.pop(key, None)
                raise

    def delete_link(self, link: Any) -> None:
        """Delete *link* and forget its backend id."""
        with self._link_lock:
            key = self._link_key(link)
            link_id = self._link_ids.get(key)
            if not link_id:
                link_id = self._find_link_id(link)
            if not link_id:
                logging.warning(
                    "RusckerLauncher: delete_link could not find %s<->%s; "
                    "treating it as already deleted",
                    link.source.name,
                    link.target.name,
                )
                self._link_ids.pop(key, None)
                return
            self._delete_link_by_id(link_id)
            self._link_ids.pop(key, None)

    def set_link_capacities(self, isl_kbps: int, gnd_kbps: int, links: list) -> None:
        """Update default capacities and push every affected link."""
        apply_default_link_capacities(self, isl_kbps, gnd_kbps, links)
        for link in links:
            self.update_link(link)
