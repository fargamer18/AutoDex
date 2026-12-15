#!/bin/sh
# Static APK checks, no device needed (CI runs this after android/build.sh; verify.sh adds the emulator start-up check):
#  1. size budget: the APK has no libraries beyond the Kotlin stdlib, and a regression past APK_BUDGET bytes fails;
#  2. every class the code refers to is inside the APK or part of Android (R8 removed nothing that is still used).
# Prints a one-line JSON summary.
set -eu
cd "$(dirname "$0")/.."
BT=${BUILD_TOOLS:-/opt/android-sdk/build-tools/36.1.0}; J=${ANDROID_JAR:-$HOME/.local/share/android-platform/android-36/android.jar}
APK=${1:-android/build/autodex.apk}; BUDGET=${APK_BUDGET:-65536}
size=$(stat -c %s "$APK")
[ "$size" -le "$BUDGET" ] || { echo "APK is $size bytes, over the $BUDGET-byte budget (raise APK_BUDGET only with a reason in the PR)"; exit 1; }
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
unzip -q "$APK" classes.dex -d "$T"
"$BT/dexdump" "$T/classes.dex" | grep "Class descriptor" | grep -o "L[^;]*;" | sort -u > "$T/have"
"$BT/dexdump" -d "$T/classes.dex" | grep -oE "L[a-zA-Z][A-Za-z0-9_/\$]*;" | sort -u > "$T/used"
unzip -l "$J" | grep -o "[a-zA-Z][^ ]*\.class" | sed 's/^/L/; s/\.class$/;/' | sort -u > "$T/sys"
sort -u "$T/have" "$T/sys" | comm -23 "$T/used" - > "$T/missing"
[ ! -s "$T/missing" ] || { echo "classes that are neither in the APK nor in Android:"; cat "$T/missing"; exit 1; }
printf '{"apk_bytes": %s, "budget": %s, "classes_inside": %s, "missing_classes": 0}\n' "$size" "$BUDGET" "$(wc -l < "$T/have")"
