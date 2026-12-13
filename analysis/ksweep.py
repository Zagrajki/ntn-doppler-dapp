#!/usr/bin/env python3
"""Decision M0 of the plan: one LEO pass with the injected error stepped 0 -> 1 -> 2 -> 0 -> 3 -> 2 -> 1 %.

  python analysis/ksweep.py runs/m0/Ksweep_k0_n10_p1 --out docs/m0
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from ntnfo import orbit  # noqa: E402
from ntnfo.events import load  # noqa: E402


def main():
    p = argparse.ArgumentParser()
    p.add_argument("run", type=Path)
    p.add_argument("--out", type=Path, default=Path("docs/m0"))
    a = p.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    col = load(a.run / "collector.jsonl")
    off = float(np.median([e["t_orbit"] - e["t"] for e in col if e["type"] == "orbit" and e.get("t_orbit") is not None]))
    mac = np.array([(e["t"] + off, e["mcs"], e["bler"], e["goodput_mbps"]) for e in col if e["type"] == "mac_ul"])
    steps = [(e["t"] + off, e["k"]) for e in col if e["type"] == "scenario"]
    rows = []
    for i, (x0, k) in enumerate(steps):
        x1 = steps[i + 1][0] if i + 1 < len(steps) else mac[-1, 0]
        sel = (mac[:, 0] >= x0 + 10) & (mac[:, 0] < x1)
        if sel.any():
            xs = np.linspace(x0, x1, 200)
            rows.append(dict(orbit_from=round(x0), orbit_to=round(x1), k=k,
                             max_residual_hz=round(float(np.max(np.abs(orbit.true_residual(xs, k))))),
                             mcs=round(float(mac[sel, 1].mean()), 2), bler=round(float(mac[sel, 2].mean()), 3),
                             goodput_mbps=round(float(mac[sel, 3].mean()), 2)))
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, axs = plt.subplots(3, 1, figsize=(9, 6.5), sharex=True)
    xs = np.linspace(-385, 385, 4000)
    ks = np.array([[k for x0, k in steps if x0 <= x][-1] if any(x0 <= x for x0, _ in steps) else 0.0 for x in xs])
    axs[0].plot(xs, orbit.true_residual(xs, ks), lw=.6, color="#111827")
    axs[0].set_ylabel("residual [Hz]")
    for x0, k in steps:
        axs[0].axvline(x0, color="#9ca3af", lw=.6, ls="--")
        axs[0].text(x0 + 3, axs[0].get_ylim()[1] * 0.8 if k >= 0 else 0, f"k={k * 100:g}%", fontsize=7)
    axs[1].step(mac[:, 0], mac[:, 1], where="post", color="#7c3aed", lw=1)
    axs[1].set_ylabel("UL MCS")
    axs[2].plot(mac[:, 0], mac[:, 3], color="#059669", lw=1)
    axs[2].set_ylabel("UL goodput (MAC)\n[Mbit/s]")
    axs[2].set_xlabel("orbit time [s]")
    axs[0].set_title("One LEO pass with the injected UL Doppler error stepped (decision M0)")
    for ax in axs:
        ax.grid(alpha=.3)
    fig.tight_layout()
    fig.savefig(a.out / "ksweep.png", dpi=130)
    (a.out / "ksweep.json").write_text(json.dumps(rows, indent=1))
    for r in rows:
        print(r)


if __name__ == "__main__":
    main()
