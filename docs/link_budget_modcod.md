# Modulation and Coding (5G NR MCS & DVB-S2/S2X MODCOD)

SatGoNetem supports three capacity-mapping schemes behind the `CapacityStrategy` protocol:

| Scheme | Config value | Strategy class | Standard | Default use |
|---|---|---|---|---|
| **5G NR / NTN MCS** *(default)* | `modcod_scheme="5g-nr"` | `NrMcsCapacityStrategy` | 3GPP TS 38.214 | Downlink (`64qam`) and Uplink (`64qam_dfts`) |
| **DVB-S2 / DVB-S2X MODCOD** | `modcod_scheme="dvb-s2x"` | `ModCodCapacityStrategy` | ETSI EN 302 307-1 & 307-2 | Gateway/feeder links & HTS broadband |
| **Shannon Limit** | `modcod_scheme="shannon"` | `ShannonCapacityStrategy` | Information-theoretic bound | Theoretical upper-bound benchmarks |

> For the RF equations producing $C/N_0$ and $C/N$, see [link_budget_physics.md](link_budget_physics.md).  
> For step-by-step usage with `TopologyManager`, see [link_budget_guide.md](link_budget_guide.md).

---

## 1. 5G NR / 5G NTN MCS (Default)

Implemented in `satgonetem/link_budget/nr_mcs.py` (`NrMcs`, `NrMcsEntry`) and `NrMcsCapacityStrategy`.

### How selection and throughput work

1. Compute channel SNR from $C/N_0$ and occupied bandwidth $B$:
   $$\text{SNR}_{\text{eff}} = \left(\frac{C}{N_0} - 10\log_{10}(B)\right) - M_{\text{impl}}$$
   where $M_{\text{impl}}$ is `implementation_margin_db` (dB).
2. Select the entry with the highest spectral efficiency $\eta_{\text{MCS}}$ in the chosen 3GPP TS 38.214 table whose AWGN 10%-BLER threshold satisfies $\text{SNR}_{\text{thr}} \le \text{SNR}_{\text{eff}}$. If none qualify, the link is marked **physically unclosable** (`0 kbps`, `loss = 100%` in GoNetEm).
3. Compute throughput using the OFDM usable-resource fraction $(1 - \text{OH})$ (3GPP TS 38.306):
   $$C = B \cdot (1 - \text{OH}) \cdot \eta_{\text{MCS}}$$

Typical 3GPP TS 38.306 overhead values (`OH`):
- **FR1:** `0.14` (downlink default), `0.08` (uplink default)
- **FR2 / Ka-band:** `0.18` (downlink), `0.10` (uplink)

### Supported 5G NR MCS Tables

| Table key | 3GPP Reference | Waveform / Direction | Modulation range | Peak SE (bits/RE) |
|---|---|---|---|---|
| `"64qam"` | TS 38.214 Table 5.1.3.1-1 | CP-OFDM (DL & UL) | QPSK → 64QAM (29 indices) | `5.5547` |
| `"256qam"` | TS 38.214 Table 5.1.3.1-2 | CP-OFDM (DL & UL) | QPSK → 256QAM (28 indices) | `7.4063` |
| `"64qam_dfts"` | TS 38.214 Table 6.1.4.1-1 | DFT-s-OFDM (UL, low PAPR) | $\pi/2$-BPSK → 64QAM (28 indices) | `5.5547` |

#### Table `"64qam"` — 3GPP TS 38.214 Table 5.1.3.1-1 (Default Downlink)

| $I_{\text{MCS}}$ | Modulation | $Q_m$ | Code rate $\times 1024$ | SE (bits/RE) | SNR threshold (dB) |
|---:|---|---:|---:|---:|---:|
| 0 | QPSK | 2 | 120 | 0.2344 | -6.0 |
| 1 | QPSK | 2 | 157 | 0.3066 | -4.8 |
| 2 | QPSK | 2 | 193 | 0.3770 | -3.8 |
| 3 | QPSK | 2 | 251 | 0.4902 | -2.5 |
| 4 | QPSK | 2 | 308 | 0.6016 | -1.4 |
| 5 | QPSK | 2 | 379 | 0.7402 | -0.3 |
| 6 | QPSK | 2 | 449 | 0.8770 | 0.7 |
| 7 | QPSK | 2 | 526 | 1.0273 | 1.6 |
| 8 | QPSK | 2 | 602 | 1.1758 | 2.5 |
| 9 | QPSK | 2 | 679 | 1.3262 | 3.3 |
| 10 | 16QAM | 4 | 340 | 1.3281 | 3.6 |
| 11 | 16QAM | 4 | 378 | 1.4766 | 4.3 |
| 12 | 16QAM | 4 | 434 | 1.6953 | 5.2 |
| 13 | 16QAM | 4 | 490 | 1.9141 | 6.1 |
| 14 | 16QAM | 4 | 553 | 2.1602 | 7.1 |
| 15 | 16QAM | 4 | 616 | 2.4063 | 8.0 |
| 16 | 16QAM | 4 | 658 | 2.5703 | 8.6 |
| 17 | 64QAM | 6 | 438 | 2.5664 | 9.0 |
| 18 | 64QAM | 6 | 466 | 2.7305 | 9.5 |
| 19 | 64QAM | 6 | 517 | 3.0293 | 10.6 |
| 20 | 64QAM | 6 | 567 | 3.3223 | 11.6 |
| 21 | 64QAM | 6 | 616 | 3.6094 | 12.6 |
| 22 | 64QAM | 6 | 666 | 3.9023 | 13.6 |
| 23 | 64QAM | 6 | 719 | 4.2129 | 14.6 |
| 24 | 64QAM | 6 | 772 | 4.5234 | 15.6 |
| 25 | 64QAM | 6 | 822 | 4.8164 | 16.5 |
| 26 | 64QAM | 6 | 873 | 5.1152 | 17.5 |
| 27 | 64QAM | 6 | 910 | 5.3320 | 18.2 |
| 28 | 64QAM | 6 | 948 | 5.5547 | 18.9 |

#### Table `"256qam"` — 3GPP TS 38.214 Table 5.1.3.1-2 (High-SNR DL & UL)

| $I_{\text{MCS}}$ | Modulation | $Q_m$ | Code rate $\times 1024$ | SE (bits/RE) | SNR threshold (dB) |
|---:|---|---:|---:|---:|---:|
| 0 | QPSK | 2 | 120 | 0.2344 | -6.0 |
| 1 | QPSK | 2 | 193 | 0.3770 | -3.8 |
| 2 | QPSK | 2 | 308 | 0.6016 | -1.4 |
| 3 | QPSK | 2 | 449 | 0.8770 | 0.7 |
| 4 | QPSK | 2 | 602 | 1.1758 | 2.5 |
| 5 | 16QAM | 4 | 378 | 1.4766 | 4.3 |
| 6 | 16QAM | 4 | 434 | 1.6953 | 5.2 |
| 7 | 16QAM | 4 | 490 | 1.9141 | 6.1 |
| 8 | 16QAM | 4 | 553 | 2.1602 | 7.1 |
| 9 | 16QAM | 4 | 616 | 2.4063 | 8.0 |
| 10 | 16QAM | 4 | 658 | 2.5703 | 8.6 |
| 11 | 64QAM | 6 | 466 | 2.7305 | 9.5 |
| 12 | 64QAM | 6 | 517 | 3.0293 | 10.6 |
| 13 | 64QAM | 6 | 567 | 3.3223 | 11.6 |
| 14 | 64QAM | 6 | 616 | 3.6094 | 12.6 |
| 15 | 64QAM | 6 | 666 | 3.9023 | 13.6 |
| 16 | 64QAM | 6 | 719 | 4.2129 | 14.6 |
| 17 | 64QAM | 6 | 772 | 4.5234 | 15.6 |
| 18 | 64QAM | 6 | 822 | 4.8164 | 16.5 |
| 19 | 64QAM | 6 | 873 | 5.1152 | 17.5 |
| 20 | 256QAM | 8 | 682.5 | 5.3320 | 18.6 |
| 21 | 256QAM | 8 | 711 | 5.5547 | 19.3 |
| 22 | 256QAM | 8 | 754 | 5.8906 | 20.4 |
| 23 | 256QAM | 8 | 797 | 6.2266 | 21.4 |
| 24 | 256QAM | 8 | 841 | 6.5703 | 22.5 |
| 25 | 256QAM | 8 | 885 | 6.9141 | 23.5 |
| 26 | 256QAM | 8 | 916.5 | 7.1602 | 24.3 |
| 27 | 256QAM | 8 | 948 | 7.4063 | 25.0 |

#### Table `"64qam_dfts"` — 3GPP TS 38.214 Table 6.1.4.1-1 (Default Uplink, DFT-s-OFDM)

Identical to `"64qam"` for indices 2–27, except indices 0–1 use low-PAPR **$\pi/2$-BPSK** ($Q_m = 1$) for power-limited NTN uplinks:

| $I_{\text{MCS}}$ | Modulation | $Q_m$ | Code rate $\times 1024$ | SE (bits/RE) | SNR threshold (dB) |
|---:|---|---:|---:|---:|---:|
| 0 | $\pi/2$-BPSK | 1 | 240 | 0.2344 | -6.2 |
| 1 | $\pi/2$-BPSK | 1 | 314 | 0.3066 | -5.0 |
| 2–27 | QPSK / 16QAM / 64QAM | 2–6 | 193–948 | 0.3770–5.5547 | -3.8 to 18.9 |

---

## 2. DVB-S2 / DVB-S2X MODCOD (Optional)

Implemented in `satgonetem/link_budget/modcod.py` (`ModCod`) and `ModCodCapacityStrategy`.

### How selection and throughput work

1. Compute the single-carrier symbol rate from occupied bandwidth $B$ and RRC roll-off factor $\alpha \in [0, 1]$:
   $$R_s = \frac{B}{1 + \alpha}$$
2. Compute the link metric:
   $$\text{metric}_{\text{dB}} = \frac{C}{N_0} - 10\log_{10}(R_s) - M_{\text{impl}}$$
3. Select the highest-SE `ModCod` qualifying against either:
   - **`csat_n0_rs`** (`use_linear_es_n0=False`, default): non-linear hard-limiter channel threshold $C_{\text{sat}}/(N_0 R_s)$ (includes HPA output back-off), or
   - **`es_n0_db`** (`use_linear_es_n0=True`): linear AWGN $E_s/N_0$ threshold (use when `sspa_output_power_db` is already backed off).
4. Compute throughput:
   $$C = R_s \cdot \eta_{\text{MODCOD}}$$

### Coverage

`ModCod` includes both **ETSI EN 302 307-1 Table 13** (inherited DVB-S2 base MODCODs: QPSK 1/4–9/10, 8PSK 3/5–9/10, 16APSK 2/3–9/10, 32APSK 3/4–9/10) and **ETSI EN 302 307-2 Table 20a** (DVB-S2X extensions up to `256APSK 3/4`, `5.9009` bits/symbol), spanning `-2.85 dB` to `24.02 dB` with no SNR gaps.

---

## 3. Switching Schemes and Tables in `LinkBudgetConfig`

```python
from satgonetem.link_budget.config import LinkBudgetConfig

# Default: 5G NR (64QAM DL, DFT-s-OFDM 64QAM UL)
cfg_default = LinkBudgetConfig()

# 5G NR with 256QAM on both DL and UL (and FR2/Ka-band overheads)
cfg_5g_256 = LinkBudgetConfig(
    modcod_scheme="5g-nr",
    nr_mcs_table_downlink="256qam",
    nr_mcs_table_uplink="256qam",
    nr_overhead_downlink=0.18,
    nr_overhead_uplink=0.10,
    implementation_margin_db=1.0,
)

# Switch to DVB-S2 / DVB-S2X (e.g. Ka-band feeder link)
cfg_dvb = LinkBudgetConfig(
    modcod_scheme="dvb-s2x",
    rolloff_factor=0.20,
    use_linear_es_n0=True,
)

# Theoretical Shannon upper bound
cfg_shannon = LinkBudgetConfig(modcod_scheme="shannon")
```

You can also mix schemes per direction using `downlink_strategy` and `uplink_strategy`:

```python
from satgonetem.link_budget.strategies import (
    ModCodCapacityStrategy,
    NrMcsCapacityStrategy,
)

cfg_mixed = LinkBudgetConfig(
    downlink_strategy=ModCodCapacityStrategy(rolloff_factor=0.20),
    uplink_strategy=NrMcsCapacityStrategy(table="64qam_dfts", overhead=0.08),
)
```
