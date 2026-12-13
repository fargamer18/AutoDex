//! Fixed-memory token buckets. Single process, so no external store is needed.
use std::{collections::HashMap, sync::Mutex, time::{Duration, Instant}};

const MAX_KEYS: usize = 50_000;

struct Bucket { tokens: f64, at: Instant, burst: f64, per_secs: f64 }

impl Bucket {
    fn level(&self, now: Instant) -> f64 { (self.tokens + now.duration_since(self.at).as_secs_f64() * self.burst / self.per_secs).min(self.burst) }
}

#[derive(Default)]
struct State { m: HashMap<String, Bucket>, swept: Option<Instant> }

#[derive(Default)]
pub struct Limiter(Mutex<State>);

impl Limiter {
    /// Allow `burst` requests at once, refilling over `per_secs`.
    pub fn allow(&self, key: String, burst: f64, per_secs: f64) -> bool { self.allow_at(key, burst, per_secs, Instant::now()) }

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
            if s.m.len() >= MAX_KEYS { return false; }
        }
        let b = s.m.entry(key).or_insert(Bucket { tokens: burst, at: now, burst, per_secs });
        b.tokens = b.level(now);
        b.at = now;
        if b.tokens < 1.0 { return false; }
        b.tokens -= 1.0;
        true
    }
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
        for i in 0..MAX_KEYS - 1 { assert!(l.allow_at(format!("flood{i}"), 2.0, 1.0, t0)); }
        assert!(l.allow_at("victim".into(), 1.0, 3600.0, t0));
        assert!(!l.allow_at("new".into(), 2.0, 1.0, t0), "full and nothing has refilled yet");
        let t1 = t0 + Duration::from_secs(2);
        assert!(l.allow_at("new".into(), 2.0, 1.0, t1), "refilled flood buckets were dropped");
        assert!(!l.allow_at("victim".into(), 1.0, 3600.0, t1), "an exhausted bucket survives the sweep");
    }

    #[test]
    fn sweeps_are_rate_limited() {
        let (l, t0) = (Limiter::default(), Instant::now());
        for i in 0..MAX_KEYS { assert!(l.allow_at(format!("k{i}"), 1.0, 3600.0, t0)); }
        assert!(!l.allow_at("x".into(), 1.0, 1.0, t0));
        assert!(l.0.lock().unwrap().swept == Some(t0));
        assert!(!l.allow_at("y".into(), 1.0, 1.0, t0 + Duration::from_millis(10)));
        assert!(l.0.lock().unwrap().swept == Some(t0), "no second sweep within a second");
    }
}
