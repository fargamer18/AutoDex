# AutoDex

Photograph real cars, identify them with a small model trained for the purpose, and collect them in a Pokédex. No paid AI
APIs, ads, subscriptions, analytics or paywalls.

> **Experimental alpha, private beta.** The pilot recognises **24 car models**. Expect wrong answers. Throughout the
> documentation, results are marked as **measured** (with where and on what), **estimate**, **planned** or **not done**.

**New contributor?** Start with [docs/ONBOARDING.md](docs/ONBOARDING.md). **Using a coding agent?** It reads
[AGENTS.md](AGENTS.md) (Claude Code loads it through [CLAUDE.md](CLAUDE.md)).

## Quick start (no model, no data, no accounts needed)

    git clone https://github.com/fargamer18/AutoDex.git && cd AutoDex
    git config core.hooksPath .githooks           # repository guard on every commit
    cd server && cargo test --locked && cd ..     # server tests, including the API contract
    dev/run-server.sh                             # server with a fake colour-based model on 127.0.0.1:8420
    python3 dev/seed.py                           # demo users alice, bob, carol with catches
    python3 dev/mock_server.py                    # or: canned API on 127.0.0.1:8421 for app work only

Android builds need the SDK tools and kotlinc ([docs/DEVELOPMENT.md](docs/DEVELOPMENT.md)):
`DEV_SERVER=http://10.0.2.2:8420 android/build.sh` builds an emulator APK pointed at the development server.

## Measured so far

| Figure | Value | Conditions |
|---|---|---|
| Model size | **8.8 MB** | MobileNetV3-Large, FP16 ONNX (`large_other_s1`, frozen baseline `pilot-v1`) |
| Inference | **about 23 ms** | p50, 1 thread, PC (Ryzen 7 4800H) through the server's own code. p95 52 ms. **Not an ARM64 or phone figure.** |
| Backend memory at idle | **43.7 MB** resident | Server with model and plate detector loaded, 1 CPU / 512 MB limit |
| Accuracy, closed set | **87.7%** top-1, 96.8% top-5 | 717 held-out Commons test photos, 24 classes (95% CI 85.4 to 90.2%). Counting "not recognised" as wrong: 85.2%. |
| Unsupported cars | 16.9% wrongly accepted, 22.9% of supported cars turned away | Same test set plus unsupported-car photos, threshold 0.818 |
| Whole request | 8.2 requests/s, p50 123 ms | 1 CPU / 512 MB, 1600 px uploads, 1 client, PC |
| Android checks | **42 of 42 passed**, 1 skipped | **Emulator** (x86_64 Android 15), build 0.1.19, not a phone |
| APK | 58 KB | Release build 0.1.0-alpha (draft), recognition on the server |

Sources: [reports/pilot.md](reports/pilot.md), [reports/phase2.md](reports/phase2.md), index in [reports/README.md](reports/README.md).
Test photos are Wikimedia Commons photos, not street photos taken with a phone: real-world accuracy is **not measured** yet.

## How it works

    Android app --HTTPS--> TLS proxy --> autodex-server (one Rust process)
                                           |- Axum API, auth, game rules
                                           |- RTen inference (model.onnx) + plate detector   <- core/ (shared with native/)
                                           '- SQLite (WAL), one file

1. The app sends 1 to 4 photos of one car. The server decodes them under hard limits, runs the classifier, and answers with
   the top three, or "not recognised" below a calibrated threshold.
2. **Photos are not stored on the server.** Only a 64-bit perceptual hash per photo is kept, to refuse duplicates.
3. The user claims one of the three. XP, rarity, achievements and challenges are worked out **on the server** from an
   append-only ledger. The app cannot award itself anything.
4. Photos stay in the app's private storage, with plates covered.

More: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) · API [docs/API.md](docs/API.md) · decisions [docs/DECISIONS.md](docs/DECISIONS.md).

## Documentation

| | |
|---|---|
| [docs/ONBOARDING.md](docs/ONBOARDING.md) | Step-by-step start for new contributors |
| [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md) | Local environment, builds, tests, fake model, mock server |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Components, data flow, database, concurrency |
| [docs/API.md](docs/API.md) | HTTP API contract between app and server |
| [docs/ROADMAP.md](docs/ROADMAP.md) | Plans by track and milestone |
| [docs/ML-PIPELINE.md](docs/ML-PIPELINE.md) | Training, distillation, embeddings, evaluation |
| [docs/DATASETS.md](docs/DATASETS.md) | Data sources, licences, provenance, leakage prevention |
| [docs/SECURITY.md](docs/SECURITY.md) | Security architecture, privacy, development requirements, reporting |
| [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) | Standalone server, Vercel + Turso investigation, hosting options |
| [docs/CATALOGUE.md](docs/CATALOGUE.md) | Plan for a 5,000-6,000-car catalogue |
| [docs/DECISIONS.md](docs/DECISIONS.md) | Decisions, alternatives considered, rejected options |
| [docs/KNOWN-ISSUES.md](docs/KNOWN-ISSUES.md) | Bugs, limitations, technical debt |
| [CONTRIBUTING.md](CONTRIBUTING.md) | Branches, pull requests, rules |
| [reports/](reports/README.md) | Measured results and audits |

## Supported cars (pilot)

Toyota Land Cruiser J70, J80, J100, J200, J300 · Nissan Patrol Y60, Y61, Y62 · Toyota Camry XV40, XV50, XV70 · Ford Mustang
I, V, VI · BMW 3 Series E30, E46, G20 · Porsche 911 964, 993, 991, 992 · Mercedes-Benz G-Class W463 · Lamborghini
Aventador · Ferrari 458.

Known recognition errors: neighbouring generations are confused most often (911 993 → 964, Mustang VI → V), as are
Land Cruiser and Patrol of the same era (J100 ↔ Y61, Y60 → J70). List: [docs/beta-release.md](docs/beta-release.md#known-recognition-errors).

## Install the beta (testers)

Not released yet: the APK is a draft. When it is, follow [docs/release/INSTALL.md](docs/release/INSTALL.md).

## Security and privacy

No photos, GPS, device identifiers, email or analytics on the server. Leaderboards are friends-only. See
[docs/SECURITY.md](docs/SECURITY.md) and [docs/release/PRIVACY.md](docs/release/PRIVACY.md). Report vulnerabilities
privately ([docs/SECURITY.md](docs/SECURITY.md#reporting)).

## Model weights and data

Model weights and datasets are **not** in this repository and are not published: their redistribution rights are unresolved
(ImageNet initialisation terms, Commons attribution and ShareAlike). Everything here builds and tests without them; the
development server uses a fake model.

## Licence

**No licence has been chosen yet**, so all rights are reserved. Access is limited to invited collaborators of this private
repository. Third-party components: [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) and [docs/sbom.cdx.json](docs/sbom.cdx.json).
