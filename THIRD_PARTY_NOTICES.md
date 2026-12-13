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
| SQLite (bundled through libsqlite3-sys) | Public domain | |

## Rust crates in shipped binaries

### MIT OR Apache-2.0 (81)

argon2 0.6.0, bitflags 2.13.2, blake2 0.11.0, block-buffer 0.12.2, bumpalo 3.20.4, cc 1.14.0, cfg-if 1.0.5, cpufeatures 0.3.2, crc32fast 1.5.6, crossbeam-deque 0.8.8, crossbeam-epoch 0.9.21, crossbeam-utils 0.8.23, crypto-common 0.2.2, digest 0.11.3, either 1.19.0, errno 0.3.15, fdeflate 0.3.7, find-msvc-tools 0.1.18, flate2 1.1.11, form_urlencoded 1.2.3, futures-core 0.3.34, futures-task 0.3.34, futures-util 0.3.34, getrandom 0.4.4, hashbrown 0.17.2, hashlink 0.12.3, hermit-abi 0.5.3, http 1.6.0, httparse 1.10.1, httpdate 1.0.3, hybrid-array 0.4.16, image 0.25.10, image-webp 0.2.5, itoa 1.0.19, libc 0.2.191, log 0.4.35, mime 0.3.18, num-traits 0.2.19, num_cpus 1.17.0, once_cell 1.21.4, password-hash 0.6.1, percent-encoding 2.3.2, pkg-config 0.3.34, png 0.18.1, proc-macro2 1.0.107, quote 1.0.47, rayon 1.12.0, rayon-core 1.13.0, rten 0.28.0, rten-base 0.28.0, rten-gemm 0.28.0, rten-onnx 0.28.0, rten-parallel 0.28.0, rten-shape-inference 0.28.0, rten-simd 0.28.0, rten-tensor 0.28.0, rten-vecmath 0.28.0, rustversion 1.0.23, scopeguard 1.2.0, serde 1.0.230, serde_core 1.0.230, serde_derive 1.0.230, serde_json 1.0.157, serde_path_to_error 0.1.20, sha2 0.11.3, shlex 2.0.1, signal-hook-registry 1.4.9, simdutf8 0.1.5, smallvec 1.16.6, socket2 0.6.5, syn 3.0.10, thiserror 2.0.21, thiserror-impl 2.0.21, typeid 1.0.3, typenum 1.20.1, wasm-bindgen 0.2.130, wasm-bindgen-macro 0.2.130, wasm-bindgen-macro-support 0.2.130, wasm-bindgen-shared 0.2.130, windows-link 0.2.1, windows-sys 0.61.2

### MIT (24)

axum 0.8.9, axum-core 0.5.6, bytes 1.12.2, http-body 1.1.0, http-body-util 0.1.5, hyper 1.13.1, hyper-util 0.1.22, libsqlite3-sys 0.41.0, mio 1.2.5, multer 3.1.0, rsqlite-vfs 0.2.0, rusqlite 0.44.0, simd-adler32 0.3.10, slab 0.4.12, spin 0.9.9, sqlite-wasm-rs 0.7.0, tokio 1.54.1, tokio-macros 2.7.2, tower 0.5.3, tower-layer 0.3.3, tower-service 0.3.3, tracing 0.1.44, tracing-core 0.1.36, zmij 1.0.23

### Apache-2.0 OR MIT (10)

atomic-waker 1.1.2, autocfg 1.5.1, base64ct 1.8.3, cmov 0.5.4, const-oid 0.10.3, ctutils 0.4.9, multiversion_no_op 1.0.0, phc 0.6.1, pin-project-lite 0.2.19, rustc-hash 2.1.4

### MIT/Apache-2.0 (7)

core_detect 1.0.0, fallible-iterator 0.3.0, fallible-streaming-iterator 0.1.9, quick-error 2.0.1, serde_urlencoded 0.7.1, vcpkg 0.2.15, version_check 0.9.5

### Apache-2.0 (2)

kotlin-stdlib bundled with kotlinc, sync_wrapper 1.0.3

### Unlicense OR MIT (2)

byteorder-lite 0.1.0, memchr 2.8.4

### Zlib (2)

foldhash 0.2.0, zlib-rs 0.6.9

### MIT OR Zlib OR Apache-2.0 (2)

miniz_oxide 0.8.9, miniz_oxide 0.9.1

### BSD-3-Clause OR Apache-2.0 (2)

moxcms 0.8.2, pxfm 0.2.1

### MIT OR Apache-2.0 OR Zlib (2)

zune-core 0.5.4, zune-jpeg 0.5.15

### MIT OR Apache-2.0 OR LGPL-2.1-or-later (1)

r-efi 7.2.0

### (MIT OR Apache-2.0) AND Unicode-3.0 (1)

unicode-ident 1.0.27

### 0BSD OR MIT OR Apache-2.0 (1)

adler2 2.0.1

### Apache-2.0 WITH LLVM-exception OR Apache-2.0 OR MIT (1)

wasi 0.11.1+wasi-snapshot-preview1

### Zlib OR Apache-2.0 OR MIT (1)

bytemuck 1.25.2

### Apache-2.0 OR BSL-1.0 (1)

ryu 1.0.23

### MIT AND BSD-3-Clause (1)

matchit 0.8.4

### (Apache-2.0 OR MIT) AND BSD-3-Clause (1)

encoding_rs 0.8.44

