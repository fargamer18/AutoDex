# ML pipeline: training, distillation, embeddings, evaluation

Owner: Lead / AI & Systems track. Every training run, crawl or large download needs the owner's explicit approval, and runs
on the owner's machine, which holds the data (`data/`, not distributed) and the GPU. Contributors can work on the code with
`ml/tests` (synthetic inputs) and review results in `reports/`.

Labels used below: **measured** (with the data and machine), **estimate**, **planned** (designed, not done), **in progress**.

## 1. Data flow

    Wikimedia Commons (+ Wikidata classes)                         Open Images (plates)
      ml/collect_commons.py  ->  data/<set>/collect.db + photos     ml/fetch_plates.py
      ml/licence_audit.py    (every photo: allowed licence, author, licence link, source page; else fail)
      ml/prepare.py          (clean, COCO vehicle check, group by photographer and near-duplicates, split)
      ml/leak_check.py       (no photographer or near-duplicate on two sides)
      ml/train.py            (MobileNetV3, optional "other car" output, optional teacher)
      ml/evaluate.py         (validation for every choice; test read once)
      ml/export.py           (ONNX FP32/FP16/INT8, NCNN) -> ml/package_model.py -> model.onnx + labels.json
      ml/parity.py           (PyTorch vs the server's Rust code on the same photos)

Details of sources, licences and leakage rules: [DATASETS.md](DATASETS.md). Unattended runs on the owner's machine use
systemd user units (`ops/*.sh`) with a thermal guard (`ops/thermal_guard.py`).

## 2. Splits and evaluation integrity

| Set | Use | Rule |
|---|---|---|
| train | fitting | |
| validation | **every** choice: epoch, model, temperature, acceptance threshold | |
| test | measured once, by the report | never used for a choice |
| `other-*` (61 models) | trained as one "not recognised" output | disjoint from val/test unsupported models |
| `val-*` (6 models) | sets the acceptance threshold (10% of them accepted) | |
| `test-*` (9 models, incl. lookalikes) | final unsupported-car measurement | |
| hard negatives (382 photos, 18 lookalike classes) | collected, **not yet trained on** | never the val/test models or their badge twins |
| `data/fresh` (120 photos, 11 unsupported models) | **sealed** final check of a candidate | `load_split` refuses it |
| `data/street` (own phone photos) | **sealed** real-world evaluation; no photos yet | `load_split` refuses it; `ml/street.py eval` only |

Protected in git (guard + owner approval): `baselines/pilot-v1.json`, `taxonomy/pilot_unknown.csv`, `fresh_unknown.csv`,
`pilot_other.csv`, `pilot_hardneg.csv`. Checkpoints and exports live in `artifacts/` (never in git).

Metrics reported: top-1/3/5, macro F1, per class, confusion, manufacturer/model/generation accuracy, ECE, NLL, AUROC and FPR95
(supported vs unsupported), unsupported accepted (FAR), supported turned away, bootstrap 95% intervals.

## 3. Results so far (measured, Commons photos, PC)

Pilot, 24 classes ([reports/pilot.md](../reports/pilot.md)): 4,904 photos downloaded, 4,431 kept, split 2,957 / 757 / 717.

| Model | Test top-1 | Notes |
|---|---|---|
| `large_other_s1`, MobileNetV3-Large from ImageNet, + other output (**frozen baseline pilot-v1, deployed**) | **87.7%** (85.4-90.2), top-5 96.8% | FAR 16.9%, supported turned away 22.9%, threshold 0.818 |
| Same, random start (no ImageNet), 120 epochs | 68.9% | AUROC 73.8% vs 87.3%; the licence-clean reference |
| DINOv2 ViT-S/14 frozen + linear probe + other (validation only) | val 88.8% (baseline val 90.5%) | rejection worse: FPR95 42.7% vs 31.7% ([teacher-probe](../reports/teacher-probe.md)) |
| Distilled student (DINOv2-S teacher -> random-start MobileNetV3-L) | **in progress** | stopped by a reboot at epoch 61 of 120 (val top-1 63.3% at that epoch, a mid-run figure); resumable |

Project target for 500 classes: 85% top-1, 95% top-5 (from the pilot plan; not yet reached at that scale).

Other measured findings:
- FP16 has the same accuracy as FP32 at half the size: the deployment format. INT8 loses up to 8 points even after the
  activation fix and is no faster on the PC (no VNNI): rejected for now ([benchmarks](../reports/benchmarks.md)).
- Embedding-distance rejection (nearest photo, class centre, Mahalanobis) is **worse** than the shipped top-probability rule
  on test ([phase2 §6](../reports/phase2.md)).
- Hierarchy back-off (answer at model level when the generation is unsure): 77.1% of test answers at generation level (98.0%
  right) plus 3.9% at model level (89.3% right). Not yet in the server.
- Second photo of the same car: unsupported accepted 22.1% -> 14.3%, wrong answers 1.3% -> 0.7% (approximate pairs).
- Plate detector: 84.5% of legible plates hidden on the Open Images test split, 15.5% missed.
- Upload size: above about 512 px both models see nearly the same pixels, but the study used upscaled thumbnails, so **no
  upload size has been chosen from it**; it must be repeated on native phone photos (`bench/resize_native.py`).

## 4. Distillation (in progress)

Why: the deployed model starts from ImageNet weights, whose terms are non-commercial research. A random-start student
distilled from a teacher with a permissive licence (DINOv2, Apache-2.0) would remove that question if it gets close to the
baseline.

Setup ([reports/distillation.md](../reports/distillation.md)): teacher = frozen DINOv2 ViT-S/14 + linear probe with the "other"
output, verified against Meta's reference code (identical float32 features); student = MobileNetV3-Large, random start; loss
0.3 CE + 0.7 T² KL, T = 3; same data, seed, 120 epochs, lr and batch as the 68.9% scratch run, no hard negatives, so the
teacher's effect is measured directly. Checkpoint and threshold on validation only.

Cost (measured): about 134 s per epoch on the owner's GTX 1650 Ti, about 5.3 h for 120 epochs with thermal breaks. The teacher
forward pass is about 80% of it. A fixed bank of pre-augmented views would allow caching teacher outputs (estimate: about 1.5 h)
but changes the augmentation, so it is a follow-up, not part of this run.

State: interrupted by a reboot on 2026-12-14 at epoch 61; `last.pt` holds the full state and `ops/distill.sh` resumes it (owner
action). The comparison that matters is distilled vs the 68.9% random start, and then vs the 87.7% baseline.

## 5. Embeddings and retrieval (proof of concept measured 2026-12-15)

**Measured** in [reports/embedding-recognition.md](../reports/embedding-recognition.md) (`ml/embed_poc.py`, retrieval through
`core/` itself): 6 frozen backbones, PCA and learned heads (supervised contrastive, triplet, feature distillation) at
128/256/512-d, 1-50 references per car, 18 cars withheld from all training and added through references alone, gallery
24 -> 50 -> 102. Findings: learned heads raise trained-car accuracy (DINOv2 + triplet: 78.5% test generation over 102 cars)
but lower withheld-car accuracy (33% vs 45% for frozen pilot-v1 features); about 20 references per car are needed; 128-d
is enough; accuracy falls 8-14 points per doubling of the gallery; rejection does not transfer from validation to test.
The bottleneck is an embedding trained on only 84 cars. Next (needs approval): a 500-car stage with an end-to-end
metric-learning run and 100 withheld cars. The plan below stays the target design.

Softmax heads need a retrain for every added car. For thousands of cars ([CATALOGUE.md](CATALOGUE.md)) the plan is a
retrieval head:

1. Train the student to produce an embedding (the classifier's penultimate layer or a projection), with metric-learning or
   distillation from the teacher's features.
2. Build a reference index: several embeddings per vehicle from training photos. Size **estimate**: 6,000 vehicles x 10
   references x 256 dimensions x FP16 = about 30 MB.
3. Answer = nearest references, mapped to vehicles through `model_classes` (CATALOGUE.md step 3), with the acceptance rule
   chosen on validation.

Caution from the measured results above: embedding distances were worse than top-probability for **rejection** on the pilot.
Retrieval must therefore be judged on both accuracy and rejection, against the softmax baseline on the same classes, before
it replaces anything. Index format and search belong in `core/` so the server and the phone share them.

**Index and search: implemented** in `core/src/retrieval.rs` (2026-12-15; not wired into the server, no embedding model yet):
FP16 vectors, k-NN-mean scoring, a checked file format. Flat search measured on the PC (Ryzen 7 4800H, 1 thread, idle,
release build, synthetic vectors, `cargo test --release --lib retrieval -- --ignored --nocapture`):

| 60,000 references x 256 (30.7 MB vectors, 31.0 MB file) | p50 | p95 |
|---|---|---|
| one running sum, FP16 decoded per value | 41.7 ms | 42.5 ms |
| one running sum, FP16 lookup table | 41.4 ms | 42.4 ms |
| eight independent sums + lookup table (kept) | **8.8 ms** | 8.9-9.4 ms |

So flat search is enough at this scale on a PC: well under the 23 ms of one classifier pass. Not a phone figure; on ARM64
expect several times slower (to be measured, docs/REAL-WORLD-TESTING.md). Speed only: synthetic vectors say nothing about
accuracy.

Not decided: embedding size, loss, and where the index lives on serverless (bundled, not in the database: [DEPLOYMENT.md](DEPLOYMENT.md)).

## 6. Scaling from 24 to 500 classes (planned, needs approval)

Class list from Wikidata, weighted to GCC and common vehicles. Estimate from the pilot: about 6 GB of photos and 2-3 weeks of
polite crawling at the Wikimedia limit for clients without contact details (10 requests per minute); faster once a public
project URL can go in the User-Agent. Disk: about 60 GB for thousands of classes (estimate); the owner's disk has under 10 GB
free. Then distillation, then the hierarchy and hard-negative experiments.

## 7. Real-world evaluation (planned)

Protocol in [phase2 §7](../reports/phase2.md): about 240 daylight photos (10 per car), 72 at night, angles tagged, partly hidden
cars, 150 unsupported cars over 30 models including lookalikes, 20 second-angle pairs. Own photos taken in public, no people
on purpose, plates covered before a photo leaves the phone. Reported once per frozen model, by stratum, with intervals.

## 8. Rules for anyone touching ml/

- Keep preprocessing identical to `core/src/lib.rs` (bilinear 224, ImageNet mean/std). Prove parity after any change.
- Every result in a report says the data, split, machine and model. Mid-run numbers are labelled as such.
- No change to evaluation sets, thresholds rule or split logic without the owner.
- Python dependencies: `ml/requirements.txt` (versions used on the owner's machine). Adding one needs the owner.
