#!/bin/bash
# UE of variant A (GEO, --phy-test), on this computer, without sudo.
# Usage: scripts/ue_phytest.sh geo|geo-chan [nr-uesoftmodem options...]
. "$(dirname "$0")/env.sh"
case "$1" in
  geo) UC=$CONF/ue_ntn_geo.conf; EXTRA=() ;;
  geo-chan) UC=$CONF/ue_ntn_geo_chan.conf; EXTRA=(--rfsimulator.[0].options chanmod) ;;
  *) echo "usage: $0 geo|geo-chan [options]"; exit 1 ;;
esac
shift
cd "$OAIB" || exit 1
touch nrL1_UE_stats-0.log
./nr-uesoftmodem -O "$UC" --rfsim --phy-test --band 254 -C 2488400000 --CO -873500000 -r 25 \
  --numerology 0 --ssb 60 --rfsimulator.[0].prop_delay 238.74 --rfsimulator.[0].serveraddr 127.0.0.1 \
  --reconfig-file reconfig.raw --rbconfig-file rbconfig.raw "${EXTRA[@]}" \
  --log_config.global_log_options level,nocolor,time "$@" 2>&1 | tee -i "$WORK/logs/ue.log"
