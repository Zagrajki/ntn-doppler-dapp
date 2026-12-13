#!/bin/bash
# Robustness test of plan point 11: one observe-mode dApp for 3 LEO passes (> 30 min, so the gNB
# idle rule applies), a gNB restart between passes 2 and 3, and a second dApp (dApp-library
# spectrum example) running at the same time. Needs the core network; starts and stops the gNB.
. "$(dirname "$0")/env.sh"
OUT=${1:-$NTNFO/runs/robust}
mkdir -p "$OUT"
cd "$NTNFO" || exit 1
gnb_start() {
  : > "$WORK/logs/gnb.log"
  "$NTNFO/scripts/gnb.sh" leo --channelmod.modellist_rfsimu_1.[1].noise_power_dB -10 \
      --rfsimulator.[0].ul_fo_file "$UL_FO_FILE" > "$OUT/gnb_$1.out" 2>&1 &
  until grep -q "Running as server" "$WORK/logs/gnb.log" 2>/dev/null; do sleep 1; done
  cp "$WORK/logs/gnb.log" "$OUT/gnb_$1.log.start" 2>/dev/null
}
gnb_stop() {
  stop_gnb
  cp "$WORK/logs/gnb.log" "$OUT/gnb_$1.log"
}
pgrep -x nr-softmodem >/dev/null && { echo "stop the running gNB first"; exit 1; }
gnb_start 1
$PY -u -m ntnfo.doppler_dapp --run-dir "$OUT/dapp" --mode observe --alloc rf3 --ctrl-port 0 > "$OUT/dapp.out" 2>&1 &
DAPP=$!
$PY -u "$WORK/dApp-library/examples/spectrum_dapp.py" --link zmq --transport ipc \
    --num-prbs 25 --num-subcarrier-spacing 15 --center-freq 1614.9e6 > "$OUT/spectrum.out" 2>&1 &
SPEC=$!
sleep 5
date +%T; echo "pass 1"
$PY -u -m ntnfo.experiment --runs "$OUT" --case R --k 0.02 --passes 2 --ping --pause 5
date +%T; echo "gNB restart"
gnb_stop 1
gnb_start 2
date +%T; echo "pass 3"
$PY -u -m ntnfo.experiment --runs "$OUT" --case R --k 0.02 --passes 1 --first-pass 3 --ping
kill -TERM $DAPP $SPEC   # background jobs of a script ignore SIGINT
wait $DAPP $SPEC 2>/dev/null
gnb_stop 2
date +%T; echo "done"
