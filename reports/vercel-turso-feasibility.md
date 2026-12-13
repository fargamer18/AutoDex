# Vercel Hobby + Turso free tier: feasibility (2026-12-14)

Investigation only: nothing deployed, no account created, no code changed for it. Facts are from the providers' public pages
read on 2026-12-14. Figures marked **estimate** are not measurements. The plan and the change list are in
[docs/DEPLOYMENT.md §3](../docs/DEPLOYMENT.md).

## Verdict

Feasible for a small friends-only beta, after one medium-size change (the database layer) and about six small ones. The Rust
recognition core (`core/`) is unchanged. Blockers that are not code:
1. Vercel Hobby is limited to personal, non-commercial use. Whether a donation link counts is unclear, so none on Vercel.
2. Model weight redistribution rights are unresolved; serving predictions from a hosted model is still distribution of its output.
3. Vercel's Rust runtime is in beta.

## Findings

- **Entry point:** `vercel_runtime` 2.x with the `axum` feature serves an existing Axum router through `VercelLayer`.
- **Model files:** Vercel documents no way to bundle data files for Rust functions. Compiling them into the binary
  (`include_bytes!`, 12.6 MB) is within the 250 MB bundle limit and keeps them out of git and out of static files.
- **Warm reuse:** the runtime runs on Fluid compute; globals initialised before `run()` should persist across warm invocations.
  The docs do not say so explicitly: to be confirmed by measurement.
- **Database:** rusqlite (sync, local) must become the async `libsql` client. Interactive transactions are supported remotely
  (each statement a round trip). The SQL `hamming()` user function used by duplicate detection cannot be registered from a remote
  client, so the comparison moves into Rust. `PRAGMA` settings and `VACUUM INTO` backups are unavailable remotely;
  `foreign_keys` behaviour must be checked because account deletion relies on cascades.
- **Turso free limits:** 5 GB, 500 M rows read and 10 M rows written per month; exceeding any blocks the database. Loading the
  catalogue at every cold start would waste writes, so it becomes an explicit command.
- **Process-local state:** the rate limiter is per process; security-critical limits move to a table. `ConnectInfo` is not
  available behind `VercelLayer`: the client address must come from `x-vercel-forwarded-for`, or all clients share one bucket.
- **Uploads:** Vercel caps request bodies at 4.5 MB. The app sends 1280 px JPEGs at quality 88 (estimate 0.15-0.4 MB each), so
  four photos fit; the server cap for this target drops to 4.4 MB.
- **Budgets (estimates):** 4 h active CPU per month covers tens of thousands of identifies; 360 GB-h provisioned memory at 2 GB
  is about 180 busy instance-hours per month and is probably the tighter limit.
- **HTTPS:** `*.vercel.app` certificates work with the HTTPS-only release APK without changes.

## Measured locally for reference (PC, not Vercel)

Decode + classify of a 1600x1200 photo 32 ms p50, peak RSS 37 MB; 4080x3060 165 ms, peak 80 MB (reports/benchmarks.md).

## Not measured

Cold start, warm latency, memory and CPU on Vercel; Turso round-trip latency. They need a test deployment, which needs the
owner's approval and free accounts.
