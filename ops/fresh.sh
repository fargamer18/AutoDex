#!/bin/bash
# Fresh, independent evaluation set (approved 2026-12-12): unsupported models chosen before any result was looked at
# (taxonomy/fresh_unknown.csv), never used by any earlier set or by hard-negative selection. Waits for the hard-negative
# collector (one Wikimedia client at a time), then collects, cleans and leak-checks against every other set, and seals it:
# data.load_split refuses data/fresh, and the sha256 of clean.csv is recorded. Unit autodex-fresh, log ops/logs/fresh.log.
set -uo pipefail; cd "$(dirname "$0")/.."; exec >>ops/logs/fresh.log 2>&1
PY=/var/tmp/autodex/venv/bin/python; say() { echo "$(date -Is) $*"; }
say "waiting for autodex-hardneg"; end=$(( $(date +%s) + 12 * 3600 ))
while systemctl --user is-active --quiet autodex-hardneg && [ "$(date +%s)" -lt $end ]; do sleep 120; done
[ -f artifacts/phase2/hardneg.json ] || { say "hard negatives not finished; the leak check needs them. Rerun later."; exit 1; }
systemctl --user is-active --quiet autodex-thermal || systemd-run --user --unit=autodex-thermal --description="AutoDex temperature guard" /usr/bin/python3 -u "$PWD/ops/thermal_guard.py"
for i in 1 2 3 4 5 6; do
  python3 -u ml/collect_commons.py run --set fresh --classes taxonomy/fresh_unknown.csv --depth 2 --per-class 60 --candidates 200; rc=$?
  [ $rc -eq 0 ] && break; say "collector exit $rc, retry in 15 min"; sleep 900
done
[ $rc -eq 0 ] || { say "collection incomplete"; exit 1; }
$PY ml/prepare.py --set fresh && $PY ml/licence_audit.py fresh && $PY ml/leak_check.py fresh --against pilot unknown other hardneg || { say failed; exit 1; }
python3 - <<'PY'
import hashlib, json, datetime
h = hashlib.sha256(open("data/fresh/clean.csv", "rb").read()).hexdigest(); d = json.load(open("artifacts/phase2/fresh_leak.json"))
json.dump(d | {"clean_csv_sha256": h, "sealed": datetime.datetime.now().isoformat(timespec="seconds"),
               "rule": "evaluate once per final candidate model; never train, tune, calibrate or choose thresholds on it"}, open("artifacts/phase2/fresh_leak.json", "w"), indent=1)
PY
$PY ml/phase2_report.py; say done
