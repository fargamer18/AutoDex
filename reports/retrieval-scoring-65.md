# Issue #65: fair reference-index scoring (2026-12-15)

Owner-approved. Measured on the proof-of-concept embeddings (reports/embedding-recognition.md) through the production Rust
index (core/src/retrieval.rs, FP16), **validation split only**; the test split was not read. PC. "Other" = the 60 cars with
5-14 reference photos each, the group the mean-of-5 rule disadvantages. Threshold per row: 10% of unknown val cars accepted.

Rules: `k5_mean` (production default: mean of the 5 best references), `k1_mean` (best single reference), `adaptive:PER`
(per-car k = clamp(round(n / PER), 1, 5)), `cap:N` (index keeps the first N references per car, then mean of 5).

| Embedding | Rule | Seen top-1 | Other (5-14 refs) top-1 | Novel top-1 | Seen acc.&right | Novel acc.&right | Unknown AUROC |
|---|---|---|---|---|---|---|---|
| dinov2_vits14_raw | k5_mean | 55.5 | 7.1 | 31.0 | 33.3 | 20.4 | 0.758 |
| dinov2_vits14_raw | k1_mean | 52.4 | 20.8 | 40.8 | 30.1 | 25.4 | 0.749 |
| dinov2_vits14_raw | k5_adaptive:2 | 55.5 | 7.1 | 31.0 | 33.3 | 20.4 | 0.758 |
| dinov2_vits14_raw | k5_adaptive:3 | 56.1 | 10.7 | 31.0 | 33.5 | 20.4 | 0.758 |
| dinov2_vits14_raw | k5_adaptive:4 | 56.3 | 12.7 | 31.0 | 32.8 | 19.7 | 0.753 |
| dinov2_vits14_raw | k5_cap:5 | 13.6 | 15.2 | 19.0 | 1.4 | 4.2 | 0.653 |
| dinov2_vits14_raw | k5_cap:10 | 29.0 | 16.8 | 25.4 | 14.0 | 13.4 | 0.720 |
| dinov2_vits14_triplet_256 | k5_mean | 81.3 | 49.8 | 23.9 | 70.1 | 16.9 | 0.872 |
| dinov2_vits14_triplet_256 | k1_mean | 80.7 | 50.8 | 37.3 | 69.2 | 25.4 | 0.872 |
| dinov2_vits14_triplet_256 | k5_adaptive:2 | 81.3 | 49.8 | 23.9 | 70.1 | 16.9 | 0.872 |
| dinov2_vits14_triplet_256 | k5_adaptive:3 | 81.5 | 50.8 | 23.9 | 70.6 | 16.9 | 0.872 |
| dinov2_vits14_triplet_256 | k5_adaptive:4 | 81.5 | 51.3 | 23.9 | 70.2 | 16.9 | 0.872 |
| dinov2_vits14_triplet_256 | k5_cap:5 | 81.2 | 53.8 | 12.7 | 68.7 | 6.3 | 0.858 |
| dinov2_vits14_triplet_256 | k5_cap:10 | 80.2 | 54.8 | 19.7 | 68.2 | 12.7 | 0.864 |
| mnv3l_pilotv1_pca_256 | k5_mean | 70.5 | 16.8 | 37.3 | 63.1 | 18.3 | 0.824 |
| mnv3l_pilotv1_pca_256 | k1_mean | 67.9 | 19.8 | 36.6 | 57.8 | 16.2 | 0.811 |
| mnv3l_pilotv1_pca_256 | k5_adaptive:2 | 70.1 | 16.8 | 37.3 | 63.0 | 18.3 | 0.824 |
| mnv3l_pilotv1_pca_256 | k5_adaptive:3 | 70.3 | 17.8 | 35.9 | 61.5 | 12.7 | 0.818 |
| mnv3l_pilotv1_pca_256 | k5_adaptive:4 | 70.9 | 20.8 | 35.2 | 61.1 | 12.7 | 0.815 |
| mnv3l_pilotv1_pca_256 | k5_cap:5 | 70.5 | 15.7 | 24.6 | 56.8 | 2.8 | 0.788 |
| mnv3l_pilotv1_pca_256 | k5_cap:10 | 69.2 | 21.8 | 26.8 | 58.0 | 6.3 | 0.796 |
| mnv3l_pilotv1_raw | k5_mean | 70.7 | 18.8 | 40.8 | 60.4 | 16.9 | 0.804 |
| mnv3l_pilotv1_raw | k1_mean | 68.7 | 23.4 | 40.1 | 56.7 | 20.4 | 0.790 |
| mnv3l_pilotv1_raw | k5_adaptive:2 | 70.5 | 18.8 | 40.8 | 60.2 | 16.9 | 0.804 |
| mnv3l_pilotv1_raw | k5_adaptive:3 | 70.7 | 20.3 | 38.7 | 58.5 | 14.1 | 0.797 |
| mnv3l_pilotv1_raw | k5_adaptive:4 | 70.7 | 20.8 | 38.7 | 57.6 | 13.4 | 0.793 |
| mnv3l_pilotv1_raw | k5_cap:5 | 69.4 | 17.3 | 27.5 | 52.7 | 4.2 | 0.756 |
| mnv3l_pilotv1_raw | k5_cap:10 | 68.5 | 21.8 | 29.6 | 54.4 | 8.5 | 0.771 |

## Findings

- **Capping references per car (option A) hurts** every embedding, most of all the new (novel) cars: fewer references
  means fewer chances of a close one. Rejected.
- **Adaptive k (option B)** recovers part of the few-reference penalty (DINOv2 raw, "other": 7.1% -> 12.7% at PER 4;
  pilot-v1 raw 18.8% -> 20.8%) without hurting seen cars, but less than k = 1 does (20.8% / 23.4%).
- **k = 1** helps cars with few references and new cars on DINOv2, but lowers accepted-and-right on seen cars for both
  MobileNet embeddings (63.1% -> 57.8% for pilot-v1 + PCA 256) and AUROC slightly.
- No rule is best for every embedding; the differences besides capping are a few points on groups of 100-300 queries.
  **The production default stays mean of 5.** The fairness problem is mainly a data problem: the stage-500 crawl aims at
  about 20 references per car, which removes the inequality the rules try to correct.
- The #63 training run chooses its rule on validation among these same candidates (ml/embed_train.py `final`).

Raw: artifacts/embed_poc/eval/scoring_*.json (not in git). Code: `RefIndex::capped`, `Scoring::Adaptive`, unit tests in
core/src/retrieval.rs; `ml/embed_poc.py scoring`.
