#!/bin/bash
# The owner's conditions for the single #63 training run (2026-12-15). Starts ops/embed_train.sh only if every one holds,
# and only once ever (marker artifacts/embed_train/LAUNCHED). Otherwise logs which condition failed and starts nothing.
#   1 reference collection complete     2 thermal guard validated (and unchanged since)     3 disk space
#   4 leak checks passed                5 frozen baseline preserved                          6 no other heavy job running
set -uo pipefail; cd "$(dirname "$0")/.."
say() { echo "$(date -Is) gate: $*"; }
fail=0; no() { say "NOT MET: $*"; fail=1; }
M=artifacts/embed_train/LAUNCHED
[ -e $M ] && { say "already launched once ($(cat $M)); nothing started"; exit 0; }
for s in stage500 stage500u; do python3 ml/collect_commons.py status --set $s >/dev/null 2>&1; rc=$?; [ $rc -eq 0 ] || no "collection $s not complete (status $rc)"; done
python3 - <<'P' || no "fewer than 300 cars with 20 training references, or counts missing"
import json, sys
c = json.load(open("artifacts/stage500/counts.json")); sys.exit(0 if c["learn_cars_with_20_train_refs"] >= 300 else 1)
P
python3 - <<'P' || no "thermal validation missing, failed, or the guard changed since it passed"
import hashlib, json, sys
v = json.load(open("artifacts/thermal/validation.json"))
same = v.get("guard_sha256") == hashlib.sha256(open("ops/thermal_guard.py", "rb").read()).hexdigest()
sys.exit(0 if v.get("passed") and same else 1)
P
free=$(df --output=avail -BG /var/tmp | tail -1 | tr -dc 0-9); [ "$free" -ge 4 ] || no "only ${free} GB free in /var/tmp (need 4)"
for s in stage500 stage500u; do [ -s data/$s/clean.csv ] && [ -s artifacts/phase2/${s}_leak.json ] || no "leak check output for $s missing"; done
git diff --quiet HEAD -- baselines/ || no "baselines/ has uncommitted changes"
[ "$(sha256sum artifacts/baseline/pilot-v1/model/best.pt | cut -d' ' -f1)" = "$(cat ops/pilot-v1.sha256 2>/dev/null)" ] || no "pilot-v1 checkpoint differs from ops/pilot-v1.sha256"
busy=$(systemctl --user list-units 'autodex-*.service' --state=active --plain --no-legend | awk '{print $1}' | grep -vE '^autodex-(thermal|usage|crawl|stage500-prep)\.service$' | tr '\n' ' ')
[ -z "$busy" ] || no "other jobs running: $busy"
[ $fail -eq 0 ] || { say "conditions not met: training NOT started"; exit 1; }
mkdir -p artifacts/embed_train; date -Is > $M
systemd-run --user --unit=autodex-embed-train --description="AutoDex #63 metric-learning run" -p CPUQuota=500% -p Restart=on-failure -p RestartSec=300 \
    "$PWD/ops/embed_train.sh" >/dev/null && say "all conditions met: started autodex-embed-train (the single approved run)"
