# Changelog

Version codes rise by one with every release (`android/version.properties`). Each release lists what was tested, and where.

## Unreleased (development only, no app change)

- Server: database layer moved from rusqlite to libSQL (local file or Turso). No change to any route or response (contract
  test). New: `migrate` and `load-catalog` commands, shared database rate limits (`AUTODEX_LIMIT_SECRET`), platform
  address header (`AUTODEX_IP_HEADER`), schema migration 2 (`rate_limits`).
- Vercel test backend: `deploy/vercel/` (function, config, allowlist deploy script), live at autodex-beta.vercel.app with
  the development model; `dev/verify_deployment.py` end-to-end checks (25 pass).
- Collaboration workspace: AGENTS.md / CLAUDE.md, onboarding, development, API, ML, deployment, catalogue and known-issues
  documents; documents moved under `docs/` and `reports/`.
- Server: development fake model (`AUTODEX_FAKE_MODEL=1`, loopback only) and an API contract test against
  `contracts/examples/`. No change to any route or response.
- `dev/` tools (fake-model server, seed data, mock API server), `tools/guard.sh` with a pre-commit hook and a PR check,
  `ops/publish.sh` for the owner's publication sync.

## 0.1.0-alpha (version code 100), unreleased draft

First private beta build.

### Added
- Recognition of 24 car models on the server (MobileNetV3-Large FP16, 8.8 MB). Top three answers, or "not recognised".
- Camera and gallery capture with 1 to 4 angles. Plates covered on cards.
- Pokédex grouped by make, garage, cards, corrections with moderator review, friends, friends-only leaderboard with regions,
  achievements and challenges.
- Accounts without email. Invitation codes for registration. Sign out everywhere, password change, account deletion.
- "Experimental alpha" labels, supported-car count, app and model version, and an issue link in the app.

### Security
- Session token encrypted with AES-256-GCM using an Android Keystore key. No backup or device transfer of app data.
- Logout warns, deletes the account's photos from the phone, and revokes the session on the server (retried if offline).
- Release builds: HTTPS only, not debuggable, reproducible, signed with the release key.
- Server: rate limits, at most 10 sessions per account, daily XP cap, 3 paid catches of one car per day, duplicate-photo index,
  account-bound region. Details: reports/audit-2026-12-13.md, reports/security-hardening.md.

### Tested
- Host: server (6 unit, 23 API tests), core, native (Rust tests and JNI on a host JVM, 19 checks), app policy tests.
- **Emulator**, previous build 0.1.19: 42 of 42 checks. **This build has not been run on an emulator or a phone yet.**

### Known issues
- No public server yet. See docs/beta-release.md.
- Wrong answers between neighbouring generations (README, "Known recognition errors").
