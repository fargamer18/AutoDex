#!/bin/sh
# APPROVED 2026-12-15 (owner, "controlled embedding-model experiment"): the embedding recognition proof of concept,
# ml/embed_poc.py. Frozen-feature extraction for six backbones on the existing pilot/other/hardneg/unknown photos, small
# embedding heads on frozen features (supervised contrastive, triplet, feature distillation; 128/256/512), retrieval through
# the production Rust index, validation-only choices, the test split once. No backbone is fine-tuned; nothing is downloaded;
# the sealed fresh/street sets are not opened. It stops after the report: no larger run is started.
#   systemd-run --user --unit=autodex-embed -p Restart=on-failure -p RestartSec=120 ops/embed_poc.sh     log: ops/logs/embed_poc.log
# Resumable: every stage saves its outputs and skips work already done. The temperature guard (ops/thermal_guard.py, one
# instance by lock) watches this unit: CPU-quota steps when hot, freeze at critical, a 12-minute break each hour during
# extraction, head training and evaluation (never during the cost benchmark).
set -eu
cd "$(dirname "$0")/.."; PY=/var/tmp/autodex/venv/bin/python; L=ops/logs/embed_poc.log
export TORCH_HOME=/var/tmp/autodex/torch RETRIEVAL_EVAL=/var/tmp/autodex-claude-bin/release/examples/retrieval_eval
mkdir -p ops/logs artifacts/embed_poc
say() { echo "$(date -Is) $*" >> $L; }
say "start (pid $$)"
for u in autodex-emu autodex-emu-backend; do systemctl --user is-active --quiet $u && systemctl --user stop $u && say "stopped $u"; done
free_gb() { df --output=avail -B1G /var/tmp | tail -1 | tr -d ' '; }
[ "$(free_gb)" -ge 2 ] || { say "only $(free_gb) GB free: not starting"; exit 0; }
systemctl --user is-active --quiet autodex-thermal || systemd-run --user --unit=autodex-thermal --description="AutoDex temperature guard" /usr/bin/python3 -u "$PWD/ops/thermal_guard.py" >/dev/null

# The Rust index driver, built outside the owner's target directories (AGENTS.md section 5).
[ -x $RETRIEVAL_EVAL ] || (cd core && CARGO_TARGET_DIR=/var/tmp/autodex-claude-bin nice cargo build --locked --release --example retrieval_eval >> ../$L 2>&1)

for stage in extract heads eval final cost; do
    say "stage $stage"
    timeout 4h nice -n 5 $PY -u ml/embed_poc.py $stage >> $L 2>&1
done
$PY ml/embed_report.py >> $L 2>&1 || say "report failed"
say "done; no further run is started"
