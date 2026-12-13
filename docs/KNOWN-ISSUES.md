# Known issues, limitations and technical debt

Updated 2026-12-14. Sources: [reports/audit-2026-12-13.md](../reports/audit-2026-12-13.md), [reports/security-hardening.md](../reports/security-hardening.md) §12,
[docs/beta-release.md](beta-release.md), [reports/phase2.md](../reports/phase2.md). When you fix or find one, update this file in
the same pull request. Each open item has a GitHub issue on the project board.

## Not verified yet (highest priority)

- **The current Android build has not run on any emulator or phone.** The 2026-12-13 audit and hardening changes compile
  and pass host tests; `android/hardening_test.py` and the release test plan (docs/beta-release.md) are prepared, not run.
- No phone (ARM64) figures at all: app latency, memory, camera round trip, native recognition speed.
- No street-photo accuracy: all accuracy figures are on Wikimedia Commons photos.
- The JNI library is built and tested for x86_64 Linux only (no NDK installed): Android build, packaging and 16 KB alignment untested.

## Recognition

- 24 cars. Neighbouring generations and same-era Land Cruiser / Patrol are confused (README).
- 16.9% of unsupported cars are accepted as a supported one; 22.9% of supported cars are turned away (Commons test).
- Lookalikes are the main source of false acceptances (Lexus LX J200: 42% accepted; its nearest supported car is the Land Cruiser J200).
- The plate detector misses about 15% of legible plates; nothing detects faces. Card sharing asks for confirmation.
- Photographing a screen or a print, and crops beyond the duplicate-hash distance, are not detected.

## Product

- No public server: nothing for testers to connect to. Hosting is an owner decision.
- No password recovery (no email collected): a lost password is a lost account.
- No offline recognition in the app yet.
- Rarity tiers are editorial, not measured.

## Security and privacy (low severity unless noted; register in reports/security-hardening.md §12)

- Self-declared region can be false (visible to friends).
- Several accounts per person are possible (registration limited per address; IPv6 /48 holds many /64s). Invitations mitigate.
- Sighting ids can be reused after expiry (no `AUTOINCREMENT`); interacts with leftover correction photos on the phone.
- A photo kept for a correction stays on the phone after the server rejects it (needs a sync step).
- Deleting an account removes its photo hashes, so the same photos could be claimed by a new account.
- No idle session timeout (90-day expiry; password change revokes all).
- A moderator's correction of an already claimed entry does not adjust catch XP already paid (moderators are trusted).
- The rule that an alternative pays the lower tier costs honest users XP when the model ranked their car second.
- Development APKs allow plain HTTP to one address: never distribute one (the release script refuses development settings).

## Backend and scaling

- One SQLite connection: at 10,000 vehicles the full `/v1/pokedex` holds it for about 170 ms (measured, debug build).
- `/v1/challenges` returns every set (199 KB at 10,000 vehicles); needs paging.
- Rate limiter, semaphores and caches are per process: fine for one server, not for serverless (docs/DEPLOYMENT.md §3).
- The catalogue is reloaded at every start (cheap locally; costly on serverless).

## Technical debt

- Comments in `ml/data.py`, `ml/plates.py`, `ml/evaluate.py`, `ml/phase2_report.py` still name `server/src/vision.rs` (now
  `core/src/lib.rs`); left alone while the distillation pipeline uses those scripts.
- `android/emu_test.py` needs the owner's pilot test photos; contributors cannot run the full UI suite yet.
- `reports/distillation.md` reflects the run before its first epoch; it is regenerated when the run finishes.
- No licence chosen; contributions cannot be accepted under a licence until one is.
- Dependency licence texts are not yet bundled with binaries (needed before any distribution beyond collaborators).
- GitHub Actions host tests are manual only (free-minute budget on a private repository).

## Owner decisions pending

Hosting; licence; model weight redistribution rights (ImageNet start, CC BY-SA training photos); release key backup; tester
access model (personal repo = write access); public project URL for the Wikimedia User-Agent; street photos; disk space;
approval for further training and for lifting the 24-class cap.
