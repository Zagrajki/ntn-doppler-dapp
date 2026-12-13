#!/usr/bin/env python3
"""Doppler Tracker GUI: experiment panel of the dApp, live or from a recording.

  live:    python -m ntnfo.gui.app --live runs/exp            (follows the newest pass in runs/exp)
           python -m ntnfo.gui.app --live runs/exp/C_k0.01_n10_p1
  replay:  python -m ntnfo.gui.app --replay runs/exp/C_k0.01_n10_p1 --speed 4

Data: dapp.jsonl (dApp) and collector.jsonl (gNB log, iperf3) of one pass. The x axis is the
orbit time of the satellite: -386 s at rise, 0 at zenith, +386 s at set.
"""
import argparse
import json
import math
import threading
import time
from collections import deque
from pathlib import Path

import numpy as np
from nicegui import app, ui

from .. import orbit
from ..events import Tail, load
from . import theme as T

WINDOW_S = 120.0


class Model:
    """Everything the page shows, filled from events in time order."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.orbit = []          # (x, fd_khz, elev)
        self.truth = []          # (x, err_hz): injected part only, from the gNB log
        self.inj = None          # (k, cfo) currently injected
        self.inj_hist = []       # (t, k, cfo) at every change
        self.est = deque(maxlen=20000)   # (x, total, post, applied, corr, rho, mcs, snr, bler)
        self.mac = []            # (x, mcs, bler, snr, goodput)
        self.iperf = []          # (x, mbps)
        self.loop = deque(maxlen=50)
        self.prb = deque(maxlen=600)     # (x, [p_db])
        self.const = None
        self.state = {}
        self.run = {}
        self.offset = None
        self.t_first = None
        self.t_last = 0.0
        self.version = 0

    def x(self, t: float) -> float:
        if self.offset is not None:
            return t + self.offset
        return t - (self.t_first or t)

    def ingest(self, ev: dict):
        t = ev.get("t", 0.0)
        if self.t_first is None:
            self.t_first = t
        self.t_last = max(self.t_last, t)
        typ = ev.get("type")
        if typ == "orbit":
            if ev.get("t_orbit") is not None:
                self.offset = ev["t_orbit"] - t
            self.orbit.append((t, ev["fd_ul_hz"] / 1000.0, ev.get("elev_deg")))
        elif typ == "inj":
            self.inj = (ev["k"], ev["cfo_hz"])
            if not self.inj_hist or self.inj_hist[-1][1:] != self.inj:
                self.inj_hist.append((t, ev["k"], ev["cfo_hz"]))
            self.truth.append((t, ev["err_hz"]))
        elif typ == "est":
            tm = ev.get("t_mid", t)
            self.est.append((tm, ev["total_hz"], ev["e_hz"], ev.get("applied_hz", 0.0),
                             ev.get("corr_hz", 0.0), ev.get("rho"), ev.get("mcs"), ev.get("snr_db"), ev.get("bler")))
        elif typ == "mac_ul":
            self.mac.append((t, ev["mcs"], ev["bler"], ev["snr_db"], ev["goodput_mbps"]))
        elif typ in ("rx", "iperf"):
            self.iperf.append((t, ev["mbps"]))
        elif typ == "loop":
            self.loop.append(ev["loop_slots"])
        elif typ == "prb":
            self.prb.append((t, ev["p_db"]))
        elif typ == "const":
            self.const = ev
        elif typ == "state":
            self.state = {k: v for k, v in ev.items() if k not in ("t", "src", "type")}
        elif typ == "run":
            self.run = ev
        self.version += 1

    # ---- derived values ----
    def inj_at(self, t: float):
        """(k, cfo) in effect at monotonic time t (the gNB logs it once per second)."""
        kc = None
        for th, k, c in self.inj_hist:
            if th - 1.0 > t:
                break
            kc = (k, c)
        return kc or (self.inj_hist[0][1:] if self.inj_hist else None)

    def truth_at(self, x: float) -> float | None:
        """True residual at orbit time x: injected k*f_D + cfo plus the +-58.6 Hz quantisation
        sawtooth of the UE pre-compensation (ntnfo.orbit)."""
        if self.offset is None or not self.inj_hist:
            return None
        k, c = self.inj_at(x - self.offset)
        return float(orbit.true_residual(x + orbit.TRUTH_DT, k, c))

    def error_rms(self, seconds: float = 10.0) -> float | None:
        if not self.est:
            return None
        t_end = self.est[-1][0]
        errs = []
        for e in reversed(self.est):
            if e[0] < t_end - seconds:
                break
            tr = self.truth_at(self.x(e[0]))
            if tr is not None:
                errs.append(e[1] - tr)
        return float(np.sqrt(np.mean(np.square(errs)))) if errs else None


class Source:
    """Feeds the model: live tail of a run directory (or the newest one), or a replay."""

    def __init__(self, model: Model, live: Path | None, replay: Path | None, speed: float):
        self.m = model
        self.live, self.replay, self.speed = live, replay, speed
        self.run_dir = None
        self.tails = []
        self.events = []
        self.i = 0
        self.t0_wall = self.t0_ev = None
        self.playing = True
        self.lock = threading.Lock()
        if replay:
            self._load(replay)

    def _load(self, run_dir: Path):
        evs = []
        for name in ("collector.jsonl", "dapp.jsonl"):
            for p in (run_dir / name, run_dir / (name + ".gz")):
                if p.exists():
                    evs += load(p)
                    break
        evs.sort(key=lambda e: e.get("t", 0.0))
        self.events = evs
        self.run_dir = run_dir
        self.i = 0
        self.t0_wall, self.t0_ev = time.monotonic(), (evs[0]["t"] if evs else 0.0)

    def _pick_live_dir(self) -> Path | None:
        if (self.live / "collector.jsonl").exists() or (self.live / "dapp.jsonl").exists():
            return self.live
        dirs = [d for d in self.live.glob("*/") if (d / "collector.jsonl").exists()]
        return max(dirs, key=lambda d: (d / "collector.jsonl").stat().st_mtime) if dirs else None

    def poll(self):
        with self.lock:
            if self.replay:
                if not self.playing:
                    self.t0_wall = time.monotonic() - (self.vclock - self.t0_ev) / self.speed
                    return
                vnow = self.vclock
                while self.i < len(self.events) and self.events[self.i].get("t", 0.0) <= vnow:
                    self.m.ingest(self.events[self.i])
                    self.i += 1
                return
            d = self._pick_live_dir()
            if d is None:
                return
            if d != self.run_dir:
                self.run_dir = d
                self.m.reset()
                self.tails = [Tail(d / "collector.jsonl"), Tail(d / "dapp.jsonl")]
            new = []
            for tl in self.tails:
                new += tl.read_new()
            for ev in sorted(new, key=lambda e: e.get("t", 0.0)):
                self.m.ingest(ev)

    @property
    def vclock(self) -> float:
        return self.t0_ev + (time.monotonic() - self.t0_wall) * self.speed

    def seek_start(self):
        with self.lock:
            self.m.reset()
            self._load(self.run_dir)


class DappControl:
    """ZMQ REQ client of the dApp ControlServer (live mode only)."""

    def __init__(self, port: int):
        self.port = port

    def send(self, req: dict) -> dict:
        try:
            import zmq
            ctx = zmq.Context.instance()
            s = ctx.socket(zmq.REQ)
            s.setsockopt(zmq.LINGER, 0)
            s.setsockopt(zmq.RCVTIMEO, 1500)
            s.connect(f"tcp://127.0.0.1:{self.port}")
            s.send_string(json.dumps(req))
            rep = json.loads(s.recv_string())
            s.close(0)
            return rep
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "error": str(e)}


def fmt(v, unit="", nd=1):
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return "–"
    return f"{v:.{nd}f}{unit}"


def build_page(model: Model, src: Source, ctl: DappControl | None, replay: bool):
    ui.add_head_html(f"<style>{T.CSS}</style>")
    ui.query("body").style(f"background:{T.BG}")
    tiles = {}

    with ui.row().classes("w-full items-center justify-between q-px-md q-pt-sm"):
        with ui.row().classes("items-center gap-3"):
            ui.label("Doppler Tracker").style("font-size:20px;font-weight:700")
            ui.label("O-RAN dApp · 5G NTN LEO · residual UL Doppler").style(f"color:{T.MUTED}")
            badge = ui.label("REPLAY" if replay else "LIVE").classes("badge-rec" if replay else "badge-live")
        with ui.row().classes("items-center gap-4"):
            run_lbl = ui.label("").style(f"color:{T.MUTED}")
            if ctl:
                sw = ui.switch("Compensation", on_change=lambda e: ctl.send({"cmd": "comp", "on": e.value}))
                law = ui.toggle({"direct": "direct", "ab": "α-β", "integrator": "integrator"}, value="direct",
                                on_change=lambda e: ctl.send({"cmd": "law", "value": e.value}))
            else:
                sw = law = None
            if replay:
                ui.button("⏯", on_click=lambda: setattr(src, "playing", not src.playing)).props("flat dense")
                ui.button("⏮", on_click=src.seek_start).props("flat dense")

    with ui.row().classes("w-full q-px-md gap-3"):
        for key, label in (("mcs", "UL MCS"), ("thr", "UL throughput"), ("corr", "Correction"),
                           ("post", "Residual after corr."), ("err", "Estimator error (RMS 10 s)"),
                           ("loop", "Loop delay"), ("bler", "UL BLER"), ("elev", "Elevation")):
            with ui.column().classes("tile gap-0"):
                tiles[key] = ui.label("–").classes("tile-v")
                ui.label(label).classes("tile-l")

    def chart(opts, h="260px"):
        return ui.echart(opts).classes("w-full").style(f"height:{h}")

    with ui.row().classes("w-full q-px-md gap-3 no-wrap"):
        with ui.column().classes("panel col q-pa-xs"):
            ch_pass = chart(T.base("Satellite pass · UL Doppler [kHz], elevation [°]",
                                   xAxis=T.axis("orbit time [s]", nameLocation="end", nameGap=6, type="value", min=-390, max=390),
                                   yAxis=[T.axis("", type="value"), T.axis("", type="value", min=0, max=90, splitLine={"show": False})],
                                   series=[{"name": "UL Doppler", "type": "line", "showSymbol": False, "data": [],
                                            "lineStyle": {"color": T.C_DOPPLER, "width": 2}, "itemStyle": {"color": T.C_DOPPLER},
                                            "markLine": {"symbol": "none", "data": [], "label": {"show": False}, "lineStyle": {"color": T.MUTED}}},
                                           {"name": "elevation", "type": "line", "yAxisIndex": 1, "showSymbol": False, "data": [],
                                            "lineStyle": {"color": T.C_ELEV, "type": "dashed"}, "itemStyle": {"color": T.C_ELEV}}]))
        with ui.column().classes("panel col q-pa-xs"):
            ch_res = chart(T.base("Residual UL frequency offset [Hz] · last 120 s",
                                  xAxis=T.axis("orbit time [s]", nameLocation="end", nameGap=6, type="value", scale=True),
                                  yAxis=T.axis("", type="value", scale=True),
                                  series=[{"name": "true (injected)", "type": "line", "showSymbol": False, "data": [],
                                           "lineStyle": {"color": T.C_TRUTH, "width": 2}, "itemStyle": {"color": T.C_TRUTH}},
                                          {"name": "measured by dApp", "type": "scatter", "symbolSize": 4, "data": [],
                                           "itemStyle": {"color": T.C_MEAS}},
                                          {"name": "correction in gNB", "type": "line", "step": "end", "showSymbol": False,
                                           "data": [], "lineStyle": {"color": T.C_CORR}, "itemStyle": {"color": T.C_CORR}},
                                          {"name": "left after correction", "type": "line", "showSymbol": False, "data": [],
                                           "lineStyle": {"color": T.C_POST, "width": 1}, "itemStyle": {"color": T.C_POST}}]))

    with ui.row().classes("w-full q-px-md gap-3 no-wrap"):
        with ui.column().classes("panel col-6 q-pa-xs"):
            ch_link = chart(T.base("Uplink over the pass · MCS, throughput [Mbit/s]",
                                   xAxis=T.axis("orbit time [s]", nameLocation="end", nameGap=6, type="value", min=-390, max=390),
                                   yAxis=[T.axis("", type="value", min=0, max=10), T.axis("", type="value", min=0, splitLine={"show": False})],
                                   series=[{"name": "UL MCS", "type": "line", "step": "end", "showSymbol": False, "data": [],
                                            "lineStyle": {"color": T.C_MCS}, "itemStyle": {"color": T.C_MCS}},
                                           {"name": "UL throughput (delivered)", "type": "line", "yAxisIndex": 1, "showSymbol": False,
                                            "data": [], "lineStyle": {"color": T.C_THR}, "itemStyle": {"color": T.C_THR}}]))
        with ui.column().classes("panel col q-pa-xs"):
            cax = dict(type="value", min=-2, max=2, splitLine={"lineStyle": {"color": T.GRID}}, axisLabel={"show": False},
                       axisLine={"lineStyle": {"color": T.BORDER}})
            ch_const = chart(T.base("PUSCH constellation · symbols 4 and 9",
                                    grid=[{"left": "6%", "width": "40%", "top": 36, "bottom": 40},
                                          {"left": "54%", "width": "40%", "top": 36, "bottom": 40}],
                                    xAxis=[dict(cax, gridIndex=0), dict(cax, gridIndex=1)],
                                    yAxis=[dict(cax, gridIndex=0), dict(cax, gridIndex=1)],
                                    tooltip={"show": False},
                                    series=[{"name": "before correction", "type": "scatter", "xAxisIndex": 0, "yAxisIndex": 0,
                                             "symbolSize": 3, "data": [], "itemStyle": {"color": T.C_BEFORE}},
                                            {"name": "after correction", "type": "scatter", "xAxisIndex": 1, "yAxisIndex": 1,
                                             "symbolSize": 3, "data": [], "itemStyle": {"color": T.C_AFTER}}]))
        with ui.column().classes("panel col q-pa-xs"):
            ch_wf = chart(T.base("UL power per PRB (last 60 s)",
                                 grid={"left": 40, "right": 60, "top": 34, "bottom": 30},
                                 xAxis=T.axis("PRB", type="category", data=list(range(25))),
                                 yAxis=T.axis("", type="category", data=[], axisLabel={"show": False}),
                                 visualMap={"min": -25, "max": -5, "calculable": False, "orient": "vertical", "right": 4,
                                            "top": 40, "itemHeight": 120, "textStyle": {"color": T.MUTED},
                                            "inRange": {"color": ["#0b1220", "#1e3a8a", "#0ea5e9", "#facc15", "#f97316"]}},
                                 tooltip={"show": False},
                                 series=[{"type": "heatmap", "data": [], "progressive": 0}]))

    def refresh():
        src.poll()
        m = model
        run_lbl.set_text(f"case {m.run.get('case', '?')} · k = {m.run.get('k', 0):g} · noise {m.run.get('noise_db', '')} dB"
                         if m.run else (str(src.run_dir.name) if src.run_dir else "waiting for data"))
        if sw is not None and m.state:
            sw.set_value(bool(m.state.get("comp")))
            law.set_value(m.state.get("law", "direct"))
        if m.offset is None:
            return                                   # no orbit time yet: nothing to place on the x axis
        X = m.x
        x_now = X(m.t_last)
        # tiles
        last = m.est[-1] if m.est else None
        tiles["mcs"].set_text(fmt(m.mac[-1][1] if m.mac else None, "", 0))
        thr = [v for t, v in m.iperf if X(t) > x_now - 5]
        tiles["thr"].set_text(fmt(np.mean(thr) if thr else None, " Mbit/s", 2))
        tiles["corr"].set_text(fmt(last[3] if last else None, " Hz"))
        tiles["post"].set_text(fmt(last[2] if last else None, " Hz"))
        tiles["err"].set_text(fmt(m.error_rms(), " Hz", 2))
        tiles["loop"].set_text(fmt(float(np.median(m.loop)) if m.loop else None, " slots", 0))
        tiles["bler"].set_text(fmt(m.mac[-1][2] * 100 if m.mac else None, " %", 1))
        tiles["elev"].set_text(fmt(m.orbit[-1][2] if m.orbit and m.orbit[-1][2] is not None else None, "°", 0))
        # pass chart (1 point per second)
        ch_pass.options["series"][0]["data"] = [[round(X(t), 1), round(f, 3)] for t, f, _ in m.orbit]
        ch_pass.options["series"][1]["data"] = [[round(X(t), 1), round(e, 1)] for t, _, e in m.orbit if e is not None]
        ch_pass.options["series"][0]["markLine"]["data"] = [{"xAxis": round(x_now, 1)}]
        ch_pass.update()
        # residual chart: last WINDOW_S seconds
        x0 = x_now - WINDOW_S
        if m.inj_hist:
            xs = np.arange(max(x0, -386.0), x_now, 0.05)
            kc = np.array([m.inj_at(x - m.offset) for x in xs])
            ys = orbit.true_residual(xs + orbit.TRUTH_DT, kc[:, 0], kc[:, 1])
            ch_res.options["series"][0]["data"] = [[round(float(a), 2), round(float(b), 2)] for a, b in zip(xs, ys)]
        est = [e for e in m.est if X(e[0]) >= x0]
        ch_res.options["series"][1]["data"] = [[round(X(e[0]), 2), round(e[1], 2)] for e in est[::2]]
        ch_res.options["series"][2]["data"] = [[round(X(e[0]), 2), round(e[3], 2)] for e in est[::2]]
        ch_res.options["series"][3]["data"] = [[round(X(e[0]), 2), round(e[2], 2)] for e in est[::2]]
        ch_res.options["xAxis"]["min"], ch_res.options["xAxis"]["max"] = round(x0, 1), round(x_now, 1)
        ch_res.update()
        # link chart
        ch_link.options["series"][0]["data"] = [[round(X(t), 1), mcs] for t, mcs, *_ in m.mac if X(t) > -390]
        ch_link.options["series"][1]["data"] = [[round(X(t), 1), round(v, 3)] for t, v in m.iperf if X(t) > -390]
        ch_link.update()
        # constellation
        if m.const:
            ch_const.options["series"][0]["data"] = m.const["before"]
            ch_const.options["series"][1]["data"] = m.const["after"]
            ch_const.update()
        # waterfall
        rows = [p for p in m.prb if X(p[0]) >= x_now - 60][-150:]
        ch_wf.options["yAxis"]["data"] = list(range(len(rows)))
        ch_wf.options["series"][0]["data"] = [[k, i, v] for i, (_, ps) in enumerate(rows) for k, v in enumerate(ps)]
        ch_wf.update()

    ui.timer(0.5, refresh)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--live", type=Path, help="run directory, or a directory of runs (follows the newest)")
    g.add_argument("--replay", type=Path, help="run directory to play back")
    p.add_argument("--speed", type=float, default=1.0)
    p.add_argument("--port", type=int, default=8080)
    p.add_argument("--host", default="127.0.0.1", help="0.0.0.0 to show the panel to other computers")
    p.add_argument("--ctrl-port", type=int, default=5590, help="dApp ControlServer (live), 0 = no controls")
    a = p.parse_args()
    model = Model()
    src = Source(model, a.live, a.replay, a.speed)
    ctl = DappControl(a.ctrl_port) if (a.live and a.ctrl_port) else None

    @ui.page("/")
    def index():
        build_page(model, src, ctl, replay=bool(a.replay))

    ui.run(title="Doppler Tracker", host=a.host, port=a.port, dark=True, reload=False, show=False, favicon="🛰️")


if __name__ in {"__main__", "__mp_main__"}:
    main()
