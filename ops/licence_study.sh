#!/bin/sh
# Licence study: how much accuracy is lost without ImageNet starting weights? Trains the selected configuration
# (large_other) from a random start on the same pilot split, then evaluates it the same way. Run unattended:
#   systemd-run --user --unit=autodex-pilot ops/licence_study.sh   (the temperature guard watches that unit)
set -eu
cd "$(dirname "$0")/.."; PY=/var/tmp/autodex/venv/bin/python; L=ops/logs/licence_study.log; mkdir -p ops/logs
export TORCH_HOME=/var/tmp/autodex/torch
echo "=== $(date -Is) start" >> $L
for n in 0; do
    timeout 4h nice -n 5 $PY ml/train.py --name scratch_large_other_s$n --seed $n --epochs 120 --lr 3e-3 --arch mobilenet_v3_large --other other --bs 48 --scratch >> $L 2>&1
    timeout 30m $PY ml/evaluate.py --name scratch_large_other_s$n >> $L 2>&1
done
echo "=== $(date -Is) done" >> $L
