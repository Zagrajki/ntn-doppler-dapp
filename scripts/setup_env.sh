#!/bin/bash
# Builds env/ from scratch on Ubuntu 22.04 that already has the OAI build dependencies and libe3
# 0.7.0: OAI 14270b9e64 + base patches + patches A and B,
# Python venv with dApp-library 0.5.0, configuration files.
set -e
. "$(dirname "$0")/env.sh"
mkdir -p "$WORK/logs"
cd "$WORK"
[ -d oai ] || git clone https://github.com/wineslab/dApp-openairinterface5g oai
[ -d dApp-library ] || git clone https://github.com/wineslab/dApp-library
git -C oai checkout 14270b9e64
git -C dApp-library checkout 0.5.0
cd oai
for p in 00-base-oai-e3 00-base-oai-ntn oai-ntn-ulfo-inject oai-e3-ntn-fo-sm; do
  git apply --check "$NTNFO/patches/$p.patch" && git apply "$NTNFO/patches/$p.patch" && echo "applied $p"
done
cd cmake_targets
./build_oai -w SIMU --ninja --gNB --nrUE --build-e3 2>&1 | tee "$WORK/logs/build_oai.log" | tail -3
cd "$WORK"
python3.12 -m venv venv
venv/bin/pip install -q -U pip wheel setuptools
(cd dApp-library && ../venv/bin/pip install -q -e . "libe3py==0.7.0")
venv/bin/pip install -q nicegui pyzmq pytest matplotlib scipy
"$NTNFO/scripts/setup_conf.sh"
