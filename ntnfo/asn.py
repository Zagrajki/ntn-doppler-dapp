"""ASN.1 codecs (aligned PER) of the service models the dApp uses."""
import asn1tools

from . import config as C

_kpm = None
_ntnfo = None


def kpm():
    """L1-KPM (RAN function 2), schema taken from the OAI tree the gNB was built from."""
    global _kpm
    if _kpm is None:
        _kpm = asn1tools.compile_files(str(C.ASN_L1KPM), codec="per")
    return _kpm


def ntnfo():
    """NTN-FO (RAN function 3), schema from this repository (identical copy in patch B)."""
    global _ntnfo
    if _ntnfo is None:
        _ntnfo = asn1tools.compile_files(str(C.ASN_NTNFO), codec="per")
    return _ntnfo


def encode_set_correction(seq: int, meas_sfn: int, meas_slot: int, ttl_ms: int,
                          corrections: dict[int, float]) -> bytes:
    """corrections: {rnti: Hz}. An empty dict clears the table in the gNB."""
    items = [{"rnti": int(r), "corrMilliHz": int(round(hz * 1000))} for r, hz in corrections.items()]
    return ntnfo().encode("NtnFo-SetCorrection", {
        "seq": seq % (1 << 32), "measSfn": meas_sfn, "measSlot": meas_slot,
        "ttlMs": max(1, min(60000, int(ttl_ms))), "corrections": items})
