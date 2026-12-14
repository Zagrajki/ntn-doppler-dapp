# Paths of the project. Source it: . scripts/env.sh
NTNFO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export NTNFO
export WORK="$NTNFO/env"                                  # OAI, venv, logs (not in git)
export OAIB="$WORK/oai/cmake_targets/ran_build/build"     # nr-softmodem, nr-uesoftmodem
export CONF="$WORK/conf"
export PY="$WORK/venv/bin/python"
export CORE_DIR="$WORK/oai/ci-scripts/yaml_files/5g_rfsimulator_ntn_geo"
export UL_FO_FILE="${UL_FO_FILE:-/tmp/ntn_ul_fo}"

# Pinned versions (scripts/install_prereqs.sh, scripts/setup_env.sh)
export OAI_REPO=https://github.com/wineslab/dApp-openairinterface5g OAI_COMMIT=14270b9e64
export DAPPLIB_REPO=https://github.com/wineslab/dApp-library DAPPLIB_VERSION=0.5.0
export LIBE3_REPO=https://github.com/wineslab/libe3 LIBE3_VERSION=0.7.0

# The gNB of this project only (another nr-softmodem on the host, e.g. of another setup, is left alone).
our_gnb() { local p; for p in $(pgrep -x nr-softmodem); do
  [ "$(readlink -f "/proc/$p/exe" 2>/dev/null)" = "$(readlink -f "$OAIB/nr-softmodem")" ] && echo "$p"; done; }
foreign_gnb() { local p; for p in $(pgrep -x nr-softmodem); do
  [ "$(readlink -f "/proc/$p/exe" 2>/dev/null)" = "$(readlink -f "$OAIB/nr-softmodem")" ] || echo "$p"; done; }
stop_gnb() { local p i; p=$(our_gnb); [ -n "$p" ] && kill -INT $p
  for i in $(seq 1 60); do [ -z "$(our_gnb)" ] && return 0; sleep 0.5; done; return 1; }
# start_gnb NOISE_DB [log copy]: LEO gNB in the background, returns when it accepts the UE (or fails after 60 s)
start_gnb() { local i
  : > "$WORK/logs/gnb.log"
  "$NTNFO/scripts/gnb.sh" leo --channelmod.modellist_rfsimu_1.[1].noise_power_dB "$1" \
      --rfsimulator.[0].ul_fo_file "$UL_FO_FILE" > "${2:-/dev/null}" 2>&1 &
  for i in $(seq 1 60); do grep -q "Running as server" "$WORK/logs/gnb.log" 2>/dev/null && return 0; sleep 1; done
  echo "gNB did not start, see $WORK/logs/gnb.log"; return 1; }
