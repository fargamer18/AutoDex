#!/bin/sh
# Builds the phone benchmark (bench/ondevice, the server's own core/ code) as a static ARM64 binary, linked by rust-lld:
# no NDK and no C cross-compiler. Needs the Rust 1.99 toolchain with the aarch64-unknown-linux-musl standard library
# (rustup target add aarch64-unknown-linux-musl). Prints the binary's path; android/ondevice-bench.sh takes it as BIN.
#   CARGO_TARGET_DIR=/somewhere bench/ondevice/build-arm64.sh
set -eu
cd "$(dirname "$0")"
: "${CARGO_TARGET_DIR:?set CARGO_TARGET_DIR (agents: your own folder, never /var/tmp/autodex/target*)}"
export CARGO_TARGET_AARCH64_UNKNOWN_LINUX_MUSL_LINKER=rust-lld
nice -n 10 cargo build --locked --release --target aarch64-unknown-linux-musl >&2
echo "$CARGO_TARGET_DIR/aarch64-unknown-linux-musl/release/autodex-ondevice"
