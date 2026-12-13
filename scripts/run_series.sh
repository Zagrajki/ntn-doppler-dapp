#!/bin/bash
# Experiment series of plan point 12 on the running LEO gNB: cases A, B, C interleaved per pass.
# Usage: scripts/run_series.sh RUNS_DIR K FIRST LAST [SKIP_CASES]   e.g. runs/exp 0.02 1 3 "C1"
# CASES="A B C" by default; D = closed loop at 50 Hz. NOISE=-8 only labels the runs (the gNB sets it).
. "$(dirname "$0")/env.sh"
RUNS=$1; K=$2; FIRST=$3; LAST=$4; SKIP=" $5 "
cd "$NTNFO" || exit 1
for p in $(seq "$FIRST" "$LAST"); do
  for c in ${CASES:-A B C}; do
    [[ "$SKIP" == *" $c$p "* ]] && continue
    case $c in
      A) k=0;  app="doppler_dapp --mode observe --alloc rf3" ;;
      B) k=$K; app="doppler_dapp --mode observe --alloc rf3" ;;
      C) k=$K; app="doppler_dapp --mode closed --law direct" ;;
      D) k=$K; app="doppler_dapp --mode closed --law direct --period 0.02" ;;
    esac
    $PY -u -m ntnfo.experiment --runs "$RUNS" --case $c --k $k --passes 1 --first-pass "$p" \
        --app "$app" --ping ${NOISE:+--noise-db $NOISE} || exit 1
  done
done
