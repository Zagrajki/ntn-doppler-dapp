#!/usr/bin/env python3
"""Experiment collector: gNB log, iperf3 (UL, UDP), ping and the k scenario -> collector.jsonl.

All events carry t = CLOCK_MONOTONIC seconds. iperf3 reports wall-clock time; it is converted
with the offset time.time() - time.monotonic() measured at start (same host, same kernel).
The UE runs in the container `ntn-ue` (scripts/ue.sh), so traffic starts there with docker exec.
"""
import argparse
import json
import os
import re
import subprocess
import threading
import time
from pathlib import Path

from .events import EventLog
from .gnblog import GnbLogParser

EXT_DN = "192.168.72.135"
RE_IPERF_SRV = re.compile(
    r"\[\s*\d+\]\s+(?P<start>[\d.]+)-(?P<end>[\d.]+)\s+sec\s+[\d.]+ \w?Bytes\s+(?P<rate>[\d.]+) "
    r"(?P<unit>[KMG]?)bits/sec\s+(?P<jitter>[\d.]+) ms\s+\d+/\d+ \((?P<lost_pct>[\d.e+-]+)%\)\s*(?P<kind>receiver)?")


def write_ul_fo(path: str, k: float, cfo: float) -> None:
    tmp = f"{path}.tmp"
    with open(tmp, "w") as f:
        f.write(f"{k} {cfo}\n")
    os.replace(tmp, path)


class Collector:
    def __init__(self, a):
        self.a = a
        self.run = Path(a.run_dir)
        self.run.mkdir(parents=True, exist_ok=True)
        self.ev = EventLog(self.run / "collector.jsonl", "coll")
        self.stop = threading.Event()
        self.wall_off = time.time() - time.monotonic()
        self.connected_at = None
        self.pass_end = threading.Event()
        self.threads = []
        self.ue_ip = None

    # ---- gNB log ----
    def tail_log(self):
        p = GnbLogParser()
        path = Path(self.a.gnb_log)
        with open(path, errors="replace") as f:
            f.seek(0, os.SEEK_END)
            self.log_start = f.tell()
            buf = ""
            last_orbit = None
            while not self.stop.is_set():
                chunk = f.read()
                if not chunk:
                    time.sleep(0.2)
                    continue
                buf += chunk
                lines = buf.split("\n")
                buf = lines.pop()
                for line in lines:
                    for typ, t, fields in p.feed(line):
                        if typ == "orbit":
                            to = fields.get("t_orbit")
                            if last_orbit is not None and to is not None and to < last_orbit - 100:
                                self.ev.write("pass_restart", t)
                                self.pass_end.set()
                            last_orbit = to if to is not None else last_orbit
                            if to is not None and to > self.a.orbit_end:
                                self.pass_end.set()
                        if typ == "ul_failure" and self.connected_at and time.monotonic() - self.connected_at > 30:
                            self.pass_end.set()
                        self.ev.write(typ, t, **fields)
            self.log_end = f.tell()

    # ---- UE address and scenario ----
    def ue_addr(self):
        try:
            out = subprocess.run(["docker", "exec", self.a.ue_container, "ip", "-4", "-o", "addr", "show",
                                  "oaitun_ue1"], capture_output=True, text=True, timeout=5).stdout
            m = re.search(r"inet (\d+\.\d+\.\d+\.\d+)", out)
            return m.group(1) if m else None
        except Exception:
            return None

    def scenario(self):
        write_ul_fo(self.a.ul_fo_file, 0.0, self.a.cfo if self.a.cfo_before_connect else 0.0)
        while not self.stop.is_set():
            ip = self.ue_addr()
            if ip:
                self.ue_ip = ip
                self.connected_at = time.monotonic()
                self.ev.write("ue_connected", ip=ip)
                break
            time.sleep(1.0)
        if self.stop.wait(self.a.k_delay):
            return
        write_ul_fo(self.a.ul_fo_file, self.a.k, self.a.cfo)
        self.ev.write("scenario", k=self.a.k, cfo_hz=self.a.cfo)
        for at, k in self.a.k_steps:                 # optional steps: seconds after connect, new k
            if self.stop.wait(max(0.0, self.connected_at + at - time.monotonic())):
                return
            write_ul_fo(self.a.ul_fo_file, k, self.a.cfo)
            self.ev.write("scenario", k=k, cfo_hz=self.a.cfo)

    # ---- traffic ----
    def iperf_loop(self):
        """Long UDP stream from the UE (iperf3 only as a generator). Its own report is not used:
        under a bad link the UE queue grows and the end-of-test exchange can take minutes."""
        while not self.stop.is_set():
            ip = self.ue_ip or self.ue_addr()
            if not ip:
                time.sleep(1.0)
                continue
            cmd = ["docker", "exec", self.a.ue_container, "iperf3", "-c", EXT_DN, "-B", ip, "-u",
                   "-b", self.a.rate, "-t", "3600", "-l", "1200"]
            p = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
            self.ev.write("traffic_start", rate=self.a.rate)
            while p.poll() is None and not self.stop.is_set():
                time.sleep(0.5)
            if p.poll() is None:
                p.terminate()
            err = (p.stderr.read() or "").strip() if p.stderr else ""
            if err:
                self.ev.write("iperf_error", reason=err[-200:])
                self.ue_ip = None
            self.stop.wait(2.0)

    def rx_loop(self):
        """UL throughput delivered to the data network: rx bytes of ext-dn eth0, once per second."""
        last = None
        while not self.stop.is_set():
            t = time.monotonic()
            try:
                out = subprocess.run(["docker", "exec", "rfsim5g-oai-ext-dn", "cat",
                                      "/sys/class/net/eth0/statistics/rx_bytes"],
                                     capture_output=True, text=True, timeout=3).stdout.strip()
                b = int(out)
                if last is not None and t > last[0]:
                    self.ev.write("rx", t, mbps=round((b - last[1]) * 8 / (t - last[0]) / 1e6, 4))
                last = (t, b)
            except Exception:  # noqa: BLE001
                last = None
            self.stop.wait(max(0.0, 1.0 - (time.monotonic() - t)))

    def ping_loop(self):
        while not self.stop.is_set():
            if not (self.ue_ip or self.ue_addr()):
                time.sleep(1.0)
                continue
            t_start = time.monotonic()
            p = subprocess.Popen(["docker", "exec", self.a.ue_container, "ping", "-I", "oaitun_ue1", "-i", "1",
                                  "-c", "30", "-W", "3", EXT_DN], stdout=subprocess.PIPE,
                                 stderr=subprocess.DEVNULL, text=True)
            for line in p.stdout:
                m = re.search(r"time=([\d.]+) ms", line)
                if m:
                    self.ev.write("ping", rtt_ms=float(m.group(1)))
                if self.stop.is_set():
                    p.terminate()
                    break
            p.wait()
            if time.monotonic() - t_start < 2.0:          # no interface (UE gone): do not spin
                self.ue_ip = None
                self.stop.wait(2.0)

    # ---- main ----
    def start(self):
        meta = {k: (v if not isinstance(v, Path) else str(v)) for k, v in vars(self.a).items()}
        meta["wall_off"] = self.wall_off
        (self.run / "collector_meta.json").write_text(json.dumps(meta, indent=1))
        self.ev.write("run", **{k: meta[k] for k in ("case", "k", "cfo", "noise_db", "pass_no", "note")})
        targets = [self.tail_log, self.scenario, self.rx_loop]
        if self.a.rate != "0":
            # a test left behind by a killed UE would block the single-test iperf3 server
            subprocess.run(["docker", "exec", "rfsim5g-oai-ext-dn", "sh", "-c",
                            "pkill -x iperf3; sleep 0.3; iperf3 -s -D"], capture_output=True)
            targets.append(self.iperf_loop)
        if self.a.ping:
            targets.append(self.ping_loop)
        for fn in targets:
            th = threading.Thread(target=fn, name=fn.__name__, daemon=True)
            th.start()
            self.threads.append(th)

    def close(self):
        self.stop.set()
        write_ul_fo(self.a.ul_fo_file, 0.0, 0.0)
        self.ev.write("run_end")
        for th in self.threads:
            th.join(timeout=3)
        self.ev.close()
        try:   # keep the part of the gNB log that belongs to this run
            with open(self.a.gnb_log, "rb") as f:
                f.seek(self.log_start)
                (self.run / "gnb.log").write_bytes(f.read(max(0, getattr(self, "log_end", self.log_start) - self.log_start)))
        except Exception:  # noqa: BLE001
            pass


def add_args(p: argparse.ArgumentParser, require_run_dir: bool = True) -> None:
    p.add_argument("--run-dir", required=require_run_dir, default="")
    p.add_argument("--gnb-log", default=str(Path(os.environ.get("WORK", "env")) / "logs/gnb.log"))
    p.add_argument("--ue-container", default="ntn-ue")
    p.add_argument("--ul-fo-file", default=os.environ.get("UL_FO_FILE", "/tmp/ntn_ul_fo"))
    p.add_argument("--k", type=float, default=0.0, help="UL Doppler error after connection")
    p.add_argument("--cfo", type=float, default=0.0)
    p.add_argument("--cfo-before-connect", action="store_true")
    p.add_argument("--k-delay", type=float, default=5.0, help="seconds after connection before k")
    p.add_argument("--k-steps", type=lambda s: [tuple(map(float, x.split(":"))) for x in s.split(",") if x],
                   default=[], help="e.g. 300:0,400:0.01 (seconds after connection : k)")
    p.add_argument("--rate", default="3M", help="iperf3 UDP rate, 0 = no traffic")
    p.add_argument("--chunk", type=int, default=20)
    p.add_argument("--ping", action="store_true")
    p.add_argument("--orbit-end", type=float, default=380.0, help="orbit time (s) that ends the pass")
    p.add_argument("--case", default="")
    p.add_argument("--noise-db", type=float, default=-10.0)
    p.add_argument("--pass-no", type=int, default=0)
    p.add_argument("--note", default="")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    add_args(p)
    p.add_argument("--duration", type=float, default=0, help="stop after N s (0 = at the end of the pass)")
    a = p.parse_args()
    c = Collector(a)
    c.start()
    t0 = time.monotonic()
    try:
        while True:
            if a.duration and time.monotonic() - t0 > a.duration:
                break
            if not a.duration and c.pass_end.wait(1.0):
                break
            time.sleep(0.5)
    except KeyboardInterrupt:
        pass
    finally:
        c.close()


if __name__ == "__main__":
    main()
