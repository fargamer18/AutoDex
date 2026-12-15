#!/bin/sh
# Release test on a clean Android 15 x86_64 emulator against the deployed test backend (approved 2026-12-14).
#   APK_RELEASE=... APK_NEXT=... APK_DEV=... RED_PHOTO=... AUTODEX_TEST_INVITES=c1,c2 android/release-test.sh [URL]
# URL defaults to $AUTODEX_TEST_URL, else the first line of ~/.config/autodex/test-backend-url (kept out of the
# repository: the address is not published). Nothing local is started: the app talks to the deployed backend over
# HTTPS. Results: artifacts/emulator/release-*.json and ops/logs/emulator.log. EMULATOR figures only.
set -eu
cd "$(dirname "$0")/.."
URL=${1:-${AUTODEX_TEST_URL:-$(head -1 "$HOME/.config/autodex/test-backend-url" 2>/dev/null)}}
[ -n "$URL" ] || { echo "no backend address: pass URL, set AUTODEX_TEST_URL or write ~/.config/autodex/test-backend-url" >&2; exit 2; }
S=/var/tmp/autodex/sdk; PORT=5580; SERIAL=emulator-$PORT; U=autodex-emu; L=ops/logs/emulator.log; mkdir -p ops/logs
export ANDROID_SDK_ROOT=$S ANDROID_HOME=$S ANDROID_AVD_HOME=$S/avd
say() { echo "$(date -Is) $*" | tee -a $L; }
# The refusal checks also "pass" against a dead backend (2026-12-15: the function returned 500 everywhere): require a live one.
code=$(curl -s -m 20 -o /dev/null -w '%{http_code}' "$URL/healthz"); [ "$code" = 200 ] || { say "backend $URL/healthz answers $code: not testing"; exit 3; }
. android/emu-preflight.sh
free_mb=$(df --output=avail -BM /var/tmp | tail -1 | tr -dc 0-9)
[ "$free_mb" -ge 7600 ] || { say "only ${free_mb} MB free in /var/tmp: the emulator needs about 7,400 MB for a clean device"; exit 1; }
systemctl --user stop $U 2>/dev/null || true; systemctl --user reset-failed $U 2>/dev/null || true
systemd-run --user --unit=$U --description="AutoDex Android 15 x86_64 emulator (release test)" -p Nice=10 -p CPUQuota=200% -p MemoryMax=3G \
    --setenv=ANDROID_SDK_ROOT=$S --setenv=ANDROID_HOME=$S --setenv=ANDROID_AVD_HOME=$S/avd \
    $S/emulator/emulator -avd t -port $PORT -no-window -no-audio -no-boot-anim -no-snapshot -wipe-data -accel on \
    -gpu swiftshader_indirect -memory 2048 -cores 2 -netdelay none -netspeed full >/dev/null
ops/ensure-guard.sh
timeout 300 adb -s $SERIAL wait-for-device
timeout 300 sh -c "until [ \"\$(adb -s $SERIAL shell getprop sys.boot_completed 2>/dev/null | tr -d '\r')\" = 1 ]; do sleep 3; done" \
    || { say "emulator did not boot in 5 minutes"; systemctl --user stop $U; exit 1; }
A="adb -s $SERIAL"
$A shell settings put global window_animation_scale 0; $A shell settings put global transition_animation_scale 0; $A shell settings put global animator_duration_scale 0
$A shell settings put system screen_off_timeout 1800000; $A shell svc power stayon true; $A shell wm dismiss-keyguard >/dev/null 2>&1 || true
say "release test against $URL"
rc=0; timeout 30m python3 android/release_test.py $SERIAL "$URL" >> $L 2>&1 || rc=$?
grep -E "^(PASS|FAIL|SKIP|saved)" $L | tail -n 40
systemctl --user stop $U; say "emulator stopped"
exit $rc
