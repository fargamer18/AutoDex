# Reports

Measured results and audits, as written at the time. Newer findings do not edit old reports; they supersede them in a new
one and update `docs/`. Every figure states its data and machine; PC, emulator and phone figures are never mixed.

| Report | Date | Kind | Contents |
|---|---|---|---|
| [pilot.md](pilot.md) | 2026-12-12 | measured (generated) | 24-car pilot: data, three architectures x three seeds, test results, formats, latency, plate recall |
| [pilot-review.md](pilot-review.md) | 2026-12-12 | review | owner-facing reading of the pilot |
| [pilot-progress.md](pilot-progress.md) | 2026-12-11/12 | historical (superseded by pilot.md) | pilot progress log and blockers at the time |
| [benchmarks.md](benchmarks.md) | 2026-12-11 | measured | runtimes (RTen vs NCNN, FP32 vs INT8), end-to-end server, INT8 study |
| [phase2.md](phase2.md) | 2026-12-12/13 | measured + plans | upload size study, rejection methods, offline options, evaluation protocol, licensing of starting weights, hard negatives, teachers, fresh set, emulator |
| [phase2-summary.md](phase2-summary.md) | 2026-12-13 | summary (state on 2026-12-13; superseded where later reports say so) | job state, teacher vs baseline, emulator results (42/42), distillation cost |
| [teacher-probe.md](teacher-probe.md) | 2026-12-12 | measured (validation only) | DINOv2 ViT-S/14 linear probe vs the baseline |
| [distillation.md](distillation.md) | 2026-12-13/14 | measured (generated) | the approved DINOv2 → MobileNetV3-L run: setup, teacher check, 120 epochs, test results, FP16 bench |
| [distillation-comparison-2026-12-14.md](distillation-comparison-2026-12-14.md) | 2026-12-14 | comparison + decision | baseline vs distilled vs scratch; distilled not promoted; owner options A-D |
| [distillation-breakdown-2026-12-15.md](distillation-breakdown-2026-12-15.md) | 2026-12-15 | analysis of saved outputs | per-car and make/model/generation breakdown; teacher gain over scratch, sign test p = 0.0044 |
| [release-tests-0.1.0.md](release-tests-0.1.0.md) | 2026-12-15 | measured (emulator) | release test plan, partial: install, HTTPS-only, invitation gate, update 100 -> 101, key mismatch |
| [embedding-recognition.md](embedding-recognition.md) | 2026-12-15 | measured (validation, test once) | embedding proof of concept: backbones, heads, dimensions, references per car, withheld cars, gallery size, cost |
| [thermal-guard-2026-12-15.md](thermal-guard-2026-12-15.md) | 2026-12-15 | measured (PC, controlled load) | why the old guard let the CPU reach 104 C; guard v2 with the owner's limits; validation |
| [apk-reproducibility.md](apk-reproducibility.md) | 2026-12-15 | measured (PC) | why the two version-100 APKs differ; pinned toolchain; byte-identical rebuilds of 0.1.2-alpha (102) |
| [retrieval-scoring-65.md](retrieval-scoring-65.md) | 2026-12-15 | measured (validation only) | #65: mean-of-5 vs k = 1, adaptive k, capped references; default kept |
| [embedding-study.md](embedding-study.md) | 2026-12-14 | measured (validation only) | DINOv2 retrieval (k-NN, prototypes) as the route past a few hundred cars |
| [plates-licence-audit-2026-12-14.md](plates-licence-audit-2026-12-14.md) | 2026-12-14 | audit | licences of the plate-detector training photos |
| [android-studio-gradle-2026-12-15.md](android-studio-gradle-2026-12-15.md) | 2026-12-15 | investigation (nothing installed) | Android Studio and Gradle compatibility: options, APK and dependency cost, recommendation |
| [audit-2026-12-13.md](audit-2026-12-13.md) | 2026-12-13 | audit | source audit: 16 fixes, items not fixed, not verified |
| [security-hardening.md](security-hardening.md) | 2026-12-13 | audit + plan | token storage, logout, sessions, concurrency, JNI boundary, NDK plan, SBOM, risk register (§12) |
| [scalability.md](scalability.md) | 2026-12-13 | measured (synthetic) | catalogue and duplicate index at 10,000 vehicles |
| [vercel-turso-feasibility.md](vercel-turso-feasibility.md) | 2026-12-14 | investigation | serverless hosting: findings, required changes, estimates |
| [vercel-turso-deployment-2026-12-14.md](vercel-turso-deployment-2026-12-14.md) | 2026-12-14 | Vercel bom1 + Turso Mumbai, development model | test backend: end-to-end checks, latency, memory, cold start, compatibility findings |
| [model-rights-2026-12-14.md](model-rights-2026-12-14.md) | 2026-12-14 | licence reading, not legal advice | hosting and redistribution rights of the classifiers, plate detector and datasets; owner decisions needed |

Not measured yet: anything on a phone (ARM64), street-photo accuracy, ARM64 server latency, Vercel/Turso performance.
