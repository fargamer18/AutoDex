//! Token buckets. In one process (standalone server) they live in fixed memory. A serverless deployment runs several
//! instances, so the limits that protect accounts and resources are kept in the database instead (`check`).
use std::{
    collections::HashMap,
    sync::Mutex,
    time::{Duration, Instant},
};

const MAX_KEYS: usize = 50_000;

struct Bucket {
    tokens: f64,
    at: Instant,
    burst: f64,
    per_secs: f64,
}

impl Bucket {
    fn level(&self, now: Instant) -> f64 {
        (self.tokens + now.duration_since(self.at).as_secs_f64() * self.burst / self.per_secs).min(self.burst)
    }
}

#[derive(Default)]
struct State {
    m: HashMap<String, Bucket>,
    swept: Option<Instant>,
}

#[derive(Default)]
pub struct Limiter(Mutex<State>);

impl Limiter {
    /// Allow `burst` requests at once, refilling over `per_secs`.
    pub fn allow(&self, key: String, burst: f64, per_secs: f64) -> bool {
        self.allow_at(key, burst, per_secs, Instant::now())
    }

    fn allow_at(&self, key: String, burst: f64, per_secs: f64, now: Instant) -> bool {
        let mut s = self.0.lock().unwrap_or_else(|p| p.into_inner());
        if s.m.len() >= MAX_KEYS && !s.m.contains_key(&key) {
            // A bucket that has refilled is the same as no bucket, so dropping it loses nothing. Before, a full table
            // refused every new key for an hour: one IPv6 /48 could fill it and lock new clients out.
            // At most one sweep a second, so a flood of new keys cannot make every request scan the table.
            if s.swept.is_none_or(|t| now.duration_since(t) >= Duration::from_secs(1)) {
                s.m.retain(|_, b| b.level(now) < b.burst);
                s.swept = Some(now);
            }
            if s.m.len() >= MAX_KEYS {
                return false;
            }
        }
        let b = s.m.entry(key).or_insert(Bucket { tokens: burst, at: now, burst, per_secs });
        b.tokens = b.level(now);
        b.at = now;
        if b.tokens < 1.0 {
            return false;
        }
        b.tokens -= 1.0;
        true
    }
}

/// Database token bucket, shared by every instance. One atomic statement: the row is updated only if a token is left,
/// so two instances cannot both spend the last one. Keys hold addresses and usernames, so only a keyed hash is stored,
/// and a row is deleted once its bucket has refilled (it then means the same as no row).
pub const SHARED_BUCKET: &str =
    "INSERT INTO rate_limits (key, tokens, at, full_at) VALUES (?1, ?2 - 1, ?3, ?3 + ?4 / ?2)
    ON CONFLICT (key) DO UPDATE SET tokens = min(?2, tokens + (?3 - at) * ?2 / ?4) - 1, at = ?3,
      full_at = ?3 + (?2 - (min(?2, tokens + (?3 - at) * ?2 / ?4) - 1)) * ?4 / ?2
    WHERE min(?2, tokens + (?3 - at) * ?2 / ?4) >= 1";

/// Allow `burst` requests at once, refilling over `per_secs`: in the database when the app is configured with a limit
/// secret (serverless), otherwise in this process.
pub async fn check(app: &crate::App, key: String, burst: f64, per_secs: f64) -> crate::error::Result<()> {
    use crate::db::{Q, params};
    use std::sync::atomic::{AtomicU32, Ordering};
    static CALLS: AtomicU32 = AtomicU32::new(0);
    let Some(secret) = &app.cfg.limit_secret else {
        return if app.limits.allow(key, burst, per_secs) { Ok(()) } else { Err(crate::error::Error::TooMany) };
    };
    let h = <sha2::Sha256 as sha2::Digest>::digest([secret.as_slice(), key.as_bytes()].concat()).to_vec();
    let now = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map_or(0.0, |d| d.as_secs_f64());
    let sweep = CALLS.fetch_add(1, Ordering::Relaxed).is_multiple_of(50);
    let ok = crate::tx(app, async move |c| {
        if sweep {
            c.exec("DELETE FROM rate_limits WHERE full_at < ?1", [now]).await?;
        }
        Ok(c.exec(SHARED_BUCKET, params![h, burst, now, per_secs]).await? == 1)
    })
    .await?;
    if ok { Ok(()) } else { Err(crate::error::Error::TooMany) }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn burst_then_block() {
        let l = Limiter::default();
        assert!((0..3).all(|_| l.allow("a".into(), 3.0, 1e6)));
        assert!(!l.allow("a".into(), 3.0, 1e6));
        assert!(l.allow("b".into(), 3.0, 1e6));
    }

    #[test]
    fn a_full_table_frees_refilled_buckets_but_keeps_live_ones() {
        let (l, t0) = (Limiter::default(), Instant::now());
        // A flood of one-off keys that refill in a second, plus one client that is really being limited.
        for i in 0..MAX_KEYS - 1 {
            assert!(l.allow_at(format!("flood{i}"), 2.0, 1.0, t0));
        }
        assert!(l.allow_at("victim".into(), 1.0, 3600.0, t0));
        assert!(!l.allow_at("new".into(), 2.0, 1.0, t0), "full and nothing has refilled yet");
        let t1 = t0 + Duration::from_secs(2);
        assert!(l.allow_at("new".into(), 2.0, 1.0, t1), "refilled flood buckets were dropped");
        assert!(!l.allow_at("victim".into(), 1.0, 3600.0, t1), "an exhausted bucket survives the sweep");
    }

    #[test]
    fn sweeps_are_rate_limited() {
        let (l, t0) = (Limiter::default(), Instant::now());
        for i in 0..MAX_KEYS {
            assert!(l.allow_at(format!("k{i}"), 1.0, 3600.0, t0));
        }
        assert!(!l.allow_at("x".into(), 1.0, 1.0, t0));
        assert!(l.0.lock().unwrap().swept == Some(t0));
        assert!(!l.allow_at("y".into(), 1.0, 1.0, t0 + Duration::from_millis(10)));
        assert!(l.0.lock().unwrap().swept == Some(t0), "no second sweep within a second");
    }
}
