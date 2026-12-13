#!/bin/sh
# Compare runtimes: bench/run.sh <export dir>. Needs NCNN_DIR (unpacked ncnn release).
set -eu
cd "$(dirname "$0")/.."; M=$1; N=${NCNN_DIR:-/var/tmp/autodex/ncnn/ncnn-20261020-ubuntu-2404}
export CARGO_TARGET_DIR="${CARGO_TARGET_DIR:-/var/tmp/autodex/target}"
cargo build -q --release --manifest-path bench/rten/Cargo.toml
g++ -O3 -fopenmp -I"$N/include/ncnn" bench/ncnn/main.cpp -o "$CARGO_TARGET_DIR/bench-ncnn" -L"$N/lib" -lncnn ${NCNN_LIBS:-}
echo "runtime,model,threads,p50_ms,p95_ms,load_ms,peak_rss_mb"
for t in 1 2 4; do
  for m in model_f32 model_f16 model_int8; do "$CARGO_TARGET_DIR/release/bench-rten" "$M/$m.onnx" $t 300; done
  for m in "$M"/model*.ncnn.bin; do "$CARGO_TARGET_DIR/bench-ncnn" "${m%.bin}.param" "$m" $t 300; done
done
