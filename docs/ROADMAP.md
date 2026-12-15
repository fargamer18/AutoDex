# Roadmap

Updated 2026-12-14. Three tracks work in parallel toward eight milestones. Every item below is a GitHub issue on the project
board **AutoDex Development**, in the milestone of the same name. Owner decisions are marked; they block what depends on them.

## Done (measured, see reports/)

Pilot of 24 cars end to end: Commons collection with licence audit, leak-free splits, training (87.7% test top-1), FP16
export, Rust server with auth and server-side game rules, Android app (42/42 emulator checks on build 0.1.19), plate covering,
security audit and hardening, invitation codes, reproducible signed release build (draft). Phase 2: teacher probe, hard
negatives and a sealed fresh set collected, emulator test target. 2026-12-14: distillation finished and not promoted
(75.2% vs 87.7% test top-1); Vercel + Turso test backend live; Wikidata catalogue import with paging, term search and
"not recognisable yet" labels; frozen-feature retrieval study; plate photo licence audit.

## Milestones

| # | Milestone | Lead track | Goal | Main blockers |
|---|---|---|---|---|
| 1 | **Friends-only alpha** | all | the three of us and a few friends use the release APK against a hosted server | hosting decision, release tests, key backup |
| 2 | **Vercel and Turso deployment** | Backend | serverless target working beside the standalone server, measured | owner approval, free accounts |
| 3 | **5,000-6,000-car catalogue** | Backend (+ AI) | browseable catalogue with stable ids, paging, caching | approved 2026-12-14; import, API and app done, Turso load pending |
| 4 | **Embedding-based recognition** | AI & Systems | retrieval head judged against softmax on accuracy and rejection | proof of concept measured 2026-12-15 (reports/embedding-recognition.md); 500-car stage (crawl + one training run) needs approval |
| 5 | **Offline Android inference** | Android (+ AI) | `libautodex.so` in the app, offline preview, server verification for XP | NDK, weight rights for shipping a model |
| 6 | **Privacy and security improvements** | all | close the open items of the risk register | |
| 7 | **Real-world recognition evaluation** | AI & Systems | street-photo test set and its first results | own photos |
| 8 | **Full beta release** | all | wider testers, 500 recognised classes, licence and weights settled | owner decisions |

## Track plans

### Lead / AI & Systems (project owner)
Short term: owner decisions on model hosting (baseline vs DINOv2-S probe), plate scratch retrain, learned-projection study; (hosting, licence, weights, key backup);
phone benchmarks on the Galaxy A55; street-photo collection rules. Then: hierarchy back-off answer, second-angle prompt,
hard-negative training experiment (needs approval). Recognition stages 24 -> 50 -> 100 (measured on existing data,
2026-12-15) -> 500 -> 1,000 -> 6,000: each stage collects about 30 licensed photos per car, trains or re-measures the
embedding with withheld cars, and counts a car as recognisable only after it passes on held-out photos.
Long term: retrieval over thousands of vehicles, measured rarity from sighting counts, learned near-duplicate detection.

### Backend & Infrastructure
Short term: standalone deployment and backup/restore drill on the chosen host; serverless groundwork that also helps the
standalone server (client-address handling, explicit catalogue command, `hamming` in Rust, upload caps per target).
Then: libSQL database layer and the Vercel entry point with measurements; catalogue import support (`model_classes`, retire,
checksum, paging, aliases). Long term: read pool or cached catalogue, shared limiter, password-recovery design without email.

### Android & Product Design
Short term: run the release test plan and the hardening suite on the emulator; synthetic photo set so the UI suite runs
without the owner's photos; work against the mock server for new screens. Then: per-make Pokédex at catalogue scale, sync
step for leftover correction photos, recognisable/catalogue-only display, second-angle prompt UI. Long term: offline
recognition integration (JNI), model delivery, polish for the full beta.

## Rules that shape the order
- No expansion beyond 24 recognised classes, no crawl and no training run without the owner's approval.
- Measurements before decisions: runtime choice for offline waits for phone numbers; upload size waits for native phone photos.
- Free tiers only; nothing paid without approval.
