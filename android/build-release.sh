#!/usr/bin/env bash
# Signed release APK for testers: android/dist/AutoDex-v$VERSION_NAME.apk and SHA256SUMS.txt.
# The release key and its password live outside the repository (docs/beta-release.md). Nothing here uploads anything.
set -euo pipefail
cd "$(dirname "$0")"
[ -z "${DEV_SERVER:-}" ] || { echo "refusing: DEV_SERVER is set; development builds allow plain HTTP"; exit 1; }
# shellcheck disable=SC1091
. ./version.properties
KEYDIR=${AUTODEX_RELEASE_DIR:-$HOME/.local/share/autodex-release}
KEY=$KEYDIR/autodex-release.jks
[ -f "$KEY" ] || { echo "no release key at $KEY (docs/beta-release.md: create it once and back it up)"; exit 1; }
if [ -z "${KEYSTORE_PASS:-}" ]; then
    if [ -f "$KEYDIR/password" ]; then KEYSTORE_PASS=$(cat "$KEYDIR/password"); else read -rsp "release key password: " KEYSTORE_PASS; echo; fi
fi
export KEYSTORE_PASS
# A release is built from a commit, so it can be rebuilt from the same sources.
git diff --quiet HEAD -- . ../core ../native || { echo "refusing: uncommitted changes in android/, core/ or native/"; exit 1; }
# Pinned toolchain (toolchain.lock): the same tools give the same bytes.
BT=${BUILD_TOOLS:-/opt/android-sdk/build-tools/36.1.0}; K=${KOTLIN_HOME:-/var/tmp/autodex/kotlin/kotlinc}
JAR=${ANDROID_JAR:-$HOME/.local/share/android-platform/android-36/android.jar}
grep -v '^#' toolchain.lock | sed "s#  BT/#  $BT/#; s#  K/#  $K/#; s#  JAR/android.jar#  $JAR#" | sha256sum -c --quiet - \
    || { echo "refusing: toolchain differs from android/toolchain.lock"; exit 1; }
java -version 2>&1 | head -1 | grep -q '"17.0.20.1"' || { echo "refusing: java is not 17.0.20.1 (toolchain.lock)"; exit 1; }
"$K/bin/kotlinc" -version 2>&1 | grep -q 'kotlinc-jvm 2.5.0 ' || { echo "refusing: kotlinc is not 2.5.0 (toolchain.lock)"; exit 1; }
zip -v | sed -n 2p | grep -q 'Zip 3.0' || { echo "refusing: zip is not Info-ZIP 3.0 (toolchain.lock)"; exit 1; }
export SOURCE_DATE_EPOCH=315532800
RELEASE=1 VERSION_CODE=$VERSION_CODE VERSION_NAME=$VERSION_NAME KEYSTORE=$KEY ./build.sh >/dev/null
APK=build/autodex.apk
# Release checks: signed with the release key, not debuggable, HTTPS only, no development address inside.
"$BT/apksigner" verify --print-certs "$APK" | grep -q "CN=AutoDex release" || { echo "not signed with the release key"; exit 1; }
if "$BT/aapt2" dump xmltree --file AndroidManifest.xml "$APK" | grep -q debuggable; then echo "debuggable"; exit 1; fi
"$BT/aapt2" dump xmltree --file res/xml/network.xml "$APK" | grep -q 'cleartextTrafficPermitted.*=false' || { echo "cleartext allowed"; exit 1; }
if "$BT/aapt2" dump xmltree --file res/xml/network.xml "$APK" | grep -q 'domain-config'; then echo "network config has a development exception"; exit 1; fi
if unzip -p "$APK" resources.arsc classes.dex | grep -aqE '10\.0\.2\.2|192\.168\.|http://[0-9]'; then echo "a development address is embedded"; exit 1; fi
"$BT/aapt2" dump badging "$APK" | grep -q "versionCode='$VERSION_CODE'" || { echo "wrong version code"; exit 1; }
mkdir -p dist; OUT=dist/AutoDex-v$VERSION_NAME.apk; cp "$APK" "$OUT"
# One checksum file per version: rebuilding one release no longer overwrites the record of another.
(cd dist && sha256sum "AutoDex-v$VERSION_NAME.apk" > "SHA256SUMS-$VERSION_NAME.txt")
# Build record: what was built, from which commit, with which tools (no secrets).
{ echo "version_name=$VERSION_NAME"; echo "version_code=$VERSION_CODE"; echo "commit=$(git rev-parse HEAD)"
  echo "tree=$(git rev-parse HEAD^{tree})"; echo "sha256=$(sha256sum "$OUT" | cut -d' ' -f1)"; echo "size=$(stat -c %s "$OUT")"
  echo "source_date_epoch=$SOURCE_DATE_EPOCH"; echo "java=$(java -version 2>&1 | head -1)"; echo "kotlinc=$("$K/bin/kotlinc" -version 2>&1 | tail -1)"
  echo "build_tools=$(basename "$BT")"; echo "signer=$("$BT/apksigner" verify --print-certs "$OUT" | grep -m1 'SHA-256 digest' | sed 's/.*: //')"
} > "dist/BUILD-$VERSION_NAME.txt"
echo "built $OUT ($(stat -c %s "$OUT") bytes), version $VERSION_NAME ($VERSION_CODE)"
cat "dist/SHA256SUMS-$VERSION_NAME.txt" "dist/BUILD-$VERSION_NAME.txt"
"$BT/apksigner" verify --print-certs "$OUT" | grep -E "SHA-256 digest" | head -1 | sed 's/^/signing certificate /'
