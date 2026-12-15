#!/bin/bash
# Stage-500 preparation (#62/#64, owner-approved 2026-12-15), started by ops/stage500_crawl.sh as the guarded intensive unit
# autodex-stage500-prep. GPU detector + embeddings (ml/prepare.py), splits, leak checks, licence audit, counts. Then the
# #63 gate (ops/stage500_gate.sh) decides whether the single approved training run may start. Log ops/logs/stage500.log.
set -uo pipefail; cd "$(dirname "$0")/.."; exec >>ops/logs/stage500.log 2>&1
PY=/var/tmp/autodex/venv/bin/python; export TORCH_HOME=/var/tmp/autodex/torch
say() { echo "$(date -Is) $*"; }
ops/ensure-guard.sh || { say "no temperature guard: not starting"; exit 1; }
for s in stage500 stage500u; do
    [ -f data/$s/split.csv ] && [ data/$s/split.csv -nt data/$s/collect.db ] && continue
    say "prepare $s"; nice -n 5 $PY -u ml/prepare.py --set $s || { say "prepare $s failed"; exit 1; }
done
$PY ml/stage500_finish.py || { say "split/counts failed"; exit 1; }
# Leak checks: no file, near-duplicate or photographer shared with any other set (the sealed fresh set's metadata included).
$PY ml/leak_check.py stage500 --against pilot unknown other hardneg fresh stage500u --people-from-splits val test || { say "leak check stage500 failed"; exit 1; }
$PY ml/leak_check.py stage500u --against pilot unknown other hardneg fresh stage500 || { say "leak check stage500u failed"; exit 1; }
$PY ml/licence_audit.py stage500 stage500u || { say "licence audit failed"; exit 1; }
python3 ml/collect_commons.py attribution --set stage500 && python3 ml/collect_commons.py attribution --set stage500u
say "preparation done"
ops/stage500_gate.sh
