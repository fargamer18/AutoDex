# Deployment

**Test backend live (2026-12-14):** a `*.vercel.app` address that is deliberately not published (the owner gives it to
invited testers with their code; scripts read `AUTODEX_TEST_URL` or `~/.config/autodex/test-backend-url`), Vercel Hobby (Mumbai, `bom1`) with a Turso free
database (`autodex-beta`, Mumbai). It runs the **development model** (colour-based, meaningless answers; no model weights are
deployed), registration is invitation-only, and no tester has been invited. Section 3 has its setup, results and blockers.
The standalone server (section 1) remains the primary target and works unchanged.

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
| `AUTODEX_DB_URL` | unset | A Turso database (`libsql://…`) instead of `AUTODEX_DB`. Needs `AUTODEX_DB_TOKEN` |
| `AUTODEX_DB_TOKEN` | unset | Turso database token. Only from the environment; never in a file in the repository, never logged |
| `AUTODEX_LIMIT_SECRET` | unset | 32+ characters. Keeps the account and resource rate limits in the database, keyed-hashed with this secret, so several instances share them. Required on Vercel |
| `AUTODEX_IP_HEADER` | unset | Header the platform sets with the client address (`x-real-ip` on Vercel). Required on Vercel |
| `AUTODEX_TEST_DEPLOYMENT` | `0` | Vercel only: `1` = run the development model and add a `Server-Timing` header (time, memory) for benchmarks |

Commands (all work on a local file or, with `AUTODEX_DB_URL`, on Turso): `autodex-server migrate` (schema up to date; the
standalone server also does this at start), `autodex-server load-catalog` (upsert `AUTODEX_CATALOG`, four statements in all),
`autodex-server make-moderator USERNAME`, `autodex-server add-invite USES [NOTE]` (prints the code once),
`autodex-server backup FILE` (local files only; Turso keeps its own point-in-time copies).

## 2. Hosting options compared (2026-12-13, see docs/beta-release.md)

| Option | Fit | Caveats |
|---|---|---|
| Oracle Cloud Always Free, Ampere A1 (was recommended) | ARM64 VM with a real disk for SQLite; gives real ARM64 numbers | account with card verification; idle instances can be reclaimed; limits changed in 2026 |
| Google Cloud e2-micro | fits (1 GB RAM) | US regions only; card verification; egress beyond allowance costs |
| Vercel Hobby + Turso free (section 3) | no VM to run; HTTPS included | needs the code changes below; Hobby is for non-commercial use; Rust runtime in beta |
| Cloudflare Tunnel from the PC | rejected | serves from the owner's PC |
| Platforms with ephemeral disks and SQLite | rejected | database lost on restart |

All options must keep: HTTPS, invitation codes on, no paid billing, no account created without the owner's approval.

## 3. Vercel Hobby + Turso free tier (test backend deployed 2026-12-14)

Investigation: [reports/vercel-turso-feasibility.md](../reports/vercel-turso-feasibility.md). Measurements and test log:
[reports/vercel-turso-deployment-2026-12-14.md](../reports/vercel-turso-deployment-2026-12-14.md).

### What runs where

| Part | Where | Notes |
|---|---|---|
| API | Vercel project `autodex-beta`, one Rust function (`deploy/vercel/api/autodex.rs`), region `bom1` | Same `router()` as the standalone server behind `VercelLayer`; a catch-all rewrite sends every path to it |
| Database | Turso `autodex-beta`, `aws-ap-south-1`, libSQL engine (not the newer Turso engine), group `default` | Schema version 2 (`meta` table), 24 vehicles |
| Secrets | Vercel environment variables of type Sensitive; the owner's copy in `~/.config/autodex/turso-beta.env` (mode 600, outside the repository) | `AUTODEX_DB_URL`, `AUTODEX_DB_TOKEN`, `AUTODEX_LIMIT_SECRET` |
| Settings | Vercel environment variables | `AUTODEX_REQUIRE_INVITE=1`, `AUTODEX_IP_HEADER=x-real-ip`, `AUTODEX_TEST_DEPLOYMENT=1`; `AUTODEX_DONATION_URL` is **not** set |

The function refuses to start without invitation-only registration, the limit secret, the address header, database
credentials, or a database at the schema version it was built for. It never changes the schema or the catalogue.

### Owner operations

    deploy/vercel/deploy.sh --check     # build the function locally from the committed Cargo.lock; no upload
    deploy/vercel/deploy.sh --prod      # upload and deploy (Vercel builds it; about 2 minutes)
    set -a; . ~/.config/autodex/turso-beta.env; set +a
    autodex-server migrate              # before deploying a build with a new migration
    AUTODEX_CATALOG=taxonomy autodex-server load-catalog
    autodex-server add-invite 1 "name"  # one tester, one code
    AUTODEX_TEST_INVITES=code1,code2 python3 dev/verify_deployment.py https://<test-backend>

`deploy.sh` copies an allowlist (this folder, `server/`, `core/`) into `~/.cache/autodex-vercel`, refuses any file that is
not source, and deploys from there: weights, data, databases and keys cannot be uploaded. `rust-toolchain.toml` pins Rust
1.99.0 because Vercel's default (1.92.0) is too old for RTen 0.28.

To turn the development model off (identify answers 503 until real recognition is allowed):
`vercel env rm AUTODEX_TEST_DEPLOYMENT production` in `~/.cache/autodex-vercel`, then `deploy/vercel/deploy.sh --prod`.

### Code changes made for this target (all also used by the standalone server)

1. Database layer on the `libsql` crate (local file or remote Turso); requests run as async IMMEDIATE transactions (`tx`).
2. Duplicate detection compares hashes in Rust (`db::hamming`); the SQL `hamming()` function is gone (remote clients cannot
   register functions). The differential tests against a full scan still pass.
3. Schema version in a `meta` table (Turso refuses `PRAGMA user_version = N`); local files keep the pragma too.
4. Schema and migrations sent one statement at a time (Turso's batch parser rejects `STRICT` tables).
5. Catalogue upserts as one JSON parameter per file (`json_each`); unchanged rows are not rewritten. 49 s became 4.9 s
   from the owner's machine for the 24-vehicle catalogue, and the statement count no longer grows with the catalogue.
6. Shared rate limits (register, login, password, identify, friend requests) in a `rate_limits` table, one atomic
   statement per check, keys stored as a keyed SHA-256. The 120 requests/minute flood limit per user stays per instance.
7. Client address from the platform header. 8. `migrate` and `load-catalog` commands; neither runs on a cold start.

### Limits that matter (as published, 2026-12-14)

| Vercel Hobby | Turso free |
|---|---|
| Personal, non-commercial use only (Terms). Keep `AUTODEX_DONATION_URL` unset there | 100 databases, 5 GB storage |
| Request body 4.5 MB. The app sends at most 4 photos of 1280 px JPEG at quality 88, about 2 MB at most | 500 M rows read, 10 M rows written per month |
| 2 GB / 1 vCPU per function, one region, 300 s max duration | Overages disabled on the free plan: **an exceeded limit blocks the database** |
| 4 h active CPU, 360 GB-h provisioned memory, 1 M invocations per month | |
| Rust runtime: **beta** | |

### Measured (2026-12-14, development model, function in `bom1`, database in `aws-ap-south-1`)

Time inside the function (Server-Timing): one database transaction about 18 ms (median); authenticated reads 40-50 ms;
identify of one 320x240 photo 182 ms; claim 207 ms; registration 214 ms (Argon2id). Resident memory 7-9 MB. Cold start
about 1.1 s more than a warm request, seen from the owner's machine. Every statement is a network round trip (about 4 ms,
derived from the 18 ms transaction), so claims, with the most statements, are the slowest route.

### Expected consumption (estimates, not measured on the usage page)

- Active CPU: most request time is spent waiting on Turso, which is not active CPU. With the real model, inference is about
  23 ms per photo (PC figure): thousands of identifications per month fit in 4 h.
- Provisioned memory is probably the tighter limit: 360 GB-h is about 180 instance-hours at 2 GB. A small friends beta
  should stay well inside; check the Vercel usage page after the first week.
- Turso: a claim writes about 10 rows; a whole-catalogue Pokédex read costs one row per vehicle (6,000 at full size).

### Blockers before real testers

1. **Model hosting rights** (owner decision, issue "weights"): until resolved the deployment keeps the development model or
   none. Bundling the real model (`include_bytes!`, about 9 MB FP16) is not done; it will raise memory by roughly the
   standalone envelope (about 225 MB peak under load).
2. **Hobby is non-commercial.** Fine for a free friends beta; a donation link or any income needs a different plan or host.
3. **Rust runtime in beta;** `vercel logs` returned no records for this function, so errors are only visible in the dashboard.
4. **Turn `AUTODEX_TEST_DEPLOYMENT` off** before giving invites to anyone outside the team, so nobody mistakes the
   development model for recognition.

### Release backend (prepared 2026-12-14, not deployed)

- Turso database `autodex-release` (aws-ap-south-1): schema 2, 24 vehicles, **no** test-data mark; credentials in
  `~/.config/autodex/turso-release.env` (mode 600, owner's machine). It must never be used with the development model.
- Three beta invitation codes exist there with **0 uses** (notes `beta-tester-1..3`); the codes are in
  `~/.config/autodex/beta-invites.txt` (mode 600). After release validation: `autodex-server set-invite-uses beta-tester-1 1`
  (and 2, 3) with the release env loaded.
- Real model: `AUTODEX_WEIGHTS_CLEARED=1 deploy/vercel/deploy.sh --prod --model DIR` into a project whose env points at the
  release database, without `AUTODEX_TEST_DEPLOYMENT`. Built and started locally against the release database with the pilot
  model (PC): `/v1/about` showed the real model, `development: false`, plate hiding on. Not uploaded: rights unresolved.
- Guards: the function refuses a test-data database without `AUTODEX_TEST_DEPLOYMENT`, and the reverse; the deploy script
  refuses weights without the clearance variable.

### Free-tier monitoring

`ops/usage-monitor.sh install` runs `ops/usage_monitor.py` once a day (systemd user timer): `vercel billing usage` and
`turso plan show`, one log line per resource in `~/.local/state/autodex/usage.log`, a desktop notification at 50% or on any
error, and an alert if the Vercel plan is not Hobby or Turso overages are enabled. It only reads.

## 4. Android connectivity

Release builds accept only `https://` server addresses (`android/src/Policy.kt`) and have no address built in: testers type
it. Any of the options above works with the existing release APK once it has a valid certificate (Caddy with Let's Encrypt
on a VM, or the `*.vercel.app` certificate). For the test backend testers type the address the owner sends them with their invitation.
