# Architecture

    Android app --HTTPS--> TLS proxy --> autodex-server (one process)
                                           |- Axum API
                                           |- RTen inference (model.onnx, labels.json)
                                           '- SQLite, WAL

One process and one database file. There is no queue, cache server, object store or container.

## Components and owners

| Component | Path | Track | Notes |
|---|---|---|---|
| Recognition core | `core/` | Lead / AI & Systems | decode under limits, preprocessing, RTen inference, known/unknown; shared by server and phone |
| API server | `server/` | Backend & Infrastructure | Axum routes, auth, game rules, SQLite, migrations; fake model for development (`devmodel.rs`) |
| JNI library | `native/` | Lead (+ Android for integration) | `core/` behind ten hand-written JNI functions (docs/offline-jni.md) |
| Android app | `android/` | Android & Product Design | Kotlin, no Gradle, minSdk 33; talks to the server only through `docs/API.md` |
| API contract | `contracts/`, `docs/API.md` | Backend + Android | recorded examples checked by `server/tests/contract.rs`, served by `dev/mock_server.py` |
| ML pipeline | `ml/`, `bench/`, `taxonomy/` | Lead / AI & Systems | docs/ML-PIPELINE.md |
| Operations | `deploy/`, `ops/` | Backend (deploy), Lead (ops) | docs/DEPLOYMENT.md |

Development without private assets: `dev/run-server.sh` (fake model), `dev/seed.py` (demo data), `dev/mock_server.py`
(contract examples). Deployment targets: standalone (primary) and Vercel + Turso (investigated, docs/DEPLOYMENT.md §3).

## Identify and claim

1. `POST /v1/identify` takes 1-4 photos of one car (12 MB total, 16 MP each). Tiers use the account's region, which the first
   identification sets and `PUT /v1/me/region` changes at most once a week.
2. Photos are decoded under hard limits, rotated per EXIF, resized to 224x224 and run through the model. Logits are averaged
   over the angles, divided by the calibrated temperature, and softmaxed. If the top probability is under the threshold in
   `labels.json`, the result is `known: false`.
3. Photos are then dropped. Only a 64-bit perceptual hash per photo is kept. The server writes no image to disk.
4. `POST /v1/sightings/{id}/claim` accepts only a vehicle from that sighting's own top three, within an hour, from its owner.
   The server works out XP, rarity, achievements and challenges. An alternative pays the lower tier of it and the first choice.
5. Unknown or wrong results go through a correction, which a moderator other than the author must approve.

## Configurations

| Build | Server address | Plain HTTP |
|---|---|---|
| Development (`android/build.sh`) | typed by the user | to `127.0.0.1` (adb reverse) only |
| Emulator (`DEV_SERVER=http://10.0.2.2:PORT`) | pre-filled | to that one address |
| Release (`android/build-release.sh`) | typed by the tester (no address is built in) | **never** |

A server reachable from outside runs with `AUTODEX_REQUIRE_INVITE=1`. Offline recognition (`native/`, not yet in the APK) only
ever shows a result: XP needs the server's own identification of the same photos.

## Concurrency and memory

| Resource | Bound | Reason |
|---|---|---|
| Uploads in memory | 4 | 12 MB each |
| Decode + inference | 1 | A 16 MP decode is the memory peak |
| Argon2 hashes | 2 | About 19 MB each |
| SQLite | 1 connection | Short transactions; removes writer contention |

## Database

Schema: `server/src/schema.sql`.

- `users`, `sessions` (token SHA-256 only), `friends`
- `vehicles`, `specs` (each value has a source), `variants`, `rarity` (tier 1-5 per region, falling back to `global`)
- `sightings`, `photo_hashes`, `photo_bands` (claimed photos by 16-bit dHash band, for the duplicate check), `corrections`
- `xp_events`: append-only ledger; a user's XP is its sum
- `user_achievements`: milestones and completed challenges. Challenges are derived from the catalogue, not stored.

Deleting an account cascades to everything belonging to it. Changes to existing tables are numbered migrations in
`server/src/lib.rs`, recorded in the `meta` table (and `PRAGMA user_version` on local files). The server reaches SQLite
through libSQL: a local file, or Turso for the Vercel deployment (docs/DEPLOYMENT.md section 3). Scaling the catalogue: docs/CATALOGUE.md and reports/scalability.md.

## Model portability

The server runs ONNX through RTen. `ml/export.py` also writes NCNN files from the same checkpoint for future on-device use.
Preprocessing must stay identical in `ml/data.py` and `core/src/lib.rs` (moved from `server/src/vision.rs`; comments in `ml/*.py`
still name the old path and were left alone while the distillation pipeline uses those scripts).
