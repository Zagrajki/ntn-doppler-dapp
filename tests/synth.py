"""Synthetic PUSCH slots on the E3 grid (14 x 300), for the estimator tests."""
import numpy as np

from ntnfo.dmrs import dmrs_symbols, pusch_dmrs
from ntnfo.timing import T_SYM


def make_slot(rng, slot, df_hz, snr_db, rb0=1, nrb=23, mask=0x421, n_id=0, timing_slope=0.3,
              applied_hz=0.0):
    """One slot with a single-path channel, CFO df_hz and optional gNB correction applied_hz."""
    syms = dmrs_symbols(mask)
    Y = np.zeros((14, 300), np.complex64)
    H = np.exp(1j * rng.uniform(0, 2 * np.pi)) * np.exp(-2j * np.pi * np.arange(300) * timing_slope / 512)
    sc = np.arange(12 * rb0, 12 * (rb0 + nrb))
    m = np.arange(6 * rb0, 6 * (rb0 + nrb))
    for l in range(14):
        x = np.zeros(300, complex)
        if l in syms:
            x[2 * m] = pusch_dmrs(slot, l, n_id)[m]
        else:
            x[sc] = (rng.choice([-1, 1], sc.size) + 1j * rng.choice([-1, 1], sc.size)) / np.sqrt(2)
        Y[l] = H * x * np.exp(2j * np.pi * (df_hz - applied_hz) * T_SYM[l])
    noise = (rng.normal(size=Y.shape) + 1j * rng.normal(size=Y.shape)) * np.sqrt(10 ** (-snr_db / 10) / 2)
    return Y + noise * (np.abs(Y) > 0)
