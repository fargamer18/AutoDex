CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY, username TEXT NOT NULL UNIQUE COLLATE NOCASE, password_hash TEXT NOT NULL,
  is_moderator INTEGER NOT NULL DEFAULT 0, created_at INTEGER NOT NULL
) STRICT;
-- Only the SHA-256 of a session token is stored; a database leak does not leak sessions.
CREATE TABLE IF NOT EXISTS sessions (
  token_hash BLOB PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, expires_at INTEGER NOT NULL
) STRICT, WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS sessions_user ON sessions(user_id);
CREATE TABLE IF NOT EXISTS vehicles (
  id TEXT PRIMARY KEY, make TEXT NOT NULL, model TEXT NOT NULL, generation TEXT NOT NULL,
  year_from INTEGER, year_to INTEGER, body TEXT NOT NULL
) STRICT;
CREATE INDEX IF NOT EXISTS vehicles_make ON vehicles(make, model);
-- Every spec carries its source so unsourced numbers cannot slip in.
CREATE TABLE IF NOT EXISTS specs (
  vehicle_id TEXT NOT NULL REFERENCES vehicles(id), key TEXT NOT NULL, value TEXT NOT NULL, source TEXT NOT NULL,
  PRIMARY KEY (vehicle_id, key)
) STRICT, WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS variants (
  id TEXT PRIMARY KEY, vehicle_id TEXT NOT NULL REFERENCES vehicles(id), name TEXT NOT NULL
) STRICT;
-- Catalogue support (migration 3 adds the matching vehicles columns: source, origin, wikidata, commons, sort_key, retired_at).
-- Search terms: each word of make, model, generation and aliases, folded to lower-case ASCII. A query word matches a term by
-- prefix through the primary key, so a search reads only matching rows (Turso bills every row read).
CREATE TABLE IF NOT EXISTS vehicle_terms (
  term TEXT NOT NULL, vehicle_id TEXT NOT NULL REFERENCES vehicles(id), PRIMARY KEY (term, vehicle_id)
) STRICT, WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS vehicle_terms_vehicle ON vehicle_terms(vehicle_id);
CREATE TABLE IF NOT EXISTS vehicle_aliases (
  vehicle_id TEXT NOT NULL REFERENCES vehicles(id), alias TEXT NOT NULL, PRIMARY KEY (vehicle_id, alias)
) STRICT, WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS vehicle_related (
  vehicle_id TEXT NOT NULL REFERENCES vehicles(id), related_id TEXT NOT NULL REFERENCES vehicles(id), relation TEXT NOT NULL,
  PRIMARY KEY (vehicle_id, related_id, relation)
) STRICT, WITHOUT ROWID;
-- One row per manufacturer, kept by the catalogue loader, so the make list never reads the whole catalogue.
CREATE TABLE IF NOT EXISTS catalogue_makes (
  make TEXT PRIMARY KEY, total INTEGER NOT NULL, origin TEXT
) STRICT, WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS rarity (
  vehicle_id TEXT NOT NULL REFERENCES vehicles(id), region TEXT NOT NULL, tier INTEGER NOT NULL CHECK (tier BETWEEN 1 AND 5),
  PRIMARY KEY (vehicle_id, region)
) STRICT, WITHOUT ROWID;
-- No photo, no GPS, no device data. region is a coarse user-chosen market, not a position.
CREATE TABLE IF NOT EXISTS sightings (
  id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  region TEXT NOT NULL, created_at INTEGER NOT NULL, predictions TEXT NOT NULL, known INTEGER NOT NULL,
  vehicle_id TEXT REFERENCES vehicles(id), variant_id TEXT REFERENCES variants(id), claimed_at INTEGER
) STRICT;
CREATE INDEX IF NOT EXISTS sightings_user ON sightings(user_id, vehicle_id);
-- Unclaimed identifications expire for everyone, not only when their owner comes back.
CREATE INDEX IF NOT EXISTS sightings_unclaimed ON sightings(created_at) WHERE claimed_at IS NULL;
CREATE TABLE IF NOT EXISTS photo_hashes (
  sighting_id INTEGER NOT NULL REFERENCES sightings(id) ON DELETE CASCADE, dhash INTEGER NOT NULL, created_at INTEGER NOT NULL
) STRICT;
CREATE INDEX IF NOT EXISTS photo_hashes_sighting ON photo_hashes(sighting_id);
-- Claimed photos only, four rows each: one per 16-bit band of the dHash. Two hashes at most 3 bits apart share a band
-- (pigeonhole), so the check against other users' photos looks up 4 keys per photo instead of scanning every hash.
CREATE TABLE IF NOT EXISTS photo_bands (
  key INTEGER NOT NULL, created_at INTEGER NOT NULL, dhash INTEGER NOT NULL, user_id INTEGER NOT NULL,
  sighting_id INTEGER NOT NULL REFERENCES sightings(id) ON DELETE CASCADE
) STRICT;
CREATE INDEX IF NOT EXISTS photo_bands_key ON photo_bands(key, created_at);
CREATE INDEX IF NOT EXISTS photo_bands_sighting ON photo_bands(sighting_id);
-- Append-only ledger. XP is always a SUM over this table; clients never send an amount.
CREATE TABLE IF NOT EXISTS xp_events (
  id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  amount INTEGER NOT NULL, reason TEXT NOT NULL, created_at INTEGER NOT NULL
) STRICT;
CREATE INDEX IF NOT EXISTS xp_user ON xp_events(user_id, reason, created_at, amount);
CREATE TABLE IF NOT EXISTS user_achievements (
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, key TEXT NOT NULL, earned_at INTEGER NOT NULL,
  PRIMARY KEY (user_id, key)
) STRICT, WITHOUT ROWID;
-- Beta invitations. Only the SHA-256 of a code is stored; `autodex-server add-invite USES` prints a new code once.
CREATE TABLE IF NOT EXISTS invites (
  code_hash BLOB PRIMARY KEY, uses_left INTEGER NOT NULL CHECK (uses_left >= 0), note TEXT NOT NULL DEFAULT '', created_at INTEGER NOT NULL
) STRICT, WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS friends (
  requester INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, addressee INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  accepted INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (requester, addressee), CHECK (requester <> addressee)
) STRICT, WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS friends_addressee ON friends(addressee);
CREATE TABLE IF NOT EXISTS corrections (
  id INTEGER PRIMARY KEY, sighting_id INTEGER NOT NULL UNIQUE REFERENCES sightings(id) ON DELETE CASCADE,
  vehicle_id TEXT REFERENCES vehicles(id), note TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','approved','rejected')),
  reviewed_by INTEGER REFERENCES users(id) ON DELETE SET NULL, created_at INTEGER NOT NULL
) STRICT;

-- Schema version, for databases where PRAGMA user_version cannot be set (Turso). Local files keep user_version as well.
CREATE TABLE IF NOT EXISTS meta (
  key TEXT PRIMARY KEY, value INTEGER NOT NULL
) STRICT, WITHOUT ROWID;

-- Rate-limit buckets shared by serverless instances (src/limit.rs). The key is a keyed hash; rows go once refilled.
CREATE TABLE IF NOT EXISTS rate_limits (
  key BLOB PRIMARY KEY, tokens REAL NOT NULL, at REAL NOT NULL, full_at REAL NOT NULL
) STRICT, WITHOUT ROWID;
