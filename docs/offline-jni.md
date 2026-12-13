# Offline recognition through JNI

Status: the architecture is in place and tested on the host. The Android build is waiting for an NDK. Owner rule:
production offline recognition goes through JNI, and the app never ships or runs a standalone binary.

## Parts

    MainActivity ──> OfflineRecognizer (android/src/Offline.kt)
                        │  System.loadLibrary("autodex"), JNI
                        v
                     libautodex.so (native/: Engine and src/jni.rs)
                        │
                        v
                     autodex-core (core/): decode limits, EXIF, preprocessing, RTen, plate decoding, known/unknown
                        ^
                        │  the same crate
                     autodex-server (server/)

`core/` is the server's former `vision.rs`, moved without changes. Decoding, resizing, normalisation, temperature,
threshold and the "other car" rule are therefore one piece of code for both. With the same `model.onnx` and `labels.json`
(the FP16 serving files), an offline answer equals the server's. `native/src/lib.rs` tests this against the server's steps
written out.

## Interface (ABI 1)

| Kotlin (`app.autodex.Native`) | Does |
|---|---|
| `abi(): Int` | 1. The app uses the library only if this matches `Native.ABI`. |
| `open(dir, threads): Long` | Loads `model.onnx` and `labels.json`, plus `plates.onnx` and `plates.json` if present. Returns a handle. |
| `identify(handle, photos: Array<ByteArray>): String` | 1 to 4 JPEG/PNG/WebP files of up to 8 MB each. Returns JSON with `known`, `predictions`, `plates` and `model_note`, the server's fields without a sighting id. |
| `close(handle)` | Frees the model. |

- **Errors:** any failure, including a Rust panic, becomes `IllegalStateException` with a message. Nothing unwinds across JNI.
- **Contract:** a handle is used by one thread at a time and closed once. `OfflineRecognizer` enforces both (`@Synchronized`, and the handle is zeroed before close).
- **Memory:** a photo's size is checked before it is copied out of the Java heap. Decoding keeps the server's limits (16 MP,
  6,000 px a side). The model is loaded once per `open`. On this PC the server's classifier peaks at about 34 MB RSS. The
  Android figure must be measured on the device.
- **JNI surface:** ten JNIEnv functions are declared by hand, each by its table slot. They were checked against the JDK's
  `jni.h`, and the table is fixed by the JNI specification, ART included. Every slot runs in `native/test-jvm.sh` under
  `-Xcheck:jni`. The `jni` crate is not in the offline registry, and ten functions do not justify adding it.

## How offline results are used

An offline answer is a **preview**. XP, garage entries and duplicate checks stay on the server, which is the only judge.
A phone's result can be forged, so it is never trusted for XP.

1. With no connection, the app runs `OfflineRecognizer` on the sanitised shots (EXIF is already gone) and shows the answer.
   If a plate model is bundled, it hides plates.
2. The shots stay as a pending set (the existing `new-*.jpg` files, kept rather than deleted on start while marked pending).
3. Online again, the app sends them to `/v1/identify` and offers the server's answer for claiming. If the two differ, the
   server's answer counts.

None of this is wired into the screens yet. `Native.available` is false in every current APK, so behaviour is unchanged.

## Model delivery

Recommended first: the FP16 `model.onnx` (8.8 MB) and `labels.json` go in the APK's assets and are copied to `filesDir/model`
on first start. The APK signature then covers their integrity, at the cost of a larger APK and a model updated only with
the app. Download from the server comes later and needs a signed manifest (hash and model version), checked before `open`.

## Building for Android (once an NDK is installed)

    rustup target add aarch64-linux-android
    export CARGO_TARGET_AARCH64_LINUX_ANDROID_LINKER=$NDK/toolchains/llvm/prebuilt/linux-x86_64/bin/aarch64-linux-android33-clang
    export RUSTFLAGS="-C link-arg=-Wl,-z,max-page-size=16384"   # 16 KB pages, required on Android 15 devices that use them
    cargo build --release --manifest-path native/Cargo.toml --target aarch64-linux-android
    NATIVE_LIB=$CARGO_TARGET_DIR/aarch64-linux-android/release/libautodex.so android/build.sh

`android/build.sh` then stores the library uncompressed in `lib/arm64-v8a/` with 16 KB alignment, and keeps native method
names out of R8's renaming. That hook has not been run, since there is no library to package.

## Verified

- `cargo test` in `native/` (model and photo set through `AUTODEX_TEST_MODEL` / `AUTODEX_TEST_PHOTO`): the engine gives the
  server pipeline's answer. A validation J70 photo was recognised as J70 at 0.990.
- `native/test-jvm.sh MODEL_DIR PHOTO`: 14 checks through real JNI on OpenJDK 17 under `-Xcheck:jni`. They cover the
  version, open errors, one and two angles, 0 and 5 photos, garbage, null arrays and elements, a 9 MB photo refused before
  copying, a zero handle, use after errors, and close.

## Not verified

- An aarch64 Android build, loading inside the app, and speed and memory on a phone. Emulator figures would not stand in
  for these, so they wait for the Galaxy A55 benchmark scripts.
- The `NATIVE_LIB` packaging step and the 16 KB alignment.
