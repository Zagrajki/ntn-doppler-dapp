#!/usr/bin/env python3
"""Runs LEO passes one after another on a gNB that is already running (scripts/gnb.sh leo ...).

For every pass: dApp (or recorder) -> UE container -> collector; the pass ends with the orbit,
an UL failure or the timeout; then everything except the gNB and the core network is stopped.

Example (case B of the plan, observe-only dApp, 3 passes):
  python -m ntnfo.experiment --runs runs/exp --case B --k 0.01 --passes 3 \
      --app "doppler_dapp --mode observe"
"""
import argparse
import shlex
import signal
import subprocess
import sys
import time
from pathlib import Path

from . import config as C
from .collector import Collector, add_args, write_ul_fo

SCRIPTS = C.REPO / "scripts"


def ran_ready() -> bool:
    gnb = subprocess.run(["pgrep", "-x", "nr-softmodem"], capture_output=True).returncode == 0
    core = subprocess.run(["docker", "inspect", "-f", "{{.State.Running}}", "rfsim5g-oai-amf"],
                          capture_output=True, text=True).stdout.strip() == "true"
    return gnb and core


def stop_ue(name: str = "ntn-ue") -> None:
    subprocess.run(["docker", "kill", "-s", "INT", name], capture_output=True)
    for _ in range(20):
        r = subprocess.run(["docker", "inspect", name], capture_output=True)
        if r.returncode != 0:
            return
        time.sleep(0.5)
    subprocess.run(["docker", "rm", "-f", name], capture_output=True)


def stop_proc(p: subprocess.Popen | None, timeout: float = 15.0) -> None:
    if p is None or p.poll() is not None:
        return
    p.send_signal(signal.SIGINT)
    try:
        p.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        p.kill()
        p.wait()


def run_pass(a, run_dir: Path, pass_no: int) -> None:
    run_dir.mkdir(parents=True, exist_ok=True)
    write_ul_fo(a.ul_fo_file, 0.0, 0.0)
    app = None
    if a.app:
        argv = shlex.split(a.app)
        cmd = [sys.executable, "-u", "-m", f"ntnfo.{argv[0]}"] + [x.replace("{run}", str(run_dir)) for x in argv[1:]]
        if argv[0] == "recorder" and "--out" not in argv:
            cmd += ["--out", str(run_dir / "iq")]
        if argv[0] == "doppler_dapp" and "--run-dir" not in argv:
            cmd += ["--run-dir", str(run_dir)]
        app = subprocess.Popen(cmd, stdout=open(run_dir / "app.log", "w"), stderr=subprocess.STDOUT,
                               cwd=C.REPO)
        time.sleep(a.app_warmup)
    ue_log = open(run_dir / "ue_stdout.log", "w")
    ue = subprocess.Popen([str(SCRIPTS / "ue.sh"), "leo"] + shlex.split(a.ue_opts), stdout=ue_log,
                          stderr=subprocess.STDOUT)
    a.run_dir, a.pass_no = str(run_dir), pass_no
    col = Collector(a)
    col.start()
    t0 = time.monotonic()
    ok = True
    try:
        # data-plane check: the core sometimes sets up the PDU session without working UPF rules
        while col.connected_at is None and time.monotonic() - t0 < 120:
            time.sleep(1.0)
        deadline = time.monotonic() + 40
        while time.monotonic() < deadline:
            r = subprocess.run(["docker", "exec", "ntn-ue", "ping", "-c", "1", "-W", "2", "-I", "oaitun_ue1",
                                "192.168.72.135"], capture_output=True)
            if r.returncode == 0:
                break
            time.sleep(1.0)
        else:
            ok = False
            (run_dir / "NO_DATA_PLANE").write_text("no ping reply within 40 s after the UE connected\n")
            print("  no data plane: pass aborted", flush=True)
        while ok and time.monotonic() - t0 < a.timeout:
            if col.pass_end.wait(1.0):
                time.sleep(2.0)
                break
            if app is not None and app.poll() is not None:
                print(f"  app exited with {app.returncode}", flush=True)
                break
    except KeyboardInterrupt:
        print("interrupted", flush=True)
        raise
    finally:
        col.close()
        stop_ue()
        stop_proc(ue, 10)
        stop_proc(app, 20)
        ue_log.close()
    print(f"  pass {pass_no} done in {time.monotonic() - t0:.0f} s -> {run_dir}", flush=True)
    return ok


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    add_args(p, require_run_dir=False)
    p.add_argument("--runs", required=True, help="parent directory of the run directories")
    p.add_argument("--passes", type=int, default=1)
    p.add_argument("--first-pass", type=int, default=1)
    p.add_argument("--app", default="", help='module in ntnfo + options, e.g. "recorder --every 10"')
    p.add_argument("--app-warmup", type=float, default=4.0)
    p.add_argument("--ue-opts", default="")
    p.add_argument("--timeout", type=float, default=840.0)
    p.add_argument("--pause", type=float, default=10.0, help="seconds between passes")
    a = p.parse_args()
    if not ran_ready():
        raise SystemExit("gNB (scripts/gnb.sh leo ...) and core network (scripts/core.sh up) must run")
    runs = Path(a.runs)
    for i in range(a.first_pass, a.first_pass + a.passes):
        name = f"{a.case or 'run'}_k{a.k:g}_n{abs(a.noise_db):g}_p{i}"
        print(f"{time.strftime('%H:%M:%S')} pass {i}: {name}", flush=True)
        if not run_pass(a, runs / name, i):
            raise SystemExit(3)          # let the caller restart the core network and try again
        time.sleep(a.pause)


if __name__ == "__main__":
    main()
