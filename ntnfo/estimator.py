"""Residual UL frequency offset from PUSCH DMRS.

For every DMRS symbol l of a PUSCH:   h_l(m) = Y_l(2m) * conj(r_l(m))   (least-squares channel)
For consecutive DMRS symbols a < b:   z_ab = sum_m conj(h_a(m)) * h_b(m)
A frequency offset df rotates symbol l by 2*pi*df*t(l), so  arg(z_ab) = 2*pi*df*(t(b) - t(a)).
With DMRS in symbols 0, 5, 10 the spacing is 0.357 ms: unambiguous range +-1.4 kHz.
The timing offset adds the same phase slope to every symbol and cancels in z_ab.

The coherence |z_ab| / sqrt(E_a * E_b) is ~0.99 for a PUSCH with the right DMRS sequence and
positions and ~0 otherwise, so it validates the assumptions slot by slot.
"""
from collections import deque
from dataclasses import dataclass
from typing import Mapping

import numpy as np

from . import config as C
from .dmrs import dmrs_symbols, pusch_dmrs
from .timing import T_SYM

TWO_PI = 2 * np.pi


@dataclass
class SlotTerms:
    """Per-slot sums used by the window estimator."""
    pairs: tuple                # ((a, b), ...) consecutive DMRS symbol pairs
    z: np.ndarray               # complex, sum conj(h_a) h_b per pair
    dt: np.ndarray              # seconds between the symbols of each pair
    norm: np.ndarray            # sqrt(E_a * E_b) per pair
    n_re: int                   # DMRS REs per symbol

    @property
    def rho(self) -> float:
        """Coherence of the slot (0..1)."""
        den = float(self.norm.sum())
        return float(abs(self.z.sum()) / den) if den > 0 else 0.0

    def freq(self) -> float:
        """Single-slot estimate in Hz (noisy; the window estimate is what the dApp uses)."""
        w = np.abs(self.z)
        if w.sum() <= 0:
            return 0.0
        return float(np.sum(w * np.angle(self.z) / (TWO_PI * self.dt)) / w.sum())


def channel_at_dmrs(Y: Mapping[int, np.ndarray], slot: int, syms, rb0: int, nrb: int,
                    n_id: int = C.PHY_CELL_ID, n_scid: int = 0, n_prb_grid: int = C.N_PRB) -> dict:
    """h_l(m) on the DMRS REs of PRBs rb0 .. rb0+nrb-1 (Y[l] = 300 complex subcarriers)."""
    m = np.arange(6 * rb0, 6 * (rb0 + nrb))
    return {l: Y[l][2 * m] * np.conj(pusch_dmrs(slot, l, n_id, n_scid, n_prb_grid)[m]) for l in syms}


def slot_terms(Y: Mapping[int, np.ndarray], slot: int, syms, rb0: int, nrb: int,
               n_id: int = C.PHY_CELL_ID, n_scid: int = 0) -> SlotTerms:
    syms = list(syms)
    h = channel_at_dmrs(Y, slot, syms, rb0, nrb, n_id, n_scid)
    pairs = tuple(zip(syms[:-1], syms[1:]))
    energy = {l: float(np.vdot(h[l], h[l]).real) for l in syms}
    z = np.array([np.vdot(h[a], h[b]) for a, b in pairs], dtype=np.complex128)
    dt = np.array([T_SYM[b] - T_SYM[a] for a, b in pairs])
    norm = np.array([np.sqrt(energy[a] * energy[b]) for a, b in pairs])
    return SlotTerms(pairs, z, dt, norm, 6 * nrb)


@dataclass
class Estimate:
    f_post_hz: float        # residual still in the IQ (after the gNB correction)
    f_total_hz: float       # f_post + correction applied by the gNB = residual of the UE signal
    n_slots: int
    rho: float              # mean coherence of the slots used
    s_last: int             # absolute slot number of the newest slot in the window
    t_mid: float            # monotonic time of the middle of the window
    t_first: float = 0.0    # monotonic times of the oldest and newest slot
    t_last: float = 0.0


class WindowEstimator:
    """Coherent sum of the per-slot terms over the last `window` slots.

    Jump detection: the UE pre-compensation is quantised in 117 Hz steps, so the residual jumps.
    When the last `jump_n` slots all differ from the window estimate by more than `jump_hz`,
    the older slots are dropped and the window restarts from the new level.
    """

    def __init__(self, window: int = 100, min_rho: float = 0.5, jump_hz: float = 0.0, jump_n: int = 4):
        self.window = window
        self.min_rho = min_rho
        self.jump_hz = jump_hz
        self.jump_n = jump_n
        self._q: deque = deque(maxlen=window)
        self.rejected = 0
        self.jumps = 0
        self._est_total = None
        self._streak = 0

    def set_window(self, window: int) -> None:
        self.window = max(1, int(window))
        self._q = deque(list(self._q)[-self.window:], maxlen=self.window)

    def clear(self) -> None:
        self._q.clear()

    def __len__(self) -> int:
        return len(self._q)

    def add(self, s_abs: int, t: float, terms: SlotTerms, applied_hz: float = 0.0) -> bool:
        if terms.rho < self.min_rho or len(terms.z) == 0:
            self.rejected += 1
            return False
        if self.jump_hz > 0 and len(self._q) >= 2 * self.jump_n:
            if self._est_total is None or len(self._q) % 8 == 0:
                e = self.estimate()
                self._est_total = e.f_total_hz if e else None
            f_slot = terms.freq() + applied_hz
            if self._est_total is not None and abs(f_slot - self._est_total) > self.jump_hz:
                self._streak += 1
                if self._streak >= self.jump_n:
                    keep = list(self._q)[-(self.jump_n - 1):] if self.jump_n > 1 else []
                    self._q.clear()
                    self._q.extend(keep)
                    self._streak = 0
                    self._est_total = None
                    self.jumps += 1
            else:
                self._streak = 0
        self._q.append((s_abs, t, terms, applied_hz))
        return True

    def estimate(self) -> Estimate | None:
        if not self._q:
            return None
        acc_post: dict = {}
        acc_total: dict = {}
        rhos = []
        for _, _, terms, applied in self._q:
            rhos.append(terms.rho)
            for z, dt in zip(terms.z, terms.dt):
                key = round(dt * 1e7)               # pairs with the same spacing (0.1 us)
                acc_post[key] = acc_post.get(key, 0j) + z
                # undo the gNB correction inside the pair: the UE signal had applied_hz more
                acc_total[key] = acc_total.get(key, 0j) + z * np.exp(1j * TWO_PI * applied * dt)
        f_post = _combine(acc_post)
        f_total = _combine(acc_total)
        ts = [q[1] for q in self._q]
        return Estimate(f_post, f_total, len(self._q), float(np.mean(rhos)), self._q[-1][0],
                        0.5 * (ts[0] + ts[-1]), ts[0], ts[-1])


def _combine(acc: dict) -> float:
    num = den = 0.0
    for key, z in acc.items():
        dt = key / 1e7
        w = abs(z)
        num += w * np.angle(z) / (TWO_PI * dt)
        den += w
    return float(num / den) if den > 0 else 0.0


def prb_power(Y: Mapping[int, np.ndarray], l: int, n_prb: int = C.N_PRB) -> np.ndarray:
    """Mean power per PRB in symbol l."""
    return (np.abs(Y[l][:12 * n_prb]) ** 2).reshape(n_prb, 12).mean(axis=1)


def detect_pusch_prbs(Y: Mapping[int, np.ndarray], slot: int, syms, thr: float, min_rho: float = 0.7,
                      n_id: int = C.PHY_CELL_ID, n_prb: int = C.N_PRB) -> tuple[int, int] | None:
    """Longest run of PRBs with power above thr in the first DMRS symbol and a coherent DMRS.

    Used when the allocation is not known (no RAN function 3). Returns (rb0, nrb) or None.
    """
    syms = list(syms)
    if len(syms) < 2:
        return None
    a, b = syms[0], syms[1]
    p = prb_power(Y, a, n_prb)
    h = channel_at_dmrs(Y, slot, (a, b), 0, n_prb, n_id)
    ha = h[a].reshape(n_prb, 6)
    hb = h[b].reshape(n_prb, 6)
    num = np.abs(np.sum(np.conj(ha) * hb, axis=1))
    den = np.sqrt(np.sum(np.abs(ha) ** 2, axis=1) * np.sum(np.abs(hb) ** 2, axis=1)) + 1e-30
    good = (p > thr) & (num / den > min_rho)
    best, run_start, best_len = None, None, 0
    for i in range(n_prb + 1):
        if i < n_prb and good[i]:
            run_start = i if run_start is None else run_start
        elif run_start is not None:
            if i - run_start > best_len:
                best, best_len = (run_start, i - run_start), i - run_start
            run_start = None
    return best


def mask_coherence(Y: Mapping[int, np.ndarray], slot: int, rb0: int, nrb: int, mask: int,
                   n_id: int = C.PHY_CELL_ID) -> float:
    """Coherence of a candidate DMRS mask (DMRS position discovery, step 0)."""
    return slot_terms(Y, slot, dmrs_symbols(mask), rb0, nrb, n_id).rho


def constellation(Y: Mapping[int, np.ndarray], slot: int, syms, rb0: int, nrb: int, data_syms,
                  applied_hz: float, f_hat_hz: float, n_id: int = C.PHY_CELL_ID,
                  max_points: int = 300) -> tuple[np.ndarray, np.ndarray]:
    """Equalised data REs before and after the correction, like the gNB: channel of the closest
    earlier DMRS symbol, one coefficient per PRB.

    `Y` is what the dApp sees. With a correction applied in the gNB (applied_hz != 0) that is the
    'after' picture and 'before' is rotated back. In observe mode (applied_hz == 0) `Y` is the
    'before' picture and 'after' applies f_hat_hz the way the gNB would.
    """
    syms = list(syms)
    h = channel_at_dmrs(Y, slot, syms, rb0, nrb, n_id)
    before, after = [], []
    for l in data_syms:
        prev = [d for d in syms if d < l]
        if not prev or l in syms:
            continue
        d = prev[-1]
        hp = h[d].reshape(nrb, 6).mean(axis=1)
        x = Y[l][12 * rb0:12 * (rb0 + nrb)].reshape(nrb, 12) / hp[:, None]
        x = x.ravel()
        dphi = TWO_PI * (T_SYM[l] - T_SYM[d])
        if applied_hz != 0.0:
            after.append(x)
            before.append(x * np.exp(1j * dphi * applied_hz))
        else:
            before.append(x)
            after.append(x * np.exp(-1j * dphi * f_hat_hz))
    if not before:
        return np.zeros(0, complex), np.zeros(0, complex)
    b, a = np.concatenate(before), np.concatenate(after)
    if b.size > max_points:
        idx = np.linspace(0, b.size - 1, max_points).astype(int)
        b, a = b[idx], a[idx]
    return b, a
