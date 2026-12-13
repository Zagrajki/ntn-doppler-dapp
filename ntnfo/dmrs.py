"""PUSCH DMRS for CP-OFDM (TS 38.211 6.4.1.1), configuration type 1, antenna port 0.

The gNB of this OAI fork generates the sequence with nr_gold_pusch() (refsig.c:101):
    c_init = ((14 * n_s + l + 1) * (2 * N_ID + 1) << 17) + 2 * N_ID + n_SCID   (mod 2^31)
and maps element m of r() to subcarrier 2m counted from subcarrier 0 of CRB 0
(nr_pusch_dmrs_rx: i = k + start_sc / 2). For port 0, w_f = w_t = +1.

In the NTN configs the BWP starts at PRB 0 and offsetToCarrier is 0, so the E3 grid
(subcarrier 0 = PRB 0) is indexed like CRB 0.
"""
from functools import lru_cache

import numpy as np

_NC = 1600


def gold_sequence(c_init: int, length: int) -> np.ndarray:
    """Pseudo-random sequence c(n) of TS 38.211 5.2.1, n = 0 .. length-1, as uint8."""
    total = length + _NC
    x1 = np.zeros(total + 31, dtype=np.uint8)
    x2 = np.zeros(total + 31, dtype=np.uint8)
    x1[0] = 1
    for i in range(31):
        x2[i] = (c_init >> i) & 1
    # 31-step blocks: x(n+31) only depends on x(n..n+3), so each block of 28 can be vectorised
    n = 0
    while n < total:
        k = min(28, total - n)
        x1[n + 31:n + 31 + k] = x1[n + 3:n + 3 + k] ^ x1[n:n + k]
        x2[n + 31:n + 31 + k] = x2[n + 3:n + 3 + k] ^ x2[n + 2:n + 2 + k] ^ x2[n + 1:n + 1 + k] ^ x2[n:n + k]
        n += k
    return x1[_NC:_NC + length] ^ x2[_NC:_NC + length]


def c_init(slot: int, symbol: int, n_id: int, n_scid: int = 0, symbols_per_slot: int = 14) -> int:
    return ((((symbols_per_slot * slot + symbol + 1) * (2 * n_id + 1)) << 17) + 2 * n_id + n_scid) % (1 << 31)


@lru_cache(maxsize=4096)
def _dmrs_cached(slot: int, symbol: int, n_id: int, n_scid: int, n_prb: int) -> np.ndarray:
    c = gold_sequence(c_init(slot, symbol, n_id, n_scid), 2 * 6 * n_prb).astype(np.float32)
    r = ((1 - 2 * c[0::2]) + 1j * (1 - 2 * c[1::2])) / np.sqrt(2)
    r = r.astype(np.complex64)
    r.setflags(write=False)
    return r


def pusch_dmrs(slot: int, symbol: int, n_id: int = 0, n_scid: int = 0, n_prb: int = 25) -> np.ndarray:
    """r(m), m = 0 .. 6*n_prb-1, for slot `slot` (0..9) and symbol `symbol`. Read-only array."""
    return _dmrs_cached(int(slot), int(symbol), int(n_id), int(n_scid), int(n_prb))


def dmrs_symbols(mask: int, start: int = 0, length: int = 14) -> list[int]:
    """Symbols with DMRS inside [start, start+length) from a 14-bit mask."""
    return [l for l in range(start, start + length) if (mask >> l) & 1]
