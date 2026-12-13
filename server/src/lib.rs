pub mod auth;
pub mod catalog;
pub mod devmodel;
pub mod error;
pub mod game;
pub mod limit;
pub mod routes;
pub mod vision;

use error::{Error, Result};
use rusqlite::Connection;
use std::{path::Path, sync::{Arc, Mutex}, time::{SystemTime, UNIX_EPOCH}};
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
}

pub struct Inner {
    db: Mutex<Connection>,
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

pub fn open_db(path: &Path) -> rusqlite::Result<Connection> {
    let c = Connection::open(path)?;
    c.execute_batch("PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL; PRAGMA foreign_keys=ON; PRAGMA busy_timeout=5000; PRAGMA cache_size=-4096;")?;
    c.create_scalar_function("hamming", 2, rusqlite::functions::FunctionFlags::SQLITE_DETERMINISTIC, |x| {
        Ok((x.get::<i64>(0)? ^ x.get::<i64>(1)?).count_ones())
    })?;
    c.execute_batch(include_str!("schema.sql"))?;
    migrate(&c)?;
    Ok(c)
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
];

fn migrate(c: &Connection) -> rusqlite::Result<()> {
    let v: i64 = c.query_row("PRAGMA user_version", [], |r| r.get(0))?;
    for (i, m) in MIGRATIONS.iter().enumerate().skip(v.max(0) as usize) {
        c.execute_batch(&format!("BEGIN IMMEDIATE; {m} PRAGMA user_version = {}; COMMIT;", i + 1))
            .inspect_err(|_| { let _ = c.execute_batch("ROLLBACK"); })?;
    }
    Ok(())
}

pub fn app(db: Connection, classifier: Option<Box<dyn vision::Classifier>>, plates: Option<Box<dyn vision::PlateFinder>>, cfg: Config) -> App {
    Arc::new(Inner {
        db: Mutex::new(db), classifier, plates, limits: Default::default(),
        vision_slots: Semaphore::new(1), upload_slots: Semaphore::new(4), hash_slots: Semaphore::new(2), cfg,
    })
}

/// Run a closure in one IMMEDIATE transaction on the blocking pool. Commits only on Ok.
pub async fn tx<T: Send + 'static>(app: &App, f: impl FnOnce(&Connection) -> Result<T> + Send + 'static) -> Result<T> {
    let app = app.clone();
    tokio::task::spawn_blocking(move || {
        let mut c = app.db.lock().unwrap_or_else(|p| p.into_inner());
        let t = c.transaction_with_behavior(rusqlite::TransactionBehavior::Immediate)?;
        let out = f(&t)?;
        t.commit()?;
        Ok(out)
    }).await.map_err(|e| Error::Internal(e.to_string()))?
}
