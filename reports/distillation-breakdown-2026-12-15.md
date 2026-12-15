# Distillation comparison: per-class and hierarchy breakdown, 2026-12-15

Completes [distillation-comparison-2026-12-14.md](distillation-comparison-2026-12-14.md), which compared the three
MobileNetV3-Large models on overall metrics and left one question open: is the distilled model's gain over the scratch run
real, given one seed each? This page answers that from the **saved** evaluation outputs (`report.json`, `confusion.csv` of
each model), with `ml/distill_breakdown.py`. No photo was loaded and no model was run: the test split was **not** read again,
nothing was chosen, and the sealed `data/fresh` and `data/street` sets were not touched. All figures come from the Wikimedia
test split (717 photos of the 24 cars, read once on 2026-12-14). PC evaluation, not phone.

Models: **Baseline** = frozen `pilot-v1` (ImageNet start, `large_other_s1`); **Distilled** = random start + DINOv2 ViT-S/14
teacher (`distill_dinov2_large_other_s0`, best epoch 110 on validation); **Scratch** = random start, no teacher
(`scratch_large_other_s0`).

## 1. Where in the hierarchy the accuracy is lost

| Level (test, 95% CI) | Baseline | Distilled | Scratch |
|---|---|---|---|
| Manufacturer (8 groups) | 91.3% (89.3–93.4) | 83.7% (80.9–86.3) | 78.9% (75.9–82.0) |
| Model family (9 groups) | 91.5% (89.4–93.6) | 82.6% (79.6–85.2) | 77.7% (74.5–80.8) |
| Generation (24 cars) | 87.7% (85.4–90.2) | 75.2% (71.8–78.4) | 68.9% (65.3–72.4) |
| Generation, given the right model | 95.8% | 88.8% | 87.1% |

The distilled model's deficit is mostly **upstream**, not in telling generations apart. It already gets the make wrong 16% of
the time (baseline 9%). Given the right model family, it picks the right generation 88.8% of the time, close to the scratch
run (87.1%) and 7 points behind the baseline. So the teacher helped the student find the right family (+4.9 points over
scratch at model level) and did little for generation detail (+1.7 given the model).

Errors that stay inside one model family (e.g. 911 992 → 991): baseline 24 of 88 (27%), distilled 59 of 178 (33%), scratch
65 of 223 (29%).

## 2. Per car (test top-1, sorted by the distilled model's loss against the baseline)

| Car | n | Baseline | Distilled | Scratch | Distilled − baseline | Distilled − scratch |
|---|---|---|---|---|---|---|
| porsche-911-992 | 29 | 86% | 52% | 41% | −34 | +10 |
| toyota-camry-xv50 | 31 | 90% | 61% | 71% | −29 | −10 |
| nissan-patrol-y62 | 21 | 76% | 48% | 43% | −29 | +5 |
| porsche-911-991 | 30 | 90% | 67% | 63% | −23 | +3 |
| toyota-camry-xv70 | 28 | 96% | 75% | 61% | −21 | +14 |
| porsche-911-964 | 31 | 84% | 64% | 64% | −19 | 0 |
| bmw-3-series-e30 | 31 | 81% | 61% | 52% | −19 | +10 |
| ford-mustang-v | 30 | 87% | 70% | 70% | −17 | 0 |
| ford-mustang-vi | 30 | 87% | 70% | 70% | −17 | 0 |
| porsche-911-993 | 31 | 77% | 61% | 74% | −16 | −13 |
| toyota-land-cruiser-j80 | 29 | 100% | 86% | 83% | −14 | +3 |
| ford-mustang-i | 28 | 79% | 68% | 36% | −11 | +32 |
| nissan-patrol-y60 | 10 | 60% | 50% | 70% | −10 | −20 |
| bmw-3-series-g20 | 31 | 84% | 74% | 61% | −10 | +13 |
| toyota-camry-xv40 | 24 | 96% | 88% | 83% | −8 | +4 |
| ferrari-458 | 29 | 72% | 66% | 48% | −7 | +17 |
| mercedes-g-class-w463 | 31 | 94% | 87% | 74% | −6 | +13 |
| bmw-3-series-e46 | 33 | 100% | 94% | 94% | −6 | 0 |
| toyota-land-cruiser-j100 | 25 | 88% | 84% | 64% | −4 | +20 |
| toyota-land-cruiser-j70 | 28 | 75% | 71% | 64% | −4 | +7 |
| lamborghini-aventador | 29 | 90% | 86% | 66% | −4 | +21 |
| toyota-land-cruiser-j200 | 30 | 97% | 93% | 87% | −3 | +7 |
| nissan-patrol-y61 | 41 | 90% | 88% | 80% | −2 | +7 |
| toyota-land-cruiser-j300 | 57 | 96% | 95% | 95% | −2 | 0 |

Per-car samples are small (10 to 57 photos); single rows are noisy, so only the pattern matters:
- The baseline is at least as good as the distilled model on **all 24 cars**.
- The largest losses are **recent generations of long-running families** (911 992/991, Camry XV50/XV70, Patrol Y62): near
  neighbours whose differences are details (lamps, bumpers). That is where ImageNet pre-training transfers best, and where a
  teacher trained on general images gives the least.
- The teacher's largest gains over scratch are on **visually distinctive** cars (Mustang I +32, Aventador +21, Land Cruiser
  J100 +20, Ferrari 458 +17).

## 3. Is the teacher's gain over scratch real?

Paired by car (each car is one pair, ties dropped): distilled better on 16 cars, worse on 3, equal on 5. Exact two-sided
sign test **p = 0.0044**. With the car as the unit this is unlikely to be chance, which settles the "likely but not established"
reading of the 2026-12-14 page. Its limits: one seed per method, and a car-level test, not a photo-level one. A photo-level
McNemar test needs per-photo predictions, which were not saved; producing them means running inference on the test split
again, which needs the owner's approval (evaluation rule: the test split is read once).

## 4. Unsupported cars (false acceptance per unseen model, test)

| Unseen model | Baseline | Distilled | Scratch |
|---|---|---|---|
| Lexus LX J200 | 42.1% | 29.8% | 31.6% |
| Land Cruiser Prado J150 | 34.6% | 17.3% | 9.6% |
| Porsche 981 | 23.6% | 18.2% | 16.4% |
| BMW F30 | 14.0% | 8.0% | 12.0% |
| Tesla Model 3 | 10.2% | 4.1% | 4.1% |
| Chevrolet Camaro | 9.3% | 7.4% | 5.6% |
| Land Rover Defender | 8.5% | 10.2% | 6.8% |
| Mercedes S W222 | 2.3% | 7.0% | 2.3% |
| Hyundai Accent | 2.0% | 6.1% | 4.1% |

All three models are most often fooled by the **close relatives of recognised cars** (LX J200 and Prado next to the Land
Cruisers, 981 next to the 911s). As the 2026-12-14 page noted, the distilled model's lower acceptance comes from rejecting
more of everything (AUROC 76.9% vs 87.3%), so these rows do not show better separation.

## 5. What this changes

- The recommendation stands: **do not replace the baseline** with the distilled student. Nothing here was chosen or tuned.
- For a future distillation attempt (option C of the 2026-12-14 page, not started; needs approval), the losses point at
  fine generation detail within families. Higher input resolution for crops, or a teacher fine-tuned on car crops, are the
  directions this data supports. They are hypotheses, not results.
- For the embedding route toward 5,000-6,000 recognisable cars (docs/ML-PIPELINE.md §5), the same weakness matters more:
  near-neighbour generations are the hard case for retrieval too (embedding-study.md: 76.0% k-NN top-1 on validation).
