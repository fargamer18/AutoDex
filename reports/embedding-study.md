# Embedding retrieval study, 2026-12-14 (validation only)

Script: `ml/embedding_study.py`, results `artifacts/embedding_study/report.json`. Frozen DINOv2 ViT-S/14 features (768, class
token + mean patch token) from the teacher-probe cache; **no model trained**, no GPU used, 1.8 s on the PC CPU. Pilot
validation split (757 photos of the 24 cars) and the val-* unsupported cars (300 photos). Test split, test-* unsupported cars,
and the sealed fresh and street sets were **not loaded**.

Question: can recognition grow toward thousands of cars by adding reference photos to an index (docs/ML-PIPELINE.md §5),
instead of training a classifier that knows every car?

Method: references = the 2,957 training photos (whole photo and car crop, 5,914 vectors); a query photo is named by
cosine similarity to references. Acceptance threshold set so 10% of unsupported validation cars are accepted (the project
rule for every model).

## Results (validation)

| Method | Top-1 | Supported turned away | Accepted and right | AUROC | FPR95 |
|---|---|---|---|---|---|
| Fine-tuned MobileNetV3-L (pilot-v1, ImageNet start), for reference | 90.5% | 18.6% | – | 93.8% | 31.7% |
| DINOv2-S + trained linear probe + "other", for reference | 88.8% | 29.2% | – | 89.5% | 42.7% |
| Retrieval, nearest reference (1-NN) | 73.3% | 41.4% | 48.8% | 81.4% | 80.7% |
| **Retrieval, k-NN (mean of 5 best per car)** | **76.0%** | 41.2% | 50.2% | 81.7% | 81.3% |
| Retrieval, class prototype (mean embedding) | 62.4% | 43.3% | 41.1% | 82.0% | 73.3% |
| k-NN + "other cars" as negative references | 76.0% | 36.3% | 53.8% | 82.3% | n/a* |

\* With negatives a rejected photo gets a fixed lowest score, so FPR95 is not meaningful for those rows.

References per car (k-NN, mean of 5 random draws; the median car has 134 training photos):

| References per car | 1 | 3 | 5 | 10 | 20 | all (~134) |
|---|---|---|---|---|---|---|
| Top-1 | 33.0% | 34.3% | 44.8% | 54.0% | 62.5% | 76.0% |
| Supported turned away | 59.5% | 52.4% | 51.4% | 46.7% | 44.3% | 41.2% |

Index size: 1,536 bytes per reference at FP16 and 768 dimensions; 6,000 cars x 20 references = about 176 MB (measured
bytes per vector, extrapolated count). A projection to 256 dimensions would cut that by 3.

## Reading

1. **Raw frozen features are not enough.** Retrieval loses about 13 points of top-1 to a linear probe on the same features,
   and rejects unknown cars much worse (FPR95 81% vs 43%). Generic features separate "car vs not car" well, not "Land Cruiser
   J200 vs J300".
2. **Reference count matters a lot**: 20 photos per car give 62.5%, all ~134 give 76%. A catalogue of thousands with a few
   photos each would recognise poorly with this method.
3. So the next step for embedding recognition is a **learned projection** (metric learning on top of the frozen or distilled
   features, trained on the cars we have photos for, evaluated on cars held out from that training), not a bigger index.
   That is a training run and needs the owner's approval; it is listed in docs/ROADMAP.md with its cost.
4. Catalogue size and recognition stay separate: imported vehicles remain browse-only until a method like this reaches the
   acceptance bar on validation and then on the sealed sets.
