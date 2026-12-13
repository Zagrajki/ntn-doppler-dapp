#!/usr/bin/env python3
"""Turns the correction of a running closed-loop dApp off and on (ControlServer) for the demo video.

  python -m ntnfo.demo_toggle --period 20 --cycles 3 --start-delay 60
"""
import argparse
import json
import time

import zmq


def send(port: int, req: dict) -> dict:
    s = zmq.Context.instance().socket(zmq.REQ)
    s.setsockopt(zmq.LINGER, 0)
    s.setsockopt(zmq.RCVTIMEO, 2000)
    s.connect(f"tcp://127.0.0.1:{port}")
    s.send_string(json.dumps(req))
    rep = json.loads(s.recv_string())
    s.close(0)
    return rep


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--port", type=int, default=5590)
    p.add_argument("--period", type=float, default=20.0)
    p.add_argument("--cycles", type=int, default=3)
    p.add_argument("--start-delay", type=float, default=0.0)
    a = p.parse_args()
    time.sleep(a.start_delay)
    for _ in range(a.cycles):
        for on in (False, True):
            print(time.strftime("%H:%M:%S"), "compensation", "ON" if on else "OFF", send(a.port, {"cmd": "comp", "on": on}), flush=True)
            time.sleep(a.period)


if __name__ == "__main__":
    main()
