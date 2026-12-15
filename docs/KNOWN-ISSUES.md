# Known issues, limitations and technical debt

Updated 2026-12-14. Sources: [reports/audit-2026-12-13.md](../reports/audit-2026-12-13.md), [reports/security-hardening.md](../reports/security-hardening.md) §12,
[docs/beta-release.md](beta-release.md), [reports/phase2.md](../reports/phase2.md). When you fix or find one, update this file in
the same pull request. Each open item has a GitHub issue on the project board.

## Not verified yet (highest priority)

- Emulator regression and release testing: see reports/release-testing-2026-12-14.md for what ran, passed, failed and was
  skipped. Nothing has run on a phone since 2026-12-13.
- No phone (ARM64) figures at all: app latency, memory, camera round trip, native recognition speed.
- No street-photo accuracy: all accuracy figures are on Wikimedia Commons photos.
- The JNI library is built and tested for x86_64 Linux only (no NDK installed): Android build, packaging and 16 KB alignment untested.

## Recognition

- 24 cars. Neighbouring generations and same-era Land Cruiser / Patrol are confused (README).
- 16.9% of unsupported cars are accepted as a supported one; 22.9% of supported cars are turned away (Commons test).
- Lookalikes are the main source of false acceptances (Lexus LX J200: 42% accepted; its nearest supported car is the Land Cruiser J200).
- No plate detector is deployed (rights unresolved): users cover plates by hand before upload. The undeployed ImageNet-start
  detector misses about 15% of legible plates; a from-scratch one is prepared, not trained. Nothing detects faces.
- Catalogue vehicles imported from Wikidata cannot be recognised from photos (browse and correction only), and many lack
  production years or body type because Wikidata has none for them; values are never filled in by hand.
- The distilled random-start classifier is not good enough to replace the baseline (reports/distillation-comparison-2026-12-14.md).
- Photographing a screen or a print, and crops beyond the duplicate-hash distance, are not detected.

## Product

- Test backend only: the Vercel test backend (address not published) runs the development model (meaningless answers) until the model
  hosting rights are settled, and no tester is invited. See docs/DEPLOYMENT.md section 3.
- Vercel: the Rust runtime is in beta and `vercel logs` shows no records for the function; Hobby is non-commercial only.
- Vercel: every database statement is a network round trip (about 4 ms), so claims take about 200 ms in the function
  against about 2 ms on the standalone server.
- The general flood limit (120 requests a minute per user) is per instance on Vercel; the account and resource limits are
  shared through the database.
- Standalone server: database calls now run on the async workers through libsql instead of the blocking pool. The
  10,000-vehicle test is unchanged (reports/scalability.md figures, rerun 2026-12-14), but the identify throughput benchmark
  with the real model has not been rerun on this build.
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

- `/v1/pokedex` is paged (200 by default, 500 at most) and `/v1/challenges` lists only started sets or one make
  (10,000-vehicle release-build timings: pokedex page 0.8 ms, makes 0.9 ms, search 0.9 ms, challenges 13 ms for a user with
  600 catches across every make).
- Set totals now include catalogue-only vehicles, so "complete a make" needs moderator-approved corrections for most cars.
  Whether sets should count only recognisable cars is an open game-design question.
- Rate limiter, semaphores and caches are per process: fine for one server, not for serverless (docs/DEPLOYMENT.md §3).
- The standalone server reloads the catalogue at every start (unchanged rows are not rewritten). Serverless never loads it;
  `autodex-server load-catalog` runs from the owner's machine.

## Technical debt

- Comments in `ml/data.py`, `ml/plates.py`, `ml/evaluate.py`, `ml/phase2_report.py` still name `server/src/vision.rs` (now
  `core/src/lib.rs`); left alone while the distillation pipeline uses those scripts.
- `android/emu_test.py` needs the owner's pilot test photos; contributors cannot run the full UI suite yet.
- On the owner's GTX 1650 Ti (3.6 GB), fp16 MobileNetV3 inference returns NaN for batches of 100 or more (fine at 64 and in
  fp32; measured 2026-12-15). ml/embed_train.py runs every forward pass in chunks of 64 and stops on non-finite values.
- The owner's laptop sits at 55-76 C Tctl near idle; with the 75/70 C marks, guarded jobs often run at a low CPU quota
  (reports/thermal-guard-2026-12-15.md).
- No licence chosen; contributions cannot be accepted under a licence until one is.
- Dependency licence texts are not yet bundled with binaries (needed before any distribution beyond collaborators).
- The repository is public (owner decision 2026-12-15, docs/HISTORY.md); older documents said private. No licence yet: all
  rights reserved.

## Owner decisions pending

- Weights hosting rights (reports/model-rights-2026-12-14.md and its addendum): host the ImageNet-start baseline (settle
  ImageNet terms) or measure DINOv2-S + probe hosting; the distilled student was not promoted. No weights are deployed.
- Plate detector: approve the from-scratch training run (~4.1 h), and optionally a Flickr API key to verify licences live.
- Embedding recognition: proof of concept done (reports/embedding-recognition.md): cars added through references alone
  reach 33-45% generation, 68-74% make, so no car beyond the 24 counts as recognisable. 2026-12-15: the 500-car crawl,
  unknown set and one metric-learning run (#62-#65) are approved; the run starts only through ops/stage500_gate.sh.

Hosting; licence; model weight redistribution rights (ImageNet start, CC BY-SA training photos); release key backup; tester
access model (personal repo = write access); public project URL for the Wikimedia User-Agent; street photos; disk space;
approval for further training and for lifting the 24-class cap.
