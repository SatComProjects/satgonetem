import logging
import math
from dataclasses import dataclass
from typing import Any

from sat_com_model.models import Link as SatComLink

from satgonetem.link_budget.config import LinkBudgetConfig
from satgonetem.link_budget.geometry import get_elevation_angle
from satgonetem.link_budget.service import LinkBudgetInputs, LinkBudgetService
from satgonetem.link_budget.strategies import (
    CapacityStrategy,
    NrMcsCapacityStrategy,
)
from satgonetem.models.interface import Interface
from satgonetem.models.node import Node
from satgonetem.utils.utils import distance_3d_km

# Use a module logger to control verbosity more easily
logger = logging.getLogger(__name__)

# Default Ka-band frequencies for satellite-ground links (GHz)
DEFAULT_DOWNLINK_FREQ_GHZ = 19.0
DEFAULT_UPLINK_FREQ_GHZ = 29.0


def _propagation_ms(distance_m: float) -> float:
    """Round light travel time once to the nearest netem nanosecond."""
    return round(distance_m * 1_000_000_000 / 299_792_458) / 1_000_000


def validate_loss(loss: float) -> float:
    """Return *loss* as a finite percentage in ``[0, 100]``.

    Raises:
        TypeError: If *loss* is not a real number (booleans are rejected).
        ValueError: If *loss* is non-finite or outside the accepted range.
    """
    if isinstance(loss, bool) or not isinstance(loss, (int, float)):
        raise TypeError(f"Link.loss must be a number, got {loss!r}")
    try:
        value = float(loss)
    except OverflowError as exc:
        raise ValueError(f"Link.loss must be finite, got {loss!r}") from exc
    if not math.isfinite(value):
        raise ValueError(f"Link.loss must be finite, got {loss!r}")
    if not 0.0 <= value <= 100.0:
        raise ValueError(f"Link.loss must be between 0 and 100 percent, got {loss!r}")
    return value


def validate_jitter(jitter: int) -> int:
    """Return *jitter* in milliseconds.

    Raises:
        TypeError: If *jitter* is not an integer (booleans are rejected).
        ValueError: If *jitter* is negative.
    """
    if isinstance(jitter, bool) or not isinstance(jitter, int):
        raise TypeError(f"Link.jitter must be an int, got {jitter!r}")
    if jitter < 0:
        raise ValueError(f"Link.jitter must be non-negative, got {jitter}")
    return jitter


def validate_admin_up(admin_up: bool) -> bool:
    """Return *admin_up*, rejecting non-boolean values."""
    if not isinstance(admin_up, bool):
        raise TypeError(f"Link.admin_up must be a bool, got {admin_up!r}")
    return admin_up


@dataclass(frozen=True)
class OpticalEndpointMetrics:
    """Optical pointing and tracking metrics for one endpoint of an OISL."""

    azimuth_deg: float | None = None
    relative_azimuth_deg: float | None = None
    elevation_deg: float | None = None
    angular_velocity_deg_s: float | None = None
    estimated_duration_s: float | None = None

    def to_dict(self) -> dict[str, float]:
        """Return a JSON-serializable dictionary omitting unset fields."""
        result: dict[str, float] = {}
        for field_name in (
            "azimuth_deg",
            "relative_azimuth_deg",
            "elevation_deg",
            "angular_velocity_deg_s",
            "estimated_duration_s",
        ):
            value = getattr(self, field_name)
            if value is not None:
                result[field_name] = float(value)
        return result


@dataclass(frozen=True)
class OpticalLinkMetrics:
    """Pure-domain snapshot of optical inter-satellite link geometry and state."""

    model: str | None = None
    terminal_a_id: str | None = None
    terminal_b_id: str | None = None
    range_rate_km_s: float | None = None
    los_min_altitude_km: float | None = None
    source: OpticalEndpointMetrics | None = None
    destination: OpticalEndpointMetrics | None = None

    @property
    def is_advanced(self) -> bool:
        """Return True when computed under the ``advanced`` optical link model."""
        return (self.model or "").lower() == "advanced"

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable dictionary omitting unset fields."""
        result: dict[str, Any] = {}
        if self.model is not None:
            result["model"] = self.model
        if self.terminal_a_id is not None:
            result["terminal_a_id"] = self.terminal_a_id
        if self.terminal_b_id is not None:
            result["terminal_b_id"] = self.terminal_b_id
        if self.range_rate_km_s is not None:
            result["range_rate_km_s"] = float(self.range_rate_km_s)
        if self.los_min_altitude_km is not None:
            result["los_min_altitude_km"] = float(self.los_min_altitude_km)
        if self.source is not None:
            source_dict = self.source.to_dict()
            if source_dict:
                result["source"] = source_dict
        if self.destination is not None:
            dest_dict = self.destination.to_dict()
            if dest_dict:
                result["destination"] = dest_dict
        return result


class Link:
    def __init__(
        self,
        source: Node,
        target: Node,
        distance: float,
        type: str,
        direction: str = "",
        is_active: bool = True,
        default_capacity_kbps: int = 1000,
        use_budget: bool = False,
        link_budget_config: LinkBudgetConfig | None = None,
        downlink_capacity_strategy: CapacityStrategy | None = None,
        uplink_capacity_strategy: CapacityStrategy | None = None,
        loss: float = 0.0,
        jitter: int = 0,
        admin_up: bool = True,
    ):
        self.source: Node = source
        self.target: Node = target
        self.distance: float = distance
        self.type: str = type
        self.is_active: bool = is_active
        self.admin_up: bool = validate_admin_up(admin_up)
        self.loss: float = validate_loss(loss)
        self.jitter: int = validate_jitter(jitter)
        self.direction: str = direction
        self.use_budget: bool = use_budget
        self.link_budget_config: LinkBudgetConfig | None = link_budget_config
        self._explicit_downlink_strategy: bool = downlink_capacity_strategy is not None
        self._explicit_uplink_strategy: bool = uplink_capacity_strategy is not None
        self.downlink_capacity_strategy: CapacityStrategy = (
            downlink_capacity_strategy
            or NrMcsCapacityStrategy(table="64qam", overhead=0.14)
        )
        self.uplink_capacity_strategy: CapacityStrategy = (
            uplink_capacity_strategy
            or NrMcsCapacityStrategy(table="64qam_dfts", overhead=0.08)
        )

        self.default_capacity_kbps = default_capacity_kbps
        self.peer1_capacity: int = 0
        self.peer2_capacity: int = 0

        self.peer_interfaces: list[Interface] = []

        self.delay = _propagation_ms(self.distance)

        # gRPC related flags
        self.to_update = False
        self.to_add = False
        self.to_remove = False
        self.to_delete = False

        # SatComTopology object
        self.satcom_object: SatComLink | None = None

        # Optional telemetry metadata populated from sat_com_topology events
        self.elevation_deg: float | None = None
        self.estimated_duration_s: float | None = None
        self.estimated_disconnection_time: Any = None
        self.temporary_unavailable: bool = False
        self.recovery_time: Any = None
        self.optical_metrics: OpticalLinkMetrics | None = None

        # Network usage
        self.rx = 0
        self.tx = 0

        self.update_link_capacities()

    # ------------------------------------------------------------------

    @property
    def has_optical_metrics(self) -> bool:
        """Return True when this link carries ``advanced`` optical metrics."""
        return self.optical_metrics is not None and self.optical_metrics.is_advanced

    def update_link_capacities(self, *, elevation_deg: float | None = None) -> None:
        """A method that updates the link capacities based on the link budget if enabled."""
        if self.use_budget and self.type == "GroundStationLink":
            if elevation_deg is not None:
                self._compute_budget_capacity(elevation_deg=elevation_deg)
            else:
                self._compute_budget_capacity()
        else:
            self.peer1_capacity = self.default_capacity_kbps
            self.peer2_capacity = self.default_capacity_kbps

    def refresh_link_capacities(self, *, elevation_deg: float | None = None) -> bool:
        """Recompute capacities and mark the link for update if they changed.

        Returns:
            True if either peer capacity changed.
        """
        before = (self.peer1_capacity, self.peer2_capacity)
        if elevation_deg is not None:
            self.update_link_capacities(elevation_deg=elevation_deg)
        else:
            self.update_link_capacities()
        changed = (self.peer1_capacity, self.peer2_capacity) != before
        if changed:
            self.to_update = True
        return changed

    # ------------------------------------------------------------------
    # Budget helpers (SOLID: thin wrappers around LinkBudgetService)
    # ------------------------------------------------------------------

    def _identify_sat_and_gs(self) -> tuple[Node, Node]:
        """Return *(satellite, ground_station)* regardless of link direction."""
        if getattr(self.source, "type", "") == "GroundStation":
            return self.target, self.source

        return self.source, self.target

    def _compute_elevation_angle(self, sat: Node, gs: Node) -> float:
        """Compute the elevation angle from the ground station to the satellite.

        Raises:
            ValueError: If either node lacks latitude/longitude/altitude.
                Inventing a fallback elevation would silently produce a
                plausible but wrong link budget.
        """
        missing = [
            f"{node.name}.{key}"
            for node in (sat, gs)
            for key in ("latitude", "longitude", "altitude")
            if key not in node.position
        ]
        if missing:
            raise ValueError(
                f"Missing position data for link geometry: {', '.join(missing)}"
            )

        return get_elevation_angle(
            sat_coordinates=(
                sat.position["latitude"],
                sat.position["longitude"],
                sat.position["altitude"],
            ),
            gnd_coordinates=(
                gs.position["latitude"],
                gs.position["longitude"],
                gs.position["altitude"],
            ),
        )

    def _compute_budget_capacity(self, *, elevation_deg: float | None = None) -> None:
        """Compute capacity for a *GroundStationLink* using the link budget.

        Downlink (SAT -> GS) is computed with a ModCodCapacityStrategy and
        stored as peer1_capacity.  Uplink (GS -> SAT) is computed with a
        ShannonCapacityStrategy and stored as peer2_capacity.

        If either node lacks an antenna, or either position is incomplete, the
        method falls back to the default static capacity, setting both peers
        equally and logging the fallback.
        """
        sat, gs = self._identify_sat_and_gs()

        if sat.antenna is None or gs.antenna is None:
            logger.debug(
                "Missing antenna on %s or %s; falling back to default capacity.",
                sat.name,
                gs.name,
            )
            self.peer1_capacity = self.default_capacity_kbps
            self.peer2_capacity = self.default_capacity_kbps
            return

        try:
            elevation = (
                float(elevation_deg)
                if elevation_deg is not None
                else self._compute_elevation_angle(sat, gs)
            )
            gs_lat = float(gs.position["latitude"])
            gs_lon = float(gs.position["longitude"])
        except (KeyError, TypeError, ValueError) as exc:
            logger.warning(
                "Missing or invalid position for %s->%s (%s); "
                "using default capacity %d kbps",
                sat.name,
                gs.name,
                exc,
                self.default_capacity_kbps,
            )
            self.peer1_capacity = self.default_capacity_kbps
            self.peer2_capacity = self.default_capacity_kbps
            return
        raw_diam = getattr(gs.antenna, "diameter", None)
        gs_diam = (
            float(raw_diam)
            if isinstance(raw_diam, (int, float))
            and not isinstance(raw_diam, bool)
            and math.isfinite(float(raw_diam))
            and float(raw_diam) > 0.0
            else 1.0
        )

        cfg = self.link_budget_config
        time_step = int(getattr(self, "time_step", 0))
        if cfg is not None:
            bw_dl = float(cfg.bandwidth_hz_downlink)
            bw_ul = float(cfg.bandwidth_hz_uplink)
            dl_freq = cfg.downlink_freq_ghz
            ul_freq = cfg.uplink_freq_ghz
            rx_tsys_dl = float(cfg.rx_tsys_k_downlink)
            rx_tsys_ul = float(cfg.rx_tsys_k_uplink)
            unav = float(cfg.unavailability_percent)
            pointing_loss_db = float(cfg.pointing_loss_db)
            include_sky_noise_dl = bool(cfg.include_sky_noise_downlink)
            min_elevation_deg = float(cfg.min_elevation_deg)
            c_over_i_db = cfg.c_over_i_db
            residual_doppler_hz = float(cfg.residual_doppler_hz)
            subcarrier_spacing_hz = float(cfg.subcarrier_spacing_hz)
            propagation_model = cfg.propagation_model
            dl_strategy = (
                self.downlink_capacity_strategy
                if self._explicit_downlink_strategy
                else cfg.build_downlink_strategy()
            )
            ul_strategy = (
                self.uplink_capacity_strategy
                if self._explicit_uplink_strategy
                else cfg.build_uplink_strategy()
            )
        else:
            bw_dl = 500e6
            bw_ul = 500e6
            dl_freq = DEFAULT_DOWNLINK_FREQ_GHZ
            ul_freq = DEFAULT_UPLINK_FREQ_GHZ
            rx_tsys_dl = float(getattr(self, "rx_tsys_k", 150.0))
            rx_tsys_ul = float(getattr(self, "rx_tsys_k", 550.0))
            unav = float(getattr(self, "unavailability_percent", 0.1))
            pointing_loss_db = 0.0
            include_sky_noise_dl = True
            min_elevation_deg = 5.0
            c_over_i_db = None
            residual_doppler_hz = 0.0
            subcarrier_spacing_hz = 30_000.0
            propagation_model = None
            dl_strategy = self.downlink_capacity_strategy
            ul_strategy = self.uplink_capacity_strategy

        # Downlink (SAT -> GS)
        dl_inputs = LinkBudgetInputs(
            tx_antenna=sat.antenna,
            rx_antenna=gs.antenna,
            frequency_ghz=dl_freq,
            distance_km=self.distance / 1000.0,
            elevation_angle=elevation,
            gs_lat=gs_lat,
            gs_lon=gs_lon,
            gs_diameter=gs_diam,
            bandwidth_hz=bw_dl,
            rx_tsys_k=rx_tsys_dl,
            unavailability_percent=unav,
            pointing_loss_db=pointing_loss_db,
            include_sky_noise=include_sky_noise_dl,
            min_elevation_deg=min_elevation_deg,
            c_over_i_db=c_over_i_db,
            residual_doppler_hz=residual_doppler_hz,
            subcarrier_spacing_hz=subcarrier_spacing_hz,
            propagation_model=propagation_model,
            time_step=time_step,
        )
        dl_service = LinkBudgetService(capacity_strategy=dl_strategy)
        dl_capacity = dl_service.compute_one_way(dl_inputs)
        if dl_capacity > 0:
            resolved_dl = dl_capacity
        elif getattr(dl_service, "last_link_unclosable", False) is True:
            logger.warning(
                "Downlink physically unclosable for %s->%s; setting capacity to 0 kbps",
                sat.name,
                gs.name,
            )
            resolved_dl = 0
        else:
            logger.warning(
                "Downlink budget failed for %s->%s; using default %d kbps",
                sat.name,
                gs.name,
                self.default_capacity_kbps,
            )
            resolved_dl = self.default_capacity_kbps

        # Uplink (GS -> SAT)
        ul_inputs = LinkBudgetInputs(
            tx_antenna=gs.antenna,
            rx_antenna=sat.antenna,
            frequency_ghz=ul_freq,
            distance_km=self.distance / 1000.0,
            elevation_angle=elevation,
            gs_lat=gs_lat,
            gs_lon=gs_lon,
            gs_diameter=gs_diam,
            bandwidth_hz=bw_ul,
            rx_tsys_k=rx_tsys_ul,
            unavailability_percent=unav,
            pointing_loss_db=pointing_loss_db,
            include_sky_noise=False,
            min_elevation_deg=min_elevation_deg,
            c_over_i_db=c_over_i_db,
            residual_doppler_hz=residual_doppler_hz,
            subcarrier_spacing_hz=subcarrier_spacing_hz,
            propagation_model=propagation_model,
            time_step=time_step,
        )
        ul_service = LinkBudgetService(capacity_strategy=ul_strategy)
        ul_capacity = ul_service.compute_one_way(ul_inputs)
        if ul_capacity > 0:
            resolved_ul = ul_capacity
        elif getattr(ul_service, "last_link_unclosable", False) is True:
            logger.warning(
                "Uplink physically unclosable for %s->%s; setting capacity to 0 kbps",
                gs.name,
                sat.name,
            )
            resolved_ul = 0
        else:
            logger.warning(
                "Uplink budget failed for %s->%s; using default %d kbps",
                gs.name,
                sat.name,
                self.default_capacity_kbps,
            )
            resolved_ul = self.default_capacity_kbps

        if self.source is sat:
            self.peer1_capacity = resolved_dl
            self.peer2_capacity = resolved_ul
        else:
            self.peer1_capacity = resolved_ul
            self.peer2_capacity = resolved_dl

        logger.debug(
            "Link budget %s->%s | elev=%.2f deg, DL=%d kbps, UL=%d kbps",
            sat.name,
            gs.name,
            elevation,
            resolved_dl,
            resolved_ul,
        )

    # Sync helpers

    def update_distance_and_delay(
        self, new_distance: float, *, elevation_deg: float | None = None
    ) -> None:
        """Update distance and delay from an already-computed distance.

        Args:
            new_distance: New link distance in metres.
            elevation_deg: Optional pre-computed elevation angle in degrees
                (for example from a sat_com_topology event). When provided,
                reused by link-budget capacity computation.
        """
        new_delay = _propagation_ms(new_distance)

        # Keep the exact distance current even when the rounded delay does not
        # change; consumers such as routing and diagnostics need the precise
        # value, not a value quantised to the nanosecond delay bucket.
        distance_changed = new_distance != self.distance
        elevation_changed = (
            elevation_deg is not None and elevation_deg != self.elevation_deg
        )
        self.distance = new_distance
        if elevation_deg is not None:
            self.elevation_deg = float(elevation_deg)
        if new_delay != self.delay:
            self.delay = new_delay
            self.to_update = True
        if (
            (distance_changed or elevation_changed)
            and self.use_budget
            and self.type == "GroundStationLink"
        ):
            self.refresh_link_capacities(elevation_deg=elevation_deg)

    def sync_distance_from_satcom_and_delay(self) -> None:
        """
        A method that syncs the distance from the satcom object.
        """
        if self.satcom_object is None:
            raise ValueError("Satcom object is not set")

        new_distance = (
            distance_3d_km(
                lat1=self.source.position["latitude"],
                lon1=self.source.position["longitude"],
                alt1=self.source.position["altitude"],
                lat2=self.target.position["latitude"],
                lon2=self.target.position["longitude"],
                alt2=self.target.position["altitude"],
            )
            * 1000
        )  # Convert to meters

        self.update_distance_and_delay(new_distance)
        return None

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, Link):
            return NotImplemented
        return self.source == other.source and self.target == other.target

    def __hash__(self) -> int:
        return hash((self.source, self.target))

    def get_names(self) -> tuple[str, str]:
        return self.source.name + "." + str(
            self.target.id
        ), self.target.name + "." + str(self.source.id)

    def update_interfaces_state(self) -> None:
        """
        A method that updates the state of the interfaces.

        A link is usable only when it is both topology-active and not
        administratively down, so a later topology tick cannot overwrite an
        explicit ``set_link_state(..., up=False)``.
        """
        active = bool(self.is_active and self.admin_up)
        for interface in self.peer_interfaces:
            interface.is_active = active

        return None

    def get_capacity(self) -> int:
        """Return peer1_capacity (downlink for SAT->GS links, uplink otherwise).

        Returns:
            peer1_capacity in kbps.
        """
        return self.peer1_capacity

    def get_mac_addresses(self) -> tuple[str, str]:
        """
        A method that retrieves the MAC addresses of the interfaces on both ends of the link.

        Returns:
            A tuple containing the MAC addresses of the source and target interfaces, respectively.
        """

        if not self.peer_interfaces:
            raise ValueError("No peer interfaces available on this link")

        src_iface_name = f"{self.source.name}.{self.target.id}"
        dst_iface_name = f"{self.target.name}.{self.source.id}"

        src_iface = None
        dst_iface = None
        for iface in self.peer_interfaces:
            if iface.name == src_iface_name:
                src_iface = iface
            elif iface.name == dst_iface_name:
                dst_iface = iface

        if src_iface is None or dst_iface is None:
            raise ValueError(
                "Could not find matching peer interfaces for MAC address lookup"
            )

        src_mac_address = src_iface.get_mac_address()
        if src_mac_address is None:
            src_mac_address = self.source.execute_command(
                f"cat /sys/class/net/{src_iface.get_iname()}/address"
            )
            src_iface.set_mac_address(src_mac_address)

        dst_mac_address = dst_iface.get_mac_address()
        if dst_mac_address is None:
            dst_mac_address = self.target.execute_command(
                f"cat /sys/class/net/{dst_iface.get_iname()}/address"
            )
            dst_iface.set_mac_address(dst_mac_address)

        return src_mac_address, dst_mac_address
