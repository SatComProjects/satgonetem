# Link Budget Physics and RF Model

This document describes the complete physical chain implemented in `satgonetem/link_budget/` to compute one-way satellite-ground capacities for both **downlink** (satellite to ground station) and **uplink** (ground station to satellite).

> For MODCOD / 5G NR MCS tables, see [link_budget_modcod.md](link_budget_modcod.md).  
> For step-by-step usage, see [link_budget_guide.md](link_budget_guide.md).

---

## Overview of the RF Chain

```text
WGS-84 Geometry (elevation, slant range)
  -> TX EIRP
  -> FSPL + Atmospheric / Dynamic Rain Fade + Pointing Loss
  -> RX G/T (with RX losses + downlink sky noise)
  -> C/N0 -> Interference C/(N+I) -> Residual Doppler ICI
  -> MCS / MODCOD Strategy
  -> Capacity (kbps)
```

Physical constants (`satgonetem/link_budget/constants.py`):
- Speed of light: `c = 299,792,458 m/s`
- Boltzmann constant: `k_B = 1.380649e-23 J/K` (`10 * log10(k_B) ≈ -228.60 dBW/(Hz·K)`)

---

## 1. WGS-84 Ellipsoid Geometry and Elevation Angle

Implemented in `satgonetem/link_budget/geometry.py`.

Satellite and ground-station geodetic coordinates `(lat, lon, alt_km)` are converted to **WGS-84 ECEF** Cartesian coordinates using semi-major axis `a = 6378.137 km`, flattening `f = 1 / 298.257223563`, and `e² = f(2 - f)`:

$$
N(\phi) = \frac{a}{\sqrt{1 - e^2 \sin^2\phi}}
$$

$$
X = (N(\phi) + h)\cos\phi\cos\lambda, \quad Y = (N(\phi) + h)\cos\phi\sin\lambda, \quad Z = \left(N(\phi)(1 - e^2) + h\right)\sin\phi
$$

The slant vector from ground station to satellite is projected onto the ground station's local geodetic Up unit vector to obtain the true geodetic elevation angle:

$$
\varepsilon = \operatorname{atan2}\!\left(\vec{\Delta}\cdot\hat{u},\; \left\|\vec{\Delta} - (\vec{\Delta}\cdot\hat{u})\hat{u}\right\|\right)
$$

### Minimum Elevation Mask

`LinkBudgetConfig.min_elevation_deg` (default `5.0°`) enforces a minimum elevation mask. Links at or below `0°`, or below `min_elevation_deg`, are immediately marked **physically unclosable** (`0 kbps`, `loss = 100%` in GoNetEm) without invoking ITU-R slant-path models outside their valid range.

`compute_off_axis_angle_deg(...)` also computes the 3-D off-axis separation angle at any receiver between a desired transmitter and an interfering transmitter.

---

## 2. Antenna Gain and Transmitter EIRP

Implemented in `satgonetem/link_budget/antenna.py` and `transmitter.py`.

### Parabolic Aperture Gain

When `Antenna.gain_db` is not explicitly set, boresight gain at carrier frequency `f` (wavelength `λ = c / f`) is computed from dish diameter `D` (m) and aperture efficiency `η` in `(0, 1]`:

$$
G_{\mathrm{linear}} = \eta \left(\frac{\pi D}{\lambda}\right)^2, \qquad G_{\mathrm{dBi}} = 10\log_{10}\!\left(G_{\mathrm{linear}}\right)
$$

### Effective Isotropic Radiated Power (EIRP)

When `Antenna.eirp_db` is not explicitly set:

$$
\mathrm{EIRP}_{\mathrm{dBW}} = P_{\mathrm{TX,dBW}} + G_{\mathrm{TX,dBi}} - L_{\mathrm{TX,dB}}
$$

where `P_TX,dBW` is `sspa_output_power_db` in **dBW** (`10 dBW = 10 W = 40 dBm`) and `L_TX,dB` is `losses_db`.

---

## 3. Free-Space Path Loss (FSPL)

Implemented in `satgonetem/link_budget/propagation.py`.

From the Friis equation for slant range `d` (m) and wavelength `λ = c / f`:

$$
\mathrm{FSPL}_{\mathrm{dB}} = 10\log_{10}\!\left[\left(\frac{4\pi d}{\lambda}\right)^2\right] = 20\log_{10}\!\left(\frac{4\pi d f}{c}\right)
$$

At `f = 19 GHz` and `d = 1000 km`, `FSPL ≈ 178.03 dB`.

---

## 4. Atmospheric Attenuation and Dynamic Rain-Fade Models

Implemented in `satgonetem/link_budget/propagation.py` behind the `PropagationModel` protocol:

- **`IturPropagationModel` (default):** Wraps `itur.atmospheric_attenuation_slant_path` (ITU-R P.618 / P.676 / P.840) combining gaseous, cloud, rain, and scintillation attenuation:

$$
A_{\mathrm{total}} = A_g + \sqrt{(A_r + A_c)^2 + A_s^2}
$$

  Results are cached via `@lru_cache` on quantized `(lat, lon, freq, elev, unav, diam)` inputs.
- **`DynamicRainFadeModel`:** Deterministic, time-correlated log-normal Ornstein–Uhlenbeck rain-fade generator (ITU-R P.1853 style) scaled by elevation path factor `sin(30°) / sin(ε)`.
- **`TracePropagationModel`:** Replays user-supplied per-step attenuation values (list or `{step: dB}` mapping) for reproducible weather scenarios.

Additional pointing/polarization losses (`pointing_loss_db`) are added to total attenuation:

$$
L_{\mathrm{other,dB}} = A_{\mathrm{total}} + L_{\mathrm{pointing}}
$$

---

## 5. Receiver Noise Temperature and Figure of Merit (G/T)

Implemented in `satgonetem/link_budget/receiver.py` and `service.py`.

### Receiver Noise Temperature from Noise Figure

$$
T_{\mathrm{rx}} = T_0 \left(10^{\mathrm{NF}_{\mathrm{dB}}/10} - 1\right), \qquad T_0 = 290\;\mathrm{K}
$$

### Downlink vs. Uplink System Noise Temperature

- **Downlink (Ground Station RX):** The ground dish looks at cold sky (`T_cosmic = 2.7 K`, clear-sky default `rx_tsys_k_downlink = 150 K`). During atmospheric attenuation `A`, the absorbing medium radiates thermal noise at mean radiating temperature `T_m = 275 K`:

$$
T_{\mathrm{sky}}(A) = T_m\left(1 - 10^{-A/10}\right) + T_{\mathrm{cosmic}} \cdot 10^{-A/10}
$$

$$
T_{\mathrm{sys,eff}} = T_{\mathrm{sys,clear}} + \max\!\left(0,\; T_{\mathrm{sky}}(A) - T_{\mathrm{cosmic}}\right)
$$

  *(Enabled by default via `include_sky_noise_downlink=True`.)*

- **Uplink (Satellite RX):** The satellite antenna looks at the warm Earth (`~290 K`), giving a typical onboard system noise temperature of `500–700 K` (default `rx_tsys_k_uplink = 550 K`), with no downlink sky-noise addition.

### Receiver Figure of Merit (G/T)

Including receiver feeder/waveguide losses `rx_antenna.losses_db`:

$$
\left(\frac{G}{T}\right)_{\mathrm{dB/K}} = G_{\mathrm{RX,dBi}} - L_{\mathrm{RX,dB}} - 10\log_{10}\!\left(T_{\mathrm{sys,eff}}\right)
$$

---

## 6. Carrier-to-Noise, Interference (SINR), and Doppler ICI

Implemented in `satgonetem/link_budget/receiver.py`, `interference.py`, and `doppler.py`.

### Thermal Carrier-to-Noise Ratios

$$
\left(\frac{C}{N_0}\right)_{\mathrm{dB\text{-}Hz}} = \mathrm{EIRP}_{\mathrm{dBW}} + \left(\frac{G}{T}\right)_{\mathrm{dB/K}} - \mathrm{FSPL}_{\mathrm{dB}} - L_{\mathrm{other,dB}} - 10\log_{10}(k_B)
$$

$$
\left(\frac{C}{N}\right)_{\mathrm{dB}} = \left(\frac{C}{N_0}\right)_{\mathrm{dB\text{-}Hz}} - 10\log_{10}(B)
$$

### Co-Channel / Aggregate Interference (`C/I` to `SINR`)

When `c_over_i_db` is configured (or computed geometrically from visible co-channel satellites via `compute_constellation_ci_db(...)` using the **ITU-R S.465-6** off-axis antenna pattern `32 - 25 log10(θ)` floored at `-10 dBi`), thermal `C/N` and interference `C/I` combine in linear power:

$$
\left(\frac{C}{N + I}\right)^{-1} = \left(\frac{C}{N}\right)^{-1} + \left(\frac{C}{I}\right)^{-1}
$$

### Doppler Shift and OFDM Residual ICI Penalty

One-way Doppler shift from radial velocity `v_r` (m/s) is computed by `calculate_doppler_shift_hz`:

$$
f_D = -\frac{v_r}{c} \cdot f_c
$$

When `residual_doppler_hz > 0`, residual uncompensated frequency offset `Δf` relative to OFDM subcarrier spacing `Δf_sc` (`subcarrier_spacing_hz`, default `30 kHz`) degrades effective SINR via Inter-Carrier Interference (ICI):

$$
\Delta_{\mathrm{ICI,dB}} = 10\log_{10}\!\left(1 + \frac{\pi^2}{3}\left(\frac{\Delta f}{\Delta f_{\mathrm{sc}}}\right)^2 \cdot \mathrm{SINR}_{\mathrm{linear}}\right)
$$

---

## 7. Capacity Mapping

From the effective `C/(N0 + I0)` and bandwidth `B`, the configured `CapacityStrategy` computes bitrate `C` (bps), converted to integer kbps (`max(1, int(C / 1000))` for closable links, `0` when unclosable):

- **5G NR / NTN MCS (default):**

$$
\mathrm{SNR}_{\mathrm{eff}} = \frac{C}{N + I} - \Delta_{\mathrm{ICI}} - M_{\mathrm{impl}}
$$

$$
C = B (1 - \mathrm{OH}) \cdot \eta_{\mathrm{MCS}}\!\left(\mathrm{SNR}_{\mathrm{eff}}\right)
$$

- **DVB-S2 / DVB-S2X MODCOD:**

$$
R_s = \frac{B}{1 + \alpha}, \qquad C = R_s \cdot \eta_{\mathrm{MODCOD}}\!\left(\frac{C}{N_0 + I_0} - 10\log_{10}(R_s) - M_{\mathrm{impl}}\right)
$$

- **Shannon theoretical bound:**

$$
C = B \log_2\!\left(1 + 10^{(C/(N+I))/10}\right)
$$

---

## 8. Unclosable Links in Emulation

When a direction is physically unclosable (elevation below `min_elevation_deg`, infinite atmospheric attenuation, or SINR below the lowest MCS/MODCOD threshold):
1. `LinkBudgetService` returns `0` and sets `last_link_unclosable = True`.
2. `Link` sets that direction's capacity (`peer1_capacity` or `peer2_capacity`) to `0 kbps` instead of falling back to `default_capacity_kbps`.
3. The GoNetEm launcher sets `loss = 100.0%` on that direction's `QoSConfig` so packets are dropped cleanly rather than forwarded unshaped.
