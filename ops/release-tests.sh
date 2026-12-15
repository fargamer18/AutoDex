#!/bin/sh
# Release regression run, unattended (unit autodex-release-tests). Approved by the owner on 2026-12-14 after distillation ended.
# 1. host tests: server, core, native (JNI on the host JVM), app policy tests, ML unit tests, repository guard
# 2. release server build for the emulator backend
# 3. emulator: full end-to-end test (android/emu_test.py), then the audit/hardening suite (android/hardening_test.py)
# Results: ops/logs/release-tests.log and artifacts/emulator/*.json. Every step is bounded; a failure is recorded and the
# next step still runs. Emulator figures are EMULATOR figures (x86_64 under KVM), never ARM64 or Galaxy A55.
#   systemd-run --user --unit=autodex-release-tests -p Nice=10 ops/release-tests.sh
set -u
cd "$(dirname "$0")/.."
L=ops/logs/release-tests.log; mkdir -p ops/logs; [ -f $L ] && mv $L $L.prev
T=$(mktemp -d /var/tmp/autodex/test-target.XXXX)   # own target dir for test builds; deleted at the end (disk is tight)
say() { echo "$(date -Is) $*" | tee -a $L; }
step() { name=$1; shift; say "BEGIN $name"; if timeout 60m "$@" >> $L 2>&1; then say "RESULT PASS $name"; else say "RESULT FAIL $name (exit $?)"; fi; }
say "release tests start (commit $(git rev-parse --short HEAD), dirty files: $(git status --porcelain | wc -l))"

step server-tests  env CARGO_TARGET_DIR=$T cargo test --locked --manifest-path server/Cargo.toml -j 4
step core-tests    env CARGO_TARGET_DIR=$T cargo test --locked --manifest-path core/Cargo.toml -j 4
step native-tests  env CARGO_TARGET_DIR=$T cargo test --locked --manifest-path native/Cargo.toml -j 4
rm -rf "$T"
step app-policy    android/test/run.sh
step ml-tests      /var/tmp/autodex/venv/bin/python -m pytest -q ml/tests
step guard         tools/guard.sh all

# The emulator backend runs /var/tmp/autodex/target/release/autodex-server (ops/emu-backend.sh): rebuild it from this tree.
step server-release cargo build --locked --release --manifest-path server/Cargo.toml --target-dir /var/tmp/autodex/target -j 4
step emulator-e2e        android/emu.sh
step emulator-hardening  env TEST=android/hardening_test.py android/emu.sh
say "release tests done: $(grep -c 'RESULT PASS' $L) pass lines, $(grep -c 'RESULT FAIL' $L) fail lines in the log"
