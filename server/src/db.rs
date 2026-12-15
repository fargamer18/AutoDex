//! Database access through libSQL: a local SQLite file (standalone server, tests) or a remote Turso database (serverless).
//!
//! The helpers below keep the call sites close to plain SQL: `query_row` (exactly one row, else NotFound), `query_opt`,
//! `list` and `exec`. Every request runs its statements in one IMMEDIATE transaction through `crate::tx`.
use crate::error::{Error, Result};
use libsql::params::IntoParams;
pub use libsql::{Connection, Row, Value, params};
use std::time::Duration;
use tokio::sync::{Mutex, MutexGuard};

/// Where the data lives.
pub enum Target<'a> {
    /// A file path, or ":memory:" for tests.
    Local(&'a str),
    /// libsql:// or https:// URL and an auth token, both from the environment (never from a file in the repository).
    Remote { url: String, token: String },
}

/// Local: one shared connection, as before (short transactions, no writer contention). Remote: a fresh connection per
/// transaction, since a Turso connection is a cheap handle and concurrent requests must not share one transaction.
pub enum Db {
    Local(Mutex<Connection>),
    Remote(libsql::Database),
}

pub enum Conn<'a> {
    Shared(MutexGuard<'a, Connection>),
    Own(Connection),
}

impl std::ops::Deref for Conn<'_> {
    type Target = Connection;
    fn deref(&self) -> &Connection {
        match self {
            Conn::Shared(g) => g,
            Conn::Own(c) => c,
        }
    }
}

impl Db {
    pub async fn open(t: Target<'_>) -> Result<Self> {
        match t {
            Target::Local(path) => {
                let db = libsql::Builder::new_local(path).build().await?;
                let c = db.connect()?;
                // journal_mode returns a row, so it is queried rather than executed.
                if path != ":memory:" {
                    let _ = c.query("PRAGMA journal_mode=WAL", ()).await?;
                }
                c.execute_batch("PRAGMA synchronous=NORMAL; PRAGMA foreign_keys=ON; PRAGMA cache_size=-4096;").await?;
                c.busy_timeout(Duration::from_secs(5))?;
                Ok(Db::Local(Mutex::new(c)))
            }
            Target::Remote { url, token } => Ok(Db::Remote(libsql::Builder::new_remote(url, token).build().await?)),
        }
    }

    pub async fn conn(&self) -> Result<Conn<'_>> {
        Ok(match self {
            Db::Local(m) => Conn::Shared(m.lock().await),
            Db::Remote(d) => {
                let c = d.connect()?;
                // Per connection, like SQLite: account deletion relies on ON DELETE CASCADE.
                c.execute("PRAGMA foreign_keys=ON", ()).await?;
                Conn::Own(c)
            }
        })
    }

    pub fn is_remote(&self) -> bool {
        matches!(self, Db::Remote(_))
    }
}

/// Row helpers on a connection or transaction (a Transaction derefs to Connection).
#[allow(async_fn_in_trait)]
pub trait Q {
    async fn query_row<T>(&self, sql: &str, p: impl IntoParams, f: impl FnOnce(&Row) -> libsql::Result<T>)
    -> Result<T>;
    async fn query_opt<T>(
        &self,
        sql: &str,
        p: impl IntoParams,
        f: impl FnOnce(&Row) -> libsql::Result<T>,
    ) -> Result<Option<T>>;
    async fn list<T>(&self, sql: &str, p: impl IntoParams, f: impl FnMut(&Row) -> libsql::Result<T>) -> Result<Vec<T>>;
    async fn exec(&self, sql: &str, p: impl IntoParams) -> Result<u64>;
}

impl Q for Connection {
    async fn query_row<T>(
        &self,
        sql: &str,
        p: impl IntoParams,
        f: impl FnOnce(&Row) -> libsql::Result<T>,
    ) -> Result<T> {
        self.query_opt(sql, p, f).await?.ok_or(Error::NotFound)
    }
    async fn query_opt<T>(
        &self,
        sql: &str,
        p: impl IntoParams,
        f: impl FnOnce(&Row) -> libsql::Result<T>,
    ) -> Result<Option<T>> {
        let mut rows = self.query(sql, p).await?;
        match rows.next().await? {
            Some(r) => Ok(Some(f(&r)?)),
            None => Ok(None),
        }
    }
    async fn list<T>(
        &self,
        sql: &str,
        p: impl IntoParams,
        mut f: impl FnMut(&Row) -> libsql::Result<T>,
    ) -> Result<Vec<T>> {
        let mut rows = self.query(sql, p).await?;
        let mut out = vec![];
        while let Some(r) = rows.next().await? {
            out.push(f(&r)?);
        }
        Ok(out)
    }
    async fn exec(&self, sql: &str, p: impl IntoParams) -> Result<u64> {
        Ok(self.execute(sql, p).await?)
    }
}

/// Hamming distance between two 64-bit perceptual hashes. Computed here rather than in SQL: a remote libSQL client cannot
/// register custom SQL functions.
pub fn hamming(a: i64, b: i64) -> u32 {
    (a ^ b).count_ones()
}
