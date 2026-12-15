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

## 0.1.2-alpha (102) release candidate, 2026-12-15 10:49 (EMULATOR, Android 15 x86_64)

Owner approved two temporary single-use invitation codes on the isolated test backend. Inputs: the draft's own 100 APK
(`2fed8d6a…`), the exact candidate `AutoDex-v0.1.2-alpha.apk` (`3084832f…`, reports/apk-reproducibility.md), and a
development build at version code 200 signed with the development key.

| Check | Result |
|---|---|
| Release 100 installs on a clean device; version code 100 | pass |
| No server pre-filled; alpha label; `http://` and loopback refused | pass |
| Registration without an invitation refused | pass, **but not meaningful**: see below |
| Registration with an invitation | **fail: test backend down** |
| Development-model note shown | **fail: no account** (follows from the above) |
| 102 (same key) installs over 100 | installed (`Success`); the check failed only because it expected version 101 (test fixed) |
| Session kept across the update | skipped (no account) |
| Development build (other key) refused over the release | pass: `INSTALL_FAILED_UPDATE_INCOMPATIBLE` (signatures) |

**The test backend is down.** Every endpoint (`/healthz`, `/v1/about`, `/v1/auth/register`) returns HTTP 500
`FUNCTION_INVOCATION_FAILED` from Vercel; the deployment (created 2026-12-14 00:43, last verified 25/25 on 2026-12-14) has not
changed, the Turso database is reachable and its token has no expiry, free-tier usage is under 50%, and Vercel returned no
runtime log records. Redeploying an internet-facing service needs the owner's approval, so it was not done. The earlier
refusal checks (here and in the 09:41-09:47 runs) also pass against a dead backend; `release-test.sh` now refuses to run
unless `/healthz` answers 200.

Cleanup: neither code was used and no account exists on the test database (checked: 0 users); both codes were revoked
(`set-invite-uses … 0`) and the local file holding them was shredded. No real beta-tester invitation was touched.

Still to run once the backend works: registration with an invitation, the session kept across 100 -> 102, claim,
logout/login and account deletion (about 5 minutes; two new codes needed).
