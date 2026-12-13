#!/bin/bash
# One command for a scenario and its measurement: fresh core network, gNB (LEO, given UL noise),
# PASSES passes of one case (retried with a fresh core if the data plane does not work), gNB stopped.
# Usage: scripts/run_experiment.sh CASE [K] [PASSES] [NOISE_DB] [RUNS_DIR]
#   e.g. scripts/run_experiment.sh C 0.02 1 -10        then: python analysis/make_figures.py runs/one
. "$(dirname "$0")/env.sh"
cd "$NTNFO" || exit 1
CASE=${1:?case A|B|C|D}; K=${2:-0.02}; N=${3:-1}; NOISE=${4:--10}; RUNS=${5:-runs/one}
[ "$CASE" = A ] && K=0
case $CASE in
  A|B) app="doppler_dapp --mode observe --alloc rf3" ;;
  C) app="doppler_dapp --mode closed --law direct" ;;
  D) app="doppler_dapp --mode closed --law direct --period 0.02" ;;
  *) echo "case A|B|C|D"; exit 1 ;;
esac
[ -n "$(foreign_gnb)" ] && { echo "another nr-softmodem is running (pgrep -a nr-softmodem): stop it first"; exit 1; }
start() {
  stop_gnb
  scripts/core.sh down >/dev/null 2>&1; scripts/core.sh up >/dev/null 2>&1 || { echo "core network did not start"; exit 1; }
  start_gnb "$NOISE" || exit 1
  sleep 3
}
trap stop_gnb EXIT
echo "0 0" > "$UL_FO_FILE"
start
for p in $(seq 1 "$N"); do
  dir="$RUNS/${CASE}_k${K}_n${NOISE#-}_p${p}"
  [ -e "$dir" ] && mv "$dir" "$dir.$(date +%Y%m%d-%H%M%S)"      # keep an earlier run of the same name
  for try in 1 2 3; do
    $PY -u -m ntnfo.experiment --runs "$RUNS" --case "$CASE" --k "$K" --passes 1 --first-pass "$p" \
        --app "$app" --ping --noise-db "$NOISE"
    rc=$?
    [ $rc -eq 0 ] && break
    [ $rc -ne 3 ] && exit $rc                                       # 3 = no data plane, anything else is fatal
    echo "retry pass $p with a fresh core network (try $try)"
    rm -rf "$dir"
    start
  done
done
