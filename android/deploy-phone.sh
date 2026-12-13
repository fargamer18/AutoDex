#!/bin/sh
# Build the development APK and install it on a phone over wireless debugging, keeping the app's data.
#   android/deploy-phone.sh            install, launch, check startup and crashes
#   android/deploy-phone.sh --test     also run the on-phone test (android/phone_test.py) and save metrics in artifacts/phone/
# First time only: pair with  adb pair IP:PAIRPORT CODE  (Settings > Developer options > Wireless debugging).
# PHONE=IP:PORT picks a device; otherwise the first wireless device adb finds. The backend: ops/phone-backend.sh.
set -eu
cd "$(dirname "$0")/.."
IP=$(ip -4 -o route get 1.1.1.1 | sed -n 's/.* src \([0-9.]*\).*/\1/p'); export DEV_SERVER=${DEV_SERVER:-http://$IP:8420}
if [ -z "${PHONE:-}" ]; then
    PHONE=$(adb devices | awk '$2 == "device" && $1 ~ /:[0-9]+$/ {print $1; exit}')
    if [ -z "$PHONE" ]; then
        C=$(timeout 10 adb mdns services | awk '/_adb-tls-connect/ {print $3; exit}')
        [ -n "$C" ] && timeout 15 adb connect "$C" >/dev/null && PHONE=$C
    fi
fi
[ -n "${PHONE:-}" ] || { echo "no phone found: turn on Wireless debugging, pair once with adb pair, then retry"; exit 1; }
A="adb -s $PHONE"
curl -fsS --max-time 3 "$DEV_SERVER/health" >/dev/null || echo "warning: no backend at $DEV_SERVER (start it with ops/phone-backend.sh)"
android/build.sh
# -r keeps the app's data; the version code rises with each commit, and the key is the same, so this is an update.
timeout 180 $A install -r android/build/autodex.apk
[ "${1:-}" = "--no-launch" ] && { echo "installed on $PHONE (not launched)"; exit 0; }
$A logcat -c
$A shell am start -W -n app.autodex/.MainActivity | grep -E "Status|TotalTime"
sleep 3
$A shell pidof app.autodex >/dev/null || { echo "AutoDex is not running after launch"; exit 1; }
if $A logcat -d -b crash | grep -q "app.autodex"; then echo "AutoDex crashed:"; $A logcat -d -b crash | tail -30; exit 1; fi
echo "installed and running on $PHONE, backend $DEV_SERVER"
[ "${1:-}" = "--test" ] && exec python3 android/phone_test.py "$PHONE" "$DEV_SERVER"
exit 0
