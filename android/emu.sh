#!/bin/sh
# Phase 2 development target: the Android 15 x86_64 emulator (AVD "t" in /var/tmp/autodex/sdk; nothing is downloaded).
# Starts the emulator headless with KVM (2 GB RAM, 2 cores) as user unit autodex-emu, starts the emulator backend on
# 127.0.0.1:8420 (10.0.2.2:8420 inside the emulator), builds and installs the latest AutoDex APK,
# runs the end-to-end test once (android/emu_test.py), then stops the emulator. Every step has a time limit.
#   android/emu.sh            full run, results in artifacts/emulator/<time>.json
#   android/emu.sh --keep     leave the emulator running afterwards (stop: systemctl --user stop autodex-emu)
#   TEST=android/emu_profile.py android/emu.sh    photo-preparation profile instead of the full test
# The physical-phone scripts (deploy-phone.sh, phase2-phone.sh, phone_test.py, ondevice-bench.sh) are kept for later.
# Emulator numbers are x86_64 under KVM on the PC: they are NOT ARM64 or Galaxy A55 performance.
set -eu
cd "$(dirname "$0")/.."
S=/var/tmp/autodex/sdk; PORT=5580; SERIAL=emulator-$PORT; U=autodex-emu; L=ops/logs/emulator.log; mkdir -p ops/logs
export ANDROID_SDK_ROOT=$S ANDROID_HOME=$S ANDROID_AVD_HOME=$S/avd
say() { echo "$(date -Is) $*" | tee -a $L; }

# Thermal protection: same limits as ops/thermal_guard.py. Do not start hot.
# (Read hwmon directly: importing thermal_guard would run the guard itself.)
t=$(for h in /sys/class/hwmon/*; do [ "$(cat $h/name)" = k10temp ] && echo $(( $(cat $h/temp1_input) / 1000 )); done | head -1); t=${t:-0}
[ "$t" -lt 88 ] || { say "CPU at ${t} C (hot mark 88 C): not starting the emulator"; exit 1; }
busy=$(for u in autodex-pilot autodex-phase2 autodex-hardneg autodex-teacher autodex-fresh autodex-distill; do systemctl --user is-active --quiet $u && echo $u; done | tr '\n' ' ')
[ -n "$busy" ] && say "background jobs running ($busy): emulator kept at low priority, 2 cores"

# -wipe-data recreates a 7.4 GB userdata image: refuse clearly instead of timing out (seen 2026-12-14).
free_mb=$(df --output=avail -BM /var/tmp | tail -1 | tr -dc 0-9)
[ "$free_mb" -ge 7600 ] || { say "only ${free_mb} MB free in /var/tmp: the emulator needs about 7,400 MB for a clean device"; exit 1; }
# A fresh backend database per run: the same test photos are claimed every run, and a kept database refuses them as duplicates.
FRESH=1 ops/emu-backend.sh | tee -a $L
systemctl --user stop $U 2>/dev/null || true; systemctl --user reset-failed $U 2>/dev/null || true
# -wipe-data: each run starts from a clean device, so results do not depend on the last run.
systemd-run --user --unit=$U --description="AutoDex Android 15 x86_64 emulator" -p Nice=10 -p CPUQuota=200% -p MemoryMax=3G \
    --setenv=ANDROID_SDK_ROOT=$S --setenv=ANDROID_HOME=$S --setenv=ANDROID_AVD_HOME=$S/avd \
    $S/emulator/emulator -avd t -port $PORT -no-window -no-audio -no-boot-anim -no-snapshot -wipe-data -accel on \
    -gpu swiftshader_indirect -memory 2048 -cores 2 -camera-back virtualscene -netdelay none -netspeed full >/dev/null
t0=$(date +%s)
timeout 300 adb -s $SERIAL wait-for-device
timeout 300 sh -c "until [ \"\$(adb -s $SERIAL shell getprop sys.boot_completed 2>/dev/null | tr -d '\r')\" = 1 ]; do sleep 3; done" \
    || { say "emulator did not boot in 5 minutes"; journalctl --user -u $U -n 30 --no-pager >> $L; systemctl --user stop $U; exit 1; }
say "emulator booted in $(( $(date +%s) - t0 )) s"
A="adb -s $SERIAL"
$A shell settings put global window_animation_scale 0; $A shell settings put global transition_animation_scale 0; $A shell settings put global animator_duration_scale 0
$A shell settings put system screen_off_timeout 1800000; $A shell svc power stayon true; $A shell wm dismiss-keyguard >/dev/null 2>&1 || true

DEV_SERVER=http://10.0.2.2:8420 android/build.sh >> $L 2>&1
timeout 180 $A install -r android/build/autodex.apk >> $L
say "installed AutoDex $($A shell dumpsys package app.autodex | tr -d '\r' | awk -F= '/versionName/ {print $2; exit}')"

rc=0; timeout 45m python3 ${TEST:-android/emu_test.py} $SERIAL http://10.0.2.2:8420 >> $L 2>&1 || rc=$?
grep -E "^(PASS|FAIL|SKIP|saved)" $L | tail -n 80
[ "${1:-}" = --keep ] || { systemctl --user stop $U; ops/emu-backend.sh stop; say "emulator and emulator backend stopped"; }
exit $rc
