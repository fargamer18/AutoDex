#!/bin/sh
# Serve the backend to phones on this Wi-Fi as a user service (autodex-phone), separate from the pilot pipeline.
# Uses the pilot model once it exists, otherwise the 4-car trial model, which the app then labels as a placeholder.
# Stop with: systemctl --user stop autodex-phone
set -eu
cd "$(dirname "$0")/.."; W=/var/tmp/autodex; T=${CARGO_TARGET_DIR:-$W/target}
IP=${LAN_IP:-$(ip -4 -o route get 1.1.1.1 | sed -n 's/.* src \([0-9.]*\).*/\1/p')}; PORT=${PORT:-8420}
case "$IP" in 10.*|192.168.*|172.1[6-9].*|172.2[0-9].*|172.3[01].*) ;; *) echo "refusing to listen on $IP: not a private address"; exit 1;; esac
MODEL=$W/phone-model; rm -rf "$MODEL"; mkdir -p "$MODEL"
if [ -f artifacts/pilot/serve_f16/model.onnx ]; then
    cp artifacts/pilot/serve_f16/model.onnx artifacts/pilot/serve_f16/plates.onnx artifacts/pilot/serve_f16/plates.json "$MODEL/"
    NOTE="Pilot model: knows 24 cars only and has been tested on Wikimedia photos, not yet on phone photos. Unsupported cars are sometimes given a name."
    SRC=artifacts/pilot/serve_f16/labels.json
else
    cp artifacts/smoke/export2/model_f16.onnx "$MODEL/model.onnx"
    NOTE="Placeholder model: a 4-class trial that only knows Land Cruiser J70, J80, J100 and J200. Real recognition is not ready yet."
    SRC=artifacts/smoke/labels.json
fi
python3 -c "import json,sys; d=json.load(open(sys.argv[1])); d['note']=sys.argv[3]; json.dump(d,open(sys.argv[2],'w'))" "$SRC" "$MODEL/labels.json" "$NOTE"
[ -x "$T/release/autodex-server" ] || cargo build --release --manifest-path server/Cargo.toml
systemctl --user stop autodex-phone 2>/dev/null || true; systemctl --user reset-failed autodex-phone 2>/dev/null || true
mkdir -p $W/phone
systemd-run --user --unit=autodex-phone --description="AutoDex backend for phone testing" -p MemoryMax=1G \
    --setenv=AUTODEX_DB=$W/phone/autodex.db --setenv=AUTODEX_CATALOG="$PWD/taxonomy" --setenv=AUTODEX_MODEL_DIR="$MODEL" \
    --setenv=AUTODEX_ADDR="$IP:$PORT" --setenv=AUTODEX_THREADS=2 "$T/release/autodex-server"
for _ in $(seq 50); do curl -fsS "http://$IP:$PORT/health" >/dev/null 2>&1 && break; sleep 0.2; done
curl -fsS "http://$IP:$PORT/v1/about"; echo; echo "backend: http://$IP:$PORT  model: $MODEL"
