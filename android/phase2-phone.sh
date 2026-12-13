#!/bin/sh
# Phase 2 phone work as one unattended job: wait (up to 12 h) for the phone's wireless debugging, update AutoDex keeping its
# data (no launch), record installed size, then run the native on-device benchmark over adb shell. Opens no app.
#   systemd-run --user --unit=autodex-phone-wait android/phase2-phone.sh
# Start-up time, warm start and identify latency need the screen, so they are a separate, manual step:
#   android/phone_test.py PHONE http://PC:8420   (phone unlocked and left alone for about 3 minutes)
set -eu
cd "$(dirname "$0")/.."; L=ops/logs/phase2-phone.log; mkdir -p ops/logs artifacts/phone
say() { echo "$(date -Is) $*" >> $L; }
say "waiting for the phone"
end=$(( $(date +%s) + 12 * 3600 ))
PHONE=""
while [ "$(date +%s)" -lt $end ]; do
    PHONE=$(adb devices | awk '$2 == "device" && $1 ~ /:[0-9]+$/ {print $1; exit}')
    if [ -z "$PHONE" ]; then
        C=$(timeout 10 adb mdns services | awk '/_adb-tls-connect/ {print $3; exit}')
        [ -n "$C" ] && timeout 15 adb connect "$C" >/dev/null 2>&1 && sleep 2 && PHONE=$(adb devices | awk '$2 == "device" && $1 ~ /:[0-9]+$/ {print $1; exit}')
    fi
    [ -n "$PHONE" ] && break
    sleep 120
done
[ -n "$PHONE" ] || { say "phone not seen in 12 h; nothing done"; exit 1; }
say "phone $PHONE"
export PHONE
timeout 900 android/deploy-phone.sh --no-launch >> $L 2>&1 || { say "install failed, see above"; exit 1; }
A="adb -s $PHONE"
apk=$($A shell pm path app.autodex | tr -d '\r' | sed 's/^package://')
apk_b=$($A shell stat -c %s "$apk" | tr -d '\r')
ver=$($A shell dumpsys package app.autodex | tr -d '\r' | awk -F= '/versionName/ {print $2; exit}')
sizes=$($A shell dumpsys diskstats | tr -d '\r')
idx=$(echo "$sizes" | sed -n 's/^Package Names: \[\(.*\)\]/\1/p' | tr ',' '\n' | grep -n '"app.autodex"' | cut -d: -f1)
pick() { [ -n "$idx" ] && echo "$sizes" | sed -n "s/^$1: \[\(.*\)\]/\1/p" | cut -d, -f"$idx" || echo null; }
printf '{"apk_bytes": %s, "version": "%s", "app_code_bytes": %s, "app_data_bytes": %s, "app_cache_bytes": %s}\n' "$apk_b" "$ver" "$(pick 'App Sizes')" "$(pick 'App Data Sizes')" "$(pick 'Cache Sizes')" > artifacts/phone/installed.json
say "installed: $(cat artifacts/phone/installed.json)"
timeout 3h android/ondevice-bench.sh >> $L 2>&1 && say "on-device benchmark saved" || say "on-device benchmark failed, see above"
/var/tmp/autodex/venv/bin/python ml/phase2_report.py >> $L 2>&1 || true
say "done"
