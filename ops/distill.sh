#!/bin/sh
# APPROVED 2026-12-13 (one experiment): knowledge distillation from the frozen DINOv2 ViT-S/14 + linear probe into a randomly
# initialised MobileNetV3-Large, with the same data, seed, epochs, lr and batch as the scratch run (scratch_large_other_s0:
# 68.9% test top-1), so the teacher's effect is measured directly. Hard negatives are NOT used. Then: validation-only checkpoint
# and threshold choice (ml/evaluate.py), FP16 export and benchmark (ml/distill_bench.py), reports/distillation.md.
# The sealed fresh set and the street set are not touched. No other run is started.
#   systemd-run --user --unit=autodex-distill -p Restart=on-failure -p RestartSec=120 ops/distill.sh      log: ops/logs/distill.log
# Resumable: training checkpoints every epoch; if the unit stops (crash, time limit) systemd restarts it and training resumes.
# After a reboot, run the same command again. The temperature guard (ops/thermal_guard.py, one instance by lock) watches this unit:
# CPU-quota steps when hot, freeze at critical, a 12-minute break each hour of training.
set -eu
cd "$(dirname "$0")/.."; PY=/var/tmp/autodex/venv/bin/python; L=ops/logs/distill.log; N=distill_dinov2_large_other_s0
mkdir -p ops/logs artifacts/distill
say() { echo "$(date -Is) $*" >> $L; }
say "start (pid $$)"

# Keep the emulator closed while training.
emu=closed
for u in autodex-emu autodex-emu-backend; do systemctl --user is-active --quiet $u && { systemctl --user stop $u; emu="was running, stopped"; }; done

# Disk: the run needs about 1 GB (checkpoints, exports). Below 3 GB free, remove only rebuildable caches; below 2 GB, stop.
free_gb() { df --output=avail -B1G / | tail -1 | tr -d ' '; }
removed=""
if [ "$(free_gb)" -lt 3 ]; then
    find ml ops bench android -name __pycache__ -type d -prune -exec rm -rf {} + 2>/dev/null || true
    rm -rf /var/tmp/autodex/target/debug /var/tmp/autodex/target/release/incremental
    removed="python __pycache__, cargo debug and incremental caches"; say "low disk: removed $removed"
fi
[ "$(free_gb)" -ge 2 ] || { say "only $(free_gb) GB free: not starting"; exit 0; }

systemctl --user is-active --quiet autodex-thermal || systemd-run --user --unit=autodex-thermal --description="AutoDex temperature guard" /usr/bin/python3 -u "$PWD/ops/thermal_guard.py" >/dev/null
printf '{"when": "%s", "free_gb": %s, "removed": "%s", "emulator": "%s", "guard": "%s"}\n' "$(date '+%F %T')" "$(free_gb)" "$removed" "$emu" \
    "$(systemctl --user is-active autodex-thermal) (exclusive flock $XDG_RUNTIME_DIR/autodex-thermal.lock)" > artifacts/distill/preflight.json

# Teacher check against Meta's reference code; a failure stops everything (exit 0: a restart would not change the answer).
timeout 20m nice -n 5 $PY ml/verify_dinov2.py >> $L 2>&1 || { say "DINOv2 parity FAILED: not training"; $PY ml/distill_report.py >> $L 2>&1; exit 0; }

if [ ! -f artifacts/$N/done.json ]; then
    say "training (resumes from artifacts/$N/last.pt if present)"
    timeout 9h nice -n 5 $PY -u ml/train.py --name $N --seed 0 --epochs 120 --lr 3e-3 --arch mobilenet_v3_large \
        --other other --bs 48 --scratch --teacher artifacts/teacher_probe/probe_other.pt --kd 0.7 --T 3 >> $L 2>&1
fi
say "evaluating (temperature and threshold from validation; test measured)"
timeout 30m nice -n 5 $PY ml/evaluate.py --name $N >> $L 2>&1
say "FP16 export and benchmark"
timeout 1h nice -n 5 $PY ml/distill_bench.py $N >> $L 2>&1 || say "benchmark failed, see above"
$PY ml/distill_report.py >> $L 2>&1; $PY ml/phase2_report.py >> $L 2>&1 || true
say "done; no further run is started"
