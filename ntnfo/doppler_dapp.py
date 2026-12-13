#!/usr/bin/env python3
"""dApp "Doppler Tracker": residual UL Doppler of a LEO UE from PUSCH DMRS, and its correction.

Inputs (E3):
  RF 2 (L1-KPM)  IQ of every UL slot in /dev/shm
  RF 3 (NTN-FO)  per-slot PUSCH allocation, DMRS mask, CRC, SNR and the correction applied
                 (patch B); without it (--alloc power) the PUSCH is found from the IQ
Output (E3):
  RF 3, control 1: correction table {rnti: Hz} with a TTL, 10 times per second (--mode closed)

Modes:
  observe  estimate only (works without patch B)
  closed   estimate and correct; the GUI switch (ControlServer) turns the correction on and off

The IQ that the dApp reads is already corrected by the gNB, so it measures what is left (f_post).
RF 3 tells which correction each slot got, so the dApp also knows the residual of the UE signal
(f_total = f_post + applied). Both correction laws work on f_total.
"""
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from . import asn
from . import config as C
from .dmrs import dmrs_symbols
from .e3base import E3App, base_args, run
from .estimator import WindowEstimator, constellation, detect_pusch_prbs, prb_power, slot_terms
from .events import EventLog
from .tracker import make_law

CONST_SYMS = (4, 9)           # data symbols farthest from their DMRS (DMRS 0/5/10)


@dataclass
class UeState:
    rnti: int
    est: WindowEstimator
    law: object
    applied: float = 0.0          # correction the gNB applied to the newest slot (RF 3)
    applied_seq: int = 0
    command: float = 0.0          # last correction sent
    last_seen: float = 0.0
    last_slot: int = 0
    crc_ok: int = 0
    crc_bad: int = 0
    mcs: int = -1
    snr_db: float = float("nan")
    sent: dict = field(default_factory=dict)        # seq -> measurement slot (loop delay)


class DopplerDApp(E3App):
    def __init__(self, a):
        super().__init__("DopplerTracker", link=a.link, transport=a.transport, encoding_method="asn1")
        self.a = a
        self.use_rf3 = a.alloc == "rf3" or a.mode == "closed"
        self.SUBSCRIPTIONS = {C.RF_KPM: ([1, 4, 5, 6], [])}
        if self.use_rf3:
            self.SUBSCRIPTIONS[C.RF_NTNFO] = ([1, 2, 3, 4], [1])
            self.ntnfo = asn.ntnfo()
        self.ev = EventLog(Path(a.run_dir) / "dapp.jsonl", "dapp")
        self.lock = threading.Lock()
        self.ues: dict[int, UeState] = {}
        self.iq_pending: dict = {}       # slot -> (ref, t)        (rf3 mode)
        self.alloc_pending: dict = {}    # slot -> (pusch list, t)  (rf3 mode)
        self.comp_on = a.mode == "closed" and not a.start_off
        self.seq = 0
        self.prb_acc = np.zeros(C.N_PRB)
        self.prb_n = 0
        self.const_due = 0.0
        self.stats = dict(slots=0, pusch=0, used=0, stale=0, unmatched=0)
        self.t_ctrl = self.t_prb = self.t_print = time.monotonic()
        self.cleared = True
        self.ctrl = None
        if a.ctrl_port:
            from dapp.control_server import ControlServer
            self.ctrl = ControlServer(a.ctrl_port)
            self.ctrl.register("state", lambda req: self.state())
            self.ctrl.register("comp", self._cmd_comp)
            self.ctrl.register("law", self._cmd_law)
            self.ctrl.register("window", self._cmd_window)
            self.ctrl.start()
        self.write_state()

    # ---- GUI commands ----
    def state(self) -> dict:
        return dict(ok=True, mode=self.a.mode, comp=self.comp_on, law=self.a.law, window=self.a.window,
                    gain=self.a.gain, rf3=self.use_rf3)

    def write_state(self):
        s = self.state()
        s.pop("ok")
        self.ev.write("state", **s)

    def _cmd_comp(self, req):
        if self.a.mode != "closed":
            return dict(ok=False, error="dApp runs in observe mode")
        self.comp_on = bool(req.get("on"))
        self.write_state()
        return self.state()

    def _cmd_law(self, req):
        name = req.get("value", "direct")
        with self.lock:
            self.a.law = name
            for ue in self.ues.values():
                ue.law = self._make_law()
        self.write_state()
        return self.state()

    def _cmd_window(self, req):
        w = int(req.get("slots", self.a.window))
        with self.lock:
            self.a.window = w
            for ue in self.ues.values():
                ue.est.set_window(w)
        self.write_state()
        return self.state()

    def _make_law(self):
        if self.a.law == "integrator":
            return make_law("integrator", gain=self.a.gain)
        if self.a.law == "direct":
            return make_law("direct")
        return make_law("ab", jump_hz=self.a.jump_hz)

    def _ue(self, rnti: int) -> UeState:
        ue = self.ues.get(rnti)
        if ue is None:
            ue = self.ues[rnti] = UeState(rnti, WindowEstimator(self.a.window, self.a.min_rho, self.a.jump_hz),
                                          self._make_law())
            self.ev.write("ue", rnti=rnti)
        return ue

    # ---- indications ----
    def _handle_indication(self, dapp_identifier, ran_function_id, data):
        try:
            if ran_function_id == C.RF_KPM:
                self._on_iq(self.decode_kpm(data))
            elif ran_function_id == C.RF_NTNFO and self.use_rf3:
                self._on_alloc(self.ntnfo.decode("NtnFo-Indication", bytes(data)))
        except Exception as e:      # noqa: BLE001 - never let one bad slot stop the stream
            self.decode_errors += 1
            if self.decode_errors < 5:
                print("indication error:", repr(e), flush=True)

    def _on_iq(self, msg):
        self.indications += 1
        self.stats["slots"] += 1
        if self.age_ms(msg["timestamp"]) > self.a.max_age_ms:
            self.stats["stale"] += 1
            return
        s = C.slot_index(msg["sfn"], msg["slot"])
        t = msg["timestamp"] / 1e9
        if not self.use_rf3:
            self._process_power(msg, s, t)
            return
        with self.lock:
            alloc = self.alloc_pending.pop(s, None)
            if alloc is None:
                self.iq_pending[s] = (msg, t)
                self._trim(self.iq_pending)
                return
        self._process_rf3(msg, s, t, alloc[0])

    def _on_alloc(self, ind):
        s = C.slot_index(ind["sfn"], ind["slot"])
        with self.lock:
            iq = self.iq_pending.pop(s, None)
            if iq is None:
                self.alloc_pending[s] = (ind["pusch"], time.monotonic())
                self._trim(self.alloc_pending)
                return
        self._process_rf3(iq[0], s, iq[1], ind["pusch"])

    @staticmethod
    def _trim(d: dict, keep: int = 64):
        while len(d) > keep:
            d.pop(next(iter(d)))

    def _process_power(self, msg, s, t):
        syms = dmrs_symbols(self.a.mask)
        want_const = time.monotonic() >= self.const_due
        Y = self.iq.read(msg["iqSamplesRef"], symbols=sorted(set(syms) | (set(CONST_SYMS) if want_const else set())))
        p = prb_power(Y, syms[0])
        self._prb(p)
        if p.max() <= self.a.thr:
            return
        rb = detect_pusch_prbs(Y, msg["slot"], syms, self.a.thr)
        if rb is None:
            return
        self.stats["pusch"] += 1
        terms = slot_terms(Y, msg["slot"], syms, rb[0], rb[1])
        with self.lock:
            ue = self._ue(0)
            ue.last_seen, ue.last_slot = time.monotonic(), s
            if ue.est.add(s, t, terms, 0.0):
                self.stats["used"] += 1
        if want_const:
            self._const(Y, msg["slot"], syms, rb, 0.0, ue)

    def _process_rf3(self, msg, s, t, pusch_list):
        for pu in pusch_list:
            self.stats["pusch"] += 1
            if pu["transformPrecoding"] != 1 or pu["dmrsConfigType"] != 0:
                continue                                   # only CP-OFDM, DMRS type 1
            syms = dmrs_symbols(pu["dmrsSymbPos"], pu["startSymbol"], pu["nrOfSymbols"])
            if len(syms) < 2:
                continue
            want_const = time.monotonic() >= self.const_due
            Y = self.iq.read(msg["iqSamplesRef"], symbols=sorted(set(syms) | (set(CONST_SYMS) if want_const else set())))
            self._prb(prb_power(Y, syms[0]))
            rb0 = pu["bwpStart"] + pu["rbStart"]
            terms = slot_terms(Y, msg["slot"], syms, rb0, pu["rbSize"], pu["dmrsScramblingId"], pu["scid"])
            applied = pu["appliedCorrMilliHz"] / 1000.0
            with self.lock:
                ue = self._ue(pu["rnti"])
                ue.last_seen, ue.last_slot = time.monotonic(), s
                ue.applied, ue.mcs, ue.snr_db = applied, pu["mcs"], pu["snrX10"] / 10.0
                if pu["crcStatus"] == 0:
                    ue.crc_ok += 1
                elif pu["crcStatus"] == 1:
                    ue.crc_bad += 1
                seq = pu["appliedSeq"]
                if seq and seq != ue.applied_seq:
                    ue.applied_seq = seq
                    meas = ue.sent.pop(seq, None)
                    if meas is not None:
                        self.ev.write("loop", rnti=ue.rnti, seq=seq, loop_slots=C.slot_diff(s, meas))
                if ue.est.add(s, t, terms, applied):
                    self.stats["used"] += 1
            if want_const:
                self._const(Y, msg["slot"], syms, (rb0, pu["rbSize"]), applied, ue)

    def _prb(self, p):
        with self.lock:
            self.prb_acc += p
            self.prb_n += 1

    def _const(self, Y, slot, syms, rb, applied, ue):
        e = ue.est.estimate()
        f_hat = e.f_post_hz if e else 0.0
        b, a = constellation(Y, slot, syms, rb[0], rb[1], CONST_SYMS, applied, f_hat, max_points=240)
        if b.size:
            self.const_due = time.monotonic() + 0.5
            self.ev.write("const", rnti=ue.rnti, before=np.round(np.c_[b.real, b.imag], 3),
                          after=np.round(np.c_[a.real, a.imag], 3))

    # ---- control loop ----
    def _control_loop(self):
        time.sleep(0.02)
        now = time.monotonic()
        self.renew_if_due()
        if now - self.t_ctrl >= self.a.period:
            self.t_ctrl = now
            self._step(now)
        if now - self.t_prb >= 0.2:
            self.t_prb = now
            with self.lock:
                if self.prb_n:
                    p = 10 * np.log10(self.prb_acc / self.prb_n + 1e-12)
                    self.ev.write("prb", p_db=np.round(p, 1))
                self.prb_acc[:] = 0
                self.prb_n = 0
        if now - self.t_print >= 1.0:
            self.t_print = now
            st = self.stats
            parts = [f"slots {st['slots']} pusch {st['pusch']} used {st['used']} stale {st['stale']}"]
            with self.lock:
                for ue in self.ues.values():
                    e = ue.est.estimate()
                    if e:
                        parts.append(f"rnti {ue.rnti:04x}: post {e.f_post_hz:7.2f} total {e.f_total_hz:7.2f} "
                                     f"corr {ue.command:7.2f} Hz rho {e.rho:.3f}")
            print(" | ".join(parts) + (" [ON]" if self.comp_on else ""), flush=True)
            self.stats = dict(slots=0, pusch=0, used=0, stale=0, unmatched=0)

    def _step(self, now):
        corrections = {}
        last = None
        with self.lock:
            for rnti, ue in list(self.ues.items()):
                if now - ue.last_seen > 5.0:            # UE gone (end of pass): forget it
                    del self.ues[rnti]
                    self.ev.write("ue_gone", rnti=rnti)
                    continue
                e = ue.est.estimate()
                if e is None or e.n_slots < self.a.min_slots:
                    continue
                if self.comp_on:
                    ue.command = ue.law.update(e.t_mid, e.f_post_hz, e.f_total_hz, ue.applied)
                    corrections[rnti] = ue.command
                    last = e.s_last
                else:
                    ue.command = 0.0
                n = ue.crc_ok + ue.crc_bad
                self.ev.write("est", rnti=rnti, sfn=e.s_last // 10, slot=e.s_last % 10,
                              e_hz=round(e.f_post_hz, 3), total_hz=round(e.f_total_hz, 3),
                              applied_hz=round(ue.applied, 3), corr_hz=round(ue.command, 3),
                              rho=round(e.rho, 4), n_slots=e.n_slots, t_mid=round(e.t_mid, 4),
                              t_first=round(e.t_first, 4), t_last=round(e.t_last, 4), jumps=ue.est.jumps,
                              mcs=ue.mcs, snr_db=ue.snr_db, bler=round(ue.crc_bad / n, 4) if n else None)
                ue.crc_ok = ue.crc_bad = 0
        if self.a.mode != "closed":
            return
        if corrections:
            self.seq += 1
            payload = asn.encode_set_correction(self.seq, last // 10, last % 10, self.a.ttl_ms, corrections)
            self.e3_interface.schedule_control(dappId=self.dapp_id, ranFunctionId=C.RF_NTNFO, controlId=1,
                                               actionData=payload)
            with self.lock:
                for rnti in corrections:
                    self.ues[rnti].sent[self.seq] = last
                    if len(self.ues[rnti].sent) > 50:
                        self.ues[rnti].sent.pop(next(iter(self.ues[rnti].sent)))
            self.ev.write("ctrl", seq=self.seq, corr=corrections, meas_slot=last)
            self.cleared = False
        elif not self.comp_on and not self.cleared:
            self.clear()

    def clear(self):
        """Empty table: the gNB stops correcting right away (otherwise only after the TTL)."""
        self.seq += 1
        payload = asn.encode_set_correction(self.seq, 0, 0, 1, {})
        self.e3_interface.schedule_control(dappId=self.dapp_id, ranFunctionId=C.RF_NTNFO, controlId=1,
                                           actionData=payload)
        self.ev.write("ctrl", seq=self.seq, corr={}, meas_slot=None)
        self.cleared = True

    def _stop(self):
        if self.a.mode == "closed" and not self.cleared:
            try:
                self.clear()
                time.sleep(0.3)
            except Exception:  # noqa: BLE001
                pass
        if self.ctrl:
            self.ctrl.stop()
        self.ev.close()
        super()._stop()

    def stop(self):
        # clear the gNB table before the release message of DApp.stop()
        if self.a.mode == "closed" and not self.cleared:
            try:
                self.clear()
                time.sleep(0.3)
            except Exception:  # noqa: BLE001
                pass
        super().stop()


def main():
    p = base_args("dApp Doppler Tracker")
    p.add_argument("--run-dir", required=True)
    p.add_argument("--mode", choices=("observe", "closed"), default="observe")
    p.add_argument("--alloc", choices=("power", "rf3"), default="power")
    p.add_argument("--law", choices=("direct", "ab", "integrator"), default="direct")
    p.add_argument("--jump-hz", type=float, default=40.0, help="window restart on a residual step (0 = off)")
    p.add_argument("--gain", type=float, default=0.3, help="integrator gain")
    p.add_argument("--window", type=int, default=100, help="slots in the estimation window")
    p.add_argument("--min-slots", type=int, default=20)
    p.add_argument("--min-rho", type=float, default=0.5)
    p.add_argument("--period", type=float, default=0.1, help="seconds between estimates/controls")
    p.add_argument("--ttl-ms", type=int, default=2000)
    p.add_argument("--thr", type=float, default=1e-3, help="PRB power threshold (power mode)")
    p.add_argument("--mask", type=lambda x: int(x, 0), default=C.DEFAULT_DMRS_MASK)
    p.add_argument("--max-age-ms", type=float, default=16.0)
    p.add_argument("--ctrl-port", type=int, default=5590, help="ZMQ REP port for the GUI (0 = off)")
    p.add_argument("--start-off", action="store_true", help="closed mode: start with correction off")
    a = p.parse_args()
    run(DopplerDApp(a))


if __name__ == "__main__":
    main()
