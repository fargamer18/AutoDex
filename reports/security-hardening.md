# Security hardening, 2026-12-13 (second pass)

Follows `reports/audit-2026-12-13.md`. Approved by the owner: delete account data on logout, and encrypt the session token with
the Android Keystore. The distillation run was not touched. Tests were built in a separate target directory at `nice 19`,
and the emulator was not started.

Verification status: **host-tested** means it ran on this PC and passed. **Prepared** means the test is written but needs
the emulator (`android/hardening_test.py`, after training).

## 1. Local data on logout (approved decision 1)

- Logout deletes AutoDex's own copies for the account: garage photos, thumbnails, shots not yet identified, and shared or
  capture temporary files (`wipeLocal`). The gallery and the server's catches and XP are untouched.
- If anything would be lost, a dialog says what first: shots not yet identified, which were never sent, and garage photos.
  It also says that photos taken with AutoDex's camera exist only in AutoDex. Text and logic are in `Policy.logoutWarning`.
- An expired or revoked session (401) is not a logout. Photos are kept and tagged with their account (`photos_owner`). If
  a different account then signs in, they are deleted first (`Policy.otherAccount`).
- Account deletion and "Sign out everywhere" clean up the same way.
- Status: the policy is host-tested (`android/test/run.sh`, 29 checks). Deleting files on a device is prepared.

## 2. Token at rest (approved decision 2)

- `SecretStore` (`android/src/Tokens.kt`) uses AES-256-GCM with a non-exportable Android Keystore key and a random 96-bit
  IV. The stored value is base64(IV ‖ ciphertext ‖ tag) under `token.enc`. The slot name is bound as associated data, so
  the pending-revocation blob cannot be swapped in as the live token.
- Migration: a plaintext `token` from earlier versions is encrypted on first read, and the plaintext is removed.
- Key invalidation, a missing key (for example, preferences restored on another phone), a bad tag or corrupt base64 all
  make the value unreadable. It is then deleted and the user signs in again. The app never crashes over it, and never falls
  back to plaintext. If the Keystore refuses to encrypt, the token stays in memory only.
- Backups: `allowBackup="false"` and `fullBackupContent="false"`. New: `dataExtractionRules` excludes every domain from
  both cloud backup and **device-to-device transfer**, which `allowBackup="false"` alone does not stop on Android 12+.
- Logs: no token, password or URL is logged anywhere. The only app log tag is `AutoDexPerf`, which carries numbers only. Checked by grep.
- Status: compiles. On-device encryption is prepared: the test checks that no 64-hex token is in the preferences file.
  **It has not run.**

## 3. Logout revokes the server session

- Logout sends `POST /v1/auth/logout`. If the phone is offline, the token is kept encrypted as a "pending revocation" and
  sent at the next start or login. It is forgotten once the server answers, with 204 or with 401 (already ended).
- New: `POST /v1/auth/logout-all` ("Sign out everywhere" under Me).
- Status: the server side is host-tested. The offline retry is prepared.

## 4. Session expiry, rotation and revocation

| Property | Behaviour |
|---|---|
| Token | 256 bits from the OS RNG. Only its SHA-256 is stored. |
| Expiry | Absolute 90 days, checked in SQL on every request. No cache, so revocation takes effect at once. |
| Revocation | Logout (this session), logout-all, password change (all sessions, new token), account deletion (cascade). |
| Number of sessions | **New:** at most 10 per account. A new login ends the one closest to expiry. |
| Rotation | None. One bearer token over TLS, and no refresh tokens. Rotating on use would race between concurrent requests and gains little while revocation is immediate. |
| Cleanup | Expired hashes are deleted when any session is created. |

Tests: `sessions_are_capped_and_can_all_be_ended`, `password_change_ends_every_session`, `every_private_route_needs_a_live_session`
(the 6 new routes are included).

Open item: an idle timeout (for example, 30 days unused) would need a write on every request on the single connection.
Deferred.

## 5. Concurrent claims

Every claim is one `BEGIN IMMEDIATE` transaction run while holding the single connection's mutex. Two claims therefore
cannot interleave: each sees the other's committed duplicate-index rows, XP and achievements.

`concurrent_claims_cannot_bypass_limits` checks this on a 4-thread runtime:
- 8 sightings with the same photo, claimed at once: exactly 1 succeeds.
- 10 distinct photos of one car, starting from 995 catch XP, claimed at once: catch XP ends at exactly 1,000, `first_catch`
  is paid once, and at most 3 catches pay.

If a read-only connection pool is added later (audit open item 8), claims must stay on the single writer.

## 6. Diminishing returns and region changes

**Repeat catches** (3 paid catches of one vehicle a day): the cost to a genuine spotter is small. A repeat is worth a tenth
of the tier, so a fourth Land Cruiser J70 in the GCC in one day loses 1 XP, and a fourth Ferrari 458 loses 25. First
catches of every vehicle, and all achievements, are unaffected. **Kept as is.** A gentler curve (for example, halving after
the third) is an option if testers find the cutoff abrupt.

**Region** (weekly changes): the lock limits how often a region changes, not whether it is true. A GCC resident can still
declare "Elsewhere" and get the higher global tiers. Location is not collected, by design, so the server cannot check.
What was done, without penalising travellers:
- **The region is now shown on friends' leaderboards** (`/v1/leaderboard` and the Friends screen). Leaderboards are
  friends-only, so a false region is visible to exactly the people it would mislead.
- Not done: paying the minimum tier across regions. That would penalise genuine locals where a car really is rarer
  (Mustang I: GCC 5, global 4).

Residual risk: Low. XP is per account and only visible to friends.

## 7. Duplicate-photo index compared with the original

`game::tests::indexed_check_matches_the_original` compares the indexed check with the original full-scan SQL from commit
916b4d8, kept verbatim in the test. It runs 12 databases × 300 queries, with these cases:
- Random hashes.
- Hot band values: 0, all ones, a zeroed low band, a filled high band.
- `i64::MIN` and `i64::MAX`.
- Distances 0 to 8, weighted to the thresholds 3/4 and 6/7.
- Photos either side of the 90-day window.
- Unclaimed sightings, which must be ignored.
- Sightings with up to 4 photos.

Both outcomes must each cover at least 600 queries. The test passes.

**Mutation check:** changing the band query's `<= 3` to `< 3` makes it fail at round 0, query 8. The code was restored and
re-run. A second test (`band_lookup_equals_full_scan`, 4,000 queries) compares the SQL- and Rust-computed band keys.

## 8. JNI boundary

| Concern | Handling | Tested (`native/test-jvm.sh`, `-Xcheck:jni`, 19 checks) |
|---|---|---|
| Null array, null element, null string | Error, then an exception | yes |
| 0 photos or more than 4 | Error, then an exception | yes |
| A photo over 8 MB | Refused **before** copying from the Java heap | yes |
| Garbage bytes | Decoder error, then an exception (the decoder is fuzzed in core's tests) | yes |
| Invented, stale or repeated handle | **New:** handles are keys in a registry, not pointers, so this is an exception, not undefined behaviour | yes (zero, +1000, after close, double close, -1) |
| `close` while another thread identifies | **New:** the engine is reference-counted and freed after the last call | yes (4 threads × 6 calls, close part-way: 24 calls all accounted for, no crash) |
| Integer overflow | Lengths come from `GetArrayLength` (non-negative i32, clamped), sizes ≤ 8 MB, threads clamped to 1-4 | by review |
| Rust panic | `catch_unwind` at every export, then an exception. The release profile keeps `panic = "unwind"`. | by review (no panic path could be triggered) |
| Pending Java exception | Checked after `GetByteArrayRegion`. `throw` does nothing if one is already pending. | yes (via the error paths) |
| Non-ASCII text in the modified-UTF-8 API | Results must be ASCII. Error messages are made ASCII. | by review |

**Not recoverable, and not claimed to be:**
- Allocation failure, since Rust aborts the process. Bounded inputs (4 × 8 MB, decode limits) mean this needs a device
  that is already out of memory.
- Stack overflow.
- A fault inside native code.
- A JVM or ART bug.

Any of these kills the app process. Only the Kotlin side's catch around `IllegalStateException` is recoverable.

Remaining `unsafe`: the ten function-table calls and their arguments. Each slot was checked against `jni.h`.

## 9. Android regression tests for the 16 audit fixes

| Fix | Where it is tested |
|---|---|
| 1 region, 2 alternative tier, 3 repeat limit, 5 password change, 6 delete needs password, 10 expiry, 15 migration | `android/hardening_test.py` through the emulator backend (prepared), and `server/tests/api.rs` (host-tested) |
| 4 achievements and cap, 7 limiter, 8 duplicate index, 9 sets per claim | Host only (Rust). The prepared suite lists them as SKIP with the test name. |
| 11 Garage memory | Prepared: 300 claimed entries with local photos, 25 flings, then PSS under 150 MB and the process alive |
| 12 share intent | Prepared on device: `file://` and own-provider `SEND` intents add no photo. Host-tested: `PolicyTest`. |
| 13 server address | Host-tested: `PolicyTest`, 17 address cases |
| 14 response limit | Code review only. It needs a hostile server. |
| 16 systemd unit | `systemd-analyze verify` (host) |
| New: token at rest, backup flags, logout cleanup and warning, revocation, grouped Pokédex | Prepared (`hardening_test.py`) |

Run it after training, with a release server built from this commit:
`cargo build --release --manifest-path server/Cargo.toml && TEST=android/hardening_test.py android/emu.sh`.

## 10. NDK and Android JNI build plan (nothing downloaded)

Already here:
- rustup 1.99.0 in `/var/tmp/autodex/rustup` (745 MB, with aarch64-musl std).
- `/opt/android-sdk/tools/bin/sdkmanager`.
- build-tools 36.1.0 and the android-36 platform.

| Step | Command | Disk |
|---|---|---|
| 1. Pick the NDK | `sdkmanager --list \| grep "ndk;"`. Choose the newest stable LTS, write its revision in `native/NDK_VERSION`, and check `source.properties` after install | |
| 2. Install the NDK | `sdkmanager --sdk_root=/var/tmp/autodex/sdk "ndk;<rev>"` | download about 0.7 GB, installed about 2.0 to 2.5 GB |
| 3. Rust target | `RUSTUP_HOME=/var/tmp/autodex/rustup rustup target add aarch64-linux-android` (x86_64-linux-android as well, for the emulator) | about 0.2 GB each |
| 4. Build | Linker `aarch64-linux-android33-clang`, `-Wl,-z,max-page-size=16384`, `cargo build --release --target aarch64-linux-android` in a separate target directory (docs/offline-jni.md) | about 1 to 1.5 GB of build cache |
| 5. Package | `NATIVE_LIB=… android/build.sh` | `.so` estimated at 3 to 6 MB |
| Peak total | | **about 4 to 5 GB.** Free now: about 8.7 GB. Do it after the run, and delete the NDK zip and build cache afterwards. |

Reproducibility: pin the NDK revision, the Rust toolchain (1.99.0), `native/Cargo.lock` and `--locked`, and record the
`.so` SHA-256 with each APK. An x86_64 build is for the emulator only. The emulator's figures are never ARM64 figures.

## 11. Licences and SBOM

`python3 ops/sbom.py` writes `docs/sbom.cdx.json` (CycloneDX 1.5): 205 components, 142 of them in shipped binaries (the
Rust crates of the server and libautodex, and the Kotlin standard library in the APK).
- Rust: all permissive (MIT, Apache-2.0, BSD, Zlib, Unlicense, BSL-1.0, Unicode-3.0). `r-efi` lists LGPL-2.1+ only as one
  of three alternatives (MIT or Apache-2.0 available), and is UEFI-only. SQLite is public domain.
- APK runtime: kotlin-stdlib (Apache-2.0). Shipping it requires keeping its notice.
- Python (training only, never shipped): permissive, except `certifi` and `tqdm` (MPL-2.0, file-level copyleft, unmodified
  here) and the NVIDIA CUDA wheels (proprietary EULA, local use only).
- Model weights (open, owner decision): the MobileNetV3 ImageNet initialisation and the model trained on Commons photos
  (CC BY / BY-SA). Redistribution is unresolved, so no weights may be published. DINOv2 is Apache-2.0 and used locally only.

## 12. Remaining vulnerabilities

| # | Issue | Severity | Exploitability | Priority |
|---|---|---|---|---|
| 1 | Self-declared region can be false (§6). Visible to friends now. | Low | Easy, small gain | Monitor |
| 2 | Several accounts per person. Registration is limited per address, and one IPv6 /48 holds many /64s. | Low (friends-only leaderboard) | Moderate | Invite codes for the beta, then a coarser limit |
| 3 | Photographing a screen or print, and recrops beyond the dHash distance | Medium (game integrity) | Easy | After the beta: a learned near-duplicate embedding |
| 4 | Prepared device tests not yet run (encryption, cleanup, Garage memory) | Unknown until run | | **High:** first job after training |
| 5 | Sighting ids reused after expiry (no AUTOINCREMENT). It interacts with leftover correction photos (audit item 3). | Low | Not attacker-controlled | Table rebuild with the next migration |
| 6 | Leftover photos of rejected corrections stay on the phone | Low (own data, own phone) | | Sync step |
| 7 | No idle session timeout | Low | Needs a stolen token, which a password change revokes | Deferred |
| 8 | One database connection: long reads block claims at 10,000 vehicles | Low (availability) | Needs a large catalogue | When the catalogue grows |
| 9 | Fatal native errors (§8) kill the app | Low | Needs an out-of-memory device | Accepted |
| 10 | Model weight redistribution rights | Legal blocker for publishing weights or an offline model | | Owner decision |
| 11 | Development APKs allow plain HTTP to one LAN address | Medium if distributed | Only if a development APK reaches testers | Release script refuses development settings (beta release) |
