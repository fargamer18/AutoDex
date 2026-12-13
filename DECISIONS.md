# Decisions

1. **Commons and Wikidata as the primary dataset.** The usual academic sets are non-commercial. See DATASETS.md.
2. **RTen for the server, NCNN kept for on-device.** NCNN is 3 to 4 times faster on x86 float32, but RTen takes about 10 ms on one
   thread, and JPEG decoding costs more than that for a large photo. RTen is pure Rust: no C++ in the process that handles
   uploads, and simple ARM64 builds. Revisit if ARM64 measurements disagree.
3. **MobileNetV3 Small at 224 px as baseline.** 8.4 MB float32 and 2.3 MB INT8 with a 500-class head. A larger teacher is worth
   trying only once the baseline shows the data is good enough.
4. **The server does not store photos.** This removes the largest privacy, storage and moderation cost. Users keep their own.
5. **rusqlite with one connection instead of SQLx and a pool.** Less code and memory. Revisit if load tests show lock waits.
6. **Rate limiting in 30 lines in process.** There is one process, so a shared store adds nothing.
7. **Unknown rejection by thresholded, temperature-scaled softmax.** Needs no extra model. Judge it by AUROC in BENCHMARKS.md.
8. **Detector used only for cleaning data.** The server classifies the whole photo, so training mixes full frames and crops.
9. **Rarity starts as editorial judgement** in `taxonomy/rarity.csv`. It is not measured; real sighting counts can replace it.
10. **Specs need a source.** The table requires one, and it stays empty rather than holding remembered numbers.
12. **FP16 is the deployment format.** Same accuracy as float32 at half the file. INT8 is 1.8 MB but 8 points worse even after
    the fix, and no faster on this CPU. Revisit once accuracy is established, and on ARM64.
13. **An extra "other car" output** trained on 61 unsupported models, judged against separate unsupported models. Whether it
    helps is measured (`small` vs `small_other`), not assumed.
14. **Selection on validation only**, by "accepted and right" at 10% validation FAR. Test data is read only by the report.
15. **Plates are covered with solid black, not blurred.** Blur can be partly reversed. The server only returns boxes; the
    phone covers them in its stored copy. Sharing still asks for confirmation because the detector misses plates.
16. **Unattended pipeline under systemd** (`ops/pipeline.py`): standard library, one task per resource lane, bounded
    attempts, failures stop only dependants. No monitoring session needed.
17. **Development builds** (`DEV_SERVER=...`) allow plain HTTP to one LAN address. Release builds stay HTTPS-only.
11. **Slow crawling.** The Commons API returned 429 at a few requests per second, so the collector is paced, obeys
    `Retry-After`, and slows down further when throttled.
18. **The region is part of the account**, changeable once a week. Tiers differ by region, so a region chosen per photo was
    an XP lever. Seven days still lets a traveller switch. (2026-12-13 audit, as are 19 to 23.)
19. **An alternative pays the lower tier** of itself and the model's first choice. Otherwise the best strategy is to always
    claim the rarest car offered. It costs honest users XP when the model ranked their car second.
20. **The daily cap covers catches only, plus at most 3 paid catches per vehicle a day.** Achievements are finite, so
    capping them only lost XP for good.
21. **A band index for duplicate photos**, not a BK-tree or a vector index: plain SQL, exact for distance 3 or less
    (pigeonhole over four 16-bit bands), and 4 rows per claimed photo.
22. **`core/` is shared by the server and the JNI library**, so on-device and server answers come from one piece of code. The
    JNI layer declares its ten functions by hand instead of adding the `jni` crate. An offline answer is a preview and
    never gives XP.
23. **Catalogue scaling is driven by access patterns first** (per-make pages, search, per-claim set checks). Normalised
    make and model tables, aliases and model-class mapping wait until there is data (docs/catalogue.md).
