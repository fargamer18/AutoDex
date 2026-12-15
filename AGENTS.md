# AGENTS.md: working on AutoDex with a coding agent

This file is for coding agents (Claude Code, Codex and others) and for the people who drive them. It is the single source of
agent instructions: `CLAUDE.md` only points here. Read this file fully before changing anything, then the document for the
area you are working in (table under "Where things are explained").

## 1. What AutoDex is

An Android app for spotting real cars: photograph a car, the server identifies the model generation with a small model we
trained ourselves, and the user collects it in a Pokédex with XP, rarity, achievements and friends. No paid AI APIs, ads,
analytics, subscriptions or paywalls.

**Status (2026-12-14): experimental private alpha.** The model recognises 24 car models (the pilot). The catalogue that
users browse, search and correct to is far larger (CATALOGUE_COUNT vehicles imported from Wikidata, `taxonomy/catalogue/`);
those extra vehicles are **browse-only** and labelled "not recognisable yet". Recognition runs on our Rust server. The
release APK is a draft that has not been given to testers. A test backend runs on Vercel + Turso with the development model
(no real recognition, nobody invited): `docs/DEPLOYMENT.md`. See `docs/KNOWN-ISSUES.md`.

### Design philosophy (do not trade these away)

1. **Light.** One Rust server process with one SQLite file. A Kotlin app with no Gradle and no libraries beyond the Kotlin
   standard library. No queues, containers, caches or external services unless the owner approves one.
2. **Privacy by not collecting.** The server never stores photos, GPS, device identifiers or email. Photos stay on the phone
   with plates covered.
3. **The server is the authority.** XP, rarity, duplicate detection, limits and claims are decided on the server from an
   append-only ledger. The app only displays them.
4. **Honest numbers.** Every measurement says where it was taken (PC, emulator, phone) and on which data. Estimates,
   proposals and unfinished work are labelled as such. Never present an emulator figure as a phone figure, and never invent
   a result.
5. **Licence-clean data.** Only data and weights whose terms allow the use. No non-commercial datasets.

## 2. Team and tracks

Three developers. Each owns a track; the project lead reviews and merges.

| Track | Owns | Typical work |
|---|---|---|
| **Lead / AI & Systems** (project owner) | `ml/`, `core/`, `native/`, `taxonomy/`, `baselines/`, `ops/`, `reports/`, releases, merges | training and evaluation, recognition core, data, security review, owner decisions |
| **Backend & Infrastructure** | `server/`, `deploy/`, `dev/`, server side of `contracts/` | API, database, auth, game rules, deployment (standalone, Vercel + Turso), dev tooling |
| **Android & Product Design** | `android/`, app side of `contracts/` | UI/UX, camera, Pokédex, cards, offline integration, app tests |

Cross-track rules: `contracts/` (the API contract) changes only with the agreement of both the Backend and Android tracks
(`docs/API.md`). `core/` is shared by the server and the phone library; changes there need the lead's review.

## 3. Repository map

| Path | What | Language |
|---|---|---|
| `server/` | API server: Axum routes, auth, game rules, SQLite schema and migrations | Rust |
| `core/` | Recognition shared by server and phone: bounded decode, preprocessing, RTen inference, known/unknown | Rust |
| `native/` | `libautodex.so`: `core/` behind JNI for offline recognition (host-tested only) | Rust |
| `android/` | The app (`src/*.kt`), build scripts, emulator and phone test scripts, host policy tests (`test/`) | Kotlin, Python, sh |
| `contracts/examples/` | Recorded request/response examples: the API contract, checked by `server/tests/contract.rs` | JSON |
| `dev/` | Development without private assets: fake-model server, seed script, mock API server | sh, Python |
| `ml/` | Data collection, preparation, leak checks, training, distillation, evaluation, export | Python |
| `taxonomy/` | The recognised pilot list (`vehicles.csv`, specs, variants, rarity), the unsupported-car split definitions, and `catalogue/`: the browse-only Wikidata import (`wikidata_import.py` builds it) | CSV, Python |
| `baselines/` | Frozen baseline results (`pilot-v1`). **Protected** | JSON |
| `bench/` | Benchmarks (runtimes, end-to-end, load) | Python, sh |
| `ops/` | Owner's unattended jobs (systemd), thermal guard, publication sync | sh, Python |
| `deploy/` | Standalone deployment: systemd unit, Caddy, backup | sh |
| `docs/` | Plans, architecture, decisions, guides | Markdown |
| `reports/` | Measured results and audits, dated | Markdown |
| `tools/guard.sh`, `.githooks/` | Repository guard (no secrets, weights, data, photos; protected files) | sh |

Not in git, never add them: `data/` (datasets, sealed sets), `artifacts/` (checkpoints, exports), model weights, databases,
APKs, keystores, `.env` files.

## 4. Where things are explained

| Need | Read |
|---|---|
| Set up and run anything | `docs/ONBOARDING.md`, then `docs/DEVELOPMENT.md` |
| How the system fits together | `docs/ARCHITECTURE.md` |
| API between app and server | `docs/API.md`, `contracts/examples/` |
| Why something is the way it is | `docs/DECISIONS.md` (read before proposing an alternative: it may have been rejected already) |
| Security rules | `docs/SECURITY.md` |
| Data and licences | `docs/DATASETS.md` |
| Training, distillation, evaluation | `docs/ML-PIPELINE.md` |
| Deployment (standalone, Vercel + Turso) | `docs/DEPLOYMENT.md` |
| Catalogue growth to 5,000-6,000 cars | `docs/CATALOGUE.md` |
| What is broken or unfinished | `docs/KNOWN-ISSUES.md` |
| Street-photo test and phone benchmarks (protocol fixed before data) | `docs/REAL-WORLD-TESTING.md` |
| Why the public history starts at a snapshot; repository visibility | `docs/HISTORY.md` |
| Plans by track | `docs/ROADMAP.md` |
| Measured results | `reports/README.md` (index) |

## 5. Build and test

    cd server && cargo test --locked          # 11 unit + 30 API + 1 contract test; no model or data needed
    cd server && cargo test --release --test scale -- --ignored --nocapture   # 10,000-vehicle timings (on demand)
    cd core && cargo test --locked
    cd native && cargo test --locked          # model-dependent checks skip without AUTODEX_TEST_MODEL
    android/test/run.sh                       # app security policy tests on a host JVM (needs kotlinc, KOTLIN_HOME)
    android/build.sh                          # development APK (needs Android SDK; docs/DEVELOPMENT.md)
    python3 -m pytest ml/tests                # ML unit tests (needs ml/requirements.txt), no dataset needed
    tools/guard.sh all                        # repository guard

Run without private assets: `dev/run-server.sh` (server with the fake model on 127.0.0.1:8420), `python3 dev/seed.py`
(demo accounts and catches), `python3 dev/mock_server.py` (canned API on 127.0.0.1:8421 for app work). Details in
`docs/DEVELOPMENT.md`.

Build hygiene: Rust builds stay `--locked`. If you are on the owner's machine, use your own `CARGO_TARGET_DIR` and never
`/var/tmp/autodex/target*` (the owner's jobs use them). Disk is tight there. On the owner's machine every heavy command
(cargo build/test, emulator, QEMU, benchmarks, GPU work) runs under the temperature guard: `ops/guarded.sh NAME command...`,
never loose in a shell. Limits: `ops/thermal_limits.json`, design and validation: `reports/thermal-guard-2026-12-15.md`.

## 6. Constraints you must keep

### Architecture
- Preprocessing must stay identical in `core/src/lib.rs` and `ml/data.py` (bilinear resize to 224, ImageNet mean/std).
  If you change one, change both and prove parity (`ml/parity.py`).
- Server memory envelope: measured 44 MB idle and up to about 225 MB under load at 4000 px photos (512 MB / 1 CPU limit).
  The systemd unit caps it at 400 MB. Uploads: at most 4 photos, 12 MB per request, 8 MB and 16 MP per photo (Vercel
  plan: 4.5 MB per request, docs/DEPLOYMENT.md).
- SQLite schema changes go through numbered migrations in `server/src/lib.rs` (version in `meta` and `PRAGMA user_version`), each in one
  transaction. Never edit an existing migration.
- API response changes: update the server, regenerate `contracts/examples/` (`AUTODEX_WRITE_CONTRACT=1 cargo test --test
  contract`), update `docs/API.md`, and label the PR `contract-change`. The Android track must agree.
- Model format for deployment is FP16 ONNX run by RTen. INT8 was measured and rejected (reports/benchmarks.md).

### Catalogue and recognition (docs/CATALOGUE.md, decisions 30-33)
- Catalogue size and recognition are different numbers. A vehicle is recognisable only if the loaded model's class list
  names it; never store or hard-code that flag, never show a catalogue-only vehicle as recognisable, and never let the
  development model name anything outside `source = 'pilot'`.
- Imported data comes only from Wikidata (CC0) through `taxonomy/wikidata_import.py`. Never type in or invent a vehicle,
  year or spec; a missing value stays empty. Every spec row has a source URL.
- Vehicle ids are stable forever. The loader never deletes: removed vehicles are retired.
- Queries must not read the whole catalogue per request (Turso bills rows read): use `vehicle_terms` for search, `sort_key`
  keyset paging for lists, `catalogue_makes` for per-make totals. Run the scale test when you touch these queries.

### Security and privacy (full list: `docs/SECURITY.md`)
- Never move a game or security rule (XP, rarity, duplicates, claims, limits) into the app.
- Never store photos, GPS, EXIF, device identifiers or email on the server. Never log image data or tokens.
- All SQL parameterised. Tokens stored only as SHA-256. Passwords only through Argon2id.
- Release builds: HTTPS only, not debuggable, no development address. `android/build-release.sh` enforces it; do not weaken it.
- Never change the application id `app.autodex` or anything about the release signing key.

### Data and model licensing (full rules: `docs/DATASETS.md`)
- No non-commercial datasets or weights (CompCars, Stanford Cars, DVM-CAR and similar are out).
- Model weights are not in git and are not published: their redistribution rights are unresolved.
- Training data comes from Wikimedia Commons with licence, author and source kept per file; `ml/licence_audit.py` must pass.
- No photos of people or readable number plates anywhere in the repository, issues or pull requests.

### Evaluation integrity
- Choices (checkpoint, threshold, temperature) are made on validation only. The test split is read once, by reports.
- `data/fresh` and `data/street` are sealed final-evaluation sets: `load_split` refuses them, and nothing may train, tune or
  calibrate on them.
- Unsupported-car sets `other` / `val` / `test` share no model (`ml/tests/test_taxonomy.py`).
- `baselines/` and the split definitions in `taxonomy/` are protected (guard + owner approval).

### Performance reference (measured; keep changes within or measure the change)
- Model: 8.8 MB FP16 MobileNetV3-Large. Inference about 23 ms p50 on one PC thread through the server code (not a phone figure).
- Whole identify request: p50 123 ms, 8.2 requests/s at 1 CPU / 512 MB, 1600 px uploads (PC).
- APK: 58 KB (no native code, model on the server).
Any change that could affect these needs a before/after measurement in the PR, labelled with where it was measured.

## 7. Prohibited without the owner's explicit approval
- Starting any training run, data crawl or large download; expanding beyond 24 recognised classes. (2026-12-15: the owner
  approved the embedding proof of concept, reports/embedding-recognition.md; each later stage, 500 cars and up, needs its
  own approval after its report. 2026-12-15 later: the owner approved the stage-500 crawl #62, the unknown set #64, the
  scoring study #65 and ONE training run #63, which only `ops/stage500_gate.sh` may start, once, when its conditions hold.
  No other training run. The Wikidata catalogue import is approved; re-running its `fetch` stage is a crawl: ask
  first, `build` is offline and fine.)
- Adding runtime dependencies, Gradle, Android libraries, paid services, or any infrastructure that needs an account.
- Changing protected files (`baselines/`, `taxonomy/pilot_unknown.csv`, `fresh_unknown.csv`, `pilot_other.csv`,
  `pilot_hardneg.csv`), the release key, the application id, or the licence position.
- Committing weights, datasets, photos, databases, APKs, keys, tokens, passwords or `.env` files.
- Pushing to `main`, force-pushing anywhere, rewriting published history, or changing repository settings or access.
- Deploying anything reachable from the internet, loading a catalogue into a Turso database, or creating or activating
  invitation codes.
- Setting `AUTODEX_WEIGHTS_CLEARED=1`, deploying any model, or deploying the plate detector.

## 8. How to take and complete a task

1. Pick an issue from your track's **Ready** column on the project board ("AutoDex Development"). Each issue lists its
   objective, requirements, acceptance criteria, files, tests and dependencies. Skip anything assigned to someone else or
   marked **Blocked**.
2. Assign yourself (one person per issue), move it to **In Progress**, and create a branch from up-to-date `main`:
   `feature/ml/<issue>-<slug>`, `feature/backend/<issue>-<slug>`, `feature/android/<issue>-<slug>`, `fix/<issue>-<slug>` or
   `docs/<slug>`.
3. Make the change in small commits that each say what changed and why. Add or update tests with every fix or feature.
4. Run the tests for every area you touched (section 5) and `tools/guard.sh staged` (automatic once the hook is installed).
5. Update documentation in the same PR: `docs/API.md` + `contracts/` for API changes, `docs/KNOWN-ISSUES.md` when you fix or
   find a limitation, `CHANGELOG.md` for user-visible changes, `reports/` for new measurements (with conditions).
6. Open a pull request into `main` with `Closes #<issue>`, fill in the template (what, why, tests run and where, risks), and
   move the card to **Review**. The project lead reviews and merges. Address review comments with new commits; do not
   force-push a branch someone else has pulled.
7. If you are blocked, say why on the issue and move it to **Blocked**. Do not work around a blocker that is an owner decision.

### Working without the owner's private assets
Contributors do not get model weights, datasets, the release key or database credentials. Everything in sections 5 and 6
works without them: `dev/run-server.sh` (fake model), `dev/seed.py`, `dev/mock_server.py`, the host tests, the contract
test and the scale test. `android/emu_test.py` needs the owner's pilot photos: on your machine run the app against
`dev/run-server.sh` by hand, and say in the PR which flows you exercised and where (emulator or phone).
Tasks are not assigned until the owner adds collaborators; pick only unassigned issues in **Ready** once you are added.
Every contribution lands through a pull request; nobody rewrites another person's commits (no force-push, no squashing
someone else's branch without their agreement).

### For agents specifically
- Stay inside the issue's scope. If you find something else, note it in the PR or open an issue; do not fix it silently.
- Ask the human before anything in section 7, before deleting files, and before changing anything outside your track's paths.
- Never fabricate test results, benchmark numbers or citations. If you could not run something, say so in the PR.
- Prefer the existing style: short functions, comments that explain why, no new abstractions without a second use.
- Measurements you produce on an emulator must be labelled **emulator**; PC numbers must say PC.
