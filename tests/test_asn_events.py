import time

from ntnfo import asn, events


def test_ntnfo_roundtrip():
    c = asn.ntnfo()
    p = dict(rnti=0x1234, bwpStart=0, rbStart=1, rbSize=23, startSymbol=0, nrOfSymbols=13,
             dmrsSymbPos=0x421, dmrsConfigType=0, numCdmGrpsNoData=1, dmrsScramblingId=0, scid=0,
             transformPrecoding=1, mcs=9, qamModOrder=2, harqRound=0, crcStatus=0, snrX10=200,
             appliedCorrMilliHz=-123456, appliedSeq=77)
    ind = dict(timestamp=time.monotonic_ns(), sfn=512, slot=7, pusch=[p])
    assert c.decode("NtnFo-Indication", c.encode("NtnFo-Indication", ind)) == ind


def test_set_correction():
    b = asn.encode_set_correction(5, 100, 3, 2000, {0x4601: 371.234})
    d = asn.ntnfo().decode("NtnFo-SetCorrection", b)
    assert d["corrections"] == [{"rnti": 0x4601, "corrMilliHz": 371234}] and d["ttlMs"] == 2000
    assert asn.ntnfo().decode("NtnFo-SetCorrection", asn.encode_set_correction(6, 0, 0, 1, {}))["corrections"] == []


def test_same_schema_as_patch():
    """The ASN.1 file in patch B must be byte-identical to asn1/ (when the OAI tree has it)."""
    from ntnfo import config as C
    oai = C.OAI / "openair2/E3AP/service_models/ntn_fo_sm/MESSAGES/ASN1/V1/e3sm_ntn_fo.asn"
    if oai.exists():
        assert oai.read_bytes() == C.ASN_NTNFO.read_bytes()


def test_eventlog_and_tail(tmp_path):
    p = tmp_path / "x.jsonl"
    tail = events.Tail(p)
    log = events.EventLog(p, "dapp")
    log.write("est", f_post_hz=1.5)
    log.write("est", f_post_hz=2.5)
    log.close()
    got = tail.read_new()
    assert [e["f_post_hz"] for e in got] == [1.5, 2.5] and got[0]["src"] == "dapp"
    assert tail.read_new() == []
