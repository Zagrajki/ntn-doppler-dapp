"""JSON Lines event log shared by the dApp, the collector and the GUI.

Every line: {"t": CLOCK_MONOTONIC seconds, "src": "dapp" | "coll", "type": ..., ...fields}.
The gNB log with `--log_config.global_log_options level,nocolor,time` and the `timestamp` of
E3 indications use the same clock, so all sources line up without conversion.
"""
import json
import os
import queue
import threading
import time
from pathlib import Path


class EventLog:
    """Thread-safe, buffered writer. write() never blocks the caller for disk I/O."""

    def __init__(self, path, src: str):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.src = src
        self._q: queue.Queue = queue.Queue(maxsize=100000)
        self._stop = threading.Event()
        self._f = open(self.path, "a", buffering=1 << 16)
        self.dropped = 0
        self._thread = threading.Thread(target=self._run, name=f"events-{src}", daemon=True)
        self._thread.start()

    def write(self, type_: str, t: float | None = None, **fields) -> None:
        ev = {"t": round(time.monotonic() if t is None else t, 6), "src": self.src, "type": type_}
        ev.update(fields)
        try:
            self._q.put_nowait(ev)
        except queue.Full:
            self.dropped += 1

    def _run(self) -> None:
        last_flush = time.monotonic()
        while not (self._stop.is_set() and self._q.empty()):
            try:
                ev = self._q.get(timeout=0.2)
                self._f.write(json.dumps(ev, separators=(",", ":"), default=_default) + "\n")
            except queue.Empty:
                pass
            if time.monotonic() - last_flush > 0.2:
                self._f.flush()
                last_flush = time.monotonic()
        self._f.flush()

    def close(self) -> None:
        self._stop.set()
        self._thread.join(timeout=3)
        self._f.close()


def _default(o):
    try:
        import numpy as np
        if isinstance(o, np.generic):
            return o.item()
        if isinstance(o, np.ndarray):
            return o.tolist()
    except ImportError:
        pass
    raise TypeError(type(o))


def load(path) -> list[dict]:
    out = []
    import gzip
    opener = gzip.open if str(path).endswith(".gz") else open
    with opener(path, "rt") as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    out.append(json.loads(line))
                except json.JSONDecodeError:
                    pass            # a line cut by a crash
    return out


class Tail:
    """Incremental reader of a growing JSON Lines file (GUI live mode)."""

    def __init__(self, path):
        self.path = Path(path)
        self._pos = 0
        self._partial = ""
        self._inode = None

    def read_new(self) -> list[dict]:
        try:
            st = os.stat(self.path)
        except FileNotFoundError:
            return []
        if self._inode != st.st_ino or st.st_size < self._pos:
            self._inode, self._pos, self._partial = st.st_ino, 0, ""
        if st.st_size == self._pos:
            return []
        with open(self.path) as f:
            f.seek(self._pos)
            data = f.read()
            self._pos = f.tell()
        data = self._partial + data
        lines = data.split("\n")
        self._partial = lines.pop()
        out = []
        for line in lines:
            if line.strip():
                try:
                    out.append(json.loads(line))
                except json.JSONDecodeError:
                    pass
        return out
