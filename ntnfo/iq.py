"""Reader of the E3 IQ shared memory written by the gNB (L1-KPM, RAN function 2).

Layout (e3_ran_buffers.c): 64-byte header, then two FH buffers of 16 rows. A row is one slot:
[antenna 4][symbol 14][273 PRB * 12 subcarriers] pairs of float16 (I, Q), scaled by
fp16_beta (1/2048). Subcarrier 0 is the first subcarrier of PRB 0 (the gNB reorders the FFT).

After a gNB restart the old mapping stays readable but frozen, so the dApp drops it
(`reset()`) every time it renews its subscriptions.
"""
import mmap
import os
import struct

import numpy as np

from . import config as C

N_SC_LAYOUT = 273 * 12      # subcarriers per symbol in the layout
HEADER = 64


class IQReader:
    def __init__(self, n_prb: int = C.N_PRB):
        self.n_sc = 12 * n_prb
        self._shm = None
        self._row = 0
        self._buf = 0

    def reset(self) -> None:
        """Forget the mapping; the next read opens the current /dev/shm object again."""
        self._shm = None

    def _open(self, name: str):
        fd = os.open("/dev/shm/" + name.lstrip("/"), os.O_RDONLY)
        try:
            shm = mmap.mmap(fd, 0, prot=mmap.PROT_READ)
        finally:
            os.close(fd)
        _, buf_size, _, _, _, rows = struct.unpack_from("<6I", shm, 0)
        self._buf, self._row = buf_size, buf_size // rows
        self._shm = shm
        return shm

    def read(self, ref: dict, symbols=range(14), antenna: int = 0) -> dict:
        """{symbol: complex64[n_sc]} for one slot. `ref` is the decoded L1KPM-ShmRef."""
        shm = self._shm      # local copy: reset() may run in another thread
        if shm is None:
            shm = self._open(ref["shmName"].decode() if isinstance(ref["shmName"], bytes) else ref["shmName"])
        base = HEADER + ref["fhBufferIndex"] * self._buf + ref["fhWriteIndex"] * self._row
        out = {}
        for l in symbols:
            off = base + ((antenna * C.SYMBOLS + l) * N_SC_LAYOUT) * 4
            v = np.frombuffer(shm, np.float16, 2 * self.n_sc, off).astype(np.float32)
            out[l] = v.view(np.complex64)
        return out
