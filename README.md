<h1 align="center">Doppler Tracker</h1>

<p align="center">
  <b>An O-RAN dApp that removes the residual uplink Doppler of a LEO satellite UE, 4 ms after measuring it.</b><br>
  OpenAirInterface 5G NTN · E3 interface · DMRS-based frequency estimation · closed loop in the gNB receiver
</p>

<p align="center">
  <img alt="O-RAN dApp" src="https://img.shields.io/badge/O--RAN-dApp%20(E3)-1f6feb">
  <img alt="5G NTN" src="https://img.shields.io/badge/5G-NTN%20LEO%20600%20km-0a7d5a">
  <img alt="OpenAirInterface" src="https://img.shields.io/badge/OpenAirInterface-rfsim-6f42c1">
  <img alt="Python 3.12" src="https://img.shields.io/badge/python-3.12-3776ab">
  <img alt="C" src="https://img.shields.io/badge/gNB%20patches-C-555555">
  <img alt="tests" src="https://img.shields.io/badge/tests-28%20passed-2ea44f">
</p>

<p align="center"><img src="docs/gui/demo.gif" alt="Doppler Tracker GUI: the correction is switched off and on during a pass" width="900"></p>
<p align="center"><sub>Live GUI during a 13-minute LEO pass with a 2 % Doppler error. The correction is switched off and on every 20 s (GIF at 2× speed).</sub></p>

## At a glance

- **The problem.** A LEO satellite at 600 km moves at 7.6 km/s. The UE pre-compensates the ±37 kHz
  Doppler from SIB19, but whatever is left reaches the gNB as a frequency offset that rotates the data
  symbols away from their reference signals. The OAI gNB has no UL frequency-offset estimation.
- **The dApp** measures that residual in every PUSCH from the DMRS in the IQ samples (median error
  **0.6–0.9 Hz** against offsets up to 800 Hz) and sends a per-UE correction table to the gNB over E3.
- **The gNB** (new RAN function 3, "NTN-FO", written in C for this project) rotates the UE's resource
  elements before channel estimation, **4 ms** after the measurement, with a 2 s time-to-live as a dead-man switch.
- **Result:** with a 2 % Doppler error the UL throughput falls from **2.62 to 0.93 Mbit/s**; with the
  dApp it is back to **2.62 Mbit/s**, MCS 9, 0 % BLER.
- **Found on the way:** the OAI UE compensates Doppler in **117.19 Hz steps**, so even a perfect link
  carries a ±58.6 Hz sawtooth; PUSCH DMRS sit in symbols 0/5/10; two core-network pitfalls that silently
  break long experiments.

**Contents:** [Results](#results) · [What it does](#what-it-does) · [Findings](#findings-on-the-way) ·
[How the numbers were obtained](#how-the-numbers-were-obtained) · [Settings](#simulation-settings) ·
[Repository](#repository) · [Reproduce](#reproduce) · [Limits](#limits) · [Licences](#licences)

## Results

<!-- RESULTS:START -->
**Result (OAI rfsim, LEO 600 km, 13-minute passes, UL noise −10 dB, k = 2 % injected UL Doppler error):**

| | UL throughput | UL MCS | UL BLER | estimator error: RMS / median / within ±10 Hz | residual after correction, median / p95 | control loop |
|---|---|---|---|---|---|---|
| A: no error (3 passes) | 2.62 Mbit/s | 9.0 | 0 % | 2.4 / 0.6 Hz / 99.8 % | – | – |
| B: error, dApp only observes (3) | **0.93 Mbit/s** | 2.8 | 9 % | 2.9 / 0.9 Hz / 99.8 % | – | – |
| C: error, dApp corrects at 10 Hz (3) | **2.62 Mbit/s** | 9.0 | 0 % | 2.5 / 0.8 Hz / 99.8 % | 2.4 Hz / 77 Hz | 4 slots (p95 12) |
| D: error, dApp corrects at 50 Hz (2) | **2.61 Mbit/s** | 9.0 | 0 % | 2.9 / 0.7 Hz / 99.8 % | **0.5 Hz / 4.8 Hz** | 4 slots (p95 14) |

The residual it removes peaks at ~800 Hz (RMS ~660 Hz over a pass). One slot is 1 ms, so the loop from the
measurement to the first corrected PUSCH takes 4 ms; any correction on the UE side would wait for Koffset
(40 slots in this configuration). With 2 dB more noise (−8 dB, 2 passes each) the result is the same:
B 0.91 Mbit/s, C 2.63 Mbit/s, estimator median 0.8–0.9 Hz ([all numbers](docs/results/results.md)).

![UL throughput and MCS over the pass](docs/results/uplink_n10.png)
![Tracking of the residual, 50 Hz loop](docs/results/residual_tracking_D.png)
<!-- RESULTS:END -->

## What it does

```text
  UE ── UL, Doppler pre-compensated from SIB19 (--cont-fo-comp 3) ──┐
                                                                    ▼
  ┌─ OAI gNB (nr-softmodem) ───────────────────────────────────────────────────┐
  │  rfsim      UL Doppler × (1 + k) + CFO, k and CFO read from a file   patch A │
  │  L1         rotate the UE's PUSCH REs by −Δf before channel estimation  B │
  │  E3 agent   RF 2: IQ in /dev/shm,  RF 3: PUSCH info, CRC, correction    B │
  └──────┬────────────────────────────────────┬───────────────▲───────────────┘
         │ gnb.log                            │ RF 2, RF 3    │ correction table, 10–50 Hz, TTL 2 s
         ▼                                    ▼               │
  ┌─ collector ──────────────┐         ┌─ dApp "Doppler Tracker" ─┐
  │ gNB log, traffic, ping,  │         │ join RF 2 + RF 3,         │ ◄── ZMQ from the GUI:
  │ k scenario (file)        │         │ DMRS estimator, control   │     on/off, control law
  └──────┬───────────────────┘         └──────┬───────────────────┘
         │ collector.jsonl                    │ dapp.jsonl
         └────► GUI (NiceGUI + ECharts) ◄─────┘   live, or replay of a recorded pass
```

* **Problem.** A LEO satellite at 600 km moves at 7.6 km/s: the UL Doppler at 1614.9 MHz goes from
  +37 kHz to −37 kHz in a 13-minute pass. The UE removes most of it with the satellite position
  broadcast in SIB19. Whatever is left reaches the gNB as a frequency offset, and the OAI gNB has
  no UL frequency-offset estimation and no PTRS in this configuration: a few hundred hertz rotate
  the data symbols away from the DMRS they are equalised with.
* **Measurement (dApp, Python).** For every PUSCH the dApp takes the three DMRS symbols from the
  IQ the gNB shares over E3 (RAN function 2), removes the known DMRS sequence (TS 38.211, Gold
  sequence) and measures the phase advance between DMRS symbols 0, 5 and 10 (0.357 ms apart,
  unambiguous range ±1.4 kHz). The allocation and the DMRS mask come from a new RAN function.
* **Correction (gNB, C).** RAN function 3 ("NTN-FO", written for this project) takes a table
  {RNTI: Hz} with a time-to-live and rotates the PUSCH resource elements of that UE by
  exp(−j2πΔf·t(l)) in every symbol l, before PUSCH channel estimation. The dApp sees the corrected
  IQ, so the loop is closed in the data itself.
* **Ground truth.** The simulator (rfsim) gets a new parameter that scales the UL Doppler by
  (1 + k) without touching SIB19, so the UE keeps compensating only f_D and the gNB receives
  exactly k·f_D more. The collector logs it next to the satellite orbit.

## Findings on the way

1. **The UE pre-compensation is quantised in 117.19 Hz steps.** `nr_fo_compensation()` rotates the
   samples in chunks of 128 with a phase from a 512-entry sine table, so the frequency it can
   remove is a multiple of 7.68 MHz / (128 · 512) = 117.1875 Hz. Even without any injected error the
   gNB receives a sawtooth residual of ±58.6 Hz that jumps every time the Doppler crosses a step
   (every ~12 s near the horizon, every 0.25 s at the zenith). The dApp measured it before it was
   understood; the model `f_D − 117.1875·round(f_D / 117.1875)` matches 7 599 measured slots with a
   median error of 2 Hz (`docs/step0/step0.png`).
2. **DMRS of the default PUSCH are in symbols 0, 5 and 10, not 2, 7, 11.** OAI configures every UL
   time-domain allocation with mapping type B. Checked in the IQ: coherence 0.98 for 0/5/10 against
   0.05 for 2/7/11.
3. **QPSK hides 1 % of Doppler error, not 2 %.** With MCS ≤ 9 (the NTN configuration) and ~17 dB SNR,
   k = 1 % (≤ 430 Hz) leaves MCS and throughput unchanged; k = 2 % (≤ 800 Hz) drops MCS from 9 to
   1.2–1.7 and throughput by 70 %; k = 3 % to MCS 0 (`runs/m0`, step-sweep pass).
4. **The DMRS pair across the half-subframe reads 0.44 % low.** In a constant-CFO calibration (GEO,
   phy-test) the 0–5 pair is exact and the 5–10 pair, which spans the long-CP symbol 7, reads 0.44 %
   low, so the combined estimate reads 0.2 % low; data symbols show no such step. Effect: 1.6 Hz at the
   800 Hz peak of case B, negligible in the closed loop, where the measured offset is small.

<!-- DETAILS:START -->
## How the numbers were obtained

* **Passes.** `ntnfo/experiment.py` runs one pass at a time on a running gNB: dApp (or not), UE container, collector,
  end at the set of the satellite (~13 min), clean stop. Cases are interleaved A, B, C per pass. The UE pass starts at
  the rise of the satellite, so passes are directly comparable.
* **Throughput** is what reaches the data network: the byte counter of `ext-dn` every second, under a 3 Mbit/s UDP
  stream from the UE (`iperf3` used as a generator only). The gNB's own MAC goodput is the second measure.
* **Truth** is the injected error `k·f_D` plus the quantisation sawtooth of finding 1, from the rfsim orbit model
  (`ntnfo/orbit.py`), averaged over the same slots as each estimate.
* **Decision of the plan (M0).** One pass with k stepped 0 → 1 → 2 → 0 → 3 → 2 → 1 % (`docs/m0/ksweep.png`) chose k = 2 %.
* **Step 0.** IQ snapshots (`ntnfo/recorder.py`) checked the DMRS positions and found the sawtooth (`docs/step0`).
* **Tests.** 28 unit tests, a from-scratch build of the patched OAI, GEO calibration with a constant CFO, a TTL test
  with `kill -9`, and a 6.5-hour robustness run with a gNB restart and a second dApp (`docs/tests/README.md`).

Two things in the simulator setup were found and worked around: the OAI AMF (v2.2.1) keeps the timers of a UE that
disappeared without de-registering and releases a new UE with the same IMSI 116 minutes later (the scripts restart
the core network before each series), and the core sometimes sets up a PDU session without working UPF rules (the
pass runner pings through the UE first and retries with a fresh core). Runs hit by them are kept in `runs/invalid`.
<!-- DETAILS:END -->

## Simulation settings

| Setting | Value | Why |
|---|---|---|
| orbit, mode | LEO 600 km, transparent, satellite moving (13-minute pass from rise to set) | Doppler exists only in LEO; transparent is the tested NTN path of this OAI fork |
| carrier | band n254 FDD, 25 PRB, SCS 15 kHz, UL 1614.9 MHz | NTN configuration of OAI |
| time | `speed = 1` (real time) | Doppler rate and E3 timing as in reality |
| UL noise | `noise_power_dB` −10 (SNR ~17 dB), second series −8 | the estimator must work in noise |
| fading | off | TDL models do not work in this OAI commit |
| HARQ | on (LEO default) | MCS is chosen by the gNB BLER loop |
| UL MCS | ≤ 9 (QPSK, NTN configuration) | unchanged; it is why 1 % of error is harmless |
| UE Doppler pre-compensation | `--cont-fo-comp 3` (from SIB19) | the UE removes f_D, quantised in 117.19 Hz steps |
| injected error | k = 2 % of the UL Doppler (≤ 800 Hz), patch A | stress test, not a typical ephemeris error |
| traffic | 3 Mbit/s UDP from the UE, `iperf3` | above the ~2.6 Mbit/s capacity, so throughput = capacity |
| E3 | zmq + ipc + ASN.1, dApp on the same host | E3 latency 1–2.5 ms |

## Repository

| Path | What |
|---|---|
| `patches/oai-ntn-ulfo-inject.patch` | patch A (rfsim): `ul_doppler_err`, `ul_cfo_hz`, `ul_fo_file`, `UL FO error` log line |
| `patches/oai-e3-ntn-fo-sm.patch` | patch B: RAN function 3 NTN-FO (service model, ASN.1, L1 hooks, PUSCH rotation, TTL) |
| `patches/00-base-*.patch` | base patches this work builds on: E3 agent fixes and NTN setup of the OAI fork |
| `asn1/e3sm_ntn_fo.asn` | ASN.1 of RAN function 3 (same file as in patch B) |
| `ntnfo/doppler_dapp.py` | the dApp (observe or closed loop) |
| `ntnfo/dmrs.py`, `estimator.py`, `timing.py`, `tracker.py` | DMRS sequence, estimator, symbol timing, control laws |
| `ntnfo/collector.py`, `gnblog.py`, `experiment.py` | gNB log parser, traffic and k scenario, pass runner |
| `ntnfo/orbit.py` | ground truth: rfsim orbit model and the 117.19 Hz quantisation |
| `ntnfo/gui/` | NiceGUI + ECharts panel (live and replay), screenshot / GIF tool |
| `ntnfo/recorder.py`, `analysis/step0.py` | IQ recorder and step-0 analysis |
| `analysis/make_figures.py` | figures and table of the experiment series |
| `scripts/run_experiment.sh`, `run_retry.sh` | one scenario with one command; a series with retries |
| `scripts/` (other) | environment, gNB, UE (container), core network, robustness and demo runs, patch export |
| `docs/` | figures, step-0 and result tables, GUI screenshots |
| `runs/sample/` | one recorded pass for the replay mode |

## Reproduce

Ubuntu 22.04 (x86_64) with the OAI build dependencies, [libe3](https://github.com/wineslab/libe3) 0.7.0
(E3 library), Docker with Compose ≥ 2.36 and Python 3.12; 16 GB RAM and ~15 GB of free disk recommended.
`scripts/install_prereqs.sh` installs whatever of this is missing (run it as your normal user, it asks for
`sudo` itself; a step already satisfied is skipped):

| Step | What it installs |
|---|---|
| system packages | compiler, CMake, Ninja, `libjson-c-dev` (E3 agent), `nlohmann-json3-dev` (libe3), curl |
| Python 3.12 | `python3.12`, `-venv`, `-dev` from the deadsnakes PPA (Ubuntu 22.04 has 3.10) |
| Docker | Docker Engine and the Compose plugin from Docker's apt repository; adds you to group `docker` |
| libe3 0.7.0 | clone into `env/libe3`, `build_libe3 -I`, `build_libe3 --disable-uring --install` → `/usr/local`. Without protobuf and the io_uring link: both need newer `protoc` / `liburing` than Ubuntu 22.04 has, and neither is used here (ASN.1 over zmq) |
| OAI build dependencies | clone of OAI `14270b9e64` into `env/oai`, `build_oai -I` (apt packages, asn1c, SIMDE) |

`scripts/install_prereqs.sh --check` only reports what is there and changes nothing. After you are added to
group `docker`, log out and in again. If Ubuntu's own `docker.io` is installed, the script stops and tells you
which packages to remove first.

One command per scenario (fresh core network, gNB, one 13-minute pass, gNB stopped):

```bash
scripts/install_prereqs.sh                   # once: system packages, Python 3.12, Docker, libe3, OAI dependencies
scripts/setup_env.sh                         # OAI 14270b9e64 + base patches + patches A, B; venv; configs
scripts/run_experiment.sh C 0.02 1 -10       # case C, k = 2 %, 1 pass, UL noise −10 dB -> runs/one
. scripts/env.sh; $PY -m ntnfo.gui.app --live runs/one     # second terminal: http://127.0.0.1:8080
$PY analysis/make_figures.py runs/one --out runs/one/figures
```

Step by step:

```bash
scripts/core.sh up                   # AMF, SMF, UPF, ext-dn (Docker)
scripts/gnb.sh leo --channelmod.modellist_rfsimu_1.[1].noise_power_dB -10 \
    --rfsimulator.[0].ul_fo_file /tmp/ntn_ul_fo          # terminal 1
. scripts/env.sh
$PY -m ntnfo.experiment --runs runs/demo --case C --k 0.02 \
    --app "doppler_dapp --mode closed --law direct"      # terminal 2: one 13-minute pass
$PY -m ntnfo.gui.app --live runs/demo                    # terminal 3: http://127.0.0.1:8080
```

* The UE runs in a container (`scripts/ue.sh`) with `NET_ADMIN` and `/dev/net/tun`, in its own network
  namespace, instead of `sudo nr-uesoftmodem` on the host.
* A series with retries: `scripts/run_retry.sh -10 "A:0:1 B:0.02:1 C:0.02:1 D:0.02:1"` (fresh core network,
  then `case:k:pass` items in order), then `python analysis/make_figures.py runs/exp`.
* Restart the core network before every series (`scripts/core.sh down; scripts/core.sh up`), see above.
* Replay without OAI or Docker: `python -m ntnfo.gui.app --replay runs/sample/<pass> --speed 4`.
* Unit tests: `python -m pytest` (DMRS against a bit-by-bit reference, estimator, ASN.1, event log).

## Limits

* Everything is simulated (OAI rfsim): one UE, one satellite on a circular orbit, AWGN, no fading.
  The Doppler error is injected as a stress test, not a typical ephemeris error.
* The correction is a phase rotation after the FFT: fine up to ~10 % of the subcarrier spacing
  (inter-carrier interference −27 dB at 370 Hz), not a substitute for a time-domain correction.
* Every 117 Hz step of the UE quantisation (finding 1) stays in the data for tens of milliseconds until the
  loop has detected it, measured again and applied the new value. These moments dominate the RMS of the
  residual after correction: 14 Hz with the 50 Hz loop, 28 Hz with the 10 Hz loop, against medians of 0.5
  and 2.4 Hz. Predicting the steps from the satellite ephemeris would remove them; it is not done here.
* Only CP-OFDM PUSCH with DMRS type 1; the NTN configuration caps the UL MCS at 9 (QPSK).
* RAN function 3 works with the ASN.1 encoding of E3 only.

## Licences

The OAI patches modify files of the OAI fork, which is under CSSL v1.0 (Collaborative Standards
Software License): they keep its headers and its terms; the patent licence is free for research
and testing only. Everything else in this repository (the Python code, scripts, analysis and docs)
is new work under the MIT licence, see [`LICENSE`](LICENSE). Not legal advice.
