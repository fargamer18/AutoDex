//! XP, achievements and challenges. All values are computed here from database state.
use crate::db::{Connection, Q, hamming, params};
use crate::{
    error::{Error, Result},
    now,
};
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

pub fn level(xp: i64) -> i64 {
    ((xp.max(0) as f64 / 50.0).sqrt()).floor() as i64 + 1
}

pub async fn xp(c: &Connection, user: i64) -> Result<i64> {
    c.query_row("SELECT COALESCE(SUM(amount), 0) FROM xp_events WHERE user_id = ?1", [user], |r| r.get(0)).await
}

pub async fn tier(c: &Connection, vehicle: &str, region: &str) -> Result<i64> {
    let q =
        "SELECT tier FROM rarity WHERE vehicle_id = ?1 AND region IN (?2, 'global') ORDER BY region = 'global' LIMIT 1";
    Ok(c.query_opt(q, params![vehicle, region], |r| r.get(0)).await?.unwrap_or(1))
}

async fn grant(c: &Connection, user: i64, amount: i64, reason: &str) -> Result<i64> {
    let a = if reason == "catch" {
        let today: i64 = c.query_row("SELECT COALESCE(SUM(amount), 0) FROM xp_events WHERE user_id = ?1 AND reason = 'catch' AND created_at > ?2", params![user, now() - 86400], |r| r.get(0)).await?;
        amount.min(DAILY_XP_CAP - today).max(0)
    } else {
        amount.max(0)
    };
    if a > 0 {
        c.exec(
            "INSERT INTO xp_events (user_id, amount, reason, created_at) VALUES (?1, ?2, ?3, ?4)",
            params![user, a, reason, now()],
        )
        .await?;
    }
    Ok(a)
}

/// The four lookup keys of a hash: band number in bits 16-17, the band's 16 bits below. Must equal the SQL in `claim` and lib.rs.
pub fn band_keys(h: i64) -> [i64; 4] {
    std::array::from_fn(|b| ((b as i64) << 16) | ((h as u64 >> (16 * b)) & 0xffff) as i64)
}

/// Adds a newly claimed sighting's photos to the band index. ?1 sighting, ?2 its owner.
pub const INDEX_CLAIMED: &str = "INSERT INTO photo_bands (key, created_at, dhash, user_id, sighting_id)
    SELECT (b.i << 16) | ((h.dhash >> (16 * b.i)) & 65535), h.created_at, h.dhash, ?2, h.sighting_id
    FROM photo_hashes h, (SELECT 0 AS i UNION ALL SELECT 1 UNION ALL SELECT 2 UNION ALL SELECT 3) b WHERE h.sighting_id = ?1";

/// Is any photo of this sighting a near-copy of one already used in another claimed sighting?
/// Own photos: every claim ever, through the owner's claimed sightings. Others' photos: last 90 days, through the band
/// index: two hashes at most 3 bits apart share a 16-bit band, so only rows with one of the 4 keys can match.
/// Distances are computed in Rust (`db::hamming`), so the check also runs on a remote libSQL database.
async fn is_duplicate(c: &Connection, user: i64, sighting: i64) -> Result<bool> {
    let hashes: Vec<i64> =
        c.list("SELECT dhash FROM photo_hashes WHERE sighting_id = ?1", [sighting], |r| r.get(0)).await?;
    let own: Vec<i64> = c
        .list(
            "SELECT o.dhash FROM sightings s JOIN photo_hashes o ON o.sighting_id = s.id
        WHERE s.user_id = ?1 AND s.claimed_at IS NOT NULL AND s.id <> ?2",
            [user, sighting],
            |r| r.get(0),
        )
        .await?;
    if hashes.iter().any(|h| own.iter().any(|o| hamming(*h, *o) as i64 <= DUP_OWN)) {
        return Ok(true);
    }
    for h in hashes {
        for k in band_keys(h) {
            let near: Vec<i64> = c
                .list(
                    "SELECT dhash FROM photo_bands WHERE key = ?1 AND created_at > ?2 AND user_id <> ?3",
                    params![k, now() - DUP_OTHERS_WINDOW, user],
                    |r| r.get(0),
                )
                .await?;
            if near.iter().any(|o| hamming(h, *o) as i64 <= DUP_OTHERS) {
                return Ok(true);
            }
        }
    }
    Ok(false)
}

#[derive(Serialize)]
pub struct Claim {
    pub xp_awarded: i64,
    pub first_catch: bool,
    pub tier: i64,
    pub new_achievements: Vec<String>,
    pub total_xp: i64,
    pub level: i64,
    pub development: bool,
}

/// Turn a pending sighting into a garage entry. The caller has established that `vehicle` is legitimate for it.
/// `top` is the model's first choice when the user picked from its predictions; None when a moderator decided.
/// `development`: the server runs the development model, whose answers mean nothing. Every check still applies (ownership,
/// duplicates, one claim per sighting), but the claim pays no XP and earns no achievements.
pub async fn claim(
    c: &Connection,
    user: i64,
    sighting: i64,
    vehicle: &str,
    variant: Option<&str>,
    top: Option<&str>,
    development: bool,
) -> Result<Claim> {
    if is_duplicate(c, user, sighting).await? {
        return Err(Error::Conflict("this photo has already been used"));
    }
    if let Some(v) = variant {
        let ok: bool = c
            .query_row(
                "SELECT EXISTS (SELECT 1 FROM variants WHERE id = ?1 AND vehicle_id = ?2)",
                params![v, vehicle],
                |r| r.get(0),
            )
            .await?;
        if !ok {
            return Err(Error::Bad("variant does not belong to this vehicle"));
        }
    }
    let first: bool = c.query_row("SELECT NOT EXISTS (SELECT 1 FROM sightings WHERE user_id = ?1 AND vehicle_id = ?2 AND claimed_at IS NOT NULL)", params![user, vehicle], |r| r.get(0)).await?;
    let recent: i64 = c
        .query_row(
            "SELECT COUNT(*) FROM sightings WHERE user_id = ?1 AND vehicle_id = ?2 AND claimed_at > ?3",
            params![user, vehicle, now() - 86400],
            |r| r.get(0),
        )
        .await?;
    let n = c.exec("UPDATE sightings SET vehicle_id = ?3, variant_id = ?4, claimed_at = ?5 WHERE id = ?1 AND user_id = ?2 AND claimed_at IS NULL", params![sighting, user, vehicle, variant, now()]).await?;
    if n == 0 {
        return Err(Error::Conflict("already claimed"));
    }
    c.exec(INDEX_CLAIMED, params![sighting, user]).await?;
    let region: String = c.query_row("SELECT region FROM sightings WHERE id = ?1", [sighting], |r| r.get(0)).await?;
    let tier = tier(c, vehicle, &region).await?;
    // Picking an alternative over the model's first choice pays the lower of the two tiers, so choosing the rarest car
    // on offer earns nothing extra. The garage still records the user's choice.
    let paid = match top {
        Some(t) if t != vehicle => tier.min(self::tier(c, t, &region).await?),
        _ => tier,
    };
    let base = TIER_XP[(paid - 1) as usize];
    // Variants are self-declared and unverified, so they never change XP.
    let amount = if development {
        0
    } else if first {
        base
    } else if recent >= REPEAT_XP_PER_DAY {
        0
    } else {
        (base / 10).max(1)
    };
    let mut gained = grant(c, user, amount, "catch").await?;
    let (bonus, new) = if development { (0, vec![]) } else { award(c, user, vehicle).await? };
    gained += bonus;
    let total = xp(c, user).await?;
    Ok(Claim {
        xp_awarded: gained,
        first_catch: first,
        tier,
        new_achievements: new,
        total_xp: total,
        level: level(total),
        development,
    })
}

/// Grant milestones and the sets `vehicle` belongs to, if now complete. Only those sets can have changed, so a claim
/// costs the size of two sets, not of the catalogue.
pub async fn award(c: &Connection, user: i64, vehicle: &str) -> Result<(i64, Vec<String>)> {
    let (mut gained, mut new) = (0, vec![]);
    for (key, reward) in earned(c, user, vehicle).await? {
        if c.exec(
            "INSERT INTO user_achievements (user_id, key, earned_at) VALUES (?1, ?2, ?3) ON CONFLICT DO NOTHING",
            params![user, key.as_str(), now()],
        )
        .await?
            == 1
        {
            gained += grant(c, user, reward, &key).await?;
            new.push(key);
        }
    }
    Ok((gained, new))
}

#[derive(Serialize)]
pub struct Challenge {
    pub key: String,
    pub kind: &'static str,
    pub name: String,
    pub have: i64,
    pub total: i64,
}

/// Manufacturer sets and generation sets, derived from the catalogue (only sets with at least two members, retired
/// vehicles left out). Without `make`: the sets this user has started, found from their own catches, so the cost follows
/// their garage and not the catalogue. With `make`: every set of that manufacturer, started or not.
pub async fn challenges(c: &Connection, user: i64, make: Option<&str>) -> Result<Vec<Challenge>> {
    let mut out = vec![];
    for (kind, expr, cols, on) in [
        ("make", "v.make", "make", ""),
        ("generation", "v.make || ' ' || v.model", "make, model", " AND v.model = g.model"),
    ] {
        // `groups` is small (the user's started sets, or one make), and vehicles are reached through the (make, model) index.
        let q = format!("WITH mine AS (SELECT DISTINCT vehicle_id FROM sightings WHERE user_id = ?1 AND claimed_at IS NOT NULL),
            groups AS (SELECT DISTINCT {cols} FROM (SELECT v.make, v.model FROM mine JOIN vehicles v ON v.id = mine.vehicle_id WHERE ?2 IS NULL
                                                   UNION SELECT make, model FROM vehicles WHERE make = ?2))
            SELECT {expr} AS g, COUNT(*), COUNT(mine.vehicle_id) FROM groups g JOIN vehicles v ON v.make = g.make{on}
            LEFT JOIN mine ON mine.vehicle_id = v.id WHERE v.retired_at IS NULL GROUP BY 1 HAVING COUNT(*) > 1 ORDER BY 1");
        for (name, total, have) in
            c.list(&q, params![user, make], |r| Ok((r.get::<String>(0)?, r.get(1)?, r.get(2)?))).await?
        {
            out.push(Challenge { key: format!("challenge:{kind}:{name}"), kind, name, have, total });
        }
    }
    Ok(out)
}

pub const MILESTONES: [(&str, i64, i64); 4] =
    [("first_catch", 1, 20), ("unique_5", 5, 50), ("unique_25", 25, 150), ("unique_100", 100, 400)];

async fn earned(c: &Connection, user: i64, vehicle: &str) -> Result<Vec<(String, i64)>> {
    let unique: i64 = c
        .query_row(
            "SELECT COUNT(DISTINCT vehicle_id) FROM sightings WHERE user_id = ?1 AND claimed_at IS NOT NULL",
            [user],
            |r| r.get(0),
        )
        .await?;
    let mut v: Vec<(String, i64)> = MILESTONES.iter().filter(|m| unique >= m.1).map(|m| (m.0.into(), m.2)).collect();
    let (make, model): (String, String) = c
        .query_row("SELECT make, model FROM vehicles WHERE id = ?1", [vehicle], |r| Ok((r.get(0)?, r.get(1)?)))
        .await?;
    let q = "SELECT COUNT(*), (SELECT COUNT(DISTINCT s.vehicle_id) FROM sightings s JOIN vehicles w ON w.id = s.vehicle_id
        WHERE s.user_id = ?1 AND s.claimed_at IS NOT NULL AND w.make = ?2 AND (?3 IS NULL OR w.model = ?3) AND w.retired_at IS NULL)
        FROM vehicles WHERE make = ?2 AND (?3 IS NULL OR model = ?3) AND retired_at IS NULL";
    for (kind, name, m) in
        [("make", make.clone(), None), ("generation", format!("{make} {model}"), Some(model.clone()))]
    {
        let (total, have): (i64, i64) =
            c.query_row(q, params![user, make.as_str(), m], |r| Ok((r.get(0)?, r.get(1)?))).await?;
        // Same rule as `challenges`: a set needs at least two members.
        if total > 1 && have == total {
            v.push((format!("challenge:{kind}:{name}"), 25 * total));
        }
    }
    Ok(v)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn levels() {
        assert_eq!([0, 49, 50, 200, 5000].map(super::level), [1, 1, 2, 3, 11]);
    }

    fn rng(mut r: u64) -> impl FnMut() -> u64 {
        move || {
            r ^= r << 13;
            r ^= r >> 7;
            r ^= r << 17;
            r
        }
    }

    async fn mem() -> crate::db::Db {
        crate::open_db(crate::db::Target::Local(":memory:")).await.unwrap()
    }

    /// The band index must find exactly what a full scan finds, for every distance up to the threshold and beyond it.
    #[tokio::test]
    async fn band_lookup_equals_full_scan() {
        let db = mem().await;
        let c = db.conn().await.unwrap();
        let mut r = rng(0x9E37_79B9_7F4A_7C15);
        let stored: Vec<i64> = (0..3000).map(|_| r() as i64).chain([0, -1, i64::MIN, i64::MAX]).collect();
        c.execute("INSERT INTO users (id, username, password_hash, created_at) VALUES (1, 'a', 'x', 0)", ())
            .await
            .unwrap();
        let t = c.transaction().await.unwrap();
        for (i, h) in stored.iter().enumerate() {
            t.execute("INSERT INTO sightings (id, user_id, region, created_at, predictions, known, claimed_at) VALUES (?1, 1, 'gcc', 0, '[]', 1, 0)", [i as i64 + 1]).await.unwrap();
            t.execute(
                "INSERT INTO photo_hashes (sighting_id, dhash, created_at) VALUES (?1, ?2, ?3)",
                params![i as i64 + 1, *h, now()],
            )
            .await
            .unwrap();
        }
        t.commit().await.unwrap();
        // The same SQL as `claim`, then compare with the Rust keys.
        c.execute("INSERT INTO photo_bands (key, created_at, dhash, user_id, sighting_id) SELECT (b.i << 16) | ((h.dhash >> (16 * b.i)) & 65535), h.created_at, h.dhash, 1, h.sighting_id
            FROM photo_hashes h, (SELECT 0 AS i UNION ALL SELECT 1 UNION ALL SELECT 2 UNION ALL SELECT 3) b", ()).await.unwrap();
        for h in &stored {
            let sql: Vec<i64> =
                c.list("SELECT key FROM photo_bands WHERE dhash = ?1 ORDER BY key", [*h], |r| r.get(0)).await.unwrap();
            let mut rust = band_keys(*h).to_vec();
            rust.sort();
            assert_eq!(&sql[..4], &rust[..], "{h:x}");
        }
        for i in 0..4000 {
            let mut q = stored[r() as usize % stored.len()];
            for _ in 0..i % 7 {
                q ^= 1 << (r() % 64);
            }
            if i % 5 == 0 {
                q = r() as i64;
            }
            let mut banded = false;
            for k in band_keys(q) {
                let near: Vec<i64> =
                    c.list("SELECT dhash FROM photo_bands WHERE key = ?1", [k], |r| r.get(0)).await.unwrap();
                banded |= near.iter().any(|s| hamming(*s, q) as i64 <= DUP_OTHERS);
            }
            let scan = stored.iter().any(|s| (s ^ q).count_ones() as i64 <= DUP_OTHERS);
            assert_eq!(banded, scan, "{q:x}");
        }
    }

    /// The check as it was before the band index (commit 916b4d8): every pair of hashes, here compared in Rust.
    async fn original_is_duplicate(c: &Connection, user: i64, sighting: i64) -> bool {
        let pairs: Vec<(i64, i64, i64, i64)> = c.list("SELECT n.dhash, o.dhash, s.user_id, o.created_at FROM photo_hashes n
            JOIN sightings s ON s.claimed_at IS NOT NULL AND s.id <> ?1 JOIN photo_hashes o ON o.sighting_id = s.id WHERE n.sighting_id = ?1",
            [sighting], |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?, r.get(3)?))).await.unwrap();
        pairs.iter().any(|&(n, o, u, at)| {
            let d = hamming(n, o) as i64;
            if u == user { d <= DUP_OWN } else { at > now() - DUP_OTHERS_WINDOW && d <= DUP_OTHERS }
        })
    }

    /// Differential test: the indexed check and the original agree on random and adversarial databases.
    /// Adversarial: hashes that share hot band values (0, all ones, one fixed band), distances exactly at and just past
    /// both thresholds, photos either side of the 90-day window, unclaimed sightings that must be ignored, sightings with
    /// up to four photos, and the extreme i64 values whose sign bit SQLite's shift must not smear into a band.
    #[tokio::test]
    async fn indexed_check_matches_the_original() {
        let mut r = rng(0xD1B5_4A32_D192_ED03);
        let flip = |h: i64, n: u64, r: &mut dyn FnMut() -> u64| {
            let mut h = h;
            let mut done = 0u64;
            while (done.count_ones() as u64) < n {
                done |= 1 << (r() % 64);
            }
            h ^= done as i64;
            h
        };
        let (mut agree, mut dup) = (0, 0);
        for round in 0..12 {
            let db = mem().await;
            let c = db.conn().await.unwrap();
            for u in 1..=4 {
                c.execute(
                    "INSERT INTO users (id, username, password_hash, created_at) VALUES (?1, 'u' || ?1, 'x', 0)",
                    [u],
                )
                .await
                .unwrap();
            }
            let t = now();
            let mut pool: Vec<i64> = vec![0, -1, i64::MIN, i64::MAX, 0x0000_FFFF_0000_FFFF, 0x1234];
            let mut sid = 0i64;
            for _ in 0..150 {
                sid += 1;
                let user = 1 + (r() % 4) as i64;
                let claimed = !r().is_multiple_of(5);
                let old = r().is_multiple_of(4); // outside the others' window, still inside the owner's
                let at = if old { t - DUP_OTHERS_WINDOW - 100 } else { t - (r() % 1000) as i64 };
                c.execute("INSERT INTO sightings (id, user_id, region, created_at, predictions, known, claimed_at) VALUES (?1, ?2, 'gcc', ?3, '[]', 1, ?4)",
                    params![sid, user, at, claimed.then_some(at)]).await.unwrap();
                for _ in 0..1 + r() % 4 {
                    let h = match r() % 6 {
                        0 => r() as i64,
                        1 => (r() as i64) & !0xFFFF,
                        2 => (r() as i64) | 0xFFFF_0000_0000_0000u64 as i64,
                        _ => pool[r() as usize % pool.len()] ^ (r() as i64 & 0xFF),
                    };
                    pool.push(h);
                    c.execute("INSERT INTO photo_hashes VALUES (?1, ?2, ?3)", params![sid, h, at]).await.unwrap();
                }
                if claimed {
                    c.execute(INDEX_CLAIMED, params![sid, user]).await.unwrap();
                }
            }
            for q in 0..300 {
                sid += 1;
                let user = 1 + (r() % 4) as i64;
                c.execute("INSERT INTO sightings (id, user_id, region, created_at, predictions, known) VALUES (?1, ?2, 'gcc', ?3, '[]', 1)", params![sid, user, t]).await.unwrap();
                for _ in 0..1 + r() % 4 {
                    let base = pool[r() as usize % pool.len()];
                    // Distances 0..=8, weighted to the thresholds 3/4 and 6/7.
                    let d = [0, 1, 2, 3, 3, 4, 4, 5, 6, 6, 7, 7, 8][(r() % 13) as usize];
                    let h = if q % 10 == 0 { r() as i64 } else { flip(base, d, &mut r) };
                    c.execute("INSERT INTO photo_hashes VALUES (?1, ?2, ?3)", params![sid, h, t]).await.unwrap();
                }
                let (a, b) = (is_duplicate(&c, user, sid).await.unwrap(), original_is_duplicate(&c, user, sid).await);
                assert_eq!(a, b, "round {round}, query {q}: indexed {a}, original {b}");
                agree += 1;
                dup += a as i32;
            }
        }
        // Both outcomes must be well represented, or the comparison proves little.
        assert!(dup > 600 && dup < agree - 600, "{dup} duplicates of {agree}");
    }
}
