#!/bin/sh
# Verifies one backup copy of the release key (docs/beta-release.md, "Release key backup"). Reads an encrypted archive made
# by the documented command, decrypts it into a private tmpfs folder, checks that keytool opens it with the release key
# password and that the certificate fingerprint is the documented one, then deletes the decrypted copy. Prints only
# "ok" or what failed: never a password, path content or key material. Nothing is uploaded.
#   ops/check_key_backup.sh /media/usb/autodex-release-key.tar.gpg
set -eu
WANT="65:09:90:D9:47:5A:FE:B2:E5:57:26:2C:91:05:64:3F:A4:90:B3:AB:DC:32:82:EC:60:AD:05:E5:AB:21:57:20"
A=${1:?usage: check_key_backup.sh ARCHIVE}; [ -f "$A" ] || { echo "no such archive"; exit 1; }
T=$(mktemp -d "${XDG_RUNTIME_DIR:-/tmp}/keycheck.XXXXXX"); chmod 700 "$T"; trap 'rm -rf "$T"' EXIT INT TERM
gpg --quiet --decrypt "$A" | tar -x -C "$T" || { echo "FAILED: could not decrypt or unpack"; exit 1; }
K=$(find "$T" -name autodex-release.jks | head -1); [ -n "$K" ] || { echo "FAILED: archive has no autodex-release.jks"; exit 1; }
if [ -z "${KEYSTORE_PASS:-}" ]; then printf 'release key password: ' >&2; stty -echo; read -r KEYSTORE_PASS; stty echo; echo >&2; fi
got=$(keytool -list -v -keystore "$K" -storepass "$KEYSTORE_PASS" -alias autodex 2>/dev/null | sed -n 's/^[[:space:]]*SHA256: //p' | head -1)
[ -n "$got" ] || { echo "FAILED: keytool could not open the key with this password (or alias autodex is missing)"; exit 1; }
[ "$got" = "$WANT" ] || { echo "FAILED: certificate fingerprint differs from docs/beta-release.md"; exit 1; }
echo "ok: alias autodex, certificate SHA-256 matches"
