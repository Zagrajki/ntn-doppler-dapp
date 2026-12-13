"""Ground truth of the residual UL frequency offset, from the rfsim orbit model.

rfsim (apply_channelmod.c) moves a satellite at 600 km on a circular orbit over the UE and applies
the UL Doppler f_D(t) (UE -> satellite, 1614.9 MHz). The UE pre-compensates the Doppler it
computes from SIB19, but nr_fo_compensation() rotates the samples in chunks of 128 with a phase
from a 512-entry sine table, so the frequency it removes is a multiple of
    fs / (128 * 512) = 7.68 MHz / 65536 = 117.1875 Hz.
The residual that reaches the gNB is therefore
    f_D * (1 + k) + cfo - Q(f_D),   Q(f) = 117.1875 * round(f / 117.1875),
i.e. the injected error k * f_D + cfo plus a sawtooth of +-58.6 Hz (the "natural residual").
"""
import numpy as np

R_EARTH = 6377900.0
H_SAT = 600e3
GM = 3.986e14
C = 299792458.0
F_UL = 1614.9e6
QSTEP = 7.68e6 / (128 * 512)        # 117.1875 Hz
# The IQ timestamp of an E3 indication is ~10 ms after the moment rfsim evaluated the orbit for
# those samples (fitted on step 0a: per-slot error std 14 Hz at 0 ms, 6 Hz at -10 ms).
TRUTH_DT = -0.010

R_SAT = R_EARTH + H_SAT
W_SAT = np.sqrt(GM / R_SAT ** 3)


def doppler_ul(t_orbit):
    """UL Doppler UE -> satellite [Hz] at orbit time t (0 = zenith), as rfsim computes it."""
    t = np.asarray(t_orbit, dtype=float)
    ys, zs = R_SAT * np.sin(W_SAT * t), R_SAT * np.cos(W_SAT * t)
    vy, vz = W_SAT * R_SAT * np.cos(W_SAT * t), -W_SAT * R_SAT * np.sin(W_SAT * t)
    dy, dz = ys, zs - R_EARTH
    d = np.sqrt(dy ** 2 + dz ** 2)
    v_ue_sat = (vy * dy + vz * dz) / d
    return (-v_ue_sat / C) * F_UL


def quantized(f):
    return QSTEP * np.round(np.asarray(f) / QSTEP)


def natural_residual(t_orbit):
    f = doppler_ul(t_orbit)
    return f - quantized(f)


def true_residual(t_orbit, k=0.0, cfo=0.0):
    f = doppler_ul(t_orbit)
    return k * f + cfo + f - quantized(f)
