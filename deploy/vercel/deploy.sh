#!/bin/sh
# Deploys the AutoDex API to Vercel from an explicit allowlist of files (docs/DEPLOYMENT.md, "Vercel + Turso").
#   deploy/vercel/deploy.sh [--prod] [--check] [--model DIR]
# The staging directory lives outside the repository ($AUTODEX_VERCEL_STAGE, default ~/.cache/autodex-vercel) and keeps
# its .vercel link between runs. Only this folder, server/ and core/ are copied: no weights, data, databases or keys can
# be uploaded. --check builds the function locally with the committed Cargo.lock and does not deploy.
# --model DIR bundles model.onnx + labels.json (+ plates.onnx + plates.json) into the function. Weights then leave this
# machine, so it refuses unless AUTODEX_WEIGHTS_CLEARED=1 records the owner's decision that their hosting rights are settled
# (docs/DATASETS.md, reports/model-rights-2026-12-14.md). --check --model builds locally only and needs no confirmation.
set -eu
REPO=$(cd "$(dirname "$0")/../.." && pwd)
STAGE=${AUTODEX_VERCEL_STAGE:-$HOME/.cache/autodex-vercel}
PROD=""; CHECK=""; MODEL=""
while [ $# -gt 0 ]; do case $1 in --prod) PROD=--prod ;; --check) CHECK=1 ;; --model) MODEL=$2; shift ;; *) echo "usage: $0 [--prod] [--check] [--model DIR]" >&2; exit 2 ;; esac; shift; done
if [ -n "$MODEL" ] && [ -z "$CHECK" ] && [ "${AUTODEX_WEIGHTS_CLEARED:-}" != 1 ]; then
    echo "refusing: --model uploads weights; set AUTODEX_WEIGHTS_CLEARED=1 only once their hosting rights are settled" >&2; exit 1
fi
mkdir -p "$STAGE"
# Everything but the Vercel link is rebuilt from the repository each time.
find "$STAGE" -mindepth 1 -maxdepth 1 ! -name .vercel -exec rm -rf {} +
cp "$REPO/deploy/vercel/Cargo.toml" "$REPO/deploy/vercel/build.rs" "$REPO/deploy/vercel/vercel.json" "$REPO/deploy/vercel/rust-toolchain.toml" "$STAGE/"
[ -f "$REPO/deploy/vercel/Cargo.lock" ] && cp "$REPO/deploy/vercel/Cargo.lock" "$STAGE/"
mkdir -p "$STAGE/api" "$STAGE/server" "$STAGE/core"
cp "$REPO/deploy/vercel/api/autodex.rs" "$STAGE/api/"
cp -r "$REPO/server/Cargo.toml" "$REPO/server/src" "$STAGE/server/"
cp -r "$REPO/core/Cargo.toml" "$REPO/core/src" "$STAGE/core/"
printf 'target/\n' > "$STAGE/.vercelignore"
if [ -n "$MODEL" ]; then
    mkdir -p "$STAGE/model"
    for f in model.onnx labels.json plates.onnx plates.json; do if [ -f "$MODEL/$f" ]; then cp "$MODEL/$f" "$STAGE/model/"; fi; done
    [ -f "$STAGE/model/model.onnx" ] && [ -f "$STAGE/model/labels.json" ] || { echo "no model.onnx + labels.json in $MODEL" >&2; exit 1; }
fi
cd "$STAGE"
if [ ! -f Cargo.lock ]; then
    # Same versions as the server's tested lockfile; only the new crates are resolved.
    cp "$REPO/server/Cargo.lock" Cargo.lock
    cargo update --workspace
    cp Cargo.lock "$REPO/deploy/vercel/Cargo.lock"
    echo "created deploy/vercel/Cargo.lock: commit it"
fi
# The upload must hold nothing but source.
bad=$(find . -path ./.vercel -prune -o -path './model/*' -prune -o -type f ! \( -name '*.rs' -o -name '*.toml' -o -name '*.sql' -o -name Cargo.lock -o -name vercel.json -o -name .vercelignore \) -print)
[ -z "$bad" ] || { echo "unexpected files in the upload: $bad" >&2; exit 1; }
if [ -n "$CHECK" ]; then
    # A local check never leaves weights in the staging folder, where a manual `vercel deploy` would pick them up.
    status=0; cargo build --locked --release --bin autodex || status=$?; rm -rf "$STAGE/model"; exit $status
fi
vercel deploy $PROD --yes
