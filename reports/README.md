# Reports

Measured results and audits, as written at the time. Newer findings do not edit old reports; they supersede them in a new
one and update `docs/`. Every figure states its data and machine; PC, emulator and phone figures are never mixed.

| Report | Date | Kind | Contents |
|---|---|---|---|
| [pilot.md](pilot.md) | 2026-12-12 | measured (generated) | 24-car pilot: data, three architectures x three seeds, test results, formats, latency, plate recall |
| [pilot-review.md](pilot-review.md) | 2026-12-12 | review | owner-facing reading of the pilot |
| [pilot-progress.md](pilot-progress.md) | 2026-12-11/12 | historical | pilot progress log and blockers at the time |
| [benchmarks.md](benchmarks.md) | 2026-12-11 | measured | runtimes (RTen vs NCNN, FP32 vs INT8), end-to-end server, INT8 study |
| [phase2.md](phase2.md) | 2026-12-12/13 | measured + plans | upload size study, rejection methods, offline options, evaluation protocol, licensing of starting weights, hard negatives, teachers, fresh set, emulator |
| [phase2-summary.md](phase2-summary.md) | 2026-12-13 | summary | job state, teacher vs baseline, emulator results (42/42), distillation cost |
| [teacher-probe.md](teacher-probe.md) | 2026-12-12 | measured (validation only) | DINOv2 ViT-S/14 linear probe vs the baseline |
| [distillation.md](distillation.md) | 2026-12-13 | **in progress** | setup and teacher verification; results pending. The run stopped at epoch 61/120 after a reboot on 2026-12-14 (validation top-1 63.3% at that epoch, a mid-run figure); it resumes from its checkpoint |
| [audit-2026-12-13.md](audit-2026-12-13.md) | 2026-12-13 | audit | source audit: 16 fixes, items not fixed, not verified |
| [security-hardening.md](security-hardening.md) | 2026-12-13 | audit + plan | token storage, logout, sessions, concurrency, JNI boundary, NDK plan, SBOM, risk register (§12) |
| [scalability.md](scalability.md) | 2026-12-13 | measured (synthetic) | catalogue and duplicate index at 10,000 vehicles |
| [vercel-turso-feasibility.md](vercel-turso-feasibility.md) | 2026-12-14 | investigation | serverless hosting: findings, required changes, estimates |
| [vercel-turso-deployment-2026-12-14.md](vercel-turso-deployment-2026-12-14.md) | 2026-12-14 | Vercel bom1 + Turso Mumbai, development model | test backend: end-to-end checks, latency, memory, cold start, compatibility findings |
| [model-rights-2026-12-14.md](model-rights-2026-12-14.md) | 2026-12-14 | licence reading, not legal advice | hosting and redistribution rights of the classifiers, plate detector and datasets; owner decisions needed |

Not measured yet: anything on a phone (ARM64), street-photo accuracy, ARM64 server latency, Vercel/Turso performance.
