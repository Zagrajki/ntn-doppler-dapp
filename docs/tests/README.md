# Tests

## Unit tests

`python -m pytest`: 28 tests, all passing.

* `test_dsp.py`: Gold sequence against a bit-by-bit implementation of TS 38.211 5.2.1, `c_init` as in OAI
  `refsig.c`, symbol timing, unbiased window estimate from −1.2 to +1.2 kHz, ~1.9 Hz per slot at 20 dB, closed-loop
  bookkeeping (`f_total = f_post + applied`), sign of the correction, rejection of a wrong DMRS mask and slot,
  PRB detection, constellation, integrator and α-β on a 4.7 Hz/s ramp.
* `test_models.py`: gNB log parser, orbit model against values printed by rfsim, quantisation sawtooth bound,
  jump detection, direct law.
* `test_asn_events.py`: NTN-FO ASN.1 round trip, correction encoding, same schema file as patch B, event log and tail.

## Build from scratch

The four patches (`patches/00-base-*.patch`, `oai-ntn-ulfo-inject.patch`, `oai-e3-ntn-fo-sm.patch`) apply to a fresh
checkout of OAI `14270b9e64`, and `./build_oai -w SIMU --ninja --gNB --nrUE --build-e3` finishes with
`BUILD SHOULD BE SUCCESSFUL` (10.5 min at `-j4`). Tail of the log: `fresh_build_tail.log`. This was a fresh source
tree, not a fresh OS: the host already had the OAI build dependencies and libe3 0.7.0.

From a fresh OS: in a clean `ubuntu:22.04` container (as a user with `sudo`, GCC 11.4, CMake 3.22),
`scripts/install_prereqs.sh` installs every prerequisite, a second run skips them all, then
`scripts/setup_env.sh` applies the four patches, builds `nr-softmodem` and `nr-uesoftmodem` against the libe3
it installed, and `pytest` passes (28). Only the Docker daemon check fails there, since a container runs no
daemon; the gNB, the UE and the core network were not started in that test.

## Integration (OAI rfsim)

| Test | Setup | Result |
|---|---|---|
| constant CFO, open loop | GEO, variant A, `ul_cfo_hz` 0, 300, −700, 1200 Hz | pair 0–5 within ±1 Hz; pair 5–10 reads 0.44 % low (calibration, `runs/calibration`) |
| constant CFO, closed loop | GEO, variant A, 300 Hz | residual after correction 0.01 Hz mean, 0.16 Hz RMS |
| TTL | `kill -9` of the closed-loop dApp | gNB: `correction for RNTI 1234 expired (seq 198), no longer applied` 2 s after the last control |
| RAN function 3 telemetry | GEO and LEO | DMRS mask `0x421` in every slot; 100 % of RF 3 indications joined with RF 2 |
| throughput of the dApp | LEO, 15 passes | 99.987 % of 4.15 M PUSCH slots used, 0 stale indications out of 7.06 M, ~34 % of one core |

## Robustness (plan point 11), `scripts/robustness.sh`, 2026-12-13

One observe-mode DopplerTracker and the dApp-library `spectrum_dapp.py` example at the same time, 3 LEO passes with
a gNB restart between passes 2 and 3; then the gNB kept running with no UE until 08:56.

| Check | Result |
|---|---|
| runtime without a restart of the dApp | 6.5 h (02:29–08:56), 20 869 853 indications, 0 stale, 0 decode errors |
| gNB restart | indications back after 46 s (subscription renewal every 60 s); all three dApps registered again by themselves |
| new UE after every pass and after the restart | UEs 0x6273, 0xeca2, 0x5e7c tracked, old ones dropped after 5 s |
| 30-minute idle rule of the gNB | DopplerTracker (renews every 60 s) never released; the spectrum example (sends nothing) released every 30 min and re-registered without subscriptions |
| two dApps at once | both served; a third (a forgotten recorder) also stayed connected |

Not covered: the user plane had no traffic in these three passes (the core network set up the PDU session without
working UPF rules, see `runs/invalid/no_data_plane`); the dApp still tracked the small PUSCH of every UE.
The pass runner now checks the data plane with a ping after the UE connects and aborts the pass otherwise.
