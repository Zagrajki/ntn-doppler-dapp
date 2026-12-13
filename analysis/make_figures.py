#!/usr/bin/env python3
"""Results of the experiment series (plan, point 12): figures and a table for the README / CV.

  python analysis/make_figures.py runs/exp --out docs/results

Run directories are named <case>_k<k>_n<noise>_p<pass> (ntnfo.experiment). Case A = no error,
B = error and observe-only dApp, C = error and closed-loop dApp.
"""
import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from ntnfo import orbit  # noqa: E402
from ntnfo.events import load  # noqa: E402

NAME = re.compile(r"(?P<case>[A-Za-z0-9]+)_k(?P<k>[\d.]+)_n(?P<n>[\d.]+)_p(?P<p>\d+)$")
LABEL = {"A": "A: no error", "B": "B: error, dApp observes", "C": "C: error, dApp corrects (10 Hz)",
         "D": "D: error, dApp corrects (50 Hz)"}
COLOR = {"A": "#4b5563", "B": "#dc2626", "C": "#16a34a", "D": "#2563eb"}
GRID = np.arange(-380.0, 381.0, 1.0)


def load_run(d: Path) -> dict | None:
    m = NAME.match(d.name)
    if not m or not (d / "collector.jsonl").exists():
        return None
    col = load(d / "collector.jsonl")
    dap = load(d / "dapp.jsonl") if (d / "dapp.jsonl").exists() else []
    orb = [(e["t"], e["t_orbit"]) for e in col if e["type"] == "orbit" and e.get("t_orbit") is not None]
    if len(orb) < 30:
        return None
    t, to = map(np.array, zip(*orb))
    off = float(np.median(to - t))
    inj = sorted((e["t"] + off, e["k"], e["cfo_hz"]) for e in col if e["type"] == "inj")
    r = dict(dir=d, case=m["case"], k=float(m["k"]), noise=float(m["n"]), p=int(m["p"]), off=off, inj=inj)
    r["x_end"] = float(to.max())
    thr_type = "rx" if any(e["type"] == "rx" for e in col) else "iperf"
    r["iperf"] = np.array([(e["t"] + off, e["mbps"]) for e in col if e["type"] == thr_type]).reshape(-1, 2)
    r["mac"] = np.array([(e["t"] + off, e["mcs"], e["bler"], e["goodput_mbps"]) for e in col if e["type"] == "mac_ul"]).reshape(-1, 4)
    r["est"] = [e for e in dap if e["type"] == "est"]
    r["loop"] = [e["loop_slots"] for e in dap if e["type"] == "loop"]
    return r


def k_at(r, x):
    """Injected (k, cfo) at orbit time x (step function of the 1 Hz inj events)."""
    xs = [i[0] for i in r["inj"]]
    j = max(0, int(np.searchsorted(xs, x, side="right")) - 1)
    return r["inj"][j][1], r["inj"][j][2]


def truth_window(r, x0, x1):
    """True residual averaged over the estimator window [x0, x1] (orbit time)."""
    k, cfo = k_at(r, 0.5 * (x0 + x1))
    xs = np.linspace(x0, x1, 25)
    return float(np.mean(orbit.true_residual(xs + orbit.TRUTH_DT, k, cfo)))


def binned(x, y, grid=GRID, width=1.0):
    out = np.full(len(grid), np.nan)
    if len(x) == 0:
        return out
    idx = np.round((x - grid[0]) / width).astype(int)
    for i in range(len(grid)):
        sel = idx == i
        if sel.any():
            out[i] = np.mean(y[sel])
    return out


def rolling(y, n=10):
    out = np.full_like(y, np.nan)
    for i in range(len(y)):
        w = y[max(0, i - n // 2):i + n // 2 + 1]
        w = w[~np.isnan(w)]
        if len(w):
            out[i] = w.mean()
    return out


def analyse(r):
    s = {}
    x_ok = (GRID > -370) & (GRID < min(370, r["x_end"] - 5))
    thr = binned(r["iperf"][:, 0], r["iperf"][:, 1]) if len(r["iperf"]) else np.full(len(GRID), np.nan)
    mcs = binned(r["mac"][:, 0], r["mac"][:, 1], width=1.0) if len(r["mac"]) else np.full(len(GRID), np.nan)
    r["thr_grid"], r["mcs_grid"] = thr, mcs
    k = r["k"]
    big = np.abs(k * orbit.doppler_ul(GRID)) > 200.0           # where the injected error is large
    s["thr_mean"] = float(np.nanmean(thr[x_ok])) if np.any(~np.isnan(thr[x_ok])) else None
    s["thr_big"] = float(np.nanmean(thr[x_ok & big])) if np.any(~np.isnan(thr[x_ok & big])) else None
    if len(r["mac"]):
        sel = (r["mac"][:, 0] > -370) & (r["mac"][:, 0] < r["x_end"] - 5)
        s["mcs_mean"] = float(np.mean(r["mac"][sel, 1]))
        s["bler_mean"] = float(np.mean(r["mac"][sel, 2]))
    errs, posts, tru = [], [], []
    for e in r["est"]:
        if "t_first" not in e:
            continue
        x0, x1 = e["t_first"] + r["off"], e["t_last"] + r["off"]
        if x0 < -370 or x1 > r["x_end"] - 5:
            continue
        tw = truth_window(r, x0, x1)
        errs.append(e["total_hz"] - tw)
        tru.append(tw)
        if r["case"] in ("C", "D"):
            posts.append(tw - e.get("applied_hz", 0.0))      # true residual left after the correction
    r["errs"] = np.array(errs)
    if errs:
        a = np.abs(errs)
        s.update(err_mean=float(np.mean(errs)), err_rms=float(np.sqrt(np.mean(np.square(errs)))),
                 err_median_abs=float(np.median(a)), err_p95_abs=float(np.percentile(a, 95)),
                 err_within10=float(np.mean(a <= 10.0) * 100), truth_rms=float(np.sqrt(np.mean(np.square(tru)))))
    if posts:
        a = np.abs(posts)
        s.update(post_rms=float(np.sqrt(np.mean(np.square(posts)))),
                 post_median_abs=float(np.median(a)), post_p95_abs=float(np.percentile(a, 95)),
                 post_within60=float(np.mean(a <= 60.0) * 100))
    if r["loop"]:
        s.update(loop_median=float(np.median(r["loop"])), loop_p95=float(np.percentile(r["loop"], 95)))
    return s


def main():
    p = argparse.ArgumentParser()
    p.add_argument("runs", type=Path, nargs="+")
    p.add_argument("--out", type=Path, default=Path("docs/results"))
    a = p.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    runs = []
    for root in a.runs:
        for d in sorted(root.glob("*")) if root.is_dir() and not (root / "collector.jsonl").exists() else [root]:
            r = load_run(d)
            if r:
                r["stats"] = analyse(r)
                runs.append(r)
    groups = defaultdict(list)
    for r in runs:
        groups[(r["case"], r["k"], r["noise"])].append(r)

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams.update({"font.size": 9})

    table = []
    for (case, k, noise), rs in sorted(groups.items()):
        row = dict(case=case, k=k, noise_db=-noise, passes=len(rs))
        for key in ("thr_mean", "thr_big", "mcs_mean", "bler_mean", "err_mean", "err_rms", "err_median_abs",
                    "err_p95_abs", "err_within10", "truth_rms", "post_rms", "post_median_abs", "post_p95_abs", "post_within60",
                    "loop_median", "loop_p95"):
            vals = [r["stats"][key] for r in rs if r["stats"].get(key) is not None]
            if vals:
                row[key] = round(float(np.mean(vals)), 3)
        table.append(row)

    for noise in sorted({k[2] for k in groups}):
        fig, axs = plt.subplots(2, 1, figsize=(9, 6.2), sharex=True)
        for (case, k, n), rs in sorted(groups.items()):
            if n != noise or case not in LABEL:
                continue
            thr = np.array([rolling(r["thr_grid"], 15) for r in rs])
            mcs = np.array([rolling(r["mcs_grid"], 5) for r in rs])
            lab = f"{LABEL[case]} (k = {k * 100:g} %, {len(rs)} passes)"
            axs[0].plot(GRID, np.nanmean(thr, 0), color=COLOR[case], label=lab, lw=1.6)
            if len(rs) > 1:
                axs[0].fill_between(GRID, np.nanmin(thr, 0), np.nanmax(thr, 0), color=COLOR[case], alpha=.15, lw=0)
            axs[1].plot(GRID, np.nanmean(mcs, 0), color=COLOR[case], label=lab, lw=1.4)
        axs[0].set_ylabel("UL throughput [Mbit/s]\n(delivered to the DN, 15 s mean)")
        axs[1].set_ylabel("UL MCS (gNB)")
        axs[1].set_xlabel("orbit time [s]   (−386 = rise, 0 = zenith, +386 = set)")
        axs[0].set_title(f"LEO 600 km pass, UL noise {-noise:g} dB: injected UL Doppler error k·f_D")
        for ax in axs:
            ax.grid(alpha=.3)
        axs[0].legend(fontsize=8, loc="center left", bbox_to_anchor=(0.01, 0.62), framealpha=0.9)
        fig.tight_layout()
        fig.savefig(a.out / f"uplink_n{noise:g}.png", dpi=130)
        plt.close(fig)

    for case_sel in ("C", "D"):
        cs = [r for r in runs if r["case"] == case_sel and len(r["est"]) > 100]
        if not cs:
            continue
        r = cs[0]
        xe = np.array([e["t_mid"] + r["off"] for e in r["est"]])
        tot = np.array([e["total_hz"] for e in r["est"]])
        app = np.array([e.get("applied_hz", 0.0) for e in r["est"]])
        fig, axs = plt.subplots(1, 3, figsize=(12, 3.6), gridspec_kw={"width_ratios": [2.2, 1, 1]})
        for ax, (lo, hi) in zip(axs, ((-386, 386), (-300, -285), (-8, 4))):
            xm = np.linspace(lo, hi, 4000)
            k_m = np.array([k_at(r, x)[0] for x in xm])
            ax.plot(xm, orbit.true_residual(xm + orbit.TRUTH_DT, k_m), color="#111827", lw=.7, label="true residual (model)")
            sel = (xe >= lo) & (xe <= hi)
            ax.plot(xe[sel], tot[sel], ".", ms=2.5, color="#f59e0b", label="measured by dApp")
            ax.step(xe[sel], app[sel], where="post", color="#0891b2", lw=1, label="correction applied in gNB")
            ax.set_xlim(lo, hi)
            ax.xaxis.set_major_locator(plt.MaxNLocator(5))
            ax.grid(alpha=.3)
            ax.set_xlabel("orbit time [s]")
        axs[0].set_ylabel("Hz")
        axs[0].set_title(f"Residual UL frequency offset, {LABEL[case_sel]}", fontsize=9)
        axs[1].set_title("zoom: low elevation")
        axs[2].set_title("zoom: zenith (117 Hz steps)")
        axs[0].legend(fontsize=7)
        fig.tight_layout()
        fig.savefig(a.out / f"residual_tracking_{case_sel}.png", dpi=130)
        plt.close(fig)

    for noise in sorted({k[2] for k in groups}):
        errs = {c: np.concatenate([r["errs"] for r in runs if r["case"] == c and r["noise"] == noise and len(r["errs"])])
                for c in ("A", "B", "C", "D")
                if any(r["case"] == c and r["noise"] == noise and len(r["errs"]) for r in runs)}
        if not errs:
            continue
        fig, ax = plt.subplots(figsize=(6.4, 3.4))
        for c, e in errs.items():
            ax.hist(np.clip(e, -20, 20), bins=np.arange(-20, 20.5, 0.5), density=True, histtype="step", lw=1.4,
                    color=COLOR[c], label=f"{LABEL[c]}: median |e| {np.median(np.abs(e)):.1f} Hz, "
                                          f"{np.mean(np.abs(e) <= 10) * 100:.1f} % within ±10 Hz")
        ax.set_xlabel("estimate − truth [Hz]  (window of ~100 PUSCH slots, clipped at ±20)")
        ax.set_ylabel("density")
        ax.set_title(f"Estimator error, UL noise {-noise:g} dB", fontsize=9)
        ax.legend(fontsize=6.5)
        ax.grid(alpha=.3)
        fig.tight_layout()
        fig.savefig(a.out / f"estimator_error_n{noise:g}.png", dpi=130)
        plt.close(fig)

    (a.out / "results.json").write_text(json.dumps(table, indent=1))
    keys = ["case", "k", "noise_db", "passes", "thr_mean", "thr_big", "mcs_mean", "bler_mean", "truth_rms",
            "err_rms", "err_median_abs", "err_p95_abs", "err_within10", "post_rms", "post_median_abs", "post_p95_abs", "loop_median", "loop_p95"]
    md = ["| " + " | ".join(keys) + " |", "|" + "---|" * len(keys)]
    for row in table:
        md.append("| " + " | ".join(str(row.get(k, "")) for k in keys) + " |")
    (a.out / "results.md").write_text("\n".join(md) + "\n")
    print("\n".join(md))


if __name__ == "__main__":
    main()
