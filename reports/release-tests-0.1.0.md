# Release tests, 0.1.0-alpha (2026-12-15): partial, EMULATOR

**All figures and results here are EMULATOR results:** Android 15 x86_64 under KVM on the PC (2 vCPU, 2 GB), clean
device (`-wipe-data`), via `android/release-test.sh` → `android/release_test.py`. Nothing here is a phone (ARM64) result.
Backend: the Vercel + Turso test backend over HTTPS (development model; address not published).

**Tested APK:** the file attached to the GitHub draft release v0.1.0-alpha (downloaded; SHA-256 `2fed8d6a…0e26` equals the
draft's own `SHA256SUMS.txt`). Version code 100, 57,947 bytes, signed by `CN=AutoDex release` (certificate SHA-256
`65:09:90:d9…57:20`, as documented). `apksigner verify`: valid, APK Signature Scheme v3 (minSdk 33, so v1/v2 are not
needed). The draft release was not changed.

## Result: 9 passed, 0 failed, 2 skipped (`artifacts/emulator/release-20261215-094733.json`)

| Plan item (docs/beta-release.md) | Check | Result |
|---|---|---|
| 1. Clean install, HTTPS only | release APK installs on a clean device; version code 100 | pass |
| | no server address pre-filled in the release build | pass |
| | alpha label on the login screen | pass |
| | `http://` server refused; `http://127.0.0.1` refused | pass, pass |
| 3. Auth | registration **without** an invitation refused over HTTPS | pass |
| | registration **with** an invitation | **skipped**: no invitation code |
| 2. Upgrade | release candidate 101 (same key, built from `53b1a69`) installs over draft 100 | pass |
| | session kept across the update | **skipped**: no account |
| | development build (other key) refused over the release | pass (`INSTALL_FAILED_UPDATE_INCOMPATIBLE`) |
| 6. Signature | apksigner, certificate, size | pass (above) |

Not run in this session: login/logout/sign-out-everywhere/password change/deletion, the development-model claim, cold start
and identify latency (all need an account on the test backend); network-failure cases (item 5); recognition through the
emulator on the release build (item 4; the development build passed 43/43 earlier today, `artifacts/emulator/20261215-011624.json`).

## Findings

1. **Test setup, fixed:** the first run tried the development build (version code 59) over 101, and Android refused it as a
   **downgrade** before comparing keys, so the key check never ran. Rerun with a development build at version code 200 (test
   only): refused for the right reason, signature mismatch. `release_test.py` now runs the install checks even without an
   account.
2. **Two different version-100 builds exist:** `android/dist/AutoDex-v0.1.0-alpha.apk` (built 2026-12-13 04:25) has the
   same version, key and size as the draft's APK but a different SHA-256 (`1753…`). Builds are not byte-reproducible, and
   `build-release.sh` overwrites the shared `dist/SHA256SUMS.txt` (restored here from the draft's file). Issue filed.

## To finish the plan (owner)

The remaining items need **two single-use invitation codes on the test backend**. AGENTS.md section 7 requires the owner's
approval to create invitation codes. With them, `AUTODEX_TEST_INVITES=c1,c2 RED_PHOTO=… APK_RELEASE=… APK_NEXT=… APK_DEV=…
android/release-test.sh` runs registration, the session-kept check, claim, logout/login and deletion in about 5 minutes.
Network-failure cases and the Galaxy A55 run (item 7) remain manual.
