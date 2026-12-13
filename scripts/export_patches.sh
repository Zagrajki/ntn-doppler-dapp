#!/bin/bash
# Export patches A and B from the OAI work tree ($WORK/oai), relative to the commit with the base
# patches (oai-e3.patch + oai-ntn.patch).
set -e
. "$(dirname "$0")/env.sh"
cd "$WORK/oai"
BASE=$(git rev-list -n1 --grep "oai-e3.patch + oai-ntn.patch" HEAD)
git add -N openair2/E3AP/service_models/ntn_fo_sm
git diff "$BASE" -- radio/rfsimulator > "$NTNFO/patches/oai-ntn-ulfo-inject.patch"
git diff "$BASE" -- openair2/E3AP openair1/SCHED_NR/phy_procedures_nr_gNB.c > "$NTNFO/patches/oai-e3-ntn-fo-sm.patch"
cp "$WORK/oai-e3.patch" "$NTNFO/patches/00-base-oai-e3.patch"
cp "$WORK/oai-ntn.patch" "$NTNFO/patches/00-base-oai-ntn.patch"
wc -l "$NTNFO"/patches/*.patch
