#!/bin/sh
# Run any heavy command (cargo build, QEMU, emulator, benchmark) as a guarded unit instead of in the shell:
#   ops/guarded.sh NAME command args...      -> unit autodex-NAME, under the temperature guard; waits and returns its status
# Order matters (2026-12-15: starting the unit first let a cargo build reach 89.6 C in its first second): the guard starts
# first and switches boost off, and the unit starts already capped at the guard's starting quota.
set -eu
n=$1; shift
here=$(cd "$(dirname "$0")/.." && pwd)
"$here/ops/ensure-guard.sh"
exec systemd-run --user --unit="autodex-$n" --description="AutoDex guarded: $n" --same-dir --collect --wait --pipe \
    -p Nice=5 -p CPUQuota=500% "$@"
