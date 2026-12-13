"""Correction laws of the dApp.

The dApp sees the IQ after the gNB correction, so it measures only what is left:
    f_post  = residual still in the IQ,
    f_total = f_post + correction the gNB applied = residual of the UE signal.
Both laws return the next correction (Hz) to send to the gNB.
"""
from dataclasses import dataclass


def _limit(value: float, previous: float, limit_hz: float, slew_hz: float) -> float:
    value = max(previous - slew_hz, min(previous + slew_hz, value))
    return max(-limit_hz, min(limit_hz, value))


@dataclass
class Integrator:
    """c <- c + g * f_post (the law of the recommendation). Steady error R / (g * f_update) on a ramp R."""
    gain: float = 0.3
    limit_hz: float = 1500.0
    slew_hz: float = 100.0

    def reset(self) -> None:
        pass

    def update(self, t: float, f_post: float, f_total: float, applied: float) -> float:
        # Start from what the gNB really applied: a lost control does not wind the loop up.
        return _limit(applied + self.gain * f_post, applied, self.limit_hz, self.slew_hz)


@dataclass
class AlphaBeta:
    """Alpha-beta tracker of f_total (value and rate); the command leads by `lead_s`.

    Tracks a ramp (the Doppler residual changes linearly over seconds) without a steady error.
    """
    alpha: float = 0.5
    beta: float = 0.15
    lead_s: float = 0.06
    jump_hz: float = 40.0
    limit_hz: float = 1500.0
    slew_hz: float = 100.0
    x: float | None = None
    v: float = 0.0
    t: float = 0.0

    def reset(self) -> None:
        self.x, self.v, self.t = None, 0.0, 0.0

    def update(self, t: float, f_post: float, f_total: float, applied: float) -> float:
        if self.x is None:
            self.x, self.v, self.t = f_total, 0.0, t
        else:
            dt = max(1e-3, t - self.t)
            pred = self.x + self.v * dt
            r = f_total - pred
            if self.jump_hz and abs(r) > self.jump_hz:      # quantisation step of the UE: restart
                self.x = f_total
            else:
                self.x = pred + self.alpha * r
                self.v = self.v + self.beta / dt * r
            self.t = t
        return _limit(self.x + self.v * self.lead_s, applied, self.limit_hz, self.slew_hz)


@dataclass
class Direct:
    """c = f_total of the current window: no filtering beyond the window, follows steps at once."""
    limit_hz: float = 1500.0
    slew_hz: float = 200.0

    def reset(self) -> None:
        pass

    def update(self, t: float, f_post: float, f_total: float, applied: float) -> float:
        return _limit(f_total, applied, self.limit_hz, self.slew_hz)


def make_law(name: str, **kw):
    if name == "direct":
        return Direct(**kw)
    if name == "integrator":
        return Integrator(**kw)
    if name in ("ab", "alpha-beta", "alphabeta"):
        return AlphaBeta(**kw)
    raise ValueError(f"unknown law {name}")
