#!/bin/sh
# Phase 2 PC work, unattended: wait for the licence study (unit autodex-pilot) to finish so timings are not disturbed by
# training, then run the upload-size study (bench/resize.py) and regenerate reports/phase2.md.
#   systemd-run --user --unit=autodex-phase2 ops/phase2-pc.sh     (the temperature guard also watches this unit)
set -eu
cd "$(dirname "$0")/.."; L=ops/logs/phase2-pc.log; mkdir -p ops/logs
echo "$(date -Is) waiting for the licence study" >> $L
end=$(( $(date +%s) + 8 * 3600 ))
while systemctl --user is-active --quiet autodex-pilot && [ "$(date +%s)" -lt $end ]; do sleep 60; done
systemctl --user is-active --quiet autodex-thermal || systemd-run --user --unit=autodex-thermal --description="AutoDex temperature guard" /usr/bin/python3 -u "$PWD/ops/thermal_guard.py"
echo "$(date -Is) upload-size study" >> $L
timeout 3h nice -n 5 /var/tmp/autodex/venv/bin/python -I bench/resize.py >> $L 2>&1 && echo "$(date -Is) resize study saved" >> $L || echo "$(date -Is) resize study FAILED" >> $L
/var/tmp/autodex/venv/bin/python ml/phase2_report.py >> $L 2>&1 || echo "$(date -Is) report FAILED" >> $L
echo "$(date -Is) done" >> $L
