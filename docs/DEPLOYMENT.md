# Deployment

**Nothing is deployed.** No cloud account or resource has been created. Hosting is an owner decision (issue in milestone
"Friends-only alpha"). This page covers the standalone server (the primary, working target), the hosting options compared so
far, and the Vercel + Turso investigation (feasible with changes, not started).

## 1. Standalone server (primary target, ready)

One static binary, one SQLite file, a TLS proxy in front. Steps: [deploy/README.md](../deploy/README.md) (systemd unit with a
400 MB memory limit and no root rights, Caddy for HTTPS, daily `backup.sh`, restore, upgrade with automatic migrations).

Measured envelope (PC, pilot report): 44 MB resident at idle; about 225 MB under load with 4000 px uploads; 8.2 requests/s
and p50 123 ms for whole identify requests at 1 CPU / 512 MB with 1600 px uploads. **No ARM64 server figure exists yet.**

### Settings

| Variable | Default | Meaning |
|---|---|---|
| `AUTODEX_ADDR` | `127.0.0.1:8420` | Listen address. Keep it on loopback behind a TLS proxy; never expose the port directly |
| `AUTODEX_DB` | `autodex.db` | SQLite file |
| `AUTODEX_CATALOG` | `taxonomy` | Catalogue directory, loaded at start |
| `AUTODEX_MODEL_DIR` | unset | `model.onnx` + `labels.json` (+ `plates.onnx`). Without it (and without the fake model) `/v1/identify` answers 503 |
| `AUTODEX_THREADS` | `2` | Inference threads |
| `AUTODEX_TRUST_PROXY` | `0` | `1` = client address from the last `X-Forwarded-For` entry (only behind your own proxy) |
| `AUTODEX_REQUIRE_INVITE` | `0` | `1` = registration needs an invitation code. **Set it on every server reachable from outside** |
| `AUTODEX_DONATION_URL` | unset | Shown in the app when set |
| `AUTODEX_FAKE_MODEL` | `0` | `1` = development fake model (docs/DEVELOPMENT.md); refused on non-loopback addresses and with invitations on |

Commands: `autodex-server make-moderator USERNAME`, `autodex-server backup FILE`, `autodex-server add-invite USES [NOTE]`.

## 2. Hosting options compared (2026-12-13, see docs/beta-release.md)

| Option | Fit | Caveats |
|---|---|---|
| Oracle Cloud Always Free, Ampere A1 (was recommended) | ARM64 VM with a real disk for SQLite; gives real ARM64 numbers | account with card verification; idle instances can be reclaimed; limits changed in 2026 |
| Google Cloud e2-micro | fits (1 GB RAM) | US regions only; card verification; egress beyond allowance costs |
| Vercel Hobby + Turso free (section 3) | no VM to run; HTTPS included | needs the code changes below; Hobby is for non-commercial use; Rust runtime in beta |
| Cloudflare Tunnel from the PC | rejected | serves from the owner's PC |
| Platforms with ephemeral disks and SQLite | rejected | database lost on restart |

All options must keep: HTTPS, invitation codes on, no paid billing, no account created without the owner's approval.

## 3. Vercel Hobby + Turso free tier (investigated 2026-12-14, not started)

Verdict: **feasible for a small friends-only beta after the changes below.** The recognition core is unchanged. Facts are
from the providers' pages on 2026-12-14; recheck before acting.

### Limits that matter (as published)

| Vercel Hobby | Turso free |
|---|---|
| Personal, non-commercial use only (Terms). Whether a donation link counts is unclear: keep `AUTODEX_DONATION_URL` unset there | 100 databases, 5 GB storage |
| Request body 4.5 MB (fixed for Rust) | 500 M rows read, 10 M rows written per month |
| 2 GB / 1 vCPU per function, 300 s max duration, one region | **Any exceeded limit blocks the database** |
| 4 h active CPU, 360 GB-h provisioned memory, 1 M invocations per month; exceeding can pause the team | |
| Rust runtime (`vercel_runtime` 2.x, `axum` feature, `VercelLayer`): **beta**; read-only filesystem except 500 MB `/tmp` | |

### Required changes

| # | Change | Size | Why |
|---|---|---|---|
| 1 | `api/autodex.rs` entry point: `vercel_runtime` + `VercelLayer` around the existing `router()`; catch-all rewrite in `vercel.json`. `main.rs` stays for the standalone server | S | serverless entry |
| 2 | Model files compiled into the binary (`include_bytes!`, 12.6 MB FP16) and loaded once into a `static OnceLock` before `run()`, so warm invocations reuse them. Deploy with `vercel build` + `vercel deploy --prebuilt` from the owner's machine: weights never enter git | S | no documented way to bundle data files for Rust functions; keeps weights private |
| 3 | Database layer on the `libsql` crate (local file for standalone, remote for Turso): `tx()` and about 35 closures become async. SQL text mostly unchanged | L | rusqlite is sync and local-only |
| 4 | Replace the SQL `hamming()` function: fetch band candidates by key, compare in Rust (`game.rs` duplicate checks) | M | remote libSQL clients cannot register custom functions |
| 5 | Client address from `x-vercel-forwarded-for` (`ConnectInfo` is absent under `VercelLayer`) | S | otherwise every client shares one rate-limit bucket |
| 6 | Shared rate limiter in a database table for register, login, password, identify, friend requests; the general 120/min per user stays in memory (storing it would cost a write per request) | M | instances do not share memory |
| 7 | Catalogue load and migrations become explicit commands, not part of start-up | S | a cold start would rewrite the catalogue and burn the write allowance (about 6,000+ rows at full catalogue size) |
| 8 | Upload cap 4.4 MB per request on this target; the app already sends 1280 px JPEG at quality 88 (about 0.15-0.4 MB each, estimate) | S | clean 413 instead of the platform's |
| 9 | Verify on a free Turso database: `foreign_keys` (account deletion relies on `ON DELETE CASCADE`), STRICT tables, partial indexes, `FILTER`, which engine a new database gets | S | compatibility unknowns |

Kept as they are: interactive `IMMEDIATE` transactions (supported remotely; each statement is a network round trip, so measure
claim latency), per-instance semaphores, Argon2 settings, all game and security rules.

### Budget (estimates, to be measured)

- Active CPU: an identify of 4 photos is probably around 150 ms of CPU, so the 4 h allowance covers tens of thousands per month.
  Argon2 costs 50-100 ms per login or registration. Waiting on Turso is not active CPU.
- Provisioned memory: at a fixed 2 GB, 360 GB-h is about 180 instance-hours per month, counted while an instance is busy,
  including database waits: probably the tighter limit.
- Rows read: `/v1/pokedex` without `make` reads the whole catalogue (about 6,000 rows at full size), so paging matters.

### Benchmark plan (after approval; needs owner-created free accounts, no card on file)

Test project with invitations on: 20 cold starts, 200 warm identifies, Turso round-trip times for claim, login and register,
peak memory, active CPU from the usage page, database and function in the same region.

### Catalogue and embedding index on this target

Catalogue rows in Turso are small. The embedding index (about 30 MB, estimate) belongs in the function bundle, not in the
database, because vector search would count rows read.

Sources (read 2026-12-14): Vercel Rust runtime docs and guide, Vercel functions limits, Hobby plan page, Vercel Terms, Turso
pricing page, libSQL custom-function issue. Full write-up: [reports/vercel-turso-feasibility.md](../reports/vercel-turso-feasibility.md).

## 4. Android connectivity

Release builds accept only `https://` server addresses (`android/src/Policy.kt`) and have no address built in: testers type
it. Any of the options above works with the existing release APK once it has a valid certificate (Caddy with Let's Encrypt
on a VM, or the `*.vercel.app` certificate).
