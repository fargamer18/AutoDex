#!/bin/sh
# Is the APK complete on its own? Builds it, checks that its code refers to nothing missing, installs it on a freshly wiped
# emulator, starts it, and looks for the login screen. Writes artifacts/apk.json. Uses and stops its own emulator.
set -eu
cd "$(dirname "$0")/.."; W=/var/tmp/autodex; export ANDROID_SDK_ROOT=$W/sdk ANDROID_HOME=$W/sdk ANDROID_AVD_HOME=$W/sdk/avd
BT=${BUILD_TOOLS:-/opt/android-sdk/build-tools/36.1.0}; ADB="adb -s emulator-5580"; APK=android/build/autodex.apk; J=${ANDROID_JAR:-$HOME/.local/share/android-platform/android-36/android.jar}
android/build.sh
$BT/apksigner verify "$APK"; $BT/zipalign -c 4 "$APK"
mkdir -p artifacts; T=$(mktemp -d); trap 'rm -rf "$T"; $ADB emu kill >/dev/null 2>&1 || true' EXIT
unzip -q "$APK" classes.dex -d "$T"
# Every class the code mentions must be inside the APK or part of Android.
$BT/dexdump "$T/classes.dex" | grep "Class descriptor" | grep -o "L[^;]*;" | sort -u > "$T/have"
$BT/dexdump -d "$T/classes.dex" | grep -oE "L[a-zA-Z][A-Za-z0-9_/\$]*;" | sort -u > "$T/used"
unzip -l "$J" | grep -o "[a-zA-Z][^ ]*\.class" | sed 's/^/L/; s/\.class$/;/' | sort -u > "$T/sys"
sort -u "$T/have" "$T/sys" | comm -23 "$T/used" - > "$T/missing"
[ ! -s "$T/missing" ] || { echo "classes that are neither in the APK nor in Android:"; cat "$T/missing"; exit 1; }
"$W/sdk/emulator/emulator" -avd t -port 5580 -no-window -no-audio -no-snapshot -wipe-data -gpu swiftshader_indirect > "$T/emu.log" 2>&1 &
timeout 300 $ADB wait-for-device
timeout 300 sh -c "until [ \"\$($ADB shell getprop sys.boot_completed 2>/dev/null | tr -d '\r')\" = 1 ]; do sleep 3; done"
$ADB shell pm list packages | grep -q app.autodex && { echo "not a clean device"; exit 1; }
timeout 120 $ADB install "$APK"
$ADB logcat -c; $ADB shell am start -W -n app.autodex/.MainActivity; sleep 8
$ADB shell uiautomator dump /sdcard/u.xml >/dev/null; $ADB shell cat /sdcard/u.xml > "$T/u.xml"
grep -q "Create account" "$T/u.xml" || { echo "login screen not shown"; head -c 2000 "$T/u.xml"; exit 1; }
! $ADB logcat -d | grep -E "FATAL EXCEPTION|NoClassDefFoundError" || exit 1
$ADB shell pidof app.autodex > /dev/null
printf '{"apk_bytes": %s, "sha256": "%s", "classes_inside": %s, "missing_classes": 0, "clean_install": true, "login_screen_shown": true, "crashes": 0, "android": "%s"}\n' \
  "$(stat -c %s "$APK")" "$(sha256sum "$APK" | cut -d' ' -f1)" "$(wc -l < "$T/have")" "$($ADB shell getprop ro.build.version.release | tr -d '\r')" > artifacts/apk.json
cat artifacts/apk.json
