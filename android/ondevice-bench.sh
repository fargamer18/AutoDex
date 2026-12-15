#!/bin/sh
# Native ARM64 recognition on the phone, measured over adb shell only (no app is opened or touched).
# Runs the server's own vision code (bench/ondevice, static binary) with the deployed model on the phone's CPU:
#   150 test photos as stored with 1, 2 and 4 threads, then 40 photos shrunk or enlarged to 640, 960, 1280, 1600 and 4000 px.
# Records battery level, charge counter, charging state and temperatures before and after. Removes its files from the phone.
# Result: artifacts/phone/ondevice.json. Compare with artifacts/phase2/resize.json (same code on the PC server).
set -eu
cd "$(dirname "$0")/.."
PHONE=${PHONE:-$(adb devices | awk '$2 == "device" && $1 ~ /:[0-9]+$/ {print $1; exit}')}
[ -n "$PHONE" ] || { echo "no phone connected"; exit 1; }
A="adb -s $PHONE"; D=/data/local/tmp/autodex-bench; W=/var/tmp/autodex/ondevice; BIN=${BIN:-/var/tmp/autodex/target-arm/aarch64-unknown-linux-musl/release/autodex-ondevice}
[ -x "$BIN" ] || { echo 'build it first: BIN=$(CARGO_TARGET_DIR=... bench/ondevice/build-arm64.sh) android/ondevice-bench.sh'; exit 1; }
rm -rf $W; mkdir -p $W/photos $W/model
cp artifacts/pilot/serve_f16/model.onnx artifacts/pilot/serve_f16/labels.json artifacts/pilot/serve_f16/plates.onnx artifacts/pilot/serve_f16/plates.json $W/model/
/var/tmp/autodex/venv/bin/python -I - "$W" "$PWD" <<'E'
import csv, pathlib, random, sys
from PIL import Image
W, R = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
rows = [r for r in csv.DictReader(open(R / "data/pilot/split.csv")) if r["split"] == "test"]; random.Random(0).shuffle(rows)
sets = {"orig": None, "640": 640, "960": 960, "1280": 1280, "1600": 1600, "4000": 4000}
for name, s in sets.items():
    with open(W / f"{name}.tsv", "w") as f:
        for i, r in enumerate(rows[:150 if s is None else 40]):
            im = Image.open(R / "data/pilot" / r["path"]).convert("RGB")
            if s: k = s / max(im.size); im = im.resize((round(im.width * k), round(im.height * k)), Image.BICUBIC)
            p = W / "photos" / f"{name}_{i}.jpg"; im.save(p, quality=90); f.write(f"/data/local/tmp/autodex-bench/photos/{p.name}\t{r['class']}\n")
E
cp "$BIN" $W/autodex-ondevice
snap() {  # battery and temperatures as one JSON object
    b=$($A shell dumpsys battery | tr -d '\r')
    t=$($A shell dumpsys thermalservice 2>/dev/null | tr -d '\r' | sed -n '/Current temperatures from HAL/,/^$/p' | grep -o 'mValue=[0-9.]*, mName=[A-Za-z_0-9]*' | sed 's/mValue=\([0-9.]*\), mName=\(.*\)/"\2": \1/' | paste -sd, -)
    printf '{"level": %s, "charge_counter_uah": %s, "status": %s, "ac_or_usb_powered": %s, "battery_temp_c": %s, "temps_c": {%s}, "time": %s}' \
        "$(echo "$b" | awk -F': ' '/^ *level:/ {print $2; exit}')" "$(echo "$b" | awk -F': ' '/Charge counter/ {print $2; exit}')" \
        "$(echo "$b" | awk -F': ' '/^ *status:/ {print $2; exit}')" \
        "$(echo "$b" | grep -qE '(AC|USB|Wireless) powered: true' && echo true || echo false)" \
        "$(echo "$b" | awk -F': ' '/^ *temperature:/ {printf "%.1f", $2/10; exit}')" "$t" "$(date +%s)"
}
trap '$A shell rm -rf $D' EXIT
$A shell rm -rf $D; $A shell mkdir -p $D
timeout 600 $A push -q $W/autodex-ondevice $W/model $W/photos $W/*.tsv $D/
$A shell chmod 755 $D/autodex-ondevice
mkdir -p artifacts/phone; out=artifacts/phone/ondevice.json
{
  printf '{"device": "%s", "soc": "%s", "android": "%s", "cpu_cores": %s, "model_mb": %s, "plates_mb": %s, "binary_mb": %s, "before": %s, "runs": [' \
    "$($A shell getprop ro.product.model | tr -d '\r')" "$($A shell getprop ro.soc.model | tr -d '\r')" "$($A shell getprop ro.build.version.release | tr -d '\r')" \
    "$($A shell nproc | tr -d '\r')" "$(du -k $W/model/model.onnx | awk '{printf "%.1f", $1/1024}')" "$(du -k $W/model/plates.onnx | awk '{printf "%.1f", $1/1024}')" \
    "$(du -k $W/autodex-ondevice | awk '{printf "%.1f", $1/1024}')" "$(snap)"
  sep=""
  run() { r=$(timeout 900 $A shell "cd $D && ./autodex-ondevice model $2 < $1.tsv" | tr -d '\r'); printf '%s{"set": "%s", %s' "$sep" "$1" "${r#\{}"; sep=", "; echo "set $1, $2 threads done" >&2; }
  for t in 1 2 4; do run orig $t; done
  for s in 640 960 1280 1600 4000; do run $s 2; done
  printf '], "after": %s}\n' "$(snap)"
} > $out
python3 -m json.tool $out > /dev/null && echo "saved $out"
rm -rf $W
