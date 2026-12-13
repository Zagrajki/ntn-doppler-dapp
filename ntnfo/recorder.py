#!/usr/bin/env python3
"""IQ recorder for step 0: every --every seconds saves --slots consecutive slots with UL signal.

Each snapshot is an .npz file: iq complex64 [n][14][300], sfn, slot, t (CLOCK_MONOTONIC of the
indication), age_ms. It also prints a live estimate of the residual once per second, with the
PUSCH allocation found from the IQ (power + DMRS coherence), DMRS mask 0x421 by default.
"""
import queue
import threading
import time
from pathlib import Path

import numpy as np

from . import config as C
from .dmrs import dmrs_symbols
from .e3base import E3App, base_args, run
from .estimator import WindowEstimator, detect_pusch_prbs, prb_power, slot_terms


class Recorder(E3App):
    def __init__(self, out: Path, every: float, n_slots: int, thr: float, mask: int, **kw):
        super().__init__("NtnFoRecorder", **kw)
        self.out = out
        self.out.mkdir(parents=True, exist_ok=True)
        self.every, self.n_slots, self.thr = every, n_slots, thr
        self.syms = dmrs_symbols(mask)
        self.buf: list = []
        self.next_snap = time.monotonic() + 2.0
        self.saveq: queue.Queue = queue.Queue()
        self.saver = threading.Thread(target=self._saver, daemon=True)
        self.saver.start()
        self.est = WindowEstimator(window=200)
        self.sec = dict(slots=0, busy=0, used=0, age=0.0)
        self.printed = time.monotonic()
        self.snaps = 0

    def _saver(self):
        while True:
            item = self.saveq.get()
            if item is None:
                return
            name, arrays = item
            np.savez(self.out / name, **arrays)

    def _handle_indication(self, dapp_identifier, ran_function_id, data):
        if ran_function_id != C.RF_KPM:
            return
        try:
            msg = self.decode_kpm(data)
        except Exception:
            self.decode_errors += 1
            return
        self.indications += 1
        age = self.age_ms(msg["timestamp"])
        if age > 16:                      # IQ ring holds 32 slots: too old to trust
            self.stale += 1
            return
        sfn, slot = msg["sfn"], msg["slot"]
        Y = self.iq.read(msg["iqSamplesRef"])
        busy = prb_power(Y, self.syms[0]).max() > self.thr
        self.sec["slots"] += 1
        self.sec["busy"] += busy
        self.sec["age"] = max(self.sec["age"], age)
        if busy:
            rb = detect_pusch_prbs(Y, slot, self.syms, self.thr)
            if rb is not None:
                terms = slot_terms(Y, slot, self.syms, rb[0], rb[1])
                if self.est.add(C.slot_index(sfn, slot), msg["timestamp"] / 1e9, terms):
                    self.sec["used"] += 1
            if time.monotonic() >= self.next_snap:
                self.buf.append((np.stack([Y[l] for l in range(14)]), sfn, slot, msg["timestamp"], age))
                if len(self.buf) >= self.n_slots:
                    iq, sfns, slots, ts, ages = zip(*self.buf)
                    name = f"snap_{time.strftime('%H%M%S')}_{self.snaps:04d}.npz"
                    self.saveq.put((name, dict(iq=np.stack(iq), sfn=np.array(sfns), slot=np.array(slots),
                                               t=np.array(ts) / 1e9, age_ms=np.array(ages))))
                    self.snaps += 1
                    self.buf = []
                    self.next_snap = time.monotonic() + self.every

    def _control_loop(self):
        time.sleep(0.2)
        self.renew_if_due()
        if time.monotonic() - self.printed >= 1.0:
            e = self.est.estimate()
            f = f"{e.f_post_hz:8.2f} Hz (rho {e.rho:.3f}, n {e.n_slots})" if e else "   -"
            s = self.sec
            print(f"slots {s['slots']:4d} busy {s['busy']:4d} used {s['used']:4d} "
                  f"max age {s['age']:.2f} ms | residual {f} | snaps {self.snaps}", flush=True)
            self.sec = dict(slots=0, busy=0, used=0, age=0.0)
            self.printed = time.monotonic()

    def _stop(self):
        self.saveq.put(None)
        self.saver.join(timeout=5)
        super()._stop()


def main():
    p = base_args("IQ recorder (step 0)")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--every", type=float, default=10.0, help="seconds between snapshots")
    p.add_argument("--slots", type=int, default=100, help="slots per snapshot")
    p.add_argument("--thr", type=float, default=1e-3, help="PRB power threshold")
    p.add_argument("--mask", type=lambda x: int(x, 0), default=C.DEFAULT_DMRS_MASK)
    a = p.parse_args()
    run(Recorder(a.out, a.every, a.slots, a.thr, a.mask,
                 link=a.link, transport=a.transport, encoding_method="asn1"))


if __name__ == "__main__":
    main()
