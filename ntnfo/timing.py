"""OFDM symbol timing inside a slot (numerology 0).

t(l) is the centre of the FFT window of symbol l, counted from the start of the slot. The gNB
patch (ntn_fo_l1.c, ntn_fo_symbol_time) uses exactly the same definition, so a correction of
X Hz computed here is applied there with the same phase per symbol. Only differences of t(l)
matter: a constant offset ends up in the channel estimate.
"""
import numpy as np

from . import config as C


def symbol_starts(n_fft: int = C.FFT_SIZE, cp0: int = C.CP0, cp: int = C.CP,
                  n_sym: int = C.SYMBOLS, long_cp_every: int = 7) -> np.ndarray:
    """Start of every symbol (beginning of its cyclic prefix), in samples."""
    starts = np.zeros(n_sym, dtype=np.int64)
    for l in range(1, n_sym):
        prev_cp = cp0 if (l - 1) % long_cp_every == 0 else cp
        starts[l] = starts[l - 1] + n_fft + prev_cp
    return starts


def symbol_centers(n_fft: int = C.FFT_SIZE, cp0: int = C.CP0, cp: int = C.CP,
                   fs: float = C.FS_HZ, n_sym: int = C.SYMBOLS, long_cp_every: int = 7) -> np.ndarray:
    """t(l) in seconds: start + CP + n_fft / 2."""
    starts = symbol_starts(n_fft, cp0, cp, n_sym, long_cp_every)
    cps = np.array([cp0 if l % long_cp_every == 0 else cp for l in range(n_sym)])
    return (starts + cps + n_fft / 2) / fs


T_SYM = symbol_centers()
