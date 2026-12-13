# Building and reproducibility

| Tool | Version used | Notes |
|---|---|---|
| Rust | 1.99.0 (stable) | `cargo build --locked` everywhere. Lock files are committed. |
| Android SDK build-tools | 36.1.0 | aapt2, zipalign, apksigner, d8/R8 |
| Android platform | android-36 `android.jar` | `ANDROID_JAR` |
| Kotlin compiler | kotlinc, `KOTLIN_HOME` | JVM target 17, only kotlin-stdlib is shipped |
| JDK | 17 or newer | keytool, `-Xcheck:jni` host tests |
| NDK | not installed | needed only for `libautodex.so` on Android (reports/security-hardening.md §10) |

## Server

    cd server && cargo test --locked && cargo build --release --locked
    # target/release/autodex-server; configuration in README and deploy/README.md

## Android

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

## Version numbers

`android/version.properties`: raise `VERSION_CODE` by one for every release, and set `VERSION_NAME`. Android installs an
update over the old app, keeping its data, only when the version code is higher, the application id (`app.autodex`) is the
same and the APK is signed with the same key.
