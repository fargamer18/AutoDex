#!/bin/sh
# PREPARED 2026-12-14, NOT APPROVED: needs the owner's explicit go-ahead before it is started (a training run).
# One experiment: the plate detector (ml/plates.py, MobileNetV3-Small features + light head) trained from random weights,
# so no ImageNet-derived weights are in it, on the Open Images photos that ml/plates_licence_audit.py accepted (all 7,289
# have a recorded CC BY 2.0 licence, author and source page; none is verified on Flickr yet, which needs a Flickr API key).
# Same data, recipe and evaluation as the existing ImageNet-start detector (24 epochs, 130 s each, ~52 min); four times the
# epochs because a random start learns slower. Then the same evaluation and an export next to, not over, the old model.
#   systemd-run --user --unit=autodex-plates-scratch -p Restart=on-failure -p RestartSec=120 ops/plates_scratch.sh
# Estimate (from the measured 130 s/epoch on the GTX 1650 Ti): 96 epochs = 3.5 h + 3 hourly 12-minute breaks = ~4.1 h.
# Disk: no download (photos already in /var/tmp/autodex/oi, 896 MB); checkpoints ~11 MB, export ~4 MB.
# Resumable from artifacts/plates_scratch/last.pt. The temperature guard applies (hourly breaks included: ml/plates.py train
# is breakable). Nothing is deployed: the result is compared with the old detector in reports/, and the owner decides.
set -eu
cd "$(dirname "$0")/.."; PY=/var/tmp/autodex/venv/bin/python; L=ops/logs/plates_scratch.log; N=plates_scratch
mkdir -p ops/logs
say() { echo "$(date -Is) $*" >> $L; }
[ "${AUTODEX_PLATES_SCRATCH_APPROVED:-0}" = 1 ] || { say "not approved: set AUTODEX_PLATES_SCRATCH_APPROVED=1 once the owner approves"; exit 0; }
say "start (pid $$)"
for u in autodex-emu autodex-emu-backend autodex-distill; do systemctl --user is-active --quiet $u && { say "$u is running: not starting"; exit 0; }; done
free_gb() { df --output=avail -B1G / | tail -1 | tr -d ' '; }
[ "$(free_gb)" -ge 2 ] || { say "only $(free_gb) GB free: not starting"; exit 0; }
systemctl --user is-active --quiet autodex-thermal || systemd-run --user --unit=autodex-thermal --description="AutoDex temperature guard" /usr/bin/python3 -u "$PWD/ops/thermal_guard.py" >/dev/null
timeout 10m $PY ml/plates_licence_audit.py >> $L 2>&1
if ! grep -q '"epoch": 96' artifacts/$N/log.jsonl 2>/dev/null; then
    say "training (resumes from artifacts/$N/last.pt if present)"
    timeout 7h nice -n 5 $PY -u ml/plates.py train --name $N --scratch --epochs 96 >> $L 2>&1
fi
say "evaluating and exporting to artifacts/$N (the ImageNet-start model in artifacts/plates is untouched)"
timeout 30m nice -n 5 $PY ml/plates.py eval --name $N >> $L 2>&1
timeout 30m nice -n 5 $PY ml/plates.py export --name $N >> $L 2>&1
say "done; no further run is started"
