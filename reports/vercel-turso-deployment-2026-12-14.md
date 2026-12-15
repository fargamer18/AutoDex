# Vercel + Turso test backend, 2026-12-14

**Where:** Vercel Hobby project `autodex-beta`, one Rust function in `bom1` (Mumbai); Turso free database `autodex-beta` in
`aws-ap-south-1` (Mumbai), libSQL engine. **Model:** the development model (`AUTODEX_TEST_DEPLOYMENT=1`, colour-based,
meaningless answers). No model weights were deployed. **Client:** the owner's PC in the Gulf, so client-side times include
about 0.3 s of network per request; server-side times come from the function's own `Server-Timing` header.

## End-to-end checks (`dev/verify_deployment.py`, against the test backend; address not published)

25 of 25 passed: HTTPS; `/v1/about` invitation-only, no donation link, test model labelled; registration refused without a
code and with a wrong code, accepted with a code; login; session use; identify; claim pays first-catch XP; second claim
refused; another user's identical photo refused as a duplicate; XP equals the ledger total; six simultaneous claims of one
sighting: exactly one succeeded and paid once; friend request and acceptance; leaderboard; garage persists across sessions;
sign out everywhere revokes old sessions; login limit (6 per address and account, shared by all instances); account
deletion; a deleted account cannot log in. Test accounts had random names and passwords and deleted themselves; the
database was checked empty of users and sightings afterwards.

Before deploying, the same server code ran on the owner's PC against the Turso database: `dev/seed.py` (all catches 200,
same XP as the local run), 32 parallel reads and 5 parallel logins with no errors, and cascade deletion of the demo accounts.

## Server-side times (function in bom1, database in Mumbai)

| Route | n | Median | Max |
|---|---|---|---|
| One database transaction (unknown session token) | 20 | 17.9 ms | 118 ms |
| `GET /v1/me`, `/v1/pokedex`, `/v1/garage`, `/v1/leaderboard`, `/v1/challenges`, `/v1/vehicles?q=` | 5 each | 41-50 ms | 65 ms |
| `POST /v1/identify` (one 320x240 PNG, development model) | 12 | 182 ms | 216 ms |
| `POST /v1/sightings/{id}/claim` | 12 | 207 ms | 248 ms |
| `POST /v1/auth/register` (Argon2id) | 1 | 214 ms | |

Resident memory: 7 MB idle, 9 MB at most during the run. Cold start: the first request after a deployment took 1.41 s
from the client against 0.30-0.51 s warm, so about 1.1 s of start-up (runtime, database connection, schema check).

## Catalogue and schema on Turso, from the owner's PC

| Step | Time |
|---|---|
| `migrate` (28 schema statements + migrations, one round trip each) | 7-10 s |
| `load-catalog`, one statement per row (first version) | 49 s |
| `load-catalog`, one JSON parameter per file (current) | 4.9 s |

The loaded catalogue matched the local one exactly (same 18,671-character dump, same SHA-256).

## Compatibility findings

- Turso accepts `STRICT` and `WITHOUT ROWID` tables as single statements, but its batch parser rejects `STRICT` inside a
  multi-statement batch. Fix: send SQL one statement at a time.
- Turso refuses `PRAGMA user_version = N` (reading works). Fix: schema version in a `meta` table.
- `PRAGMA foreign_keys=ON` per connection works; account deletion cascades.
- Interactive `BEGIN IMMEDIATE` transactions work over HTTPS; a failed migration rolled back cleanly.
- Vercel builds Rust with 1.92.0 by default; RTen 0.28 needs 1.94. `rust-toolchain.toml` (1.99.0) is honoured.
- The runtime buffers the whole body before the app sees it; Vercel caps requests at 4.5 MB.
- `vercel logs` returned no records for the function during the test.

## Standalone server on the new database layer (PC, debug build, SQLite optimised)

The 10,000-vehicle test (`cargo test --test scale -- --ignored`): catalogue load 170 ms (was 202), full Pokédex 171 ms (169),
makes 7.2 ms (7.8), one make 4.0 ms (5.0), search 4.5 ms (5.0), challenges 36 ms (35), whole claim 2.4 ms (1.8). The
identify throughput benchmark with the real model was not rerun.

## Not measured

Real recognition on Vercel (no weights deployed), Vercel's own CPU and memory accounting (usage page), behaviour under
sustained load, and cold starts with the model bundled.
