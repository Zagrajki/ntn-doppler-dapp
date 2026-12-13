#!/usr/bin/env python3
"""Step 0 of the plan: DMRS positions, natural residual (k = 0) and injected error (k = 1 %) from
the IQ snapshots of the recorder, plus MCS and throughput from the collector.

  python analysis/step0.py runs/step0/S0a_k0_n10_p1 runs/step0/S0b_k0.01_n10_p1 --out docs/step0
"""
import argparse
import glob
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from ntnfo.estimator import detect_pusch_prbs, mask_coherence, slot_terms  # noqa: E402
from ntnfo.events import load  # noqa: E402
from ntnfo import orbit  # noqa: E402

MASKS = {"0/5/10 (type B)": 0x421, "2/7/11 (rec. 1.1)": (1 << 2) | (1 << 7) | (1 << 11)}


def orbit_map(events):
    """CLOCK_MONOTONIC -> orbit time, and the truth (k * f_D + cfo) as a function of orbit time."""
    orb = [(e["t"], e["t_orbit"], e["fd_ul_hz"]) for e in events if e["type"] == "orbit" and e.get("t_orbit") is not None]
    inj = [(e["t"], e["err_hz"]) for e in events if e["type"] == "inj"]
    t, to, fd = map(np.array, zip(*orb))
    off = np.median(to - t)
    ti, err = (np.array(v) for v in zip(*inj)) if inj else (t, np.zeros_like(t))
    return off, (t + off, fd), (ti + off, err)


def snapshots(run: Path, thr=1e-3):
    rows = []
    for f in sorted(glob.glob(str(run / "iq" / "*.npz"))):
        d = np.load(f)
        z, n, coh = [], 0, {k: [] for k in MASKS}
        for Y, slot in zip(d["iq"], d["slot"]):
            slot = int(slot)
            rb = detect_pusch_prbs(Y, slot, [0, 5, 10], thr)
            if rb is None:
                continue
            for name, m in MASKS.items():
                coh[name].append(mask_coherence(Y, slot, rb[0], rb[1], m))
            st = slot_terms(Y, slot, [0, 5, 10], rb[0], rb[1])
            if st.rho > 0.5:
                z.append(st)
                n += 1
        if not z:
            continue
        acc = {}
        for st in z:
            for zz, dt in zip(st.z, st.dt):
                acc.setdefault(round(dt * 1e7), []).append(zz)
        f_est = np.mean([np.angle(np.sum(v)) / (2 * np.pi * k / 1e7) for k, v in acc.items()])
        rows.append(dict(t=float(np.mean(d["t"])), f=float(f_est), n=n,
                         coh={k: float(np.mean(v)) for k, v in coh.items() if v}))
    return rows


def main():
    p = argparse.ArgumentParser()
    p.add_argument("runs", nargs="+", type=Path)
    p.add_argument("--out", type=Path, default=Path("docs/step0"))
    a = p.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    summary = {}
    fig, axs = plt.subplots(3, 1, figsize=(10, 10), sharex=True)
    for run in a.runs:
        ev = load(run / "collector.jsonl")
        off, (xo, fd), (xi, err) = orbit_map(ev)
        snaps = snapshots(run)
        xs = np.array([r["t"] + off for r in snaps])
        fs = np.array([r["f"] for r in snaps])
        k_run = float(np.median([e["k"] for e in ev if e["type"] == "inj" and e["t"] + off > -380])) if any(e["type"] == "inj" for e in ev) else 0.0
        inj_at = np.interp(xs, xi, err)                                   # k * f_D from the gNB log
        truth = inj_at + orbit.natural_residual(xs + orbit.TRUTH_DT)        # + quantisation sawtooth
        summary.setdefault(run.name, {})["model_error"] = dict(
            mean=round(float(np.mean(fs - truth)), 2), rms=round(float(np.sqrt(np.mean((fs - truth) ** 2))), 2),
            p95_abs=round(float(np.percentile(np.abs(fs - truth), 95)), 2))
        fd_at = np.interp(xs, xo, fd)
        rate = np.gradient(fd, xo)
        rate_at = np.interp(xs, xo, rate)
        resid = fs - inj_at                      # what is not explained by the injected error
        # natural residual model: a * f_D + b * df_D/dt
        A = np.c_[fd_at, rate_at]
        coef, *_ = np.linalg.lstsq(A, resid, rcond=None)
        label = run.name
        summary[label] = dict(model_error=summary[label]["model_error"],
            snapshots=len(snaps), slots=int(sum(r["n"] for r in snaps)),
            coherence={k: round(float(np.mean([r["coh"][k] for r in snaps if k in r["coh"]])), 4) for k in MASKS},
            k=float(np.median([e["k"] for e in ev if e["type"] == "inj"])) if any(e["type"] == "inj" for e in ev) else 0.0,
            max_abs_truth_hz=round(float(np.max(np.abs(truth))), 2),
            residual_minus_truth=dict(mean=round(float(np.mean(resid)), 2), rms=round(float(np.sqrt(np.mean(resid ** 2))), 2),
                                      max_abs=round(float(np.max(np.abs(resid))), 2)),
            fit_ppm_of_doppler=round(float(coef[0] * 1e6), 1), fit_seconds_of_rate=round(float(coef[1]), 4),
            fit_rms_after=round(float(np.sqrt(np.mean((resid - A @ coef) ** 2))), 2))
        mac = [(e["t"] + off, e["mcs"], e["goodput_mbps"], e["bler"]) for e in ev if e["type"] == "mac_ul"]
        ip = [(e["t"] + off, e["mbps"]) for e in ev if e["type"] == "iperf"]
        if mac:
            mx, mm, mg, mb = map(np.array, zip(*mac))
            sel = mg > 0.05
            summary[label]["ul_mcs_mean"] = round(float(np.mean(mm[sel])), 2) if sel.any() else None
            summary[label]["ul_goodput_mac_mean_mbps"] = round(float(np.mean(mg[sel])), 3) if sel.any() else None
            axs[2].step(mx, mm, where="post", label=f"{label}: UL MCS")
        if ip:
            summary[label]["ul_iperf_mean_mbps"] = round(float(np.mean([v for _, v in ip])), 3)
        axs[0].plot(xs, fs, ".", label=f"{label}: measured")
        xm = np.arange(xo.min(), xo.max(), 0.05)
        axs[0].plot(xm, np.interp(xm, xi, err) + orbit.natural_residual(xm + orbit.TRUTH_DT), "-", lw=.6,
                    label=f"{label}: model k·f_D + (f_D − Q(f_D))")
        axs[1].plot(xs, resid, ".", label=f"{label}: measured − injected")
        axs[1].plot(xm, orbit.natural_residual(xm + orbit.TRUTH_DT), "-", lw=.6, label=f"{label}: f_D − Q(f_D), step 117.19 Hz")
    axs[0].set_ylabel("Hz")
    axs[0].set_title("Residual UL frequency offset seen by the gNB (DMRS estimator, 100-slot snapshots)")
    axs[1].set_ylabel("Hz")
    axs[1].set_title("Natural residual (not injected)")
    axs[2].set_ylabel("MCS")
    axs[2].set_xlabel("orbit time [s] (0 = zenith)")
    for ax in axs:
        ax.grid(alpha=.3)
        ax.legend(fontsize=7)
    fig.tight_layout()
    fig.savefig(a.out / "step0.png", dpi=110)
    (a.out / "step0.json").write_text(json.dumps(summary, indent=1))
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main()
