#!/bin/sh
# Backend for the Android emulator as a user service (autodex-emu-backend), separate from the pilot and the phone backend.
# Listens on 127.0.0.1 only: inside the emulator that address is 10.0.2.2, so nothing on the LAN can reach it.
# Own database (/var/tmp/autodex/emu/autodex.db), so emulator test accounts never mix with the phone's.
#   ops/emu-backend.sh          start (or restart); FRESH=1 starts from an empty database       ops/emu-backend.sh stop
set -eu
cd "$(dirname "$0")/.."; W=/var/tmp/autodex; T=${CARGO_TARGET_DIR:-$W/target}; PORT=${PORT:-8420}; U=autodex-emu-backend
systemctl --user stop $U 2>/dev/null || true; systemctl --user reset-failed $U 2>/dev/null || true
[ "${1:-}" = stop ] && exit 0
MODEL=$W/emu-model; rm -rf "$MODEL"; mkdir -p "$MODEL" $W/emu
# FRESH=1 (android/emu.sh, once per run) starts from an empty database; restarts inside a run keep it. The tests claim the same photos every run, and the server rightly
# refuses a photo already claimed, so a database kept from an earlier run made every claim fail (found 2026-12-14).
if [ "${FRESH:-0}" = 1 ]; then for f in autodex.db autodex.db-wal autodex.db-shm; do [ -f $W/emu/$f ] && mv -f $W/emu/$f $W/emu/$f.prev; done; true; fi
S=artifacts/pilot/serve_f16
[ -f $S/model.onnx ] || { echo "no pilot model in $S"; exit 1; }
cp $S/model.onnx $S/plates.onnx $S/plates.json "$MODEL/"
python3 -c "import json,sys; d=json.load(open(sys.argv[1])); d['note']=sys.argv[3]; json.dump(d,open(sys.argv[2],'w'))" $S/labels.json "$MODEL/labels.json" \
    "Pilot model: knows 24 cars only and has been tested on Wikimedia photos, not yet on phone photos. Unsupported cars are sometimes given a name."
[ -x "$T/release/autodex-server" ] || { echo "no server binary at $T/release/autodex-server (cargo build --release --manifest-path server/Cargo.toml)"; exit 1; }
# Low priority and two threads, so a training or collection job on the PC keeps its share.
systemd-run --user --unit=$U --description="AutoDex backend for the Android emulator" -p MemoryMax=1G -p Nice=10 -p CPUQuota=200% \
    --setenv=AUTODEX_DB=$W/emu/autodex.db --setenv=AUTODEX_CATALOG="$PWD/taxonomy" --setenv=AUTODEX_MODEL_DIR="$MODEL" \
    --setenv=AUTODEX_ADDR="127.0.0.1:$PORT" --setenv=AUTODEX_THREADS=2 "$T/release/autodex-server" >/dev/null
for _ in $(seq 50); do curl -fsS "http://127.0.0.1:$PORT/health" >/dev/null 2>&1 && break; sleep 0.2; done
curl -fsS "http://127.0.0.1:$PORT/health" >/dev/null && echo "emulator backend: http://127.0.0.1:$PORT (10.0.2.2:$PORT in the emulator)"
