#!/usr/bin/env bash
# Host JVM unit tests for the app's Android-free security logic (src/Policy.kt). No emulator needed.
set -euo pipefail
cd "$(dirname "$0")/.."
K=${KOTLIN_HOME:-/var/tmp/autodex/kotlin/kotlinc}
out=$(mktemp -d); trap 'rm -rf "$out"' EXIT
nice -n 19 "$K/bin/kotlinc" src/Policy.kt test/PolicyTest.kt -include-runtime -d "$out/t.jar" 2>&1 | grep -v "^warning" || true
java -cp "$out/t.jar" PolicyTestKt
