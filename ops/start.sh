#!/bin/sh
# Start or resume the pilot pipeline as a transient user service. It ends at logout or reboot; run this again to resume.
set -eu
cd "$(dirname "$0")/.."
systemctl --user is-active --quiet autodex-pilot && { echo "already running"; exit 0; }
systemctl --user reset-failed autodex-pilot 2>/dev/null || true
systemd-run --user --unit=autodex-pilot --description="AutoDex 24-car pilot" --working-directory="$PWD" \
    --setenv=PATH="$PATH" --setenv=HOME="$HOME" -p Nice=10 -p IOSchedulingClass=idle -p KillMode=mixed -p TimeoutStopSec=60 \
    /usr/bin/python3 -u ops/pipeline.py
# The temperature guard runs beside the pipeline and stops with it.
systemctl --user is-active --quiet autodex-thermal || systemd-run --user --unit=autodex-thermal --description="AutoDex temperature guard" /usr/bin/python3 -u "$PWD/ops/thermal_guard.py"
