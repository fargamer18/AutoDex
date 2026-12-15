# Development

Everything here works without the owner's machine, private datasets, model weights or production credentials.
Pinned tool versions and release reproducibility: [Toolchain and reproducible builds](#toolchain-and-reproducible-builds) below.

## Layout of a working copy

    server/  core/  native/          Rust crates, each with its own Cargo.lock (builds are --locked)
    android/                         Kotlin app, shell build (no Gradle), Python test drivers
    contracts/examples/              API examples (the contract), used by server tests and the mock server
    dev/                             run-server.sh, seed.py, mock_server.py; dev/.data/ holds the throwaway database (ignored)
    ml/  bench/  taxonomy/           training/evaluation code, benchmarks, catalogue CSVs

## Server

    cd server
    cargo test --locked                       # unit, API (tests/api.rs) and contract (tests/contract.rs) tests
    cargo test --locked --test scale -- --ignored --nocapture   # 10,000-vehicle synthetic catalogue (slow, optional)
    cargo build --release --locked            # target/release/autodex-server

Run it for development:

    dev/run-server.sh            # 127.0.0.1:8420, fake model, database dev/.data/dev.db
    dev/run-server.sh --fresh    # empty database first
    python3 dev/seed.py          # demo users alice, bob, carol ("development only 1"), friendships and catches
    # dev/verify_deployment.py URL: end-to-end checks of a deployed test backend (needs two invitation codes from the owner)

### The fake model (`AUTODEX_FAKE_MODEL=1`)

`server/src/devmodel.rs`. It looks only at a photo's average colour: a strongly coloured photo maps by hue to one of the
catalogue's vehicles (top three answers, confidence about 0.82), a grey, dark or washed-out one is "not recognised". `/v1/about`
reports `"model_version": "fake-dev"` and a model note saying the answers are meaningless. The server refuses to start it unless
it listens on a `127.x` address and invitation codes are off, so it cannot end up on a reachable server by accident.
Duplicate detection still works: two photos with the same perceptual hash are refused, so vary the picture (`dev/seed.py` uses a
different light/dark pattern per photo).

The owner can run the real model instead: `AUTODEX_MODEL_DIR=/path/to/model dev/run-server.sh` (`model.onnx`, `labels.json`,
optionally `plates.onnx`). Those files are never shared through git.

### Settings

All environment variables: [DEPLOYMENT.md](DEPLOYMENT.md#settings). For development the defaults are right.

### Database changes

`server/src/schema.sql` holds the end state for new databases. Changes to existing tables go into the `MIGRATIONS` list in
`server/src/lib.rs` (one numbered entry, one transaction, never edit an old entry). `server/tests/fixtures/schema_v0.sql` is a
pre-migration database used to test upgrades: add a test when you add a migration.

## API contract and mock server

`contracts/examples/*.json` are real request/response pairs recorded from the server with the fake model.
`server/tests/contract.rs` replays the same session and fails if a status code, field name or JSON type changes.

    python3 dev/mock_server.py            # serves those examples on 127.0.0.1:8421, no Rust needed
    curl -H 'Authorization: Bearer x' -H 'X-Mock-Example: identify_unknown' -X POST 127.0.0.1:8421/v1/identify

Rules for changing the contract: [API.md](API.md#changing-the-contract).

## Android

Environment (defaults in `android/build.sh`):

| Variable | Default | What |
|---|---|---|
| `BUILD_TOOLS` | `/opt/android-sdk/build-tools/36.1.0` | aapt2, d8, zipalign, apksigner |
| `ANDROID_JAR` | `~/.local/share/android-platform/android-36/android.jar` | platform 36 |
| `KOTLIN_HOME` | `/var/tmp/autodex/kotlin/kotlinc` | kotlinc |
| `KEYSTORE`, `KEYSTORE_PASS` | `autodex.keystore`, `autodex-dev` | development key, created on first build, git-ignored |

    DEV_SERVER=http://10.0.2.2:8420 android/build.sh    # emulator build against the dev server (or :8421 for the mock)
    android/build.sh                                     # plain dev build: type the server address in the app
    adb install -r android/build/autodex.apk
    android/test/run.sh                                  # Policy.kt tests on the host JVM

Each developer's development key is different, so installing someone else's development APK over yours needs an uninstall
first (which deletes the app's local data). Release builds (`android/build-release.sh`) need the owner's release key and are
built only by the owner.

`android/emu_test.py` is the full emulator UI suite (42 checks). It injects photos from the owner's pilot test split, so it
does not run on a contributor's machine yet (issue: synthetic photo set for the suite). `android/emu.sh` is the owner's all-in-one emulator script (AVD paths on the owner's machine); read it as an example of the
steps rather than running it unchanged. Measurements on an emulator are labelled **emulator**, always.

## core/ and native/

    cd core && cargo test --locked
    cd native && cargo test --locked           # AUTODEX_TEST_MODEL / AUTODEX_TEST_PHOTO enable the model checks (owner)
    native/test-jvm.sh MODEL_DIR PHOTO         # JNI on a host JVM (needs a model directory)

Building `libautodex.so` for Android needs the NDK: [offline-jni.md](offline-jni.md).

## ML

    python3 -m venv .venv && . .venv/bin/activate && pip install -r ml/requirements.txt
    python3 -m pytest ml/tests                 # unit tests on synthetic inputs, no dataset needed

Training and evaluation need `data/` (the owner's Commons collection, not distributed) and GPU time, and every run needs the
owner's approval: [ML-PIPELINE.md](ML-PIPELINE.md).

## Repository guard

`tools/guard.sh` refuses weights, datasets, databases, APKs, keys, archives, photos outside `android/res/` and `docs/img/`,
files over 1 MB, likely secrets and personal paths, and changes to protected evaluation files. It runs:
- on every commit once you have run `git config core.hooksPath .githooks`;
- on every pull request (`.github/workflows/guard.yml`, about 10 s of the free Actions allowance);
- by hand: `tools/guard.sh all`.

## Continuous integration

`.github/workflows/ci.yml` runs on every push to `main` and every pull request (read-only, no secrets):
- **lint** (always, about a minute): `cargo fmt --check` in every crate (one `rustfmt.toml` at the root), Python syntax,
  `shellcheck -S error`, `tools/guard.sh all`;
- **rust** (when Rust, taxonomy or contract files change): `cargo clippy --all-targets -- -D warnings` and `cargo test --locked`
  in core, server and native (unit, API, contract and scale-shape tests), plus Clippy over the Vercel function staged the way
  `deploy/vercel/deploy.sh` stages it;
- **android** (when `android/` changes): `android/test/run.sh`, `android/build.sh` with a throwaway key, then
  `android/check-apk.sh`: the APK must stay under its 64 KiB size budget and reference no class R8 removed. The release
  overlay (`RELEASE=1`) is built and checked too.

First runs on GitHub (2026-12-15, `699848e` and `2820c13`, ubuntu-latest): all jobs green. Durations of the first run, cold
cache: changes 5 s, lint 17 s, android 51 s, rust 3 min 49 s. `main` requires `guard`, `changes`, `lint`, `rust` and `android`
(a job skipped by its path filter counts as passed).

Run the same locally before a PR: `cargo fmt --check`, `cargo clippy --locked --all-targets -- -D warnings` and
`cargo test --locked` in the crate you touched, and `android/check-apk.sh` after `android/build.sh`.
Formatting-only commits are listed in `.git-blame-ignore-revs` (`git config blame.ignoreRevsFile .git-blame-ignore-revs`).

A protected file may change only with the owner's approval: label the PR `owner-approved` (the owner applies it).

## Toolchain and reproducible builds

(Formerly docs/building.md, merged here on 2026-12-15.)

| Tool | Version used | Notes |
|---|---|---|
| Rust | 1.99.0 (stable) | `cargo build --locked` everywhere. Lock files are committed. |
| Android SDK build-tools | 36.1.0 | aapt2, zipalign, apksigner, d8/R8 |
| Android platform | android-36 `android.jar` | `ANDROID_JAR` |
| Kotlin compiler | kotlinc, `KOTLIN_HOME` | JVM target 17, only kotlin-stdlib is shipped |
| JDK | 17 or newer | keytool, `-Xcheck:jni` host tests |
| NDK | not installed | needed only for `libautodex.so` on Android (reports/security-hardening.md §10) |

### Server

    cd server && cargo test --locked && cargo build --release --locked
    # target/release/autodex-server; configuration in README and deploy/README.md

### Android

    android/build.sh                    # development APK, development key (android/autodex.keystore, git-ignored)
    DEV_SERVER=http://10.0.2.2:8421 android/build.sh   # emulator build: plain HTTP to that address only
    android/build-release.sh            # release: android/dist/AutoDex-v<version>.apk + SHA256SUMS.txt

`build-release.sh` refuses to run with `DEV_SERVER` set or with uncommitted changes under `android/`, `core/` or `native/`.
It checks the result: signed with the release key, not debuggable, HTTPS only, no development address, expected version code.

Reproducible: zip entries carry the commit time (`SOURCE_DATE_EPOCH`, by default the last commit's time) and the APK signature
is deterministic. Building the same commit twice gives byte-identical APKs (checked 2026-12-13). Someone without the release
key can still compare everything but the signature: `unzip` both APKs and `diff -r` them, ignoring `META-INF/`.

Architectures: the current APK has no native code, so it runs on ARM64 phones and on x86_64 emulators alike. Once
`libautodex.so` is added (`NATIVE_LIB=`), the release is built for `arm64-v8a`. An emulator build for `x86_64` is a separate,
development-only APK, and its measurements are emulator figures.

### Version numbers

`android/version.properties`: raise `VERSION_CODE` by one for every release, and set `VERSION_NAME`. Android installs an
update over the old app, keeping its data, only when the version code is higher, the application id (`app.autodex`) is the
same and the APK is signed with the same key.

## Owner only: publication sync

The owner develops in a private repository whose history is never pushed. `ops/publish.sh` moves work between it, the sanitized
publication clone and GitHub. `main` is protected (pull requests with passing `guard` and `ci`, no force-push); the
owner's `ops/publish.sh push` goes through as a repository administrator (admins are not included in the rule), and is
still a plain, fast-forward push. Contributors always use pull requests:

    ops/publish.sh status        # what changed on each side since the last sync, and files changed on both
    ops/publish.sh import        # contributors' merged work from GitHub main -> development repository (uncommitted)
    ops/publish.sh resolved F    # after merging by hand a file import reported as changed on both sides
    ops/publish.sh export        # committed owner work -> publication clone; refuses if GitHub has unimported commits
    ops/publish.sh commit "msg"  # commit there under the no-reply identity
    ops/publish.sh push          # plain push, never --force; re-checks GitHub and scans for secrets first

A file is only copied in either direction if the destination copy is unchanged since the last sync, so neither side's work is
overwritten. Contributors never need this: they work on GitHub branches and pull requests only.
