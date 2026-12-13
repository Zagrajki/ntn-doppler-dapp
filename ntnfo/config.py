"""Paths and constants of the setup (OAI 5G NTN, E3), LEO transparent."""
import os
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
WORK = Path(os.environ.get("WORK", REPO / "env"))
OAI = WORK / "oai"
RUNS = Path(os.environ.get("NTNFO_RUNS", REPO / "runs"))

ASN_L1KPM = OAI / "openair2/E3AP/service_models/l1_kpm_sm/MESSAGES/ASN1/V1/e3sm_l1_kpm.asn"
ASN_NTNFO = REPO / "asn1/e3sm_ntn_fo.asn"

# Radio parameters of the NTN configs (band n254, FDD)
N_PRB = 25                  # 5 MHz carrier
N_SC = 12 * N_PRB           # 300 subcarriers
SCS_HZ = 15e3               # numerology 0: 1 ms slot, 10 slots per frame
SLOTS_PER_FRAME = 10
SLOT_MOD = 1024 * SLOTS_PER_FRAME
SYMBOLS = 14
FFT_SIZE = 512
FS_HZ = 7.68e6
CP0 = 40                    # samples, symbols 0 and 7
CP = 36                     # samples, other symbols
UL_FREQ_HZ = 1614.9e6
PHY_CELL_ID = 0             # physCellId of the LEO/GEO NTN configs = DMRS N_ID
DEFAULT_DMRS_MASK = 0x421   # symbols 0, 5, 10: TDA SLIV(0,13), mapping type B, pos2

# E3 identifiers
RF_SPECTRUM = 1
RF_KPM = 2
RF_NTNFO = 3


def slot_index(sfn: int, slot: int) -> int:
    """Absolute slot number inside the SFN cycle (0..10239)."""
    return (sfn * SLOTS_PER_FRAME + slot) % SLOT_MOD


def slot_diff(later: int, earlier: int) -> int:
    """later - earlier in slots, modulo the SFN cycle, in -5120..5119."""
    d = (later - earlier) % SLOT_MOD
    return d - SLOT_MOD if d >= SLOT_MOD // 2 else d
