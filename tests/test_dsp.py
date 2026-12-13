import numpy as np
import pytest

from ntnfo import config as C
from ntnfo.dmrs import c_init, dmrs_symbols, gold_sequence, pusch_dmrs
from ntnfo.estimator import (WindowEstimator, constellation, detect_pusch_prbs, mask_coherence,
                             slot_terms)
from ntnfo.timing import T_SYM, symbol_starts
from ntnfo.tracker import AlphaBeta, Integrator
from synth import make_slot


def gold_reference(cinit, n):
    """Bit-by-bit TS 38.211 5.2.1, the slow and obvious way."""
    nc = 1600
    x1 = [1] + [0] * 30
    x2 = [(cinit >> i) & 1 for i in range(31)]
    for i in range(n + nc):
        x1.append(x1[i + 3] ^ x1[i])
        x2.append(x2[i + 3] ^ x2[i + 2] ^ x2[i + 1] ^ x2[i])
    return np.array([x1[i + nc] ^ x2[i + nc] for i in range(n)], np.uint8)


@pytest.mark.parametrize("cinit", [0, 1, 12345, 2**31 - 1, c_init(7, 5, 0)])
def test_gold_matches_reference(cinit):
    assert np.array_equal(gold_sequence(cinit, 333), gold_reference(cinit, 333))


def test_c_init_formula_like_oai():
    # refsig.c: ((14*slot + symbol + 1) * (2*nid + 1)) << 17 + 2*nid + nscid
    assert c_init(3, 10, 0) == ((14 * 3 + 10 + 1) << 17)
    assert c_init(9, 13, 500, 1) == ((((14 * 9 + 14) * 1001) << 17) + 1001) % 2**31


def test_dmrs_unit_modulus_and_cache():
    r = pusch_dmrs(4, 5, 0)
    assert r.shape == (150,) and np.allclose(np.abs(r), 1)
    assert pusch_dmrs(4, 5, 0) is r


def test_timing():
    assert symbol_starts()[7] == 3840          # half subframe = 0.5 ms at 7.68 MHz
    assert abs((T_SYM[5] - T_SYM[0]) - 2740 / 7.68e6) < 1e-12
    assert abs((T_SYM[10] - T_SYM[5]) - 2744 / 7.68e6) < 1e-12
    assert dmrs_symbols(C.DEFAULT_DMRS_MASK) == [0, 5, 10]


@pytest.mark.parametrize("df", [0.0, 37.0, -370.0, 744.0, -1200.0])
def test_window_estimate_unbiased(df):
    rng = np.random.default_rng(1)
    est = WindowEstimator(window=100)
    for s in range(100):
        Y = make_slot(rng, s % 10, df, 20)
        assert est.add(s, s * 1e-3, slot_terms(Y, s % 10, [0, 5, 10], 1, 23))
    e = est.estimate()
    assert abs(e.f_post_hz - df) < 1.0 and abs(e.f_total_hz - df) < 1.0
    assert e.rho > 0.97


def test_single_slot_noise():
    rng = np.random.default_rng(2)
    f = [slot_terms(make_slot(rng, s % 10, 100.0, 20), s % 10, [0, 5, 10], 1, 23).freq()
         for s in range(300)]
    assert abs(np.mean(f) - 100) < 0.5 and np.std(f) < 3.0       # ~1.9 Hz per slot at 20 dB


def test_closed_loop_total():
    """IQ after a gNB correction: f_post = df - applied, f_total = df."""
    rng = np.random.default_rng(3)
    est = WindowEstimator(window=50)
    for s in range(50):
        Y = make_slot(rng, s % 10, 300.0, 20, applied_hz=280.0)
        est.add(s, s * 1e-3, slot_terms(Y, s % 10, [0, 5, 10], 1, 23), applied_hz=280.0)
    e = est.estimate()
    assert abs(e.f_post_hz - 20.0) < 1.0 and abs(e.f_total_hz - 300.0) < 1.0


def test_correction_sign():
    """Rotating by exp(-j 2 pi f_hat t) removes the offset (what the gNB patch does)."""
    rng = np.random.default_rng(4)
    Y = make_slot(rng, 4, 300.0, 25)
    f = slot_terms(Y, 4, [0, 5, 10], 1, 23).freq()
    Yc = Y * np.exp(-2j * np.pi * f * T_SYM)[:, None]
    assert abs(slot_terms(Yc, 4, [0, 5, 10], 1, 23).freq()) < 2.0


def test_wrong_mask_and_sequence_rejected():
    rng = np.random.default_rng(5)
    Y = make_slot(rng, 3, 100.0, 20)
    assert mask_coherence(Y, 3, 1, 23, 0x421) > 0.95
    assert mask_coherence(Y, 3, 1, 23, (1 << 2) | (1 << 7) | (1 << 11)) < 0.2   # 2/7/11
    assert slot_terms(Y, 4, [0, 5, 10], 1, 23).rho < 0.2                        # wrong slot
    est = WindowEstimator(min_rho=0.5)
    assert not est.add(0, 0.0, slot_terms(Y, 4, [0, 5, 10], 1, 23))


def test_detect_prbs():
    rng = np.random.default_rng(6)
    Y = make_slot(rng, 2, 200.0, 20, rb0=3, nrb=17)
    assert detect_pusch_prbs(Y, 2, [0, 5, 10], thr=0.1) == (3, 17)


def test_constellation_after_correction_is_qpsk():
    rng = np.random.default_rng(7)
    Y = make_slot(rng, 1, 370.0, 30)
    b, a = constellation(Y, 1, [0, 5, 10], 1, 23, [4, 9], applied_hz=0.0, f_hat_hz=370.0)
    ang_a = np.angle(a * np.exp(-1j * np.pi / 4))          # QPSK points -> multiples of pi/2
    err_a = np.abs((ang_a + np.pi / 4) % (np.pi / 2) - np.pi / 4)
    ang_b = np.angle(b * np.exp(-1j * np.pi / 4))
    err_b = np.abs((ang_b + np.pi / 4) % (np.pi / 2) - np.pi / 4)
    assert np.median(err_a) < 0.1 and np.median(err_b) > 0.5    # 38 deg rotation before


def test_integrator_and_alpha_beta_on_ramp():
    """Residual ramp of 4.7 Hz/s (k = 1 % at zenith), updates at 10 Hz."""
    for law, tol in ((Integrator(gain=0.3), 2.0), (AlphaBeta(), 0.3)):
        applied, errs = 0.0, []
        for i in range(300):
            t = i * 0.1
            truth = 100.0 + 4.7 * t
            f_post = truth - applied
            applied = law.update(t, f_post, truth, applied)
            errs.append(truth + 4.7 * 0.1 - applied)   # error during the next interval
        assert abs(np.mean(errs[-50:])) < tol, (law, np.mean(errs[-50:]))
