# Embedding recognition: proof of concept (2026-12-15)

**Question.** Can AutoDex recognise many more cars by comparing a photo against reference photos in an index, so that a car
is added by adding photos instead of retraining the network? And which embedding should do it?

**Short answer (measured, validation, then the test split read once).** Not yet. Reference-based retrieval works well for
the cars an embedding was trained on: DINOv2 with a learned 256-d head names the generation for **78.5%** of test photos
across a 102-car gallery. For cars **added through reference photos alone** it reaches only **33–45%** generation and
**68–74%** make. Accuracy also drops steeply as the gallery grows: 91% at 24 cars, 85% at 50, 74% at 102. Nothing measured
here supports recognising 500, let alone 6,000, cars. The bottleneck is the embedding, which was trained on only 84 cars.
Index cost is not the problem: 6,000 cars × 20 references at 128-d is 31 MB and 10 ms per search (PC, one thread).

Approved by the owner on 2026-12-15 as a controlled experiment. As instructed, the work stops here for review before any
larger training run.

## What was run

`ops/embed_poc.sh` (systemd unit `autodex-embed`, under the temperature guard) ran `ml/embed_poc.py`. Retrieval goes
through the **production Rust index** (`core/src/retrieval.rs`, driven by `core/examples/retrieval_eval.rs`): FP16 vectors,
cosine similarity, score = mean of the k = 5 nearest photos of each car. All figures were measured on the PC (Ryzen 7
4800H, GTX 1650 Ti). None is a phone figure.

| Item | Detail |
|---|---|
| Data | Existing photos only, all from Wikimedia Commons with licence and author kept per file. Nothing was downloaded or crawled. The sealed `fresh` and `street` sets were not opened |
| **Seen cars** (84) | 24 pilot cars + 60 "other" cars. Their train photos may train an embedding head |
| **Novel cars** (18) | `hardneg`: neighbouring generations of pilot cars (Porsche 996/997 next to the 993/991, Prado J90/J120 next to the Land Cruiser J100/J200, ...). No backbone or head used here was ever trained on them. They enter **only as reference photos**, which is the "withheld classes" experiment. They are the hardest possible new cars: each looks like a trained one |
| Unknown cars | 15 unsupported car models: `val-*` for validation, `test-*` for the final test (no model shared, `ml/tests/test_taxonomy.py`) |
| References / queries | References come from train splits only, queries from val (test once). Splits are grouped by source photo. Queries within dHash distance 6 of any reference are dropped: 5 on validation, 5 on test |
| Choices | Configuration and acceptance threshold chosen on validation only. The threshold accepts 10% of unknown validation cars (project rule). The test split was read once, for the 4 chosen configurations |
| Backbones (frozen) | DINOv2 ViT-S/14 (Apache-2.0); **pilot-v1** MobileNetV3-Large (the frozen baseline, loaded read-only, checksum unchanged); ImageNet MobileNetV3-Large and -Small (not fine-tuned); MobileNetV3-Large from scratch and distilled from DINOv2 (both trained on the 24 + other) |
| Embeddings | raw features; PCA (unsupervised); small heads (MLP 1024 → d) on frozen features, trained with **supervised contrastive**, **batch-hard triplet**, or **feature distillation** (to DINOv2's PCA). d = 128, 256, 512. 33 heads, 680 s of GPU time in total |
| Hierarchy | Make, model and generation scored separately. For experiment-only classes whose names don't split cleanly, the make/model/generation labels are set in `ml/embed_poc.py` (`LEVELS`). Nothing was written to the catalogue |

Leakage controls: no reference is ever a query; there is the dHash near-duplicate filter; the splits are grouped. The novel
cars appear in no training set used here. Weakness: the dHash filter catches near-copies only, not two different photos from
the same event.

## Results

### Every configuration, validation (102-car gallery; seen 951 queries, novel 142, unknown 298)

Top 8 by the selection score (mean of seen and novel "accepted and right"), plus the reference rows. The full table of 48
configurations is in `artifacts/embed_poc/tables.md`.

| Configuration | Seen gen. top-1 | Seen make / model | Novel gen. top-1 | Novel make / model | Unknown AUROC | Bytes / ref |
|---|---|---|---|---|---|---|
| DINOv2 + triplet 256 | **81.3** | 86.7 / 84.7 | 23.9 | 72.5 / 50.7 | **0.872** | 512 |
| DINOv2 + triplet 128 | 81.0 | 87.4 / 84.9 | 27.5 | 71.1 / 48.6 | 0.870 | 256 |
| DINOv2 + supcon 128 | 80.1 | 85.7 / 83.5 | 31.7 | 75.3 / 52.8 | 0.869 | 256 |
| pilot-v1 + PCA 256 | 70.5 | 77.8 / 74.3 | 37.3 | 71.8 / 60.6 | 0.824 | 512 |
| pilot-v1 raw (1280-d) | 70.7 | 77.7 / 74.5 | **40.8** | 72.5 / 60.6 | 0.804 | 2560 |
| pilot-v1 + supcon 512 | 76.5 | 81.8 / 79.5 | 20.4 | 55.6 / 40.8 | 0.840 | 1024 |
| distilled MobileNet raw | 61.2 | 69.8 / 67.2 | 25.4 | 63.4 / 47.2 | 0.760 | 2560 |
| DINOv2 raw (768-d) | 55.5 | 67.9 / 65.0 | 31.0 | 71.1 / 52.8 | 0.758 | 1536 |
| scratch MobileNet raw | 56.4 | 65.1 / 62.7 | 12.7 | 53.5 / 38.0 | 0.710 | 2560 |
| ImageNet MobileNet-L raw | 34.6 | 54.0 / 50.7 | 12.7 | 52.1 / 37.3 | 0.600 | 2560 |
| ImageNet MobileNet-S raw | 29.3 | 46.5 / 44.3 | 10.6 | 43.7 / 31.0 | 0.603 | 2048 |

What the measurements show:
1. **Learned heads help seen cars and hurt new ones.** A triplet or supervised contrastive head on DINOv2 lifts seen
   generation accuracy from 55% to 81%. But for novel cars every learned head is *worse* than the frozen features it sits
   on (pilot-v1: 41% raw → 20–26% with heads). The heads learn to separate the 84 training cars and fold a look-alike into
   its trained partner: with the DINOv2 heads, 32–37% of novel photos are named as exactly that partner (24–25% with the
   pilot-v1 heads).
2. **Car-specific training matters most.** ImageNet-only MobileNets reach 29–35%. The same architecture trained on the 24
   pilot cars (pilot-v1) reaches 71%. DINOv2 without training is in between (56%).
3. **Feature distillation** into a head is the weakest learned option (seen 40–60%). Metric learning beats it.
4. **Dimensions: 128 ≈ 256 ≈ 512** (within 1–2 points everywhere). 128-d is enough at this scale.
5. **Rejection is weak.** Best validation AUROC is 0.87. At the 10% unknown-acceptance threshold, only 70% of seen photos are
   accepted *and* right.

### Test split, read once (validation thresholds; seen 892, novel 145, unknown 466)

| Configuration | Seen gen. top-1 | Seen make / model | Novel gen. top-1 | Novel make / model | Unknown AUROC | Unknown accepted (target 10%) |
|---|---|---|---|---|---|---|
| DINOv2 + triplet 256 | **78.5** | 84.9 / 82.3 | 33.1 | 68.3 / 51.0 | **0.771** | 29.4% |
| pilot-v1 + PCA 256 | 69.5 | 75.9 / 72.9 | 44.1 | 72.4 / 60.0 | 0.746 | 20.8% |
| pilot-v1 raw | 69.3 | 75.8 / 73.0 | **44.8** | 73.8 / 60.7 | 0.721 | 19.5% |
| DINOv2 raw | 56.0 | 70.2 / 66.8 | 26.9 | 67.6 / 47.6 | 0.631 | 24.0% |

Recognition on the test split matches validation. **Rejection does not:** AUROC falls from 0.87 to 0.77, and the threshold
set on validation lets in 20–29% of the test's unknown cars instead of 10%. The unknown sets hold only 15 car models, so
rejection must be recalibrated on a much larger and more varied unknown set before any of this ships.

### Adding cars by references only: how many photos per car (validation, 3 random draws)

"Up to n": the 60 "other" cars have 5–14 train photos and the novel cars 24–40, so they cap early. Pilot cars have 43–145.

| Refs / car | pilot-v1 raw: novel gen. | novel make | DINOv2 + triplet 256: novel gen. | novel make | seen gen. |
|---|---|---|---|---|---|
| 1 | 20.4 | 47.2 | 16.0 | 64.1 | 77.8 |
| 5 | 21.1 | 56.1 | 8.7 | 63.6 | 82.7 |
| 10 | 36.9 | 64.3 | 22.3 | 69.0 | 81.0 |
| 20 | 49.3 | 73.0 | 31.0 | 74.6 | 80.1 |
| 50 | 51.2 | 77.0 | 31.0 | 74.4 | 81.0 |

New cars need about **20 reference photos** each. Beyond that the curve is flat here, but only for cars with that many
photos. The head's seen accuracy hardly depends on the number of references (78% with one), because the knowledge is in its
weights. That is exactly why it doesn't transfer to new cars. Novel queries are only 142, so steps of a few points are noise
(the 5-reference dip is one example).

### Gallery size: 24 → 50 → 102 cars (validation; queries only from cars in the gallery)

| Cars in gallery | DINOv2 + triplet 256: gen. | make | pilot-v1 + PCA 256: gen. | make | DINOv2 raw: gen. |
|---|---|---|---|---|---|
| 24 (the pilot) | 91.5 | 95.8 | 90.6 | 93.9 | 71.3 |
| 50 (pilot + 26 random, 3 draws) | 84.5 | 91.2 | 80.6 | 86.5 | 62.9 |
| 102 (all) | 73.8 | 84.8 | 66.1 | 77.0 | 52.3 |

That is about 8–14 points lost per doubling of the gallery, and none of these embeddings holds up at hundreds of cars. This
curve is the measure to beat at the 500-car stage.

### Scoring rule (k nearest)

Mean-of-5 favours cars with many references. With DINOv2 raw, the 60 "other" cars (5–14 photos each) score 7% at k = 5
against 21% at k = 1; with the triplet head the gap is 50% against 51%. With unequal reference counts the index needs either
the same number of references per car or k = 1. Collection should therefore aim at **about 20 references per car**.

### Cost (PC, measured; not phone figures)

| Backbone | Params | CPU 1 thread, batch 1, FP32 PyTorch |
|---|---|---|
| DINOv2 ViT-S/14 | 22.1 M | 171.6 ms |
| MobileNetV3-Large (pilot-v1) | 4.2 M | 16.4 ms |
| MobileNetV3-Small | 1.5 M | 5.9 ms |

| Index at 6,000 vehicles (Rust, FP16, synthetic vectors) | Vectors | Search p50 | p95 |
|---|---|---|---|
| 128-d × 5 refs | 7.7 MB | 3.0 ms | 3.1 ms |
| 128-d × 20 refs | 30.7 MB | 10.3 ms | 10.5 ms |
| 256-d × 20 refs | 61.4 MB | 17.7 ms | 17.8 ms |
| 512-d × 20 refs | 122.9 MB | 32.8 ms | 33.0 ms |

DINOv2 costs about 10× a MobileNet per photo. That is acceptable on the server but not yet on the phone, and the server
envelope (1 CPU, 400 MB) would need re-measuring. The index fits easily at 128-d.

## Choice and recommendation

| Need | Best measured | Why not enough yet |
|---|---|---|
| Recognise trained cars | DINOv2 + triplet head, 128–256-d | trained on 84 cars; 74% at 102 cars and falling |
| Add cars without retraining | frozen pilot-v1 features (raw or PCA-256), about 20 refs per car | 45% generation, 74% make on look-alike cars |
| Phone | MobileNetV3-Large features | same as above |

**Recommended next step (needs approval: a crawl, then a training run):**
1. **Stage 500 data.** About 400 more catalogue cars with Commons categories (5,789 of the 6,000 have one). Mix the most
   common cars (by Wikidata sitelinks and region, the import's existing score) with rare and exotic ones. Use about 30 photos
   each: 20 references + 10 val/test. That is about 12,000 photos, roughly 0.7–1 GB of 500 px thumbnails. Collect through
   the existing `ml/collect_commons.py` (licence, author, source per file; polite rate limits), plus the licence audit. To
   save disk, embed photos as they arrive and keep only the embeddings and attribution for references; keep the val/test
   photos.
2. **One training run:** fine-tune a MobileNetV3-Large end to end with supervised contrastive loss, starting from pilot-v1.
   The ImageNet start is the baseline's own licence question (#36). Use the 400 cars minus **100 withheld** ones, then repeat
   exactly this protocol: withheld cars as references only, generation / model / make, gallery-size curve, rejection.
   Metric learning generalises to new classes with the number of training classes, and 84 is the main weakness found here.
3. **Rejection:** a larger unknown set (many models, not 15) before choosing any threshold.
4. **Index:** 128-d, 20 references per car, k = 1 or balanced references.

Every stage after that (1,000 → 6,000) repeats the protocol, and recognition is claimed only for the cars that pass it on
held-out photos. The catalogue count is not the recognition count.

## Temperature (honest record)

The guard (`ops/thermal_guard.py`) was active throughout. The CPU passed the 95 °C critical mark 11 times between 09:07 and
09:31 and peaked at **103.9 °C** (09:26, during head training). Each time the guard froze the job, and the temperature fell
below 78 °C within about 20 s to 2.5 min. The 102.1 °C spike at 09:10 coincided with an ARM64 build and a QEMU check run
**outside** the guard at the same time; that was a mistake, now a standing rule. The others happened with the job alone.
The GPU stayed at or below 63 °C. The job lasted 30 minutes, so no hourly break was due. **Proposal for the owner:** before
the next run, lower the guard's hot mark for these jobs (for example 85 °C with a 200% bottom step), because the current
steps react after the spike.

## Files

- `ml/embed_poc.py`, `ops/embed_poc.sh`, `core/examples/retrieval_eval.rs`, `ml/embed_report.py`
- Results: `artifacts/embed_poc/` (eval JSON, heads, `tables.md`, `cost.json`), features in `/var/tmp/autodex/features/poc`
  (265 MB). Not in git
- Frozen baseline `pilot-v1`: unchanged (SHA-256 `84d1730c…`), loaded read-only
