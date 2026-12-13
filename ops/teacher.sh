#!/bin/sh
# DINOv2 ViT-S/14 frozen-feature linear probe (approved 2026-12-12), then a 5-step memory check of the prepared distillation
# setup, then the reports. No fine-tuning of the teacher, no student training. The temperature guard watches this unit
# (autodex-teacher); the probe is breakable for the hourly cooldown.
#   systemd-run --user --unit=autodex-teacher ops/teacher.sh        log: ops/logs/teacher.log
set -eu
cd "$(dirname "$0")/.."; PY=/var/tmp/autodex/venv/bin/python; L=ops/logs/teacher.log; mkdir -p ops/logs
systemctl --user is-active --quiet autodex-thermal || systemd-run --user --unit=autodex-thermal --description="AutoDex temperature guard" /usr/bin/python3 -u "$PWD/ops/thermal_guard.py"
echo "$(date -Is) probe" >> $L
timeout 3h nice -n 5 $PY -u ml/teacher_probe.py >> $L 2>&1
timeout 10m $PY ml/distill_smoke.py 48 >> $L 2>&1 || echo "$(date -Is) distill smoke FAILED (see above)" >> $L
$PY ml/teacher_report.py >> $L 2>&1; $PY ml/phase2_report.py >> $L 2>&1
echo "$(date -Is) done" >> $L
