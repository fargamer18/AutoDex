# Third-party notices

AutoDex itself has no licence yet (all rights reserved; see README). It ships or links the components below, each under its
own licence. The list is generated from `docs/sbom.cdx.json` (`python3 ops/sbom.py`), limited to code that ends up in the
server, `libautodex.so` or the APK. Training-only Python packages are in the SBOM, and none of them is distributed.

Licence texts: each crate's source (`cargo vendor` or crates.io) holds its `LICENSE*` files. Apache-2.0 and MIT require keeping
the copyright notice and licence text when redistributing binaries; a binary release must bundle those texts. That step is open and
tracked in docs/beta-release.md.

## Not code

| Item | Licence | Notes |
|---|---|---|
| Training photos | Wikimedia Commons, per file (CC BY, CC BY-SA, public domain) | Not distributed. Authors and licences recorded per photo (`data/`, not in git) |
| Plate detector training data | Open Images V7: annotations CC BY 4.0, images listed as CC BY 2.0 | Not distributed |
| Classifier and plate detector weights | **Unresolved**: ImageNet-initialised (ImageNet terms are non-commercial research) and trained on attributed Commons photos | **Not distributed.** Not in git, the APK or releases |
| DINOv2-S (distillation teacher) | Apache-2.0 | Used locally only |
| Kotlin standard library (in the APK) | Apache-2.0 | JetBrains |
| SQLite, as libSQL (bundled through libsql-ffi) | SQLite: public domain; libSQL changes: MIT | |

## Rust crates in shipped binaries

The standalone server, `libautodex.so` and the Vercel function (`deploy/vercel`), resolved from their lockfiles on
2026-12-14 (normal and build dependencies only). The libSQL client brings rustls, ring and webpki-roots for HTTPS to Turso.

### MIT OR Apache-2.0 (135)

anyhow 1.0.105, argon2 0.6.0, async-trait 0.1.92, base64 0.21.7, base64 0.22.1, base64 0.23.1, bitflags 2.13.2, blake2 0.11.0, block-buffer 0.12.2, bumpalo 3.20.4, cc 1.14.0, cfg-if 1.0.5, cmake 0.1.58, core-foundation 0.10.1, core-foundation 0.9.4, core-foundation-sys 0.8.7, cpufeatures 0.3.2, crc32fast 1.5.6, crossbeam-deque 0.8.8, crossbeam-epoch 0.9.21, crossbeam-utils 0.8.23, crypto-common 0.2.2, digest 0.11.3, either 1.19.0, errno 0.3.15, fdeflate 0.3.7, find-msvc-tools 0.1.18, flate2 1.1.11, form_urlencoded 1.2.3, futures 0.3.34, futures-channel 0.3.34, futures-core 0.3.34, futures-executor 0.3.34, futures-io 0.3.34, futures-macro 0.3.34, futures-sink 0.3.34, futures-task 0.3.34, futures-util 0.3.34, getrandom 0.2.17, getrandom 0.4.4, glob 0.3.4, hashbrown 0.17.2, hermit-abi 0.5.3, home 0.5.12, http 0.2.12, http 1.6.0, httparse 1.10.1, httpdate 1.0.3, hybrid-array 0.4.16, image 0.25.10, image-webp 0.2.5, ipnet 2.12.3, itertools 0.12.1, itoa 1.0.19, lazy_static 1.5.1, libc 0.2.191, lock_api 0.4.14, log 0.4.35, mime 0.3.18, num-traits 0.2.19, num_cpus 1.17.0, once_cell 1.21.4, parking_lot 0.12.5, parking_lot_core 0.9.12, password-hash 0.6.1, percent-encoding 2.3.2, png 0.18.1, prettyplease 0.2.37, proc-macro2 1.0.107, quote 1.0.47, rand 0.8.8, rand_core 0.6.4, rayon 1.12.0, rayon-core 1.13.0, regex 1.13.2, regex-automata 0.4.19, regex-syntax 0.8.12, rten 0.28.0, rten-base 0.28.0, rten-gemm 0.28.0, rten-onnx 0.28.0, rten-parallel 0.28.0, rten-shape-inference 0.28.0, rten-simd 0.28.0, rten-tensor 0.28.0, rten-vecmath 0.28.0, rustls-pki-types 1.16.0, rustversion 1.0.23, scopeguard 1.2.0, security-framework 2.11.1, security-framework-sys 2.17.0, serde 1.0.230, serde_core 1.0.230, serde_derive 1.0.230, serde_json 1.0.157, serde_path_to_error 0.1.20, sha2 0.11.3, shlex 1.3.0, shlex 2.0.1, signal-hook-registry 1.4.9, simdutf8 0.1.5, siphasher 1.0.5, smallvec 1.16.6, socket2 0.5.10, socket2 0.6.5, syn 2.0.119, syn 3.0.10, system-configuration 0.8.0, system-configuration-sys 0.6.0, thiserror 1.0.69, thiserror-impl 1.0.69, typeid 1.0.3, typenum 1.20.1, uncased 0.9.10, wasm-bindgen 0.2.130, wasm-bindgen-macro 0.2.130, wasm-bindgen-macro-support 0.2.130, wasm-bindgen-shared 0.2.130, windows-link 0.101.0, windows-link 0.2.1, windows-registry 0.101.0, windows-result 0.101.0, windows-strings 0.101.0, windows-sys 0.52.0, windows-sys 0.59.0, windows-sys 0.61.2, windows-targets 0.52.6, windows_aarch64_gnullvm 0.52.6, windows_aarch64_msvc 0.52.6, windows_i686_gnu 0.52.6, windows_i686_gnullvm 0.52.6, windows_i686_msvc 0.52.6, windows_x86_64_gnu 0.52.6, windows_x86_64_gnullvm 0.52.6, windows_x86_64_msvc 0.52.6

### MIT (44)

async-stream 0.3.6, async-stream-impl 0.3.6, axum 0.8.9, axum-core 0.5.6, bytes 1.12.2, h2 0.3.27, h2 0.4.21, http-body 0.4.6, http-body 1.1.0, http-body-util 0.1.5, hyper 0.14.32, hyper 1.13.1, hyper-util 0.1.22, libsql 0.10.0, libsql-ffi 0.10.0, libsql-hrana 0.10.0, libsql-sys 0.10.0, mio 1.2.5, multer 3.1.0, nom 7.1.3, phf 0.11.3, phf_codegen 0.11.3, phf_generator 0.11.3, phf_shared 0.11.3, redox_syscall 0.5.18, schannel 0.1.31, simd-adler32 0.3.10, slab 0.4.12, spin 0.9.9, tokio 1.54.1, tokio-macros 2.7.2, tokio-stream 0.1.19, tokio-util 0.7.20, tower 0.4.13, tower 0.5.3, tower-layer 0.3.3, tower-service 0.3.3, tracing 0.1.44, tracing-attributes 0.1.32, tracing-core 0.1.36, try-lock 0.2.5, want 0.3.2, which 4.4.2, zmij 1.0.23

### Apache-2.0 OR MIT (15)

atomic-waker 1.1.2, autocfg 1.5.1, base64ct 1.8.3, cmov 0.5.4, const-oid 0.10.3, ctutils 0.4.9, equivalent 1.0.3, indexmap 2.15.0, multiversion_no_op 1.0.0, phc 0.6.1, pin-project 1.2.0, pin-project-internal 1.2.0, pin-project-lite 0.2.19, rustc-hash 2.1.4, zeroize 1.9.2

### MIT/Apache-2.0 (9)

core_detect 1.0.0, fallible-iterator 0.3.0, lazycell 1.3.0, minimal-lexical 0.2.1, openssl-probe 0.1.6, quick-error 2.0.1, serde_urlencoded 0.7.1, tokio-rustls 0.25.0, version_check 0.9.5

### Apache-2.0 (7)

axum-streams 0.24.0, clang-sys 1.9.1, kotlin-stdlib bundled with kotlinc, prost 0.12.6, prost-derive 0.12.6, sync_wrapper 1.0.3, vercel_runtime 2.4.1

### Apache-2.0 OR ISC OR MIT (4)

hyper-rustls 0.25.0, rustls 0.22.4, rustls-native-certs 0.7.3, rustls-pemfile 2.2.0

### Apache-2.0/MIT (4)

cexpr 0.6.0, libsql-sqlite3-parser 0.13.0, peeking_take_while 0.1.2, rustc-hash 1.1.0

### Unlicense OR MIT (4)

aho-corasick 1.1.5, byteorder 1.5.1, byteorder-lite 0.1.0, memchr 2.8.4

### Apache-2.0 WITH LLVM-exception OR Apache-2.0 OR MIT (3)

linux-raw-sys 0.4.15, rustix 0.38.44, wasi 0.11.1+wasi-snapshot-preview1

### ISC (3)

libloading 0.8.9, rustls-webpki 0.102.8, untrusted 0.9.0

### BSD-2-Clause OR Apache-2.0 OR MIT (2)

zerocopy 0.7.35, zerocopy-derive 0.7.35

### BSD-3-Clause (2)

bindgen 0.66.1, subtle 2.6.1

### BSD-3-Clause OR Apache-2.0 (2)

moxcms 0.8.2, pxfm 0.2.1

### CDLA-Permissive-2.0 (2)

webpki-roots 0.26.11, webpki-roots 1.0.12

### MIT OR Apache-2.0 OR Zlib (2)

zune-core 0.5.4, zune-jpeg 0.5.15

### MIT OR Zlib OR Apache-2.0 (2)

miniz_oxide 0.8.9, miniz_oxide 0.9.1

### (Apache-2.0 OR MIT) AND BSD-3-Clause (1)

encoding_rs 0.8.44

### (MIT OR Apache-2.0) AND Unicode-3.0 (1)

unicode-ident 1.0.27

### 0BSD OR MIT OR Apache-2.0 (1)

adler2 2.0.1

### Apache-2.0 / MIT (1)

fnv 1.0.7

### Apache-2.0 AND ISC (1)

ring 0.17.14

### Apache-2.0 OR BSL-1.0 (1)

ryu 1.0.23

### MIT AND BSD-3-Clause (1)

matchit 0.8.4

### MIT OR Apache-2.0 OR LGPL-2.1-or-later (1)

r-efi 7.2.0

### Zlib (1)

zlib-rs 0.6.9

### Zlib OR Apache-2.0 OR MIT (1)

bytemuck 1.25.2
