# Security and privacy

## Reporting

This is a private beta in a **public** repository: issues are public, so never report a vulnerability in one. Contact the
owner privately with GitHub's private vulnerability reporting: Security tab → "Report a vulnerability"). Do not post exploit details, other people's data or tokens
in a public place. Please give the owner a reasonable time to fix it first. There is no bug bounty. Scope: the server, the
Android app and `libautodex`. Risk register: `reports/security-hardening.md` §12.

## In place (tests in `server/tests/api.rs` unless noted)

- Argon2id passwords. Unknown usernames cost the same hash, so login timing does not reveal them.
- 256-bit session tokens, stored only as SHA-256, 90-day expiry, revoked by logout. Changing the password ends every session.
- Deleting the account needs the password as well as a session.
- Every sighting query filters by owner; other users get 404.
- All SQL is parameterised. `format!` is used only with constants.
- Uploads: 12 MB per request, 8 MB and 16 MP per photo, dimensions checked before pixels are allocated, JPEG/PNG/WebP only,
  decoded by memory-safe Rust.
- Rate limits: register and login per address, login also per address and account, identify and all other calls per user.
  A full limiter table drops buckets that have refilled instead of refusing new clients (`limit.rs` tests).
- XP is computed on the server from an append-only ledger. Catch XP has a daily cap, and one vehicle pays for at most 3 catches a day.
- The region that sets tiers belongs to the account and changes at most once a week, so it cannot be picked per photo.
- Choosing an alternative over the model's first choice pays the lower of the two tiers.
- Duplicate photos are refused by perceptual hash, against the user's own claims and other users' last 90 days (band index,
  same results as a full scan).
- A claim must match that sighting's own predictions. Corrections need a moderator who is not the author.
- Variants are self-declared, so they never give XP.

## Privacy

- Photos stay on the phone, in app-private storage, with plates covered as soon as the server answers. Unidentified shots and
  camera captures left by a crash are deleted on the next start. The server has no route that returns an image.

- The server stores no photos, GPS, device identifiers or email. EXIF is dropped with the decoded image.
- Region is one of five coarse markets picked by the user.
- Account deletion removes everything tied to the account.
- Unclaimed identifications expire after a day for everyone, unless a correction is still pending.

## Training data poisoning

User submissions do not reach training: the server keeps no photos. Changing that requires, first, plate blurring that works,
explicit per-photo consent, moderator approval, per-user contribution limits and a held-out test set users cannot influence.

## Known gaps

- The plate detector misses some plates (recall in `reports/pilot.md`) and nothing detects faces, so sharing a card still
  needs the user's confirmation. Without `plates.onnx` the app falls back to hiding by hand.
- Development APKs allow plain HTTP to one LAN address; never distribute one. `android/build-release.sh` refuses to build
  a release with development settings and checks the APK: HTTPS only, not debuggable, no development address inside.
- Photographing a screen or a print is not detected.
- No password recovery, because no email is collected. A lost password means a lost account.
- Deleting an account also removes its photo hashes, so the same photos could be claimed by a new account.
- TLS is the proxy's job. Never expose the server port directly.
- The token is encrypted with the Android Keystore, and logout removes the account's photos (`reports/security-hardening.md`).
  Remaining items, by severity: `reports/security-hardening.md` §12.
- Registration on a server reachable from outside must use invitation codes (`AUTODEX_REQUIRE_INVITE=1`).

## Development requirements (every contributor and agent)

- **Secrets never enter git, issues or pull requests:** signing keys and passwords, database URLs and tokens (Turso, Vercel),
  GitHub tokens, `.env` files. The release key lives only on the owner's machine (`~/.local/share/autodex-release`) and its
  backups. CI uses no secrets.
- **No personal data in the repository:** no photos of people or readable plates, no real user databases, no personal email
  addresses or home paths. Test data is synthetic (`dev/seed.py`, `server/tests/`, `contracts/examples/`).
- **Guard:** install the hook (`git config core.hooksPath .githooks`); `tools/guard.sh` also runs on every pull request.
  Do not bypass it with `--no-verify`; if it is wrong, fix the guard in its own PR.
- **Server rules stay on the server:** XP, rarity, duplicates, claims, limits, moderation. New endpoints check ownership on every
  row (`WHERE ... user_id = ?`) and return 404 for other users' data, are rate-limited when they cost CPU or create rows, and get
  an access test in `server/tests/api.rs`.
- **Input limits first:** sizes and dimensions are checked before memory is allocated; new upload paths reuse `core::decode`.
- **SQL:** parameters only; `format!` only with constants.
- **Logging:** never log tokens, passwords, image bytes, EXIF or anything that identifies a device. Internal error details go
  to the server log, not the client.
- **Android:** tokens only through `Tokens.kt` (Keystore AES-GCM); no new permissions without discussion (the app does not
  request CAMERA; it uses the system camera); release builds stay HTTPS-only and non-debuggable.
- **Dependencies:** new runtime dependencies need the owner's approval and a licence check (permissive only); keep `--locked`.
- **Security changes** (auth, sessions, limits, uploads, JNI, token storage) need a test that fails without the change, and a
  line in `docs/KNOWN-ISSUES.md` or the risk register if something remains open.
