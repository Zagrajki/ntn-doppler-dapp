"""ntnfo: residual UL Doppler (frequency offset) tracking dApp for OAI 5G NTN (LEO).

Modules:
    config     paths and radio constants of the NTN setup (band n254, 25 PRB, SCS 15 kHz)
    timing     OFDM symbol timing inside a slot, shared with the gNB patch
    dmrs       PUSCH DMRS sequences (TS 38.211, type 1, port 0, CP-OFDM)
    estimator  per-slot DMRS phase terms, window estimate, coherence, PRB detection
    tracker    correction laws (integrator, alpha-beta) with limits
    iq         reader of the E3 IQ shared memory (/dev/shm/e3_ran_buffers)
    asn        ASN.1 codecs of the L1-KPM (RF 2) and NTN-FO (RF 3) service models
    events     JSON Lines event log shared by the dApp, the collector and the GUI
"""

__version__ = "0.1.0"
