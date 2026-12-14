#!/bin/bash
# Builds env/ from scratch on Ubuntu 22.04 that already has the prerequisites of
# scripts/install_prereqs.sh (OAI build dependencies, libe3 0.7.0, Python 3.12):
# OAI 14270b9e64 + base patches + patches A and B, Python venv with dApp-library 0.5.0, configuration files.
set -e
. "$(dirname "$0")/env.sh"
if ! command -v python3.12 >/dev/null || [ "$(pkg-config --modversion libe3 2>/dev/null)" != "$LIBE3_VERSION" ]; then
  echo "Python 3.12 or libe3 $LIBE3_VERSION is missing: run scripts/install_prereqs.sh first"; exit 1
fi
mkdir -p "$WORK/logs"
cd "$WORK"
[ -d oai ] || git clone "$OAI_REPO" oai
[ -d dApp-library ] || git clone "$DAPPLIB_REPO" dApp-library
git -C oai checkout "$OAI_COMMIT"
git -C dApp-library checkout "$DAPPLIB_VERSION"
cd oai
for p in 00-base-oai-e3 00-base-oai-ntn oai-ntn-ulfo-inject oai-e3-ntn-fo-sm; do
  git apply --check "$NTNFO/patches/$p.patch" && git apply "$NTNFO/patches/$p.patch" && echo "applied $p"
done
cd cmake_targets
./build_oai -w SIMU --ninja --gNB --nrUE --build-e3 2>&1 | tee "$WORK/logs/build_oai.log" | tail -3
cd "$WORK"
python3.12 -m venv venv
venv/bin/pip install -q -U pip wheel setuptools
(cd dApp-library && ../venv/bin/pip install -q -e . "libe3py==$LIBE3_VERSION")
venv/bin/pip install -q nicegui pyzmq pytest matplotlib scipy
"$NTNFO/scripts/setup_conf.sh"
