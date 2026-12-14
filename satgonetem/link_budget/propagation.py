"""Propagation loss calculations.

Atmospheric attenuation requires the optional ``itur`` package.
Install it with ``pip install satgonetem[extra]``.
"""

import math
import random
from collections.abc import Mapping, Sequence
from functools import lru_cache
from typing import Protocol

from satgonetem.link_budget.constants import SPEED_OF_LIGHT
from satgonetem.link_budget.conversions import linear_to_db


@lru_cache(maxsize=4096)
def _cached_atmospheric_attenuation_db(
    lat_q: float,
    lon_q: float,
    freq_q: float,
    elev_q: float,
    unav_q: float,
    diam_q: float,
) -> tuple[float, float, float, float, float]:
    try:
        import astropy.units as u
        import itur
    except ImportError as exc:
        raise RuntimeError(
            "The 'itur' package is required for atmospheric attenuation calculations. "
            "Install it with: pip install satgonetem[extra]"
        ) from exc

    f = freq_q * u.GHz
    D = diam_q * u.m

    a_gaseous, a_cloud, a_rain, a_scintillation, a_total = (
        itur.atmospheric_attenuation_slant_path(
            lat_q,
            lon_q,
            f,
            elev_q,
            unav_q,
            D,
            return_contributions=True,
        )
    )

    return (
        float(a_total.to(u.dB).value),
        float(a_gaseous.to(u.dB).value),
        float(a_cloud.to(u.dB).value),
        float(a_rain.to(u.dB).value),
        float(a_scintillation.to(u.dB).value),
    )


def clear_atmospheric_attenuation_cache() -> None:
    """Clear the cached ITU-R atmospheric attenuation lookup table."""
    _cached_atmospheric_attenuation_db.cache_clear()


def calculate_free_space_loss_db(
    frequency_ghz: float,
    distance_km: float,
) -> float:
    """Calculate free-space path loss (FSPL) in dB.

    Args:
        frequency_ghz: Carrier frequency in GHz.
        distance_km: Path length (slant range) in kilometres.

    Returns:
        Free-space loss in dB.
    """
    frequency_hz = frequency_ghz * 1e9
    wavelength = SPEED_OF_LIGHT / frequency_hz
    fspl_linear = ((4.0 * math.pi * distance_km * 1e3) / wavelength) ** 2
    return linear_to_db(fspl_linear)


def calculate_atmospheric_attenuation_dB(
    lat_GS: float,
    lon_GS: float,
    frequency_ghz: float,
    elevation_angle: float,
    unavailability: float,
    antenna_diameter: float,
) -> tuple[float, float, float, float, float]:
    """Calculate atmospheric attenuation along a slant path using ITU-R models.

    This function wraps :func:`itur.atmospheric_attenuation_slant_path` and
    returns the total attenuation together with the individual contributions.

    Args:
        lat_GS: Ground station latitude in degrees (-90 to 90).
        lon_GS: Ground station longitude in degrees (-180 to 180).
        frequency_ghz: Carrier frequency in GHz (0 to 1000).
        elevation_angle: Elevation angle in degrees (0 to 90).
        unavailability: Time percentage of unavailability in % (0 to 100).
        antenna_diameter: Antenna diameter in metres (0 to 100).

    Returns:
        A tuple ``(total, gaseous, cloud, rain, scintillation)`` in dB.

    Raises:
        ValueError: If any input is outside its valid range.
        RuntimeError: If the optional ``itur`` package is not installed.
    """
    if not (0 < unavailability <= 100):
        raise ValueError("Unavailability must be in (0, 100].")
    if not (0 < elevation_angle <= 90):
        raise ValueError("Elevation angle must be in (0, 90] degrees.")
    if not (0 <= antenna_diameter <= 100):
        raise ValueError("Antenna diameter must be between 0 and 100 meters.")
    if not (0 < frequency_ghz <= 1000):
        raise ValueError("Frequency must be in (0, 1000] GHz.")
    if not (-90 <= lat_GS <= 90):
        raise ValueError("Latitude must be between -90 and 90 degrees.")
    if not (-180 <= lon_GS <= 180):
        raise ValueError("Longitude must be between -180 and 180 degrees.")

    return _cached_atmospheric_attenuation_db(
        round(float(lat_GS), 2),
        round(float(lon_GS), 2),
        round(float(frequency_ghz), 2),
        round(float(elevation_angle), 1),
        round(float(unavailability), 4),
        round(float(antenna_diameter), 2),
    )


class PropagationModel(Protocol):
    """Protocol for pluggable atmospheric/rain-fade propagation models."""

    def compute_attenuation_db(
        self,
        *,
        lat_gs: float,
        lon_gs: float,
        frequency_ghz: float,
        elevation_angle: float,
        unavailability: float,
        antenna_diameter: float,
        time_step: int = 0,
    ) -> float:
        """Return total atmospheric attenuation in dB for the given step."""
        ...


class IturPropagationModel:
    """Default statistical ITU-R P.618/P.676/P.840 propagation model."""

    def compute_attenuation_db(
        self,
        *,
        lat_gs: float,
        lon_gs: float,
        frequency_ghz: float,
        elevation_angle: float,
        unavailability: float,
        antenna_diameter: float,
        time_step: int = 0,
    ) -> float:
        attenuations = calculate_atmospheric_attenuation_dB(
            lat_GS=lat_gs,
            lon_GS=lon_gs,
            frequency_ghz=frequency_ghz,
            elevation_angle=elevation_angle,
            unavailability=unavailability,
            antenna_diameter=antenna_diameter,
        )
        return (
            attenuations[0]
            if isinstance(attenuations, (list, tuple))
            else float(attenuations)
        )


class DynamicRainFadeModel:
    """Time-correlated dynamic rain-fade model (ITU-R P.1853-style OU process).

    Synthesizes a deterministic, time-correlated log-normal rain-fade envelope
    around a clear-sky gaseous/cloud baseline using an Ornstein–Uhlenbeck (OU)
    process in log-attenuation space, scaled by ``1 / sin(elevation_angle)``.
    """

    def __init__(
        self,
        *,
        clear_sky_db: float = 0.5,
        median_rain_db: float = 2.0,
        log_sigma: float = 0.6,
        correlation_steps: float = 12.0,
        seed: int = 42,
    ) -> None:
        if clear_sky_db < 0.0 or not math.isfinite(clear_sky_db):
            raise ValueError(f"clear_sky_db must be finite >= 0, got {clear_sky_db!r}")
        if median_rain_db < 0.0 or not math.isfinite(median_rain_db):
            raise ValueError(
                f"median_rain_db must be finite >= 0, got {median_rain_db!r}"
            )
        if log_sigma < 0.0 or not math.isfinite(log_sigma):
            raise ValueError(f"log_sigma must be finite >= 0, got {log_sigma!r}")
        if correlation_steps <= 0.0 or not math.isfinite(correlation_steps):
            raise ValueError(
                f"correlation_steps must be finite > 0, got {correlation_steps!r}"
            )
        self.clear_sky_db = float(clear_sky_db)
        self.median_rain_db = float(median_rain_db)
        self.log_sigma = float(log_sigma)
        self.correlation_steps = float(correlation_steps)
        self.seed = int(seed)
        self._series: list[float] = []
        self._rng = random.Random(self.seed)

    def _zenith_fade_db(self, time_step: int) -> float:
        idx = max(0, int(time_step))
        alpha = math.exp(-1.0 / self.correlation_steps)
        innov_scale = math.sqrt(max(0.0, 1.0 - alpha * alpha))
        while len(self._series) <= idx:
            prev = self._series[-1] if self._series else 0.0
            nxt = alpha * prev + innov_scale * self._rng.gauss(0.0, 1.0)
            self._series.append(nxt)
        z = self._series[idx]
        rain = self.median_rain_db * math.exp(self.log_sigma * z)
        return self.clear_sky_db + rain

    def compute_attenuation_db(
        self,
        *,
        lat_gs: float,
        lon_gs: float,
        frequency_ghz: float,
        elevation_angle: float,
        unavailability: float,
        antenna_diameter: float,
        time_step: int = 0,
    ) -> float:
        if not (0.0 < elevation_angle <= 90.0):
            raise ValueError("Elevation angle must be in (0, 90] degrees.")
        zenith_db = self._zenith_fade_db(time_step)
        # Slant-path scaling normalized to 30 deg reference elevation
        ref_sin = math.sin(math.radians(30.0))
        path_factor = ref_sin / math.sin(math.radians(elevation_angle))
        return zenith_db * path_factor


class TracePropagationModel:
    """Deterministic user-supplied per-step attenuation trace (dB)."""

    def __init__(self, trace: Mapping[int, float] | Sequence[float]) -> None:
        if isinstance(trace, Mapping):
            self._by_step: dict[int, float] = {
                int(k): float(v) for k, v in trace.items()
            }
            self._seq: tuple[float, ...] | None = None
        else:
            if not trace:
                raise ValueError("trace sequence must not be empty")
            self._seq = tuple(float(v) for v in trace)
            self._by_step = {}

    def compute_attenuation_db(
        self,
        *,
        lat_gs: float,
        lon_gs: float,
        frequency_ghz: float,
        elevation_angle: float,
        unavailability: float,
        antenna_diameter: float,
        time_step: int = 0,
    ) -> float:
        step = max(0, int(time_step))
        if self._seq is not None:
            return self._seq[min(step, len(self._seq) - 1)]
        if step in self._by_step:
            return self._by_step[step]
        # Hold last known sample before step, or earliest sample
        prior = [k for k in self._by_step if k <= step]
        key = max(prior) if prior else min(self._by_step)
        return self._by_step[key]
