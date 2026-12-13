# AutoDex

Photograph real cars, identify them with a small model trained for the purpose, and collect them in a Pokédex. No paid AI
APIs, ads, subscriptions, analytics or paywalls.

> **Experimental alpha, private beta.** The pilot recognises **24 car models** (below). Expect wrong answers. Features are
> labelled **done**, **experimental** or **planned** throughout, and [PROGRESS.md](PROGRESS.md) is the detailed record.

## Measured so far

| Figure | Value | Conditions |
|---|---|---|
| Model size | **8.8 MB** | MobileNetV3-Large, FP16 ONNX (`large_other_s1`, frozen baseline `pilot-v1`) |
| Inference | **about 23 ms** | p50, 1 thread, PC (Ryzen 7 4800H) through the server's own code. p95 52 ms. **Not an ARM64 or phone figure.** |
| Backend memory at idle | **43.7 MB** resident | Server with model and plate detector loaded, 1 CPU / 512 MB limit |
| Accuracy, closed set | **87.7%** top-1, 96.8% top-5 | 717 held-out test photos, 24 classes, best of the 24 (95% CI 85.4 to 90.2%). Counting "not recognised" as wrong: 85.2%. |
| Unsupported cars | 16.9% wrongly accepted, 22.9% of supported cars turned away | Same test set plus unsupported-car photos, shipped threshold 0.818 |
| Whole request | 8.2 requests/s, p50 123 ms | 1 CPU / 512 MB, 1600 px uploads, 1 client, PC |
| Android checks | **42 of 42 passed**, 1 skipped | **Emulator** (x86_64 Android 15), not a phone. Tests: `android/emu_test.py` |
| APK | 58 KB | Release build 0.1.0-alpha, recognition on the server |

Sources: [reports/pilot.md](reports/pilot.md), [reports/phase2.md](reports/phase2.md). Test photos are Wikimedia Commons
photos, not street photos taken with a phone. Real-world accuracy is unmeasured and probably lower.

## How it works

    Android app --HTTPS--> TLS proxy --> autodex-server (one Rust process)
                                           |- Axum API, auth, game rules
                                           |- RTen inference (model.onnx) + plate detector
                                           '- SQLite (WAL), one file

1. The app sends 1 to 4 photos of one car. The server decodes them under hard limits, runs the classifier, and answers with
   the top three, or "not recognised" below a calibrated threshold.
2. **Photos are not stored on the server.** Only a 64-bit perceptual hash per photo is kept, to refuse duplicates.
3. The user claims one of the three. XP, rarity, achievements and challenges are worked out **on the server** from an
   append-only ledger. The app cannot award itself anything.
4. Photos stay in the app's private storage, with plates covered.

Details: [ARCHITECTURE.md](ARCHITECTURE.md), design decisions in [DECISIONS.md](DECISIONS.md).

### Machine learning

- Data: Wikimedia Commons photos with licence and author recorded per file ([DATASETS.md](DATASETS.md)), split so one
  photographer never appears in both training and test.
- Model: MobileNetV3-Large from ImageNet weights, fine-tuned for 24 classes plus "other car". Temperature-calibrated,
  exported to FP16 ONNX. INT8 was tried and fails (5% accuracy), so it is not used.
- Experimental: distilling a frozen DINOv2-S teacher (Apache-2.0) into a MobileNetV3-Large that starts from **random**
  weights, with no ImageNet involved. If it matches the baseline, it removes one of the weight-rights questions below.
  The run is in progress, its results are pending, and it is not part of this release ([reports/phase2.md](reports/phase2.md)).

### Backend

Rust (Axum, rusqlite, RTen, Argon2id). One binary and one SQLite file, with no queue, cache, container or external service.
Session tokens are stored only as SHA-256. Rate limits apply per address and per account. Registration can require
invitation codes.

### Android and JNI

Kotlin with no Gradle and no libraries beyond the Kotlin standard library. Built by `android/build.sh` with the SDK
tools, minSdk 33.
- **Done:** camera, Pokédex grouped by make, garage, cards with plates covered, corrections, friends, leaderboard, account
  security (tokens encrypted with the Android Keystore).
- **Experimental:** `native/` holds `libautodex.so`, the same recognition code as the server behind JNI, for offline use.
  It is tested on a host JVM (`native/test-jvm.sh`) but **not yet built for Android**, which needs the NDK
  ([docs/offline-jni.md](docs/offline-jni.md)). Offline results will never pay XP without server verification.

## Supported cars (pilot)

Toyota Land Cruiser J70, J80, J100, J200, J300 · Nissan Patrol Y60, Y61, Y62 · Toyota Camry XV40, XV50, XV70 · Ford Mustang
I, V, VI · BMW 3 Series E30, E46, G20 · Porsche 911 964, 993, 991, 992 · Mercedes-Benz G-Class W463 · Lamborghini
Aventador · Ferrari 458.

Known recognition errors: neighbouring generations are confused most often (911 993 → 964, Mustang VI → V), as are
Land Cruiser and Patrol of the same era (J100 ↔ Y61, Y60 → J70). The weakest classes are Patrol Y60 (60%, only 10 test
photos) and Ferrari 458 (72%). Cars outside the list may be named as the nearest listed car. List and fixes:
[docs/beta-release.md](docs/beta-release.md#known-recognition-errors).

## Security and privacy

No photos, GPS, device identifiers, email or analytics on the server. Leaderboards are friends-only. Logging out removes the
account's photos from the phone after a warning. Tester photos are never used for training without explicit, separate
consent, and no such mechanism exists yet. See [SECURITY.md](SECURITY.md), [docs/security-hardening.md](docs/security-hardening.md)
and [docs/release/PRIVACY.md](docs/release/PRIVACY.md).

## Install the beta (testers)

Plain-language steps: [docs/release/INSTALL.md](docs/release/INSTALL.md). In short: download `AutoDex-v0.1.0-alpha.apk`
from the repository's Releases page, check its SHA-256 against `SHA256SUMS.txt`, allow your browser or file manager to install
apps, and open it. Updates install over the old version and keep your data.

## Build from source

    cd server && cargo test && cargo build --release --locked          # server; tests need no model
    cd core && cargo test; cd native && cargo test                     # shared recognition, JNI library (host)
    android/build.sh                                                   # development APK, development key
    android/build-release.sh                                           # signed release (needs the release key)

Requirements, pinned versions and reproducibility: [docs/building.md](docs/building.md). Running a server:
[deploy/README.md](deploy/README.md).

Model weights are **not** in this repository and are not published: their redistribution rights are unresolved (ImageNet
initialisation terms, Commons attribution). The server and tests run without them. `/v1/identify` answers 503 until a model
directory is configured.

## Limitations

- 24 cars. The 500-car target needs more data and disk ([ROADMAP.md](ROADMAP.md)).
- Measured on Commons photos and on a PC. Phone (ARM64) latency and street-photo accuracy are not measured yet.
- Recognition needs a server. No public server exists yet.
- The plate detector misses some plates, and faces are not detected, so check a card before sharing it. Public sharing is off.
- No password recovery, since no email is collected.

## Roadmap

Planned, in order: phone (ARM64) benchmark → hosted beta backend → offline recognition through JNI → street-photo test set
→ 500 classes. See [ROADMAP.md](ROADMAP.md).

## Reporting bugs

Testers: open an issue in this repository (the app's **Me → Report a problem** goes there). Pick the "Wrong recognition"
template for wrong answers. Do not attach photos showing people or readable number plates. Security problems:
[SECURITY.md](SECURITY.md#reporting).

## Licence

**No licence has been chosen yet**, so all rights are reserved. Access is limited to invited collaborators of this private
repository. Third-party components: [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) and [docs/sbom.cdx.json](docs/sbom.cdx.json).
