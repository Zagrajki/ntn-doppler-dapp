#!/bin/bash
# Remaining passes of the plan, unattended, after the noise -10 series:
#   noise -8: B and C, 2 passes each (fresh core network and gNB)
#   robustness test (scripts/robustness.sh, fresh core network; starts and stops its own gNB)
# The core network is restarted before each part: OAI AMF v2.2.1 keeps the timers of a UE that
# disappeared and de-registers the same IMSI ~116 min later (see README).
. "$(dirname "$0")/env.sh"
cd "$NTNFO" || exit 1
fresh_core() { scripts/core.sh down >/dev/null 2>&1; scripts/core.sh up >/dev/null 2>&1; }
echo "0 0" > "$UL_FO_FILE"

date +%T; echo "== noise -8"
stop_gnb; fresh_core
start_gnb -8 || exit 1
sleep 3
CASES="B C" NOISE=-8 scripts/run_series.sh runs/exp 0.02 1 2
stop_gnb

date +%T; echo "== robustness"
fresh_core
scripts/robustness.sh runs/robust
date +%T; echo "== night batch done"
