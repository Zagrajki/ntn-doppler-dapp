#!/bin/bash
# UE in a container instead of "sudo nr-uesoftmodem": the UE needs a
# TUN interface, which a container gets with NET_ADMIN, inside its own network namespace.
# The container runs the binary built in $OAIB with the libraries of this computer (/usr, read-only).
# Usage: scripts/ue.sh leo|geo [nr-uesoftmodem options]   Stop: Ctrl+C or docker kill -s INT ntn-ue
. "$(dirname "$0")/env.sh"
case "$1" in
  leo) UC=$CONF/ue_ntn_leo.conf
       OPTS=(--time-sync-I 0.1 --ntn-initial-time-drift -46 --initial-fo 57340 --cont-fo-comp 3) ;;
  geo) UC=$CONF/ue_ntn_geo.conf
       OPTS=(--band 254 -C 2488400000 --CO -873500000 -r 25 --numerology 0 --ssb 60
             --rfsimulator.[0].prop_delay 238.74) ;;
  *) echo "usage: $0 leo|geo [options]"; exit 1 ;;
esac
shift
mkdir -p "$WORK/ue_run" "$WORK/logs"
docker rm -f ntn-ue >/dev/null 2>&1
docker run --rm --name ntn-ue --network rfsim5g-oai-public-net --ip 192.168.71.150 \
  --cap-add NET_ADMIN --cap-add NET_RAW --device /dev/net/tun \
  -v /usr:/usr:ro -v "$OAIB:$OAIB:ro" -v "$CONF:$CONF:ro" -v "$WORK/ue_run:/ue" -w /ue \
  -e LD_LIBRARY_PATH="$OAIB" ubuntu:22.04 \
  "$OAIB/nr-uesoftmodem" -O "$UC" --rfsim --rfsimulator.[0].serveraddr 192.168.71.129 "${OPTS[@]}" \
  --log_config.global_log_options level,nocolor,time "$@" 2>&1 | tee -i "$WORK/logs/ue.log"
