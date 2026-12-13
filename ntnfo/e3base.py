"""Common E3 plumbing of the dApps.

Each of these fixes a silent failure:
- subscriptions are renewed every 60 s: the gNB releases a dApp that sent nothing for 30 min,
  and after a gNB restart it forgets the subscriptions;
- before renewing, dapp_id is refreshed (a restarted gNB may assign another one) and the IQ
  mapping is dropped (a restarted gNB writes a new /dev/shm object, the old one stays frozen);
- SIGTERM and SIGHUP behave like Ctrl+C, so the dApp deregisters (zmq cannot detect a dead dApp).
"""
import argparse
import signal
import sys
import time

from dapp.dapp import DApp

from . import asn
from . import config as C
from .iq import IQReader


class E3App(DApp):
    # RAN function: ([telemetry ids], [control ids]); subclasses extend it
    SUBSCRIPTIONS: dict = {C.RF_KPM: ([1, 4, 5, 6], [])}
    RENEW_S = 60.0

    def __init__(self, name: str, **kw):
        super().__init__(dapp_name=name, dapp_version="0.1.0", vendor="ntn-doppler-dapp", **kw)
        self.kpm = asn.kpm()
        self.iq = IQReader()
        self.renewed = time.monotonic()
        self.indications = 0
        self.stale = 0
        self.decode_errors = 0

    # ---- subscriptions ----
    def subscribe(self) -> bool:
        ok = True
        for rf, (telemetry, control) in self.SUBSCRIPTIONS.items():
            self.RAN_FUNCTION_ID, self.TELEMETRY_ID, self.CONTROL_ID = rf, telemetry, control
            self.send_subscription_request()
            if not self.e3_interface.wait_for_subscription_result(rf):
                print(f"gNB refused the subscription to RF={rf}:",
                      self.e3_interface.subscription_refusal(rf), flush=True)
                ok = False
        return ok

    def renew_if_due(self) -> None:
        if time.monotonic() - self.renewed > self.RENEW_S:
            self.dapp_id = self.e3_interface.agent.dapp_id or self.dapp_id
            self.iq.reset()
            self.subscribe()
            self.renewed = time.monotonic()

    def _decode_ran_function_data(self, data):
        return None

    def _handle_xapp_control(self, dapp_identifier, data, sequence_id=0):
        pass

    def _stop(self):
        print(f"stop: {self.indications} indications, {self.stale} stale, "
              f"{self.decode_errors} decode errors", flush=True)

    # ---- RF2 helpers ----
    def decode_kpm(self, data) -> dict:
        return self.kpm.decode("L1KPM-Indication", bytes(data))

    @staticmethod
    def age_ms(timestamp_ns: int) -> float:
        return (time.monotonic_ns() - timestamp_ns) / 1e6


def base_args(description: str) -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=description)
    p.add_argument("--link", default="zmq")
    p.add_argument("--transport", default="ipc")
    return p


def run(app: E3App) -> None:
    for sig in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, signal.default_int_handler)
    ok, resp = app.setup_connection()
    if not ok:
        raise SystemExit("RAN refused the setup or there is no connection")
    for rf in resp["ranFunctionList"]:
        print("RAN function", rf["ranFunctionIdentifier"],
              "telemetry", rf["telemetryIdentifierList"],
              "control", rf["controlIdentifierList"], flush=True)
    if app.subscribe():
        app.control_loop()
    else:
        app.stop()
        sys.exit(1)
