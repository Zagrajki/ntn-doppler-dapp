#!/bin/bash
# Passes with a fresh core network and gNB, retried when the data-plane check fails (exit 3).
# Usage: [RUNS=runs/exp] scripts/run_retry.sh NOISE_DB "case:k:pass ..."   e.g. -8 "B:0.02:1 C:0.02:1 B:0.02:2 C:0.02:2"
. "$(dirname "$0")/env.sh"
cd "$NTNFO" || exit 1
NOISE=$1; shift
RUNS=${RUNS:-runs/exp}
[ -n "$(foreign_gnb)" ] && { echo "another nr-softmodem is running (pgrep -a nr-softmodem): stop it first"; exit 1; }
restart() {
  stop_gnb
  scripts/core.sh down >/dev/null 2>&1; scripts/core.sh up >/dev/null 2>&1 || { echo "core network did not start"; exit 1; }
  start_gnb "$NOISE" || exit 1
  sleep 3
}
trap stop_gnb EXIT
echo "0 0" > "$UL_FO_FILE"
restart
for item in $1; do
  IFS=: read -r c k p <<< "$item"
  case $c in
    A|B) app="doppler_dapp --mode observe --alloc rf3" ;;
    C) app="doppler_dapp --mode closed --law direct" ;;
    D) app="doppler_dapp --mode closed --law direct --period 0.02" ;;
  esac
  dir="$RUNS/${c}_k${k}_n${NOISE#-}_p${p}"
  [ -e "$dir" ] && mv "$dir" "$dir.$(date +%Y%m%d-%H%M%S)"      # keep an earlier run of the same name
  for try in 1 2 3; do
    $PY -u -m ntnfo.experiment --runs "$RUNS" --case "$c" --k "$k" --passes 1 --first-pass "$p" \
        --app "$app" --ping --noise-db "$NOISE"
    rc=$?
    [ $rc -eq 0 ] && break
    [ $rc -ne 3 ] && { stop_gnb; exit $rc; }                       # 3 = no data plane, anything else is fatal
    echo "$(date +%T) retry $c p$p after a data-plane failure (try $try)"
    rm -rf "$dir"
    restart
  done
done
stop_gnb
date +%T; echo "done"
