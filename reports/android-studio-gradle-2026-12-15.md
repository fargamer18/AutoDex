# Android Studio and Gradle compatibility, 2026-12-15 (investigation)

Question from the external review: can contributors use Android Studio, and would Gradle compatibility cost APK size or
runtime dependencies? This page records what the app needs, what Studio needs, and the options. **Nothing was installed
or downloaded**: no Android Studio, Gradle or Android Gradle Plugin (AGP) exists on the owner's PC, and adding Gradle needs
the owner's approval (AGENTS.md §7; decision log "Shell-built Android app, no Gradle"). Statements about Studio and AGP
behaviour below come from their documented behaviour, not from a run here.

## Today (measured on the PC, 2026-12-15)

| | |
|---|---|
| Build | `android/build.sh`: aapt2 → kotlinc 2.5.0 → R8 (build-tools 36.1.0) → zipalign → apksigner. About 60 s. |
| Dependencies | none beyond `kotlin-stdlib`, which R8 shrinks to the parts used |
| APK | 57,947 bytes after the Activity split (classes.dex 86,436 bytes, 117 classes); 53,851 before it |
| Reproducible | same commit, same bytes (zip times from the commit) |
| Checks | `android/check-apk.sh` (64 KiB budget, no missing classes) locally and in CI |

## What Android Studio needs

Studio's Android features (run/debug buttons, layout inspector, Logcat filters by app, APK analyser on build output)
come from a **Gradle** project that it syncs. Without one, Studio or IntelliJ IDEA still works as a **Kotlin editor** if
the module is told where `android.jar` and the Kotlin standard library are. Debugging also works without Gradle: attach to
the running app's process (Run → Attach Debugger to Android Process) with any debuggable build. The development APK from
`build.sh` is debuggable only if the manifest says so, and it does not today.

## Options

| | A. Editor setup, no Gradle (recommended now) | B. Optional Gradle build for the IDE only | C. Move the build to Gradle |
|---|---|---|---|
| What | an IntelliJ module file (`android/autodex.iml`, ~20 lines) naming `src/` as Kotlin sources and `android.jar` + `kotlin-stdlib` as libraries through path variables; `build.sh` stays the only build | `android/studio/` with `settings.gradle.kts` + `build.gradle.kts` (AGP, no other plugins or libraries) whose source sets point at the existing `src/`, `res/` and manifest; `build.sh` stays the official build | Gradle replaces `build.sh` |
| APK size / runtime deps | unchanged / none | unchanged for the shipped APK (built by `build.sh`); a Studio-built APK uses the same R8 and stdlib, so it should be within a few KB, unmeasured | AGP defaults add `META-INF` version files and a baseline profile; with `minifyEnabled` and no libraries, likely 60-70 KB; unmeasured |
| Developer download | none | Gradle distribution + AGP + Kotlin plugin: several hundred MB per machine | same as B |
| Risk | none to the build | two builds can drift: CI would build both and compare `classes.dex` class lists | loses the commit-time reproducibility that `build.sh` gives, unless configured |
| Approval needed | no (editor files only) | **yes** (Gradle, AGENTS.md §7) | **yes**, and it reverses a recorded decision |

## What B (or C) would have to handle

These are differences between the current build and what AGP expects. Each one is small, but each is a place where the two
builds could disagree.

1. **Manifest `package` attribute.** AGP 8 and later refuse `package=` in the source manifest and expect `namespace` in
   the build file. B could use a copy of the manifest without it, or `build.sh` could pass `--rename-manifest-package` to
   aapt2 and the attribute could be dropped. `app.autodex` must not change (AGENTS.md §6).
2. **Build variants.** `DEV_SERVER` and `RELEASE=1` are resource overlays written by `build.sh` (`R.string.dev_server`,
   `R.bool.release`, `network.xml`). In Gradle these become `resValue` entries and a per-build-type `res/` directory.
   The release rule (HTTPS only, not debuggable) must stay enforced by `build-release.sh`, which B does not touch.
3. **Version code.** `build.sh` counts commits for development builds; `version.properties` for releases. Gradle would read
   the same file.
4. **R8 rules.** The two lines `build.sh` adds (`-dontwarn org.jetbrains.annotations.**`, keep JNI method names) go into
   `proguard-rules.pro`.
5. **Signing.** Only the development key, in B. Release signing stays in `build-release.sh`, with the key outside the
   repository.
6. **Toolchain.** Kotlin 2.5.0, compile SDK 36, min SDK 33, JVM target 17, as in `build.sh`. AGP's built-in Kotlin support
   or the Kotlin Gradle plugin, at the same Kotlin version.

## Recommendation

1. **A now**: add the editor module file and a short "Using Android Studio or IntelliJ" section to docs/DEVELOPMENT.md. It
   costs nothing and needs no approval. (Issue opened. It needs one contributor with Studio to check it, since there is no
   IDE on the owner's PC.)
2. **B only if** the Android track finds A not enough after using it. It needs the owner's approval for Gradle. If approved:
   build both in CI, keep `build.sh` as the release build, and add a CI step that fails when the two builds' class lists
   differ.
3. **Not C.** It would trade the reproducible 58 KB build for convenience the project does not need yet.
