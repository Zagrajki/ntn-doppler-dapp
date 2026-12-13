import numpy as np

from ntnfo import orbit
from ntnfo.estimator import WindowEstimator, slot_terms
from ntnfo.gnblog import GnbLogParser
from ntnfo.tracker import Direct
from synth import make_slot

LOG = """\
5435.139970 [E3AP]   I [NTN-FO] init (RF=3)
3567.236462 [HW]     I Satellite orbit: time -384.735820 s, Position = (0.000000, -2824396.916666, 6380742.156452), Velocity = (0.000000, 6911.188376, 3059.195727)
3567.236470 [HW]     I Uplink delay 16.723425 ms, Doppler shift UE->SAT 37.157626 kHz
3567.236497 [HW]     I UL FO error: k 0.02000, cfo 0.0 Hz, error 743.153 Hz
3535.005230 [NR_MAC] I Frame.Slot 128.0
UE 7f62: dlsch_rounds 1/0/0/0, dlsch_errors 0, pucch0_DTX 0 (SNR 22.0+2.0 dB), BLER 0.10000 MCS (0) 0 CCE fail 0, goodput 0.00 Mbps
UE 7f62: ulsch_rounds 15616/0/0/0, ulsch_errors 0, ulsch_DTX 0, BLER 0.00000 MCS (0) 8 (Qm 2 deltaMCS 0 dB) NPRB 5 SNR 16.7 (+1.7) dB CCE fail 1290, goodput 2.22 Mbps
"""


def test_gnblog_parser():
    p = GnbLogParser()
    ev = [e for line in LOG.splitlines() for e in p.feed(line)]
    types = [e[0] for e in ev]
    assert types == ["orbit", "inj", "mac_dl", "mac_ul"]
    orb = ev[0][2]
    assert abs(orb["t_orbit"] + 384.73582) < 1e-6 and abs(orb["fd_ul_hz"] - 37157.626) < 1e-3
    assert 0 <= orb["elev_deg"] < 5
    assert ev[1][2]["err_hz"] == 743.153 and ev[3][2]["mcs"] == 8 and ev[3][1] == 3535.005230


def test_orbit_model_matches_rfsim_log():
    # rfsim printed "Uplink delay 16.723425 ms, Doppler shift UE->SAT 37.157626 kHz" 46 s after
    # the orbit line at -384.735820 s (first LEO run of this project)
    assert abs(orbit.doppler_ul(-338.735820) - 37157.626) < 0.01
    assert abs(orbit.doppler_ul(0.0)) < 1e-6
    t = np.linspace(-385, 385, 20001)
    q = orbit.natural_residual(t)
    assert np.max(np.abs(q)) <= orbit.QSTEP / 2 + 1e-9
    assert abs(orbit.QSTEP - 117.1875) < 1e-12


def test_jump_detection_restarts_window():
    rng = np.random.default_rng(8)
    est = WindowEstimator(window=100, jump_hz=40, jump_n=4)
    for s in range(100):
        est.add(s, s * 1e-3, slot_terms(make_slot(rng, s % 10, 50.0, 20), s % 10, [0, 5, 10], 1, 23))
    for s in range(100, 110):                       # a 117 Hz step of the UE pre-compensation
        est.add(s, s * 1e-3, slot_terms(make_slot(rng, s % 10, 50.0 - 117.1875, 20), s % 10, [0, 5, 10], 1, 23))
    e = est.estimate()
    assert est.jumps == 1 and abs(e.f_total_hz - (50.0 - 117.1875)) < 3.0 and e.n_slots <= 13


def test_direct_law_follows_steps_with_slew_limit():
    law = Direct(slew_hz=200)
    assert law.update(0, 0, 150.0, 0.0) == 150.0
    assert law.update(0.1, 0, 800.0, 150.0) == 350.0          # at most 200 Hz per step
