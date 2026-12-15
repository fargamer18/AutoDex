# APK reproducibility (2026-12-15)

## Why the two version-100 APKs differ

| | Local `android/dist/AutoDex-v0.1.0-alpha.apk` | Draft release v0.1.0-alpha asset |
|---|---|---|
| SHA-256 | `175353ce…a5321f` | `2fed8d6a…3b0e26` |
| Size | 57,947 bytes | 57,947 bytes |
| Version code / name | 100 / 0.1.0-alpha | 100 / 0.1.0-alpha |
| Signer | CN=AutoDex release, RSA 4096, cert `650990d9…215720` | same |
| Built from | development clone, commit `89613c2` (04:24:58) | publication clone, commit `e8f0836` (04:28:37) |

Both were compared file by file: every entry has the same content, CRC, size, compression method and order. The only
differences are the **zip timestamps** of `classes.dex` and `META-INF/*` (04:24:58 against 04:28:38; zip times step by 2 s)
and the v1/v3 signatures, which cover those bytes. `android/build.sh` stamped the entries it adds with the HEAD commit
time, and the same sources were committed at different times in the two clones. Nothing in the app differs.

Both files are kept for reference, read-only, outside git: `/var/tmp/autodex/apk-evidence/` (with `SHA256SUMS.txt`; also
the 101 build used by the earlier release test and the other-key development build).

## Fix

- Entries are stamped 1980-01-01 (`SOURCE_DATE_EPOCH=315532800`, as aapt2 already does for its own entries), whatever the
  clone or commit time.
- Signing schemes are pinned to what 0.1.0-alpha shipped with: v1 + v3, no v2 or v4. RSA PKCS#1 signatures are
  deterministic, so the same input and key give the same bytes.
- `android/toolchain.lock` pins d8/R8, apksigner, aapt2, zipalign, kotlinc compiler and stdlib, and android.jar by SHA-256,
  and Java 17.0.20.1, kotlinc 2.5.0, Info-ZIP 3.0 by version. `build-release.sh` refuses to build with anything else.
- Each release writes `dist/SHA256SUMS-<version>.txt` and `dist/BUILD-<version>.txt` (commit, tree, checksum, size,
  tools, signer), so building one version no longer overwrites another's record.

## Verification: release candidate 0.1.2-alpha (102)

Built twice with `android/build-release.sh` (on the PC, under the temperature guard):

1. development clone, commit `699a4a6`;
2. a separate clone checked out at a commit made for the test with the **same tree** (`80e6340e`) and a **different commit
   time** (2027-01-01), which reproduces the situation behind the 100 mismatch.

Both gave **byte-identical** APKs:

| | |
|---|---|
| File | `AutoDex-v0.1.2-alpha.apk` |
| SHA-256 | `3084832f38ed6708be8a159ada86eb28981a33620f0a5e08be013f6baeac4e53` |
| Size | 57,947 bytes |
| Version code / name | 102 / 0.1.2-alpha |
| Source | commit `699a4a6a9ff814b2651b4fa064c476241f84580b` (tree `80e6340e68e1fc279f8ac41fba5afbefd9f4b58a`) |
| Signer | CN=AutoDex release, cert SHA-256 `650990d9475afeb2e557262c9105643fa490b3abdc3282ec60ad05e5ab215720` |
| Environment | Arch Linux PC; OpenJDK 17.0.20.1; kotlinc-jvm 2.5.0; Android build-tools 36.1.0; Info-ZIP 3.0; SOURCE_DATE_EPOCH 315532800 |
| Release checks | signed with the release key, not debuggable, cleartext refused, no development address, version code 102 |

The commit `699a4a6` is in the development history; the published history has its own commit with the same files (see
`docs/HISTORY.md`). The bytes no longer depend on the commit, so a clone whose `android/` files match should build the same APK; that was shown with the test clone above, not yet in the publication clone itself.

Release tests of this exact file: `reports/release-tests-0.1.0.md` (section "0.1.2-alpha"). The GitHub release stays a
draft until the release blockers are resolved.
