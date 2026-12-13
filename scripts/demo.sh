#!/bin/bash
# Demo recording: one closed-loop pass (k = 2 %); the correction is switched off and on every 20 s
# through the dApp ControlServer while the GUI is recorded as an animated GIF (docs/gui/demo.gif).
# Needs the running LEO gNB and the core network.
. "$(dirname "$0")/env.sh"
cd "$NTNFO" || exit 1
RUNS=runs/demo
$PY -u -m ntnfo.experiment --runs $RUNS --case Demo --k 0.02 --passes 1 \
    --app "doppler_dapp --mode closed --law direct" --ping > $RUNS.log 2>&1 &
EXP=$!
R=$RUNS/Demo_k0.02_n10_p1
until [ -f $R/collector.jsonl ] && grep -q '"scenario"' $R/collector.jsonl; do sleep 1; done
$PY -m ntnfo.gui.app --live $R --port 8080 > $RUNS.gui.log 2>&1 &
GUI=$!
sleep 45                                     # residual on screen first, correction on
$PY -m ntnfo.demo_toggle --period 20 --cycles 3 --start-delay 20 > $RUNS.toggle.log 2>&1 &
$PY -m ntnfo.gui.shot --url http://127.0.0.1:8080 --out docs/gui/demo_start.png --gif docs/gui/demo.gif \
    --seconds 150 --fps 1 --wait 4 --gif-width 1100
$PY -m ntnfo.gui.shot --url http://127.0.0.1:8080 --out docs/gui/demo_end.png --wait 3
wait $EXP
kill -INT $GUI
