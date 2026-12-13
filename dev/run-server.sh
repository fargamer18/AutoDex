#!/usr/bin/env bash
# Development server with the fake model: no weights, no private data, a throwaway database under dev/.data/.
#   dev/run-server.sh            # 127.0.0.1:8420 (emulator: http://10.0.2.2:8420)
#   dev/run-server.sh --fresh    # start from an empty database
# With real weights (owner only): AUTODEX_MODEL_DIR=/path/to/model dev/run-server.sh
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p dev/.data
[ "${1:-}" = "--fresh" ] && rm -f dev/.data/dev.db dev/.data/dev.db-wal dev/.data/dev.db-shm
export AUTODEX_DB=dev/.data/dev.db AUTODEX_CATALOG=taxonomy AUTODEX_ADDR=${AUTODEX_ADDR:-127.0.0.1:8420}
[ -n "${AUTODEX_MODEL_DIR:-}" ] || export AUTODEX_FAKE_MODEL=1
exec cargo run --locked --release --manifest-path server/Cargo.toml
