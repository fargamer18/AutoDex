# Decisions

1. **Commons and Wikidata as the primary dataset.** The usual academic sets are non-commercial. See docs/DATASETS.md.
2. **RTen for the server, NCNN kept for on-device.** NCNN is 3 to 4 times faster on x86 float32, but RTen takes about 10 ms on one
   thread, and JPEG decoding costs more than that for a large photo. RTen is pure Rust: no C++ in the process that handles
   uploads, and simple ARM64 builds. Revisit if ARM64 measurements disagree.
3. **MobileNetV3 Small at 224 px as baseline.** 8.4 MB float32 and 2.3 MB INT8 with a 500-class head. A larger teacher is worth
   trying only once the baseline shows the data is good enough.
4. **The server does not store photos.** This removes the largest privacy, storage and moderation cost. Users keep their own.
5. **rusqlite with one connection instead of SQLx and a pool.** Less code and memory. Revisit if load tests show lock waits. (Library replaced by libSQL in 27; one local connection kept.)
6. **Rate limiting in 30 lines in process.** There is one process, so a shared store adds nothing.
7. **Unknown rejection by thresholded, temperature-scaled softmax.** Needs no extra model. Judge it by AUROC in reports/benchmarks.md.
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
    make and model tables, aliases and model-class mapping wait until there is data (reports/scalability.md, docs/CATALOGUE.md).
24. **Development without private assets** (2026-12-14): a fake colour-based model in the server (`AUTODEX_FAKE_MODEL=1`,
    loopback only), recorded API examples as the contract (`contracts/examples/`, checked by `server/tests/contract.rs`), and a
    standard-library mock server for the app. Contributors never need weights, data or credentials.
25. **Three tracks, one integrator** (2026-12-14): Lead / AI & Systems, Backend & Infrastructure, Android & Product Design.
    Branches and pull requests for everyone; the project lead merges. GitHub Free cannot protect `main` on a private personal
    repository, so the rules are agreements backed by a pre-commit hook and a pull-request check (`tools/guard.sh`).
    *Correction 2026-12-15:* the repository has been public since it was created, so protection is available; switching it
    on is an owner decision (docs/HISTORY.md).
26. **Two repositories for the owner** (2026-12-13/14): development history stays private (it carries a personal address);
    GitHub gets a sanitized snapshot plus normal commits. `ops/publish.sh` moves files both ways and refuses whenever a file
    changed on both sides since the last sync, so contributors' commits are never overwritten and nothing is force-pushed.

27. **libSQL for both targets** (2026-12-14): the server talks to SQLite through the `libsql` crate, a local file for the
    standalone server and Turso over HTTPS for Vercel, so there is one database layer, not two. Consequences: requests run as
    async transactions; hash distances are computed in Rust; the schema version lives in a `meta` table; SQL files are sent
    one statement at a time; the catalogue loads as JSON parameters. Replaces decision 5's rusqlite (one shared connection
    locally is kept).
28. **Vercel test backend deployed from an allowlist** (2026-12-14): `deploy/vercel/deploy.sh` stages only the function,
    `server/` and `core/` and refuses anything that is not source, so weights, data and keys cannot reach the platform. The
    function refuses to start without invitations, shared rate limits, the platform address header and the expected schema.

29. **Distilled student not promoted** (2026-12-14, reports/distillation-comparison-2026-12-14.md): the DINOv2-taught
    random-start MobileNetV3-L reaches 75.2% test top-1 against 87.7% for the ImageNet-start baseline, turns away 46.9% of
    supported cars and is badly calibrated (ECE 13%). The baseline stays the reference; the real-model deployment is not
    prepared with the student.
30. **Catalogue and recognition are separate numbers** (2026-12-14, owner approved 5,000-6,000 vehicles): the catalogue is
    imported from Wikidata (CC0) by `taxonomy/wikidata_import.py` into `taxonomy/catalogue/`; `vehicles.source` says
    `pilot` or `wikidata`. Whether a vehicle is recognisable is never stored: it is the loaded model's class list, so the
    flag cannot drift from the model. The development model only names `pilot` vehicles.
31. **Search through a term table, paging by key** (2026-12-14): `vehicle_terms(term, vehicle_id)` with prefix ranges on the
    primary key, and `sort_key` keyset pages, because Turso bills rows read: a `LIKE` scan would read the whole catalogue on
    every keystroke, `OFFSET` paging would read every skipped row. Per-make totals live in `catalogue_makes`, kept by the
    loader.
32. **Retire, never delete** catalogue rows (2026-12-14): garages refer to them. Retired rows leave lists, search and
    corrections.
33. **Challenges list started sets** (2026-12-14): `/v1/challenges` returns the sets the user has a catch in, or every set
    of one make with `?make=`. A full list is thousands of sets at catalogue scale.
34. **Plates: manual masking for the alpha** (2026-12-14): the ImageNet-start detector is not deployed; a from-scratch
    detector on licence-audited photos is prepared (reports/plates-licence-audit-2026-12-14.md) and waits for approval.
35. **Frozen-feature retrieval is not the scaling answer by itself** (2026-12-14, reports/embedding-study.md): 76% val top-1
    with all references, 62.5% with 20 per car. The next embedding step is a learned projection, which needs approval.

## Alternatives considered and rejected

| Decision | Alternative | Why rejected |
|---|---|---|
| Commons + Wikidata data (1) | VMMRdb, CompCars, Stanford Cars, DVM-CAR | non-commercial or unclear photo rights (DATASETS.md) |
| RTen on the server (2) | NCNN, ONNX Runtime | NCNN is 3-4x faster on x86 but C++ in the upload path; RTen's ~10 ms is below decode cost. Revisit on ARM64 numbers |
| FP16 deployment (12) | INT8 | 8 points worse after the activation fix and no faster without VNNI |
| Top-probability rejection (7) | embedding distances, Mahalanobis, product rules | worse or no better on test (phase2 §6) |
| Term table search (31) | `LIKE` scans, FTS5 | a scan reads every row (billed on Turso); FTS5 availability on Turso unverified |
| Recognisable flag from the model (30) | a stored column | could drift from the deployed model |
| Wikidata catalogue (30) | scraping manufacturer sites or car databases | terms unclear or restrictive; Wikidata is CC0 |
| Server keeps no photos (4) | store photos for moderation or training | privacy, storage and moderation cost; poisoning risk |
| rusqlite, one connection (5) | SQLx with a pool | more code and memory; no measured lock waits at pilot scale |
| In-process rate limits (6) | Redis or another shared store | one process; serverless would change this (DEPLOYMENT.md §3) |
| Band index for duplicates (21) | BK-tree, vector index | plain SQL, exact for distance <= 3, 4 rows per photo |
| JNI with the same core for offline (22) | ONNX Runtime Android, LiteRT | second runtime or a model conversion to keep in parity; final choice waits for phone numbers |
| Plates covered black (15) | blur | blur can be partly reversed |
| Shell-built Android app, no Gradle | Gradle, Jetpack libraries | size (58 KB APK), reproducibility, fewer dependencies |
| Hosting on a free VM (DEPLOYMENT.md) | Cloudflare Tunnel from the PC | serves from the owner's PC |
| Hosting | platforms with ephemeral disks + SQLite | data lost on restart |
| Distillation teacher DINOv2 (phase2 §11) | MobileCLIP and others | licence terms (phase2 §11) |
| Region per account, weekly change (18) | region per photo | was an XP lever |
| Team process (25) | org with Read roles, required reviews, CODEOWNERS enforcement | needs GitHub Team or an org move; too heavy for three people. Org move remains an owner option |
