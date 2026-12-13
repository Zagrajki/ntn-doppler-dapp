#!/bin/bash
# gNB with E3 agent. Usage: scripts/gnb.sh geo|geo-chan|leo [nr-softmodem options...]
# Ctrl+C stops it (wait for "Bye."). Log: $WORK/logs/gnb.log, lines start with CLOCK_MONOTONIC time.
. "$(dirname "$0")/env.sh"
case "$1" in
  geo) CF=gnb_ntn_geo.conf ;;
  geo-chan) CF=gnb_ntn_geo_chan.conf ;;
  leo) CF=gnb_ntn_leo.conf ;;
  *) echo "usage: $0 geo|geo-chan|leo [nr-softmodem options]"; exit 1 ;;
esac
shift
if pgrep -x nr-softmodem >/dev/null; then
  echo "a gNB is already running (pgrep -a nr-softmodem); two gNBs break each other's E3 sockets"; exit 1
fi
mkdir -p "$WORK/logs"
cd "$OAIB" || exit 1
./nr-softmodem -O "$CONF/$CF" --rfsim --log_config.global_log_options level,nocolor,time "$@" 2>&1 \
  | tee -i "$WORK/logs/gnb.log"
