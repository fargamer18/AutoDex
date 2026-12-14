#!/bin/sh
# Deploys the AutoDex API to Vercel from an explicit allowlist of files (docs/DEPLOYMENT.md, "Vercel + Turso").
#   deploy/vercel/deploy.sh [--prod] [--check]
# The staging directory lives outside the repository ($AUTODEX_VERCEL_STAGE, default ~/.cache/autodex-vercel) and keeps
# its .vercel link between runs. Only this folder, server/ and core/ are copied: no weights, data, databases or keys can
# be uploaded. --check builds the function locally with the committed Cargo.lock and does not deploy.
set -eu
REPO=$(cd "$(dirname "$0")/../.." && pwd)
STAGE=${AUTODEX_VERCEL_STAGE:-$HOME/.cache/autodex-vercel}
PROD=""; CHECK=""
for a in "$@"; do case $a in --prod) PROD=--prod ;; --check) CHECK=1 ;; *) echo "usage: $0 [--prod] [--check]" >&2; exit 2 ;; esac; done
mkdir -p "$STAGE"
# Everything but the Vercel link is rebuilt from the repository each time.
find "$STAGE" -mindepth 1 -maxdepth 1 ! -name .vercel -exec rm -rf {} +
cp "$REPO/deploy/vercel/Cargo.toml" "$REPO/deploy/vercel/vercel.json" "$REPO/deploy/vercel/rust-toolchain.toml" "$STAGE/"
[ -f "$REPO/deploy/vercel/Cargo.lock" ] && cp "$REPO/deploy/vercel/Cargo.lock" "$STAGE/"
mkdir -p "$STAGE/api" "$STAGE/server" "$STAGE/core"
cp "$REPO/deploy/vercel/api/autodex.rs" "$STAGE/api/"
cp -r "$REPO/server/Cargo.toml" "$REPO/server/src" "$STAGE/server/"
cp -r "$REPO/core/Cargo.toml" "$REPO/core/src" "$STAGE/core/"
printf 'target/\n' > "$STAGE/.vercelignore"
cd "$STAGE"
if [ ! -f Cargo.lock ]; then
    # Same versions as the server's tested lockfile; only the new crates are resolved.
    cp "$REPO/server/Cargo.lock" Cargo.lock
    cargo update --workspace
    cp Cargo.lock "$REPO/deploy/vercel/Cargo.lock"
    echo "created deploy/vercel/Cargo.lock: commit it"
fi
# The upload must hold nothing but source.
bad=$(find . -path ./.vercel -prune -o -type f ! \( -name '*.rs' -o -name '*.toml' -o -name '*.sql' -o -name Cargo.lock -o -name vercel.json -o -name .vercelignore \) -print)
[ -z "$bad" ] || { echo "unexpected files in the upload: $bad" >&2; exit 1; }
if [ -n "$CHECK" ]; then cargo build --locked --release --bin autodex; exit 0; fi
vercel deploy $PROD --yes
