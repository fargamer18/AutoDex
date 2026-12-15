#!/bin/sh
# Start the temperature guard (ops/thermal_guard.py) unless it already runs, and wait until it has switched CPU boost off.
# Every job launcher calls this BEFORE its heavy stage: under all-core boost Tctl rises ~40 C in under a second, faster than
# any poll (validation 2026-12-15). Restart=on-failure: a crashed guard leaves the jobs frozen and the new one thaws them by
# the resume rule.
cd "$(dirname "$0")/.."
R=${XDG_RUNTIME_DIR:-/tmp}/autodex-thermal.ready
if ! systemctl --user is-active --quiet autodex-thermal; then
    systemctl --user reset-failed autodex-thermal 2>/dev/null; rm -f "$R"
    systemd-run --user --unit=autodex-thermal --description="AutoDex temperature guard" \
        -p Restart=on-failure -p RestartSec=5 /usr/bin/python3 -u "$PWD/ops/thermal_guard.py" >/dev/null
fi
n=0; until [ -f "$R" ]; do n=$((n+1)); [ $n -ge 50 ] && { echo "temperature guard not ready after 10 s" >&2; exit 1; }; sleep 0.2; done
sleep 3  # one guard poll: the calling unit gets its starting quota before the heavy stage
