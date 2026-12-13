#!/usr/bin/env bash
# Static aarch64 binary. Needs rustup with target aarch64-unknown-linux-musl, zig and cargo-zigbuild on PATH.
set -euo pipefail
cd "$(dirname "$0")/../server"
cargo zigbuild --release --locked --target aarch64-unknown-linux-musl
ls -l "${CARGO_TARGET_DIR:-target}/aarch64-unknown-linux-musl/release/autodex-server"
