pub mod auth;
pub mod catalog;
pub mod db;
pub mod devmodel;
pub mod error;
pub mod game;
pub mod limit;
pub mod routes;
pub mod vision;

use db::{Connection, Db, Q, Target};
use error::{Error, Result};
use std::{
    sync::Arc,
    time::{SystemTime, UNIX_EPOCH},
};
use tokio::sync::Semaphore;

pub fn now() -> i64 {
    SystemTime::now().duration_since(UNIX_EPOCH).map_or(0, |d| d.as_secs() as i64)
}

#[derive(Default)]
pub struct Config {
    pub trust_proxy: bool,
    pub donation_url: Option<String>,
    /// Registration needs an invitation code (AUTODEX_REQUIRE_INVITE=1). Set it on any server reachable from outside.
    pub require_invite: bool,
    /// First 12 hex digits of the SHA-256 of model.onnx, shown in the app.
    pub model_version: Option<String>,
    /// Keep the account and resource rate limits in the database, keyed with this secret (AUTODEX_LIMIT_SECRET). Needed
    /// when several instances serve one database (serverless); a single process keeps them in memory.
    pub limit_secret: Option<Vec<u8>>,
    /// Take the client address from this header, which the platform sets and overwrites (Vercel: x-real-ip). Without
    /// it, the connection's address or, with trust_proxy, the last X-Forwarded-For entry.
    pub ip_header: Option<String>,
    /// The development model is answering (AUTODEX_FAKE_MODEL or a test deployment). Claims pay no XP, responses say so,
    /// and the database must be marked as test data (`mark_test_data`).
    pub development: bool,
}

impl Config {
    /// Settings from the environment (docs/DEPLOYMENT.md#settings). Shared by the standalone server and the Vercel function.
    pub fn from_env(model_version: Option<String>) -> std::result::Result<Self, String> {
        let on = |k: &str| std::env::var(k).is_ok_and(|v| v == "1");
        let limit_secret = match std::env::var("AUTODEX_LIMIT_SECRET") {
            Ok(s) if s.len() >= 32 => Some(s.into_bytes()),
            Ok(_) => return Err("AUTODEX_LIMIT_SECRET must be at least 32 characters".into()),
            Err(_) => None,
        };
        Ok(Config {
            trust_proxy: on("AUTODEX_TRUST_PROXY"),
            donation_url: std::env::var("AUTODEX_DONATION_URL").ok(),
            require_invite: on("AUTODEX_REQUIRE_INVITE"),
            model_version,
            limit_secret,
            ip_header: std::env::var("AUTODEX_IP_HEADER").ok(),
            development: false,
        })
    }
}

pub struct Inner {
    pub db: Db,
    pub classifier: Option<Box<dyn vision::Classifier>>,
    pub plates: Option<Box<dyn vision::PlateFinder>>,
    pub limits: limit::Limiter,
    /// Decode + inference is the memory peak, so it is bounded explicitly.
    pub vision_slots: Semaphore,
    /// Bounds uploads held in memory. Separate from vision_slots so a slow client cannot stall inference.
    pub upload_slots: Semaphore,
    /// Each Argon2 hash uses ~19 MiB; bound how many run at once.
    pub hash_slots: Semaphore,
    pub cfg: Config,
}
pub type App = Arc<Inner>;

/// Opens the database and brings its schema up to date. Used by the standalone server and by the `migrate` command.
pub async fn open_db(t: Target<'_>) -> Result<Db> {
    let db = Db::open(t).await?;
    {
        let c = db.conn().await?;
        for st in statements(include_str!("schema.sql")) {
            c.execute(st, ()).await?;
        }
        migrate(&c, db.is_remote()).await?;
    }
    Ok(db)
}

/// Opens a database without changing it, and refuses one whose schema is not the version this build expects. Used by
/// serverless functions: schema changes run once, from the owner's machine (`autodex-server migrate`), not on cold starts.
pub async fn connect_db(t: Target<'_>) -> Result<Db> {
    let db = Db::open(t).await?;
    let v = schema_version(&*db.conn().await?).await?;
    if v != MIGRATIONS.len() as i64 {
        return Err(Error::Internal(format!(
            "database schema is version {v}, this build needs {}: run autodex-server migrate",
            MIGRATIONS.len()
        )));
    }
    Ok(db)
}

/// The higher of `PRAGMA user_version` (local files) and the `meta` row (every database; Turso refuses to set the pragma).
/// A database used with the development model is test data for good: the real model refuses it, so no development
/// catch can ever become a genuine collection entry. The mark is a `meta` row (`autodex-server mark-test-data`).
pub async fn is_test_data(c: &Connection) -> Result<bool> {
    Ok(c.query_opt("SELECT value FROM meta WHERE key = 'test_data'", (), |r| r.get::<i64>(0)).await?.unwrap_or(0) == 1)
}

pub async fn mark_test_data(c: &Connection) -> Result<()> {
    c.exec("INSERT INTO meta (key, value) VALUES ('test_data', 1) ON CONFLICT DO UPDATE SET value = 1", ()).await?;
    Ok(())
}

pub async fn schema_version(c: &Connection) -> Result<i64> {
    let pragma: i64 = c.query_row("PRAGMA user_version", (), |r| r.get(0)).await?;
    let has_meta: bool =
        c.query_row("SELECT EXISTS (SELECT 1 FROM sqlite_master WHERE name = 'meta')", (), |r| r.get(0)).await?;
    let meta = if has_meta {
        c.query_opt("SELECT value FROM meta WHERE key = 'schema'", (), |r| r.get::<i64>(0)).await?
    } else {
        None
    };
    Ok(pragma.max(meta.unwrap_or(0)))
}

/// Changes to databases created before them. `schema.sql` already holds the end state for new tables and indexes;
/// these add columns, rebuild changed indexes and backfill. Each runs once, in its own transaction.
const MIGRATIONS: &[&str] = &[
    // 1: account region lock, banded duplicate index, catch-only daily cap.
    "ALTER TABLE users ADD COLUMN region TEXT;
     ALTER TABLE users ADD COLUMN region_at INTEGER;
     DROP INDEX IF EXISTS photo_hashes_time;
     DROP INDEX xp_user; CREATE INDEX xp_user ON xp_events(user_id, reason, created_at, amount);
     INSERT INTO photo_bands (key, created_at, dhash, user_id, sighting_id)
       SELECT (b.i << 16) | ((h.dhash >> (16 * b.i)) & 65535), h.created_at, h.dhash, s.user_id, s.id
       FROM photo_hashes h JOIN sightings s ON s.id = h.sighting_id AND s.claimed_at IS NOT NULL,
            (SELECT 0 AS i UNION ALL SELECT 1 UNION ALL SELECT 2 UNION ALL SELECT 3) b;",
    // 2: shared rate limits (serverless). Also in schema.sql; numbered so a serverless build can refuse an older database.
    "CREATE TABLE IF NOT EXISTS rate_limits (
       key BLOB PRIMARY KEY, tokens REAL NOT NULL, at REAL NOT NULL, full_at REAL NOT NULL
     ) STRICT, WITHOUT ROWID;",
    // 3: catalogue of thousands (docs/CATALOGUE.md). `source` is 'pilot' for the recognised list (taxonomy/vehicles.csv)
    // and 'wikidata' for browse-only imports; retired rows stay for garages but leave lists and search.
    "ALTER TABLE vehicles ADD COLUMN source TEXT NOT NULL DEFAULT 'pilot';
     ALTER TABLE vehicles ADD COLUMN origin TEXT;
     ALTER TABLE vehicles ADD COLUMN wikidata TEXT;
     ALTER TABLE vehicles ADD COLUMN commons TEXT;
     ALTER TABLE vehicles ADD COLUMN sort_key TEXT NOT NULL DEFAULT '';
     ALTER TABLE vehicles ADD COLUMN retired_at INTEGER;
     UPDATE vehicles SET sort_key = lower(make) || char(31) || lower(model) || char(31) || printf('%04d', coalesce(year_from, 0)) || char(31) || id;
     CREATE INDEX vehicles_sort ON vehicles(sort_key);
     CREATE INDEX vehicles_make_sort ON vehicles(make, sort_key);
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
     CREATE TABLE IF NOT EXISTS catalogue_makes (make TEXT PRIMARY KEY, total INTEGER NOT NULL, origin TEXT) STRICT, WITHOUT ROWID;",
];

/// SQL text split into single statements at each `;` outside quotes and `--` comments (exact for SQL without triggers,
/// which ours never has). Turso parses a multi-statement batch with its own parser, which rejects STRICT tables; single
/// statements go to SQLite itself.
pub fn statements(sql: &str) -> Vec<&str> {
    let (mut out, mut start, mut quote, mut comment) = (vec![], 0, None, false);
    let b = sql.as_bytes();
    for i in 0..b.len() {
        match (b[i], quote, comment) {
            (b'\n', _, true) => comment = false,
            (_, _, true) => {}
            (q, Some(open), _) if q == open => quote = None,
            (_, Some(_), _) => {}
            (b'\'' | b'"' | b'`', None, _) => quote = Some(b[i]),
            (b'-', None, _) if b.get(i + 1) == Some(&b'-') => comment = true,
            (b';', None, _) => {
                out.push(&sql[start..i]);
                start = i + 1;
            }
            _ => {}
        }
    }
    out.push(&sql[start..]);
    // Drop pieces that hold only whitespace and comments.
    out.into_iter()
        .map(str::trim)
        .filter(|s| {
            s.lines().any(|l| {
                let l = l.trim();
                !l.is_empty() && !l.starts_with("--")
            })
        })
        .collect()
}

async fn migrate(c: &Connection, remote: bool) -> Result<()> {
    let v = schema_version(c).await?;
    for (i, m) in MIGRATIONS.iter().enumerate().skip(v.max(0) as usize) {
        let t = c.transaction_with_behavior(libsql::TransactionBehavior::Immediate).await?;
        for st in statements(m) {
            t.execute(st, ()).await?;
        }
        t.execute(
            "INSERT INTO meta (key, value) VALUES ('schema', ?1) ON CONFLICT DO UPDATE SET value = excluded.value",
            [i as i64 + 1],
        )
        .await?;
        if !remote {
            t.execute(&format!("PRAGMA user_version = {}", i + 1), ()).await?;
        }
        t.commit().await?;
    }
    Ok(())
}

pub fn app(
    db: Db,
    classifier: Option<Box<dyn vision::Classifier>>,
    plates: Option<Box<dyn vision::PlateFinder>>,
    cfg: Config,
) -> App {
    Arc::new(Inner {
        db,
        classifier,
        plates,
        limits: Default::default(),
        vision_slots: Semaphore::new(1),
        upload_slots: Semaphore::new(4),
        hash_slots: Semaphore::new(2),
        cfg,
    })
}

/// Run an async closure in one IMMEDIATE transaction. Commits only on Ok. Locally the transaction holds the one shared
/// connection, so requests are serialised as before; on Turso each transaction has its own connection and the database
/// serialises writers.
pub async fn tx<T>(app: &App, f: impl AsyncFnOnce(&Connection) -> Result<T>) -> Result<T> {
    let c = app.db.conn().await?;
    let t = c.transaction_with_behavior(libsql::TransactionBehavior::Immediate).await?;
    match f(&t).await {
        Ok(v) => {
            t.commit().await?;
            Ok(v)
        }
        Err(e) => {
            let _ = t.rollback().await;
            Err(e)
        }
    }
}

#[cfg(test)]
mod tests {
    #[test]
    fn statements_split_outside_quotes_and_comments() {
        let s = super::statements(
            "-- a; comment\nCREATE TABLE t (a TEXT DEFAULT ';') STRICT; DROP INDEX x; CREATE INDEX y ON t(a);\n-- end;\n",
        );
        assert_eq!(
            s,
            ["-- a; comment\nCREATE TABLE t (a TEXT DEFAULT ';') STRICT", "DROP INDEX x", "CREATE INDEX y ON t(a)"]
        );
        assert_eq!(
            super::statements(include_str!("schema.sql")).len(),
            include_str!("schema.sql").matches(";\n").count()
        );
    }
}
