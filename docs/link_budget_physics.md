# Link Budget Physics and RF Model

This document describes the complete physical chain implemented in `satgonetem/link_budget/` to compute one-way satellite-ground capacities for both **downlink** (satellite $\to$ ground station) and **uplink** (ground station $\to$ satellite).

> For MODCOD / 5G NR MCS tables, see [link_budget_modcod.md](link_budget_modcod.md).  
> For step-by-step usage, see [link_budget_guide.md](link_budget_guide.md).

---

## Overview of the RF Chain

$$\text{Geometry } (\varepsilon, d) \;\longrightarrow\; \text{TX EIRP} \;\longrightarrow\; \text{FSPL} + A_{\text{atm}} + L_{\text{misc}} \;\longrightarrow\; \text{RX } G/T \;\longrightarrow\; \frac{C}{N_0} \;\longrightarrow\; \text{MCS / MODCOD} \;\longrightarrow\; \text{Capacity (kbps)}$$

Physical constants (`satgonetem/link_budget/constants.py`):
- Speed of light: $c = 299\,792\,458\;\text{m/s}$
- Boltzmann constant: $k_B = 1.380\,649 \times 10^{-23}\;\text{J/K}$ ($10\log_{10} k_B \approx -228.60\;\text{dBW/(Hz}\cdot\text{K)}$)

---

## 1. Geometry and Elevation Angle

Implemented in `satgonetem/link_budget/geometry.py`.

Satellite and ground-station geodetic coordinates $(\phi, \lambda, h)$ (latitude, longitude in degrees; altitude in km) are mapped onto a spherical Earth of radius $R_E = 6378.137\;\text{km}$:

$$r = R_E + h, \qquad \vec{p} = r \begin{pmatrix} \cos\phi\cos\lambda \\ \cos\phi\sin\lambda \\ \sin\phi \end{pmatrix}$$

Let $\theta = \arccos\!\left(\frac{\vec{p}_g \cdot \vec{p}_s}{\|\vec{p}_g\|\|\vec{p}_s\|}\right)$ be the Earth central angle between the ground station ($r_g$) and satellite ($r_s$). The elevation angle $\varepsilon$ above the local horizon is:

$$\varepsilon = \arctan\!\left(\frac{\cos\theta - r_g / r_s}{\sin\theta}\right)$$

- $\varepsilon > 0^\circ$: satellite is above the horizon.
- $\varepsilon \le 0^\circ$: satellite is at or below the horizon; `LinkBudgetService` immediately marks the link **physically unclosable** (`0 kbps`).

Slant range $d$ (in km) is taken from the 3-D Euclidean distance between the two endpoints (`Link.distance / 1000.0`).

---

## 2. Antenna Gain and Transmitter EIRP

Implemented in `satgonetem/link_budget/antenna.py` and `transmitter.py`.

### Parabolic Aperture Gain

If `Antenna.gain_db` is not explicitly provided, the boresight gain at carrier frequency $f$ ($\lambda = c / f$) is computed from dish diameter $D$ (m) and aperture efficiency $\eta \in (0, 1]$:

$$G_{\text{linear}} = \eta \left(\frac{\pi D}{\lambda}\right)^2, \qquad G_{\text{dBi}} = 10\log_{10}(G_{\text{linear}})$$

### Effective Isotropic Radiated Power (EIRP)

If `Antenna.eirp_db` is not explicitly provided:

$$\text{EIRP}_{\text{dBW}} = P_{\text{TX, dBW}} + G_{\text{TX, dBi}} - L_{\text{TX, dB}}$$

where:
- $P_{\text{TX, dBW}}$ is `sspa_output_power_db` in **dBW** ($10\;\text{dBW} = 10\;\text{W} = 40\;\text{dBm}$),
- $L_{\text{TX, dB}}$ is `losses_db` (TX waveguide, feeder, and connector losses in dB).

---

## 3. Free-Space Path Loss (FSPL)

Implemented in `satgonetem/link_budget/propagation.py`.

From the Friis transmission equation for slant range $d$ (m) and wavelength $\lambda = c / f$:

$$\text{FSPL}_{\text{dB}} = 10\log_{10}\!\left[\left(\frac{4\pi d}{\lambda}\right)^2\right] = 20\log_{10}\!\left(\frac{4\pi d f}{c}\right)$$

At $f = 19\;\text{GHz}$ and $d = 1000\;\text{km}$, $\text{FSPL} \approx 178.03\;\text{dB}$.

---

## 4. Atmospheric Attenuation (ITU-R Models)

Implemented in `satgonetem/link_budget/propagation.py` via the optional `itur` package (`itur.atmospheric_attenuation_slant_path`).

For a ground station at $(\phi_{\text{GS}}, \lambda_{\text{GS}})$, frequency $f$, elevation angle $\varepsilon$, unavailability percentage $p \in (0, 100]$, and dish diameter $D$, ITU-R computes four physical components and combines them per **ITU-R P.618**:

- **Gaseous absorption** ($A_g$, ITU-R P.676): oxygen and water-vapor molecular absorption.
- **Cloud & fog attenuation** ($A_c$, ITU-R P.840): liquid water content along the slant path.
- **Rain attenuation** ($A_r$, ITU-R P.618 / P.837 / P.838): dominant impairment in Ku/Ka bands.
- **Tropospheric scintillation** ($A_s$, ITU-R P.618): rapid amplitude fluctuations averaged over dish aperture $D$.

$$A_{\text{total}} = A_g + \sqrt{(A_r + A_c)^2 + A_s^2}$$

To keep `update_simulation()` ticks fast, results are cached with `@lru_cache` on quantized inputs `(lat 0.01°, lon 0.01°, freq 0.01 GHz, elev 0.1°, unav 0.0001%, diam 0.01 m)`.

Additional link losses (`pointing_loss_db`) are added directly:

$$L_{\text{other, dB}} = A_{\text{total}} + L_{\text{pointing}}$$

---

## 5. Receiver Noise Temperature and Figure of Merit ($G/T$)

Implemented in `satgonetem/link_budget/receiver.py` and `service.py`.

### Receiver Noise Temperature from Noise Figure

$$T_{\text{rx}} = T_0 \left(10^{\text{NF}_{\text{dB}}/10} - 1\right), \qquad T_0 = 290\;\text{K}$$

### Downlink vs. Uplink System Noise Temperature ($T_{\text{sys}}$)

Satellite-ground links are thermally asymmetric:

- **Downlink (Ground Station RX):** The ground dish looks at the **cold sky** ($T_{\text{cosmic}} \approx 2.7\;\text{K}$). Clear-sky system noise temperature defaults to `rx_tsys_k_downlink = 150 K`. During atmospheric/rain attenuation $A_{\text{atm}}$, the absorbing atmosphere also radiates thermal noise at mean radiating temperature $T_m = 275\;\text{K}$:
  $$T_{\text{sky}}(A) = T_m\left(1 - 10^{-A/10}\right) + T_{\text{cosmic}} \cdot 10^{-A/10}$$
  $$T_{\text{sys, eff}} = T_{\text{sys, clear}} + \max\!\left(0,\; T_{\text{sky}}(A) - T_{\text{cosmic}}\right)$$
  *(Enabled by default via `include_sky_noise_downlink=True`.)*

- **Uplink (Satellite RX):** The satellite antenna looks at the **warm Earth** ($\approx 290\;\text{K}$). Combined with onboard LNA/receiver noise, typical satellite $T_{\text{sys}}$ is $500\text{–}700\;\text{K}$ (default `rx_tsys_k_uplink = 550 K`), and rain does not add significant excess sky noise because the Earth background is already near $T_m$.

### Receiver Figure of Merit ($G/T$)

Including receiver feeder/waveguide losses $L_{\text{RX, dB}}$ (`rx_antenna.losses_db`):

$$\left(\frac{G}{T}\right)_{\text{dB/K}} = G_{\text{RX, dBi}} - L_{\text{RX, dB}} - 10\log_{10}\!\left(T_{\text{sys, eff}}\right)$$

---

## 6. Carrier-to-Noise Ratios ($C/N_0$ and $C/N$)

Implemented in `satgonetem/link_budget/receiver.py`:

$$\left(\frac{C}{N_0}\right)_{\text{dB-Hz}} = \text{EIRP}_{\text{dBW}} + \left(\frac{G}{T}\right)_{\text{dB/K}} - \text{FSPL}_{\text{dB}} - L_{\text{other, dB}} - 10\log_{10}(k_B)$$

For channel noise bandwidth $B$ (Hz):

$$\left(\frac{C}{N}\right)_{\text{dB}} = \left(\frac{C}{N_0}\right)_{\text{dB-Hz}} - 10\log_{10}(B)$$

---

## 7. Capacity Mapping

From $C/N_0$ and $B$, the configured `CapacityStrategy` computes bitrate $C$ (bps), which `LinkBudgetService` converts to integer kbps (`max(1, int(C / 1000))` for closable links, `0` when unclosable):

- **5G NR / NTN MCS (default):**
  $$\text{SNR}_{\text{eff}} = \frac{C}{N} - M_{\text{impl}}, \qquad C = B (1 - \text{OH}) \cdot \eta_{\text{MCS}}(\text{SNR}_{\text{eff}})$$
- **DVB-S2 / DVB-S2X MODCOD:**
  $$R_s = \frac{B}{1 + \alpha}, \qquad \text{metric} = \frac{C}{N_0} - 10\log_{10}(R_s) - M_{\text{impl}}, \qquad C = R_s \cdot \eta_{\text{MODCOD}}(\text{metric})$$
- **Shannon theoretical bound:**
  $$C = B \log_2\!\left(1 + 10^{(C/N)/10}\right)$$

---

## 8. Unclosable Links in Emulation

When a direction is physically unclosable (elevation $\le 0^\circ$, infinite atmospheric attenuation, or SNR below the lowest MCS/MODCOD threshold):
1. `LinkBudgetService` returns `0` and sets `last_link_unclosable = True`.
2. `Link` sets that direction's capacity (`peer1_capacity` or `peer2_capacity`) to `0 kbps` instead of falling back to `default_capacity_kbps`.
3. The GoNetEm launcher sets `loss = 100.0%` on that direction's `QoSConfig` so packets are dropped rather than forwarded unshaped.

---

## 9. Modeling Assumptions and Limitations

- **Single-link thermal budget:** Co-channel, adjacent-channel, inter-beam, and intermodulation interference ($C/I$) are not modeled; you can approximate an aggregate interference allowance via `implementation_margin_db`.
- **Spherical Earth geometry:** Elevation angles use $R_E = 6378.137\;\text{km}$ rather than the WGS-84 ellipsoid (~0.1–0.3° difference at LEO).
- **Static statistical rain fade:** ITU-R P.618 provides long-term statistical attenuation at a chosen unavailability percentage $p$, not time-correlated dynamic weather events.
- **No Doppler / phase-noise degradation:** Doppler shift compensation is assumed ideal.
- **ITU-R validity bounds:** ITU-R P.618/P.676 slant-path models are formally recommended for $5^\circ \le \varepsilon \le 90^\circ$, $0.001\% \le p \le 50\%$, and $f \le 55\;\text{GHz}$.
