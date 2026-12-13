#!/bin/bash
# OAI core network (MySQL, AMF, SMF, UPF, ext-dn) in Docker.
# Usage: scripts/core.sh up|down|status
. "$(dirname "$0")/env.sh"
cd "$CORE_DIR" || exit 1
case "$1" in
  up)   docker compose up -d --wait mysql oai-amf oai-smf oai-upf oai-ext-dn
        docker exec rfsim5g-oai-ext-dn sh -c 'pgrep -x iperf3 >/dev/null || iperf3 -s -D' ;;
  down) docker compose down ;;
  status) docker compose ps --format '{{.Name}} {{.Status}}' ;;
  *) echo "usage: $0 up|down|status"; exit 1 ;;
esac
