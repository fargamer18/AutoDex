# AutoDex Phase 2: consolidated status (2026-12-13)

One-time check of saved results; nothing was started, trained or downloaded for this report. Scope: 24 cars. Detailed sources: `reports/phase2.md`, `reports/teacher-probe.md`, `artifacts/emulator/`.

## 1. Job state

| Job | State | Result |
|---|---|---|
| DINOv2 ViT-S/14 teacher probe (autodex-teacher) | finished 2026-12-12 16:04 | `reports/teacher-probe.md`, validation only |
| Hard-negative collection (autodex-hardneg) | **complete** 2026-12-12 16:05 | 913 collected, 382 kept after the leak check (18 lookalike classes); not trained on |
| Fresh evaluation set (autodex-fresh) | **complete and sealed** 2026-12-12 16:28 | 583 collected, 120 kept, 11 unsupported models; clean.csv sha256 `8fd65f61…b8dcf2` |
| Distillation (`ops/distill.sh`) | prepared, **not started** (needs your approval) | |
| Emulator and emulator backend | stopped | no AutoDex unit or emulator process running |

## 2. DINOv2 teacher vs the frozen MobileNetV3 baseline (validation split)

Baseline: `large_other_s1` (pilot-v1), MobileNetV3-Large fine-tuned from ImageNet. Teacher: frozen DINOv2 ViT-S/14 + linear probe (no fine-tuning). Thresholds set on validation so 10% of unsupported val cars are accepted for both; the test split was not loaded for the probe.

| Metric (validation) | Baseline MobileNetV3-L | DINOv2-S probe | DINOv2-S probe + other |
|---|---|---|---|
| Top-1 | 90.5% | 88.0% | 88.8% |
| Top-5 | 97.0% | 98.4% | 98.6% |
| Macro F1 | 89.9% | 87.5% | 88.1% |
| AUROC supported vs unsupported | 93.8% | 82.7% | 89.5% |
| FPR95 (lower is better) | 31.7% | 68.7% | 42.7% |
| Supported turned away | 18.6% | 43.7% | 29.2% |
| Accepted but wrong | 1.8% | 0.7% | 2.4% |
| ECE after temperature | 4.2% | 2.9% | 11.9% |

Probe top-1 95% interval: [0.856, 0.902], so the 1.7–2.5 point top-1 gap is within noise; the baseline also picked its epoch on validation (slightly optimistic). The clear gap is rejection: the frozen probe separates unsupported cars worse (FPR95 42.7% vs 31.7%) and turns away more supported cars. Baseline on test: top-1 87.7%, unsupported accepted 16.9%.

Reading: a frozen DINOv2-S is not better than the baseline here, so its value is as a **licence-clean teacher**: the comparison that matters is a randomly initialised student distilled from it vs the random-start student without it (68.9% test top-1), not vs the ImageNet baseline.

## 3. Emulator results

**EMULATOR measurements: Android 15 x86_64 under KVM on the PC (2 vCPU, 2 GB). Not native ARM64, not Galaxy A55.** Run 2026-12-13 01:06:04, AutoDex 0.1.19.

| Measure | Value |
|---|---|
| APK size | 45,613 bytes (44.5 KiB); models stay on the server |
| Cold start (5 runs) | median 3818 ms; 5278, 2468, 3818, 4010, 3800 |
| Warm start (5 runs) | median 1502 ms; 1904, 1502, 1798, 1310, 899 |
| RAM (PSS) | 15.5 MB after start, 22.9 MB after 8 identifications, 27.4 MB after 600 monkey events |
| Identify round trip in the app (upload + server + answer) | median 392 ms, range 142–509 ms (8 photos) |
| Photo clean-up before upload (decode, strip EXIF, re-encode) | median 1017 ms, range 16–1491 ms |
| End to end, photo picked to answer | about 1409 ms (sum of the two medians) |
| Backend alone, called from the PC | median 89.8 ms |
| Recognition (functional, 8 test photos) | 6 accepted, 6 right at top-1; app and backend agree 8/8 |
| Stability | 600 monkey events, no crash, no ANR |
| Hottest CPU during the run | 52.375 C, no thermal pause |

Not ARM64 and not the Galaxy A55: the emulator runs x86_64 code on a Ryzen 7 4800H with software GPU rendering, and the backend is on the same machine (no Wi-Fi). Phone figures still need `android/phase2-phone.sh` and `android/phone_test.py`.

### All 42 passing checks

1. app starts without crashing
2. development server pre-filled (10.0.2.2:8420) — http://10.0.2.2:8420
3. short password refused, stays on login
4. register and sign in
5. model note shown
6. log out
7. wrong password refused, stays on login
8. log in with the right password
9. duplicate username refused
10. Take photo opens the system camera — com.android.camera2
11. camera cancelled with Back: no photo added, still on Spot
12. system camera shot (virtual scene) returned to AutoDex — app.autodex
13. virtual-scene room photo identified (answer recorded; not a car)
14. corrupt picked file: no photo added, app alive
15. own CAMERA permission not requested
16. every identification answered — 8 photos
17. at least one catch — 6
18. first catch of each car says New catch!
19. second photo of a caught car: Caught again — {'screen': 'Caught again', 'xp': 5, 'level': 3, 'tier': 'Rare'}
20. same photo claimed twice is refused
21. Me: XP equals the sum of awards — Level 3 · 355 XP · 6 cars
22. Me: level follows the XP rule
23. Me: unique cars
24. XP shown after each catch is positive for new catches
25. Pokédex count — 6 of 24 caught
26. catalogue stays at 24 cars — 24
27. Garage lists the catches — 2 visible Details buttons, 7 catches
28. Goals: First catch achievement
29. rarity tier on the catch screen matches the backend
30. vehicle page lists rarity by region — GCC: Rare
31. unsupported car shown as Not recognised (test-lexus-lx-j200)
32. correction sent, back to Spot
33. unsupported car shown as Not recognised (test-mercedes-s-w222)
34. backend down: stays on Spot with Identify usable
35. backend back: identify works again
36. network off: stays on Spot with Identify usable
37. network back: identify works again
38. rotation keeps the photos
39. killed during identify: restarts signed in
40. revoked session: back to login
41. log in again after revocation
42. monkey 600 events: no crash or ANR — {'events': 600, 'seed': 1, 'seconds': 40, 'finished': True, 'crash': False, 'anr': False}

Skipped:

- offline recognition: not implemented in this build (JNI runtime waits for on-ARM64 numbers, reports/phase2.md section 5)

Limits of the checks: the Garage check only confirms catches are listed on screen (2 of 7 visible without scrolling); the camera shot is a virtual 3D room, so known car photos enter through the system photo picker, the same clean-up and identify path; the 41 s camera round trip is test automation time, not camera speed.

## 4. Disk space

/ : 9.3 GB free of 168 GB (89% used). /var/tmp/autodex holds 14 GB (venv, build targets, SDK and emulator about 3 GB, weights). The NDK (about 1 GB) would still fit, but under 10 GB free leaves little headroom for more collection or many checkpoints.

## 5. Distillation cost estimate (from measured throughput)

Measured: distillation smoke test, batch 48, 1.785 s per step after warm-up (student forward/backward + frozen DINOv2-S teacher forward), peak GPU 1365 MB of 3730 MB. Training set per epoch: 2,957 pilot + 658 other photos = 3,615 samples → 75 steps (drop_last).

| | Value |
|---|---|
| Per epoch | 75 × 1.785 s ≈ 134 s (2.2 min) |
| 120 epochs, compute only | ≈ 4.5 h |
| With the thermal guard's hourly 12-minute breaks | ≈ 5.3 h |
| Reference: same student without a teacher (scratch run) | 25.5 s/epoch median, 1.2 h for 120 epochs |
| Script limit | 9 h train + 30 min evaluation; the estimate fits |
| Disk | one checkpoint set, tens of MB |

Uncertainty: the 1.785 s/step comes from only 5 steps, so it could be off by ±30%, giving roughly 3.5–6 h. With the teacher, an epoch takes about 5 times as long as the no-teacher run (134 s vs 25.5 s), so the teacher forward pass dominates. Teacher outputs cannot simply be cached because the training views are augmented afresh each epoch. **Not started: it needs your approval.**

## 6. Open decisions for you

1. Approve or decline `ops/distill.sh` (about 5 h; licence-clean student).
2. Physical-device benchmark when the phone is available (runtime choice, upload size and heat depend on it).
3. Earlier blockers unchanged: public repo URL, street photos, ImageNet-weights licence decision, disk space.

