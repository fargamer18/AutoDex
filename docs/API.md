# HTTP API (contract between the app and the server)

Version: `/v1`. Source of truth: `server/src/routes.rs`. Recorded examples of every exchange: `contracts/examples/*.json`
(`method`, `route`, `path`, `status`, `request`, `response`). `server/tests/contract.rs` replays them against the real router and
fails on any change in status, field names or JSON types, so this file and those examples cannot silently drift from the server.

Work independently against it:
- **Android:** `python3 dev/mock_server.py` serves the examples (choose one with `X-Mock-Example: <name>`), or run the real
  server with the fake model (`dev/run-server.sh`).
- **Backend:** keep `cargo test --test contract` green; a deliberate change follows "Changing the contract" below.

## Conventions

- JSON bodies, at most 16 KB, except `/v1/identify` (multipart, 12 MB).
- Authentication: `Authorization: Bearer <token>`. Tokens are 64 hex characters, valid 90 days, at most 10 per account
  (logging in on an eleventh device ends the session closest to expiry).
- Times are Unix seconds. Ids: users by `username`; vehicles by slug (`toyota-land-cruiser-j70`, stable forever);
  sightings by integer.
- Errors: `{"error": "<message>"}` with the status below. Messages are for display; do not branch on their text.

| Status | Meaning | App behaviour |
|---|---|---|
| 400 | bad input (message says what) | show the message |
| 401 | no or expired session | back to login (except: wrong password in password/delete answers 400, see below) |
| 403 | not allowed (moderation) | show |
| 404 | not found, or not yours | show / refresh |
| 409 | conflict: name taken, duplicate photo, expired identification, region change too soon | show the message |
| 413 | image too large | ask for a smaller photo |
| 429 | rate limit | wait and retry later |
| 503 | recognition not installed on this server | tell the user recognition is unavailable |

## Rate limits (server side; in memory on the standalone server, in the database on Vercel, docs/DEPLOYMENT.md)

| What | Limit |
|---|---|
| Register | 5 per hour per address (IPv6 per /64) |
| Login | 20 per 10 min per address, and 6 per 10 min per address and username |
| Any authenticated call | 120 per minute per user |
| Identify | 20 per 5 min per user |
| Password change, account deletion | 5 per hour per user |
| Friend requests | 20 per hour per user |
| Pending corrections | 20 per user |

## Routes

Example file names in brackets.

### Public
| Method, path | Body | Answer |
|---|---|---|
| `GET /health` | | `ok` (text) |
| `GET /v1/about` | | `recognition`, `plate_hiding`, `model_note`, `classes`, `model_version`, `donation_url`, `regions`, `registration` (`open`/`invite`), `development` (true: the development model answers; show it, and expect no XP) [about] |
| `POST /v1/auth/register` | `username` (3-24 letters, digits, `_`), `password` (10-128 bytes), `invite` (when required) | 201 `{token}` [register]; 409 taken [register_taken] |
| `POST /v1/auth/login` | `username`, `password` | 200 `{token}` [login]; 401 [login_wrong_password] |

### Account
| Method, path | Body | Answer |
|---|---|---|
| `POST /v1/auth/logout` | | 204, ends this session [logout] |
| `POST /v1/auth/logout-all` | | 204, ends every session [logout_all] |
| `POST /v1/auth/password` | `password`, `new_password` | 200 `{token}`: all other sessions end [change_password]; wrong password: **400** |
| `GET /v1/me` | | `username`, `xp`, `level`, `unique_vehicles`, `moderator`, `region`, `region_change_after` [me] |
| `DELETE /v1/me` | `password` | 204, deletes everything of the account [delete_me]; wrong password: **400** |
| `PUT /v1/me/region` | `region` (one of `regions` in about) | `region`, `region_change_after`; 409 if changed within a week [set_region] |

### Recognition and catches
| Method, path | Body | Answer |
|---|---|---|
| `POST /v1/identify` | multipart: 1-4 `photo` parts (JPEG/PNG/WebP, 8 MB and 16 MP each, 12 MB total), optional `region` | `sighting_id`, `known`, `predictions` (top 3 when known, empty when not: `vehicle_id`, `confidence`, `make`, `model`, `generation`, `year_from`, `year_to`), `plates` (per photo, boxes `[x0, y0, x1, y1]` as fractions to cover; `null` if no detector), `development` [identify_known, identify_unknown] |
| `POST /v1/sightings/{id}/claim` | `vehicle_id` (one of that sighting's predictions), `variant_id` (optional) | `xp_awarded`, `first_catch`, `tier`, `new_achievements`, `total_xp`, `level`, `development` (true: no XP and no achievements were paid) [claim]; 409 already claimed [claim_again], duplicate photo, or expired (1 hour) |
| `POST /v1/sightings/{id}/correction` | `vehicle_id` and/or `note` (300 bytes) | 201 [correction] |
| `DELETE /v1/sightings/{id}` | | 204, unclaimed sightings only [delete_sighting] |

The server keeps no photo. Only its 64-bit perceptual hash is stored, for duplicate refusal. The app covers the returned
plate boxes in its own stored copy.

### Catalogue and collection
| Method, path | Answer |
|---|---|
| `GET /v1/pokedex?make=` | vehicles with `times_caught`, `first_caught_at`; whole catalogue without `make` (avoid past about 1,000 rows) [pokedex_make] |
| `GET /v1/pokedex/makes` | per make: `make`, `total`, `caught` [pokedex_makes] |
| `GET /v1/vehicles?q=` | up to 30 matches, each word matching a word start of "make model generation" [vehicles_search] |
| `GET /v1/vehicles/{id}` | vehicle, `specs` (each with `source`), `variants`, `rarity` per region, `rarity_basis: "editorial"` [vehicle] |
| `GET /v1/garage` | claimed sightings, newest first, at most 500 [garage] |
| `GET /v1/challenges` | `key`, `kind`, `name`, `have`, `total` for every set (to be paged, docs/CATALOGUE.md) [challenges] |
| `GET /v1/achievements` | `key`, `earned_at` [achievements] |

### Friends
| Method, path | Answer |
|---|---|
| `GET /v1/friends` | `username`, `accepted`, `incoming` [friends] |
| `POST /v1/friends` `{username}` | 201; accepts their request if they already asked [friend_request] |
| `POST /v1/friends/{name}/accept` | 204 [friend_accept] |
| `DELETE /v1/friends/{name}` | 204 [friend_remove] |
| `GET /v1/leaderboard` | you and accepted friends: `username`, `xp`, `level`, `region`, `unique_vehicles` [leaderboard] |

### Moderation (moderators only)
| Method, path | Answer |
|---|---|
| `GET /v1/mod/corrections` | pending corrections of other users: `id`, `vehicle_id`, `note`, `predictions`, `created_at` [mod_corrections]; 403 for others [mod_forbidden] |
| `POST /v1/mod/corrections/{id}` `{approve, vehicle_id?}` | the claim result when approval claims the sighting, otherwise null [mod_review] |

## Changing the contract

Additive changes (a new field, a new route) are safe for the current app; removals, renames and type changes are not.

1. Open or comment on an issue describing the change; both the Backend and Android tracks agree there.
2. Backend: change the server, then `AUTODEX_WRITE_CONTRACT=1 cargo test --test contract` in `server/` and review the diff of
   `contracts/examples/`. Add new exchanges to `server/tests/contract.rs`.
3. Update this file.
4. Label the PR `contract-change`. A breaking change needs a matching app change in the same release, and the old app version
   in testers' hands must still work or be told to update.
