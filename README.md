# AutoDex

Photograph real cars, identify them with a small model trained for the purpose, and collect them in a Pokédex. No paid AI
APIs, ads, subscriptions, analytics or paywalls.

> **Experimental alpha, private beta.** The model recognises **24 car models**; the Pokédex lists **6,000** (browse-only
> beyond the 24). Expect wrong answers. Throughout the documentation, results are marked as **measured** (with where and on
> what), **estimate**, **planned** or **not done**.

| Spot | Pokédex | Vehicle page | Me |
|---|---|---|---|
| ![Spot screen](docs/img/spot.png) | ![Pokédex grouped by make](docs/img/pokedex.png) | ![Vehicle page](docs/img/vehicle.png) | ![Me screen](docs/img/me.png) |

<sub>Screenshots: Android 15 emulator, development build against the fake-model development server with demo data. No real
photos are shown.</sub>

**New contributor?** Start with [docs/ONBOARDING.md](docs/ONBOARDING.md). **Using a coding agent?** It reads
[AGENTS.md](AGENTS.md) (Claude Code loads it through [CLAUDE.md](CLAUDE.md)).

## Install

### Testers (Android 13 or later)

Not released yet: the APK is a draft. When it is, follow [docs/release/INSTALL.md](docs/release/INSTALL.md) (download from
Releases, check `SHA256SUMS.txt`, allow the install, sign up with your invitation code).

### Developers (no model, no data, no accounts needed)

    git clone https://github.com/fargamer18/AutoDex.git && cd AutoDex
    git config core.hooksPath .githooks           # repository guard on every commit
    cd server && cargo test --locked && cd ..     # server tests, including the API contract
    dev/run-server.sh                             # server with a fake colour-based model on 127.0.0.1:8420
    python3 dev/seed.py                           # demo users alice, bob, carol with catches
    python3 dev/mock_server.py                    # or: canned API on 127.0.0.1:8421 for app work only

Requirements: Rust 1.99 (stable), Python 3.11+. Android work also needs JDK 17, Android SDK build-tools 36.1.0 and platform
android-36, and kotlinc 2.5.0 (no Gradle; [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md)). Then:

    DEV_SERVER=http://10.0.2.2:8420 android/build.sh   # emulator APK pointed at the development server
    android/check-apk.sh                                # size budget and missing-class check, as in CI

Before a pull request, run what CI runs for the area you touched: `cargo fmt --check`,
`cargo clippy --locked --all-targets -- -D warnings`, `cargo test --locked`, `android/test/run.sh`
([CONTRIBUTING.md](CONTRIBUTING.md)).

## How it works

```mermaid
flowchart LR
    subgraph Phone["Android app (Kotlin, no libraries, 58 KB)"]
        UI["Screens: Spot, Pokédex, Garage, Goals, Friends, Me"]
        P["Photos, plates covered (app-private storage)"]
    end
    subgraph Server["autodex-server (one Rust process)"]
        API["Axum API: auth, game rules, limits"]
        CORE["core/: bounded decode, preprocessing, RTen inference, plate detector"]
        DB[("SQLite / libSQL: one file, append-only ledger")]
    end
    UI -- "HTTPS: 1-4 photos" --> API
    API --> CORE
    API --> DB
    API -- "top 3 or 'not recognised', XP, rarity" --> UI
    CORE -. "same crate, through JNI (planned)" .-> NATIVE["native/: libautodex.so for offline recognition"]
```

1. The app sends 1 to 4 photos of one car. The server decodes them under hard limits, runs the classifier, and answers with
   the top three, or "not recognised" below a calibrated threshold.
2. **Photos are not stored on the server.** Only a 64-bit perceptual hash per photo is kept, to refuse duplicates.
3. The user claims one of the three. XP, rarity, achievements and challenges are worked out **on the server** from an
   append-only ledger. The app cannot award itself anything.
4. Photos stay in the app's private storage, with plates covered.

The same server runs standalone (systemd + Caddy) or as a Vercel function on Turso ([docs/DEPLOYMENT.md](docs/DEPLOYMENT.md)).
More: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) · API [docs/API.md](docs/API.md) · decisions [docs/DECISIONS.md](docs/DECISIONS.md).

## Measured so far

Every figure says where it was measured. **Nothing has been measured on a phone yet**, and no street photo has been tested
([docs/REAL-WORLD-TESTING.md](docs/REAL-WORLD-TESTING.md) is the plan).

| Figure | Value | Conditions |
|---|---|---|
| Accuracy, closed set | **87.7%** top-1 (95% CI 85.4-90.2), 96.8% top-5 | 717 held-out Wikimedia Commons test photos, 24 classes. Through the server's FP16 path, counting "not recognised" as wrong: 85.2% |
| Unsupported cars | 16.9% wrongly accepted; 22.9% of supported cars turned away | Same test set plus photos of unseen models, threshold 0.818 (chosen on validation) |
| Model | **8.8 MB** FP16 ONNX | MobileNetV3-Large, frozen baseline `pilot-v1` |
| Inference | **about 23 ms** p50, p95 52 ms | 1 thread, PC (Ryzen 7 4800H), through the server's own code. Not an ARM64 figure |
| Whole identify request | 8.2 requests/s, p50 123 ms | 1 CPU / 512 MB, 1600 px uploads, 1 client, PC |
| Server memory | 43.7 MB idle, about 225 MB peak | model and plate detector loaded; peak at 4000 px photos, 4 clients |
| Catalogue at scale | Pokédex page 0.8 ms, makes 0.9 ms, search 0.9 ms, challenges 13 ms, claim 1.9 ms (medians) | 10,000 synthetic vehicles, SQLite, release build, PC (`server/tests/scale.rs`, 2026-12-15) |
| Retrieval index (planned recognition past 24 cars) | flat search **8.8 ms** p50 (p95 8.9-9.4 ms), 30.7 MB | 60,000 references x 256, FP16, 1 thread, idle PC, synthetic vectors (speed only); no embedding model yet |
| Distillation (DINOv2 teacher → MobileNetV3-L, no ImageNet weights) | 75.2% top-1, not promoted | same test set; teacher beats the scratch run on 16 of 24 cars (sign test p = 0.0044) |
| Android end-to-end checks | **43 of 43** end-to-end + **22 of 22** hardening checks passed, 600-event monkey run without crash | **Emulator** (x86_64 Android 15), 2026-12-15, after the Activity split; not a phone |
| APK | 57,947 bytes | no native code, Kotlin stdlib only; CI budget 64 KiB |

Sources: [reports/pilot.md](reports/pilot.md), [reports/phase2.md](reports/phase2.md),
[reports/distillation-breakdown-2026-12-15.md](reports/distillation-breakdown-2026-12-15.md),
[reports/scalability.md](reports/scalability.md), index in [reports/README.md](reports/README.md).

## Supported cars (pilot)

Toyota Land Cruiser J70, J80, J100, J200, J300 · Nissan Patrol Y60, Y61, Y62 · Toyota Camry XV40, XV50, XV70 · Ford Mustang
I, V, VI · BMW 3 Series E30, E46, G20 · Porsche 911 964, 993, 991, 992 · Mercedes-Benz G-Class W463 · Lamborghini
Aventador · Ferrari 458.

Known recognition errors: neighbouring generations are confused most often (911 993 → 964, Mustang VI → V), as are
Land Cruiser and Patrol of the same era (J100 ↔ Y61, Y60 → J70). List: [docs/beta-release.md](docs/beta-release.md#known-recognition-errors).

## Repository layout

| Path | What |
|---|---|
| `server/` | API server (Rust, Axum, libSQL): auth, game rules, migrations |
| `core/` | Recognition shared by server and phone: decode, preprocessing, RTen inference, reference index |
| `native/` | `libautodex.so`: `core/` behind JNI (host-tested) |
| `android/` | The app: `MainActivity` (lifecycle, tabs), `Ui` (screen scaffold), `Session` (account and local data), one file per screen group; build and test scripts |
| `ml/` | Data collection, training, distillation, evaluation (Python) |
| `taxonomy/` | The 24 recognised cars, and `catalogue/`: 6,000 browse-only vehicles from Wikidata (CC0) |
| `contracts/` | Recorded API examples, checked by the server tests |
| `docs/`, `reports/` | Guides and decisions; dated, measured results |

## Documentation

| | |
|---|---|
| [docs/ONBOARDING.md](docs/ONBOARDING.md) | Step-by-step start for new contributors |
| [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md) | Local environment, builds, tests, CI, toolchain, fake model, mock server |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Components, data flow, database, concurrency |
| [docs/API.md](docs/API.md) | HTTP API contract between app and server |
| [docs/ROADMAP.md](docs/ROADMAP.md) | Plans by track and milestone |
| [docs/ML-PIPELINE.md](docs/ML-PIPELINE.md) | Training, distillation, embeddings, evaluation |
| [docs/DATASETS.md](docs/DATASETS.md) | Data sources, licences, provenance, leakage prevention |
| [docs/REAL-WORLD-TESTING.md](docs/REAL-WORLD-TESTING.md) | Street-photo test and phone benchmarks (protocol fixed before data) |
| [docs/SECURITY.md](docs/SECURITY.md) | Security architecture, privacy, development requirements, reporting |
| [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) | Standalone server, Vercel + Turso, hosting options |
| [docs/CATALOGUE.md](docs/CATALOGUE.md) | The 6,000-car catalogue and how it grows |
| [docs/DECISIONS.md](docs/DECISIONS.md) | Decisions, alternatives considered, rejected options |
| [docs/HISTORY.md](docs/HISTORY.md) | Why the public history starts at a snapshot; repository visibility |
| [docs/KNOWN-ISSUES.md](docs/KNOWN-ISSUES.md) | Bugs, limitations, technical debt |
| [CONTRIBUTING.md](CONTRIBUTING.md) | Branches, pull requests, rules |
| [reports/](reports/README.md) | Measured results and audits |

## Security and privacy

No photos, GPS, device identifiers, email or analytics on the server. Leaderboards are friends-only. See
[docs/SECURITY.md](docs/SECURITY.md) and [docs/release/PRIVACY.md](docs/release/PRIVACY.md). Never report a vulnerability
in a public issue ([docs/SECURITY.md](docs/SECURITY.md#reporting)).

## Model weights and data

Model weights and datasets are **not** in this repository and are not published: their redistribution rights are unresolved
(ImageNet initialisation terms, Commons attribution and ShareAlike). Everything here builds and tests without them; the
development server uses a fake model.

## Licence

**No licence has been chosen yet**, so all rights are reserved even though the repository is public: you may read the code,
but not reuse it. Third-party components: [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) and
[docs/sbom.cdx.json](docs/sbom.cdx.json).
