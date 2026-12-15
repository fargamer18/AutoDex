#!/bin/bash
# Issue #63, the single approved run (owner, 2026-12-15), started only by ops/stage500_gate.sh. Resumable: rerunning
# continues from artifacts/embed_train/last.pt (Restart=on-failure does that after a crash). Guarded (12-minute hourly
# breaks during training). It stops after the report; it starts nothing else. Log ops/logs/embed_train.log.
set -euo pipefail; cd "$(dirname "$0")/.."; exec >>ops/logs/embed_train.log 2>&1
PY=/var/tmp/autodex/venv/bin/python; export TORCH_HOME=/var/tmp/autodex/torch RETRIEVAL_EVAL=/var/tmp/autodex-claude-bin/release/examples/retrieval_eval
say() { echo "$(date -Is) $*"; }
ops/ensure-guard.sh
for u in autodex-emu autodex-emu-backend; do systemctl --user is-active --quiet $u && systemctl --user stop $u && say "stopped $u"; done
[ "$(df --output=avail -BG /var/tmp | tail -1 | tr -dc 0-9)" -ge 2 ] || { say "under 2 GB free: not continuing"; exit 0; }
say "train (pid $$)"; nice -n 5 $PY -u ml/embed_train.py train
$PY ml/embed_train_report.py || say "report failed"
say "done; no further run is started"
