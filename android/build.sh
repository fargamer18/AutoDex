#!/usr/bin/env bash
# Builds build/autodex.apk with the plain SDK tools and kotlinc. No Gradle, no libraries beyond the Kotlin stdlib.
set -euo pipefail
cd "$(dirname "$0")"
BT=${BUILD_TOOLS:-/opt/android-sdk/build-tools/36.1.0}
JAR=${ANDROID_JAR:-$HOME/.local/share/android-platform/android-36/android.jar}
K=${KOTLIN_HOME:-/var/tmp/autodex/kotlin/kotlinc}
KEY=${KEYSTORE:-autodex.keystore}; export KEYSTORE_PASS=${KEYSTORE_PASS:-autodex-dev}
rm -rf build; mkdir -p build
"$BT/aapt2" compile --dir res -o build/res.zip
# DEV_SERVER=http://HOST:PORT makes a development build: that one address is pre-filled and may use plain HTTP.
OVERLAY=""
if [ -n "${RELEASE:-}" ]; then
    # Tester build: HTTPS only, with no exception for the phone itself (adb reverse is a development tool).
    [ -z "${DEV_SERVER:-}" ] || { echo "RELEASE and DEV_SERVER cannot be combined"; exit 1; }
    mkdir -p build/rel/values build/rel/xml
    printf '<resources><bool name="release">true</bool></resources>\n' > build/rel/values/release.xml
    printf '<network-security-config><base-config cleartextTrafficPermitted="false" /></network-security-config>\n' > build/rel/xml/network.xml
    "$BT/aapt2" compile --dir build/rel -o build/rel.zip; OVERLAY="-R build/rel.zip"
elif [ -n "${DEV_SERVER:-}" ]; then
    case "$DEV_SERVER" in http://*:[0-9]*) ;; *) echo "DEV_SERVER must look like http://HOST:PORT"; exit 1;; esac
    H=${DEV_SERVER#http://}; H=${H%:*}
    mkdir -p build/dev/values build/dev/xml
    printf '<resources><string name="dev_server" translatable="false">%s</string></resources>\n' "$DEV_SERVER" > build/dev/values/dev.xml
    printf '<network-security-config><base-config cleartextTrafficPermitted="false" /><domain-config cleartextTrafficPermitted="true"><domain>127.0.0.1</domain><domain>%s</domain></domain-config></network-security-config>\n' "$H" > build/dev/xml/network.xml
    "$BT/aapt2" compile --dir build/dev -o build/dev.zip; OVERLAY="-R build/dev.zip"
fi
# Each commit gets a higher version code, so installing over an older build keeps the user's data.
# Releases pass VERSION_CODE and VERSION_NAME (android/version.properties via build-release.sh); other builds number by commit.
VC=${VERSION_CODE:-$(git rev-list --count HEAD 2>/dev/null || echo 1)}; VN=${VERSION_NAME:-0.1.$VC}
"$BT/aapt2" link -o build/raw.apk -I "$JAR" --manifest AndroidManifest.xml --proguard build/rules.pro \
    --min-sdk-version 33 --target-sdk-version 36 --version-code "$VC" --version-name "$VN" build/res.zip $OVERLAY --java build/gen --auto-add-overlay
"$K/bin/kotlinc" src build/gen -cp "$JAR" -jvm-target 17 -no-reflect -d build/classes.jar
# Compile-time-only annotations; absent at runtime by design.
echo '-dontwarn org.jetbrains.annotations.**' >> build/rules.pro
# JNI finds native methods by class and method name, so R8 must not rename them (android/src/Offline.kt).
echo '-keepclasseswithmembernames class * { native <methods>; }' >> build/rules.pro
java -cp "$BT/lib/d8.jar" com.android.tools.r8.R8 --release --min-api 33 --lib "$JAR" --pg-conf build/rules.pro \
    --output build build/classes.jar "$K/lib/kotlin-stdlib.jar"
# Reproducible: entries the zip step adds carry a fixed time (1980-01-01, as aapt2's own entries do). The commit time was
# used before, and the same sources then gave different bytes in the development and publication clones (reports/
# apk-reproducibility.md: the two version-100 APKs differ only in these timestamps and the signature over them).
T=${SOURCE_DATE_EPOCH:-315532800}
touch -d "@$T" build/classes.dex
(cd build && zip -qjX raw.apk classes.dex)
# NATIVE_LIB=.../libautodex.so (native/, built for aarch64-linux-android with the NDK; docs/offline-jni.md) adds on-device
# recognition. Stored uncompressed and 16 KB aligned, as Android 15 devices with 16 KB pages require. Untested until an NDK exists here.
ALIGN="-f 4"
if [ -n "${NATIVE_LIB:-}" ]; then
    mkdir -p build/lib/arm64-v8a && cp "$NATIVE_LIB" build/lib/arm64-v8a/libautodex.so && touch -d "@$T" build/lib/arm64-v8a/libautodex.so build/lib build/lib/arm64-v8a
    (cd build && zip -qX -0 raw.apk lib/arm64-v8a/libautodex.so); ALIGN="-f -P 16 4"
fi
"$BT/zipalign" $ALIGN build/raw.apk build/aligned.apk
# Development key. A release needs its own key, kept outside the repository: Android only accepts updates signed with the same one.
[ -f "$KEY" ] || keytool -genkeypair -keystore "$KEY" -storepass:env KEYSTORE_PASS -alias autodex -keyalg RSA -keysize 2048 -validity 10000 -dname "CN=AutoDex dev" 2>/dev/null
# Signing schemes pinned to what 0.1.0-alpha shipped with (v1 + v3, no v2/v4), so a new apksigner default cannot change
# the output. RSA signatures are deterministic: same input and key, same bytes.
"$BT/apksigner" sign --ks "$KEY" --ks-pass env:KEYSTORE_PASS --v1-signing-enabled true --v2-signing-enabled false \
    --v3-signing-enabled true --v4-signing-enabled false --out build/autodex.apk build/aligned.apk
"$BT/apksigner" verify build/autodex.apk && ls -lh build/autodex.apk
