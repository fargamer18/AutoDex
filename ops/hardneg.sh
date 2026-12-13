#!/bin/bash
# Collect approved hard negatives (lookalike unsupported cars), clean them and check them against every evaluation set.
# Does NOT train. Log: ops/logs/hardneg.log. Rerunnable: the collector resumes from data/hardneg/collect.db.
set -uo pipefail; cd "$(dirname "$0")/.."; exec >>ops/logs/hardneg.log 2>&1
PY=/var/tmp/autodex/venv/bin/python; [ -x "$PY" ] || PY=python3
say() { echo "$(date -Is) $*"; }
say start
for i in 1 2 3 4 5 6; do
  python3 -u ml/collect_commons.py run --set hardneg --classes taxonomy/pilot_hardneg.csv --depth 2 --per-class 60 --candidates 200; rc=$?
  [ $rc -eq 0 ] && break; say "collector exit $rc, retry in 15 min"; sleep 900
done
[ $rc -eq 0 ] || { say "collection incomplete"; exit 1; }
$PY ml/prepare.py --set hardneg && $PY ml/licence_audit.py hardneg && $PY ml/hardneg_check.py || { say failed; exit 1; }
$PY ml/phase2_report.py; say done
