//! XP, achievements and challenges. All values are computed here from database state.
use crate::{error::{Error, Result}, now};
use rusqlite::{Connection, OptionalExtension, params};
use serde::Serialize;

const TIER_XP: [i64; 5] = [10, 25, 50, 100, 250];
/// Applies to catches only. Achievements are one-off and bounded by the catalogue, so they are paid in full.
pub const DAILY_XP_CAP: i64 = 1000;
pub const CLAIM_WINDOW: i64 = 3600;
/// Catches of one vehicle that earn XP per rolling day, first catch included. More still go in the garage.
pub const REPEAT_XP_PER_DAY: i64 = 3;
/// How often a user may change the region that sets their game tiers.
pub const REGION_CHANGE_SECS: i64 = 7 * 86400;
/// dHash distances treated as the same photo.
const DUP_OWN: i64 = 6;
const DUP_OTHERS: i64 = 3;
const DUP_OTHERS_WINDOW: i64 = 90 * 86400;

pub fn level(xp: i64) -> i64 { ((xp.max(0) as f64 / 50.0).sqrt()).floor() as i64 + 1 }

pub fn xp(c: &Connection, user: i64) -> Result<i64> {
    Ok(c.query_row("SELECT COALESCE(SUM(amount), 0) FROM xp_events WHERE user_id = ?1", [user], |r| r.get(0))?)
}

pub fn tier(c: &Connection, vehicle: &str, region: &str) -> Result<i64> {
    let q = "SELECT tier FROM rarity WHERE vehicle_id = ?1 AND region IN (?2, 'global') ORDER BY region = 'global' LIMIT 1";
    Ok(c.query_row(q, params![vehicle, region], |r| r.get(0)).optional()?.unwrap_or(1))
}

fn grant(c: &Connection, user: i64, amount: i64, reason: &str) -> Result<i64> {
    let a = if reason == "catch" {
        let today: i64 = c.query_row("SELECT COALESCE(SUM(amount), 0) FROM xp_events WHERE user_id = ?1 AND reason = 'catch' AND created_at > ?2", params![user, now() - 86400], |r| r.get(0))?;
        amount.min(DAILY_XP_CAP - today).max(0)
    } else { amount.max(0) };
    if a > 0 { c.execute("INSERT INTO xp_events (user_id, amount, reason, created_at) VALUES (?1, ?2, ?3, ?4)", params![user, a, reason, now()])?; }
    Ok(a)
}

/// The four lookup keys of a hash: band number in bits 16-17, the band's 16 bits below. Must equal the SQL in `claim` and lib.rs.
pub fn band_keys(h: i64) -> [i64; 4] { std::array::from_fn(|b| ((b as i64) << 16) | ((h as u64 >> (16 * b)) & 0xffff) as i64) }

/// Adds a newly claimed sighting's photos to the band index. ?1 sighting, ?2 its owner.
pub const INDEX_CLAIMED: &str = "INSERT INTO photo_bands (key, created_at, dhash, user_id, sighting_id)
    SELECT (b.i << 16) | ((h.dhash >> (16 * b.i)) & 65535), h.created_at, h.dhash, ?2, h.sighting_id
    FROM photo_hashes h, (SELECT 0 AS i UNION ALL SELECT 1 UNION ALL SELECT 2 UNION ALL SELECT 3) b WHERE h.sighting_id = ?1";

/// Is any photo of this sighting a near-copy of one already used in another claimed sighting?
/// Own photos: every claim ever, through the owner's index. Others' photos: last 90 days, through the band index.
fn is_duplicate(c: &Connection, user: i64, sighting: i64) -> Result<bool> {
    let own: bool = c.query_row(
        "SELECT EXISTS (SELECT 1 FROM photo_hashes n, sightings s JOIN photo_hashes o ON o.sighting_id = s.id
           WHERE n.sighting_id = ?1 AND s.user_id = ?2 AND s.claimed_at IS NOT NULL AND s.id <> ?1 AND hamming(n.dhash, o.dhash) <= ?3)",
        params![sighting, user, DUP_OWN], |r| r.get(0))?;
    if own { return Ok(true); }
    let hashes: Vec<i64> = c.prepare_cached("SELECT dhash FROM photo_hashes WHERE sighting_id = ?1")?.query_map([sighting], |r| r.get(0))?.collect::<rusqlite::Result<_>>()?;
    let mut q = c.prepare_cached("SELECT EXISTS (SELECT 1 FROM photo_bands WHERE key = ?1 AND created_at > ?2 AND user_id <> ?3 AND hamming(dhash, ?4) <= ?5)")?;
    for h in hashes {
        for k in band_keys(h) {
            if q.query_row(params![k, now() - DUP_OTHERS_WINDOW, user, h, DUP_OTHERS], |r| r.get(0))? { return Ok(true); }
        }
    }
    Ok(false)
}

#[derive(Serialize)]
pub struct Claim { pub xp_awarded: i64, pub first_catch: bool, pub tier: i64, pub new_achievements: Vec<String>, pub total_xp: i64, pub level: i64 }

/// Turn a pending sighting into a garage entry. The caller has established that `vehicle` is legitimate for it.
/// `top` is the model's first choice when the user picked from its predictions; None when a moderator decided.
pub fn claim(c: &Connection, user: i64, sighting: i64, vehicle: &str, variant: Option<&str>, top: Option<&str>) -> Result<Claim> {
    if is_duplicate(c, user, sighting)? { return Err(Error::Conflict("this photo has already been used")); }
    if let Some(v) = variant {
        let ok: bool = c.query_row("SELECT EXISTS (SELECT 1 FROM variants WHERE id = ?1 AND vehicle_id = ?2)", params![v, vehicle], |r| r.get(0))?;
        if !ok { return Err(Error::Bad("variant does not belong to this vehicle")); }
    }
    let first: bool = c.query_row("SELECT NOT EXISTS (SELECT 1 FROM sightings WHERE user_id = ?1 AND vehicle_id = ?2 AND claimed_at IS NOT NULL)", params![user, vehicle], |r| r.get(0))?;
    let recent: i64 = c.query_row("SELECT COUNT(*) FROM sightings WHERE user_id = ?1 AND vehicle_id = ?2 AND claimed_at > ?3", params![user, vehicle, now() - 86400], |r| r.get(0))?;
    let n = c.execute("UPDATE sightings SET vehicle_id = ?3, variant_id = ?4, claimed_at = ?5 WHERE id = ?1 AND user_id = ?2 AND claimed_at IS NULL", params![sighting, user, vehicle, variant, now()])?;
    if n == 0 { return Err(Error::Conflict("already claimed")); }
    c.execute(INDEX_CLAIMED, params![sighting, user])?;
    let region: String = c.query_row("SELECT region FROM sightings WHERE id = ?1", [sighting], |r| r.get(0))?;
    let tier = tier(c, vehicle, &region)?;
    // Picking an alternative over the model's first choice pays the lower of the two tiers, so choosing the rarest car
    // on offer earns nothing extra. The garage still records the user's choice.
    let paid = match top { Some(t) if t != vehicle => tier.min(self::tier(c, t, &region)?), _ => tier };
    let base = TIER_XP[(paid - 1) as usize];
    // Variants are self-declared and unverified, so they never change XP.
    let amount = if first { base } else if recent >= REPEAT_XP_PER_DAY { 0 } else { (base / 10).max(1) };
    let mut gained = grant(c, user, amount, "catch")?;
    let (bonus, new) = award(c, user, vehicle)?;
    gained += bonus;
    let total = xp(c, user)?;
    Ok(Claim { xp_awarded: gained, first_catch: first, tier, new_achievements: new, total_xp: total, level: level(total) })
}

/// Grant milestones and the sets `vehicle` belongs to, if now complete. Only those sets can have changed, so a claim
/// costs the size of two sets, not of the catalogue.
pub fn award(c: &Connection, user: i64, vehicle: &str) -> Result<(i64, Vec<String>)> {
    let (mut gained, mut new) = (0, vec![]);
    for (key, reward) in earned(c, user, vehicle)? {
        if c.execute("INSERT INTO user_achievements (user_id, key, earned_at) VALUES (?1, ?2, ?3) ON CONFLICT DO NOTHING", params![user, key, now()])? == 1 {
            gained += grant(c, user, reward, &key)?;
            new.push(key);
        }
    }
    Ok((gained, new))
}

#[derive(Serialize)]
pub struct Challenge { pub key: String, pub kind: &'static str, pub name: String, pub have: i64, pub total: i64 }

/// Manufacturer sets and generation sets, derived from the catalogue (only sets with at least two members).
pub fn challenges(c: &Connection, user: i64) -> Result<Vec<Challenge>> {
    let mut out = vec![];
    for (kind, expr) in [("make", "v.make"), ("generation", "v.make || ' ' || v.model")] {
        let q = format!("SELECT {expr} AS g, COUNT(DISTINCT v.id), COUNT(DISTINCT s.vehicle_id) FROM vehicles v
            LEFT JOIN sightings s ON s.vehicle_id = v.id AND s.user_id = ?1 AND s.claimed_at IS NOT NULL GROUP BY g HAVING COUNT(DISTINCT v.id) > 1 ORDER BY g");
        let mut st = c.prepare_cached(&q)?;
        for r in st.query_map([user], |r| Ok((r.get::<_, String>(0)?, r.get(1)?, r.get(2)?)))? {
            let (name, total, have) = r?;
            out.push(Challenge { key: format!("challenge:{kind}:{name}"), kind, name, have, total });
        }
    }
    Ok(out)
}

pub const MILESTONES: [(&str, i64, i64); 4] = [("first_catch", 1, 20), ("unique_5", 5, 50), ("unique_25", 25, 150), ("unique_100", 100, 400)];

fn earned(c: &Connection, user: i64, vehicle: &str) -> Result<Vec<(String, i64)>> {
    let unique: i64 = c.query_row("SELECT COUNT(DISTINCT vehicle_id) FROM sightings WHERE user_id = ?1 AND claimed_at IS NOT NULL", [user], |r| r.get(0))?;
    let mut v: Vec<(String, i64)> = MILESTONES.iter().filter(|m| unique >= m.1).map(|m| (m.0.into(), m.2)).collect();
    let (make, model): (String, String) = c.query_row("SELECT make, model FROM vehicles WHERE id = ?1", [vehicle], |r| Ok((r.get(0)?, r.get(1)?)))?;
    let mut q = c.prepare_cached("SELECT COUNT(*), (SELECT COUNT(DISTINCT s.vehicle_id) FROM sightings s JOIN vehicles w ON w.id = s.vehicle_id
        WHERE s.user_id = ?1 AND s.claimed_at IS NOT NULL AND w.make = ?2 AND (?3 IS NULL OR w.model = ?3))
        FROM vehicles WHERE make = ?2 AND (?3 IS NULL OR model = ?3)")?;
    for (kind, name, m) in [("make", make.clone(), None), ("generation", format!("{make} {model}"), Some(&model))] {
        let (total, have): (i64, i64) = q.query_row(params![user, make, m], |r| Ok((r.get(0)?, r.get(1)?)))?;
        // Same rule as `challenges`: a set needs at least two members.
        if total > 1 && have == total { v.push((format!("challenge:{kind}:{name}"), 25 * total)); }
    }
    Ok(v)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn levels() { assert_eq!([0, 49, 50, 200, 5000].map(super::level), [1, 1, 2, 3, 11]); }

    fn rng(mut r: u64) -> impl FnMut() -> u64 { move || { r ^= r << 13; r ^= r >> 7; r ^= r << 17; r } }

    /// The band index must find exactly what a full scan finds, for every distance up to the threshold and beyond it.
    #[test]
    fn band_lookup_equals_full_scan() {
        let c = crate::open_db(std::path::Path::new(":memory:")).unwrap();
        let mut r = rng(0x9E37_79B9_7F4A_7C15);
        let stored: Vec<i64> = (0..3000).map(|_| r() as i64).chain([0, -1, i64::MIN, i64::MAX]).collect();
        c.execute("INSERT INTO users (id, username, password_hash, created_at) VALUES (1, 'a', 'x', 0)", []).unwrap();
        for (i, h) in stored.iter().enumerate() {
            c.execute("INSERT INTO sightings (id, user_id, region, created_at, predictions, known, claimed_at) VALUES (?1, 1, 'gcc', 0, '[]', 1, 0)", [i as i64 + 1]).unwrap();
            c.execute("INSERT INTO photo_hashes (sighting_id, dhash, created_at) VALUES (?1, ?2, ?3)", rusqlite::params![i as i64 + 1, h, now()]).unwrap();
        }
        // The same SQL as `claim`, then compare with the Rust keys.
        c.execute("INSERT INTO photo_bands (key, created_at, dhash, user_id, sighting_id) SELECT (b.i << 16) | ((h.dhash >> (16 * b.i)) & 65535), h.created_at, h.dhash, 1, h.sighting_id
            FROM photo_hashes h, (SELECT 0 AS i UNION ALL SELECT 1 UNION ALL SELECT 2 UNION ALL SELECT 3) b", []).unwrap();
        for h in &stored {
            let sql: Vec<i64> = c.prepare("SELECT key FROM photo_bands WHERE dhash = ?1 ORDER BY key").unwrap().query_map([h], |r| r.get(0)).unwrap().map(|x| x.unwrap()).collect();
            let mut rust = band_keys(*h).to_vec(); rust.sort();
            assert_eq!(&sql[..4], &rust[..], "{h:x}");
        }
        let banded = |q: i64| band_keys(q).iter().any(|k| c.query_row("SELECT EXISTS (SELECT 1 FROM photo_bands WHERE key = ?1 AND hamming(dhash, ?2) <= ?3)", rusqlite::params![k, q, DUP_OTHERS], |r| r.get::<_, bool>(0)).unwrap());
        for i in 0..4000 {
            let mut q = stored[r() as usize % stored.len()];
            for _ in 0..i % 7 { q ^= 1 << (r() % 64); }
            if i % 5 == 0 { q = r() as i64; }
            let scan = stored.iter().any(|s| (s ^ q).count_ones() as i64 <= DUP_OTHERS);
            assert_eq!(banded(q), scan, "{q:x}");
        }
    }

    /// The check as it was before the band index (commit 916b4d8): one scan over every hash.
    fn original_is_duplicate(c: &Connection, user: i64, sighting: i64) -> bool {
        c.query_row(
            "SELECT EXISTS (SELECT 1 FROM photo_hashes n JOIN sightings s ON s.claimed_at IS NOT NULL AND s.id <> ?1
               JOIN photo_hashes o ON o.sighting_id = s.id
               WHERE n.sighting_id = ?1 AND ((s.user_id = ?2 AND hamming(n.dhash, o.dhash) <= ?3)
                 OR (s.user_id <> ?2 AND o.created_at > ?4 AND hamming(n.dhash, o.dhash) <= ?5)))",
            params![sighting, user, DUP_OWN, now() - DUP_OTHERS_WINDOW, DUP_OTHERS], |r| r.get(0)).unwrap()
    }

    /// Differential test: the indexed check and the original agree on random and adversarial databases.
    /// Adversarial: hashes that share hot band values (0, all ones, one fixed band), distances exactly at and just past
    /// both thresholds, photos either side of the 90-day window, unclaimed sightings that must be ignored, sightings with
    /// up to four photos, and the extreme i64 values whose sign bit SQLite's shift must not smear into a band.
    #[test]
    fn indexed_check_matches_the_original() {
        let mut r = rng(0xD1B5_4A32_D192_ED03);
        let flip = |h: i64, n: u64, r: &mut dyn FnMut() -> u64| { let mut h = h; let mut done = 0u64; while (done.count_ones() as u64) < n { done |= 1 << (r() % 64); } h ^= done as i64; h };
        let (mut agree, mut dup) = (0, 0);
        for round in 0..12 {
            let c = crate::open_db(std::path::Path::new(":memory:")).unwrap();
            for u in 1..=4 { c.execute("INSERT INTO users (id, username, password_hash, created_at) VALUES (?1, 'u' || ?1, 'x', 0)", [u]).unwrap(); }
            let t = now();
            let mut pool: Vec<i64> = vec![0, -1, i64::MIN, i64::MAX, 0x0000_FFFF_0000_FFFF, 0x1234];
            let mut sid = 0i64;
            for _ in 0..150 {
                sid += 1;
                let user = 1 + (r() % 4) as i64;
                let claimed = r() % 5 != 0;
                let old = r() % 4 == 0; // outside the others' window, still inside the owner's
                let at = if old { t - DUP_OTHERS_WINDOW - 100 } else { t - (r() % 1000) as i64 };
                c.execute("INSERT INTO sightings (id, user_id, region, created_at, predictions, known, claimed_at) VALUES (?1, ?2, 'gcc', ?3, '[]', 1, ?4)",
                    params![sid, user, at, claimed.then_some(at)]).unwrap();
                for _ in 0..1 + r() % 4 {
                    let h = match r() % 6 { 0 => r() as i64, 1 => (r() as i64) & !0xFFFF, 2 => (r() as i64) | 0xFFFF_0000_0000_0000u64 as i64, _ => pool[r() as usize % pool.len()] ^ (r() as i64 & 0xFF) };
                    pool.push(h);
                    c.execute("INSERT INTO photo_hashes VALUES (?1, ?2, ?3)", params![sid, h, at]).unwrap();
                }
                if claimed { c.execute(INDEX_CLAIMED, params![sid, user]).unwrap(); }
            }
            for q in 0..300 {
                sid += 1;
                let user = 1 + (r() % 4) as i64;
                c.execute("INSERT INTO sightings (id, user_id, region, created_at, predictions, known) VALUES (?1, ?2, 'gcc', ?3, '[]', 1)", params![sid, user, t]).unwrap();
                for _ in 0..1 + r() % 4 {
                    let base = pool[r() as usize % pool.len()];
                    // Distances 0..=8, weighted to the thresholds 3/4 and 6/7.
                    let d = [0, 1, 2, 3, 3, 4, 4, 5, 6, 6, 7, 7, 8][(r() % 13) as usize];
                    let h = if q % 10 == 0 { r() as i64 } else { flip(base, d, &mut r) };
                    c.execute("INSERT INTO photo_hashes VALUES (?1, ?2, ?3)", params![sid, h, t]).unwrap();
                }
                let (a, b) = (is_duplicate(&c, user, sid).unwrap(), original_is_duplicate(&c, user, sid));
                assert_eq!(a, b, "round {round}, query {q}: indexed {a}, original {b}");
                agree += 1; dup += a as i32;
            }
        }
        // Both outcomes must be well represented, or the comparison proves little.
        assert!(dup > 600 && dup < agree - 600, "{dup} duplicates of {agree}");
    }
}
