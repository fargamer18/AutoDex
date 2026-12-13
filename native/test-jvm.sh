#!/usr/bin/env bash
# Builds libautodex for this PC and calls it from a JVM through JNI, as the app will on Android.
# Usage: native/test-jvm.sh MODEL_DIR PHOTO   (MODEL_DIR holds model.onnx and labels.json, like the server's)
set -euo pipefail
cd "$(dirname "$0")"
T=${CARGO_TARGET_DIR:-/var/tmp/autodex/target-audit}
CARGO_TARGET_DIR=$T nice -n 19 cargo build --offline -j 2 --lib
out=$(mktemp -d); trap 'rm -rf "$out"' EXIT
javac -d "$out" jvm-test/app/autodex/*.java
java -Xcheck:jni -cp "$out" app.autodex.NativeTest "$T/debug/libautodex.so" "$1" "$2"
