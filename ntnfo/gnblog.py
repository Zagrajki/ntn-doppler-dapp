"""Parser of the gNB log written with --log_config.global_log_options level,nocolor,time.

Lines start with CLOCK_MONOTONIC "sec.usec ". The MAC statistics are one multi-line message:
only its first line ("Frame.Slot ...") carries the time, the "UE xxxx: ..." lines inherit it.
"""
import math
import re

T = r"^(?P<t>\d+\.\d+) "
RE_ORBIT = re.compile(T + r".*Satellite orbit: time (?P<to>-?[\d.]+) s, Position = \((?P<x>-?[\d.]+), (?P<y>-?[\d.]+), (?P<z>-?[\d.]+)\)")
RE_ULDELAY = re.compile(T + r".*Uplink delay (?P<d>[\d.]+) ms, Doppler shift UE->SAT (?P<f>-?[\d.]+) kHz")
RE_FOERR = re.compile(T + r".*UL FO error: k (?P<k>-?[\d.]+), cfo (?P<cfo>-?[\d.]+) Hz, error (?P<err>-?[\d.]+) Hz")
RE_FRAME = re.compile(T + r".*\[NR_MAC\].*Frame\.Slot (?P<frame>\d+)\.(?P<slot>\d+)")
RE_UL = re.compile(r"^UE (?P<rnti>[0-9a-f]{4}): ulsch_rounds (?P<rounds>[\d/]+), ulsch_errors (?P<err>\d+), "
                   r"ulsch_DTX (?P<dtx>\d+), BLER (?P<bler>[\d.]+) MCS \((?P<tab>\d+)\) (?P<mcs>\d+) "
                   r"\(Qm (?P<qm>\d+) deltaMCS (?P<dmcs>-?\d+) dB\) NPRB (?P<nprb>\d+) SNR (?P<snr>-?[\d.]+) "
                   r"\((?P<snrd>[+-]?[\d.]+)\) dB CCE fail (?P<cce>\d+), goodput (?P<gp>[\d.]+) Mbps")
RE_DL = re.compile(r"^UE (?P<rnti>[0-9a-f]{4}): dlsch_rounds (?P<rounds>[\d/]+), dlsch_errors (?P<err>\d+), "
                   r"pucch0_DTX (?P<dtx>\d+) \(SNR (?P<snr>-?[\d.]+)[+-][\d.]+ dB\), BLER (?P<bler>[\d.]+) "
                   r"MCS \((?P<tab>\d+)\) (?P<mcs>\d+) CCE fail (?P<cce>\d+), goodput (?P<gp>[\d.]+) Mbps")
RE_ULFAIL = re.compile(T + r".*Detected UL Failure")

R_EARTH = 6377900.0


def elevation_deg(x: float, y: float, z: float) -> float:
    """Elevation of the satellite seen from the UE at (0, 0, R) (rfsim geometry)."""
    dx, dy, dz = x, y, z - R_EARTH
    d = math.sqrt(dx * dx + dy * dy + dz * dz)
    return math.degrees(math.asin(dz / d)) if d > 0 else 90.0


class GnbLogParser:
    """Feed lines one by one; returns a list of (type, t, fields) events."""

    def __init__(self):
        self.t_mac = None
        self.pending_orbit = None

    def feed(self, line: str) -> list:
        line = line.rstrip("\n")
        out = []
        m = RE_ORBIT.match(line)
        if m:
            x, y, z = float(m["x"]), float(m["y"]), float(m["z"])
            self.pending_orbit = (float(m["t"]), float(m["to"]), elevation_deg(x, y, z))
            return out
        m = RE_ULDELAY.match(line)
        if m:
            t_orbit = elev = None
            if self.pending_orbit and abs(self.pending_orbit[0] - float(m["t"])) < 0.5:
                _, t_orbit, elev = self.pending_orbit
            out.append(("orbit", float(m["t"]), dict(t_orbit=t_orbit, elev_deg=elev,
                                                      ul_delay_ms=float(m["d"]),
                                                      fd_ul_hz=float(m["f"]) * 1000.0)))
            return out
        m = RE_FOERR.match(line)
        if m:
            out.append(("inj", float(m["t"]), dict(k=float(m["k"]), cfo_hz=float(m["cfo"]),
                                                    err_hz=float(m["err"]))))
            return out
        m = RE_FRAME.match(line)
        if m:
            self.t_mac = float(m["t"])
            return out
        m = RE_UL.match(line)
        if m and self.t_mac is not None:
            out.append(("mac_ul", self.t_mac, dict(
                rnti=m["rnti"], rounds=[int(v) for v in m["rounds"].split("/")], errors=int(m["err"]),
                dtx=int(m["dtx"]), bler=float(m["bler"]), mcs=int(m["mcs"]), nprb=int(m["nprb"]),
                snr_db=float(m["snr"]), goodput_mbps=float(m["gp"]))))
            return out
        m = RE_DL.match(line)
        if m and self.t_mac is not None:
            out.append(("mac_dl", self.t_mac, dict(
                rnti=m["rnti"], rounds=[int(v) for v in m["rounds"].split("/")], errors=int(m["err"]),
                bler=float(m["bler"]), mcs=int(m["mcs"]), goodput_mbps=float(m["gp"]))))
            return out
        m = RE_ULFAIL.match(line)
        if m:
            out.append(("ul_failure", float(m["t"]), {}))
        return out
