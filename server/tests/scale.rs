//! Catalogue and duplicate-index behaviour at 10,000 vehicles, on a synthetic catalogue generated here.
//! Nothing is added to taxonomy/. Run on demand: cargo test --test scale -- --ignored --nocapture
use autodex_server::{
    App, Config, app, catalog,
    db::{Q, Target, params},
    game, open_db,
    routes::router,
    tx,
};
use axum::{body::Body, http::Request};
use http_body_util::BodyExt;
use std::{fmt::Write, path::Path, time::Instant};
use tower::ServiceExt;

const VEHICLES: usize = 10_000;
const MAKES: usize = 120;

fn synthetic_catalogue(dir: &Path) {
    std::fs::create_dir_all(dir).unwrap();
    let (mut v, mut r) =
        ("id,make,model,generation,year_from,year_to,body\n".to_string(), "vehicle_id,region,tier\n".to_string());
    for i in 0..VEHICLES {
        let (make, model) = (i % MAKES, i / MAKES % 15);
        writeln!(
            v,
            "make{make}-model{model}-g{i},Make{make},Model{model},G{i},{},{},sedan",
            1960 + i % 60,
            1965 + i % 60
        )
        .unwrap();
        writeln!(r, "make{make}-model{model}-g{i},global,{}", 1 + i % 5).unwrap();
        if i % 3 == 0 {
            writeln!(r, "make{make}-model{model}-g{i},gcc,{}", 1 + (i + 1) % 5).unwrap();
        }
    }
    std::fs::write(dir.join("vehicles.csv"), v).unwrap();
    std::fs::write(dir.join("rarity.csv"), r).unwrap();
}

fn ms(t: Instant) -> f64 {
    t.elapsed().as_secs_f64() * 1e3
}

async fn get(a: &App, uri: &str) -> (f64, usize) {
    let t = Instant::now();
    let r = router(a.clone())
        .oneshot(Request::get(uri).header("authorization", "Bearer scale").body(Body::empty()).unwrap())
        .await
        .unwrap();
    assert!(r.status().is_success(), "{uri}: {}", r.status());
    let n = r.into_body().collect().await.unwrap().to_bytes().len();
    (ms(t), n)
}

#[tokio::test]
#[ignore]
async fn ten_thousand_vehicles() {
    let dir = std::env::temp_dir().join(format!("autodex-scale-{}", std::process::id()));
    synthetic_catalogue(&dir);
    let db = open_db(Target::Local(":memory:")).await.unwrap();
    let t = Instant::now();
    assert_eq!(catalog::load(&db, &dir).await.unwrap(), VEHICLES);
    println!("catalogue load, {VEHICLES} vehicles: {:.0} ms", ms(t));
    std::fs::remove_dir_all(&dir).unwrap();
    let a = app(db, None, None, Config::default());
    // One user with 600 catches; 3,000 other users with 50,000 claimed photos between them.
    tx(&a, async |c| {
        let h = <sha2::Sha256 as sha2::Digest>::digest(b"scale").to_vec();
        c.execute("INSERT INTO users (id, username, password_hash, created_at, region) VALUES (1, 'me', 'x', 0, 'gcc')", ()).await?;
        c.execute("INSERT INTO sessions VALUES (?1, 1, 99999999999)", [h]).await?;
        for u in 2..3002 { c.execute("INSERT INTO users (id, username, password_hash, created_at) VALUES (?1, 'u' || ?1, 'x', 0)", [u]).await?; }
        let mut r = 0x2545_F491_4F6C_DD1Du64;
        let mut rnd = || { r ^= r << 13; r ^= r >> 7; r ^= r << 17; r };
        let now = autodex_server::now();
        for i in 0..50_600i64 {
            let user = if i < 600 { 1 } else { 2 + i % 3000 };
            let j = (i * 7) as usize % VEHICLES;
            let v = format!("make{}-model{}-g{j}", j % MAKES, j / MAKES % 15);
            c.execute("INSERT INTO sightings (id, user_id, region, created_at, predictions, known, vehicle_id, claimed_at) VALUES (?1, ?2, 'gcc', ?3, '[]', 1, ?4, ?3)", params![i + 1, user, now - 1000, v]).await?;
            c.execute("INSERT INTO photo_hashes VALUES (?1, ?2, ?3)", params![i + 1, rnd() as i64, now - 1000]).await?;
        }
        c.execute("INSERT INTO photo_bands SELECT (b.i << 16) | ((h.dhash >> (16 * b.i)) & 65535), h.created_at, h.dhash, s.user_id, s.id
            FROM photo_hashes h JOIN sightings s ON s.id = h.sighting_id, (SELECT 0 AS i UNION ALL SELECT 1 UNION ALL SELECT 2 UNION ALL SELECT 3) b", ()).await?;
        Ok(())
    }).await.unwrap();
    for uri in [
        "/v1/pokedex",
        "/v1/pokedex/makes",
        "/v1/pokedex?make=Make7",
        "/v1/vehicles?q=make7%20model3",
        "/v1/challenges",
    ] {
        let runs: Vec<(f64, usize)> = futures_lite(&a, uri, 5).await;
        let mut t: Vec<f64> = runs.iter().map(|r| r.0).collect();
        t.sort_by(f64::total_cmp);
        println!("{uri}: median {:.1} ms, {} KB", t[2], runs[0].1 / 1024);
    }
    // A claim's duplicate check and set update, against 50,000 others' photos.
    let (band, scan) = tx(&a, async |c| {
        c.execute("INSERT INTO sightings (id, user_id, region, created_at, predictions, known) VALUES (99999, 1, 'gcc', strftime('%s'), '[]', 1)", ()).await?;
        c.execute("INSERT INTO photo_hashes VALUES (99999, 1234567, strftime('%s'))", ()).await?;
        let t = Instant::now();
        for _ in 0..20 { let _ = game::claim(c, 1, 99999, "make7-model0-g7", None, None, false).await; c.execute("UPDATE sightings SET claimed_at = NULL WHERE id = 99999", ()).await?; c.execute("DELETE FROM photo_bands WHERE sighting_id = 99999", ()).await?; }
        let band = ms(t) / 20.0;
        // The check this replaces: every pair of hashes (distances now computed in Rust, as SQL functions are gone).
        let t = Instant::now();
        for _ in 0..20 {
            let pairs: Vec<(i64, i64, i64)> = c.list("SELECT n.dhash, o.dhash, s.user_id FROM photo_hashes n JOIN sightings s ON s.claimed_at IS NOT NULL AND s.id <> ?1
                JOIN photo_hashes o ON o.sighting_id = s.id WHERE n.sighting_id = ?1", [99999], |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?))).await?;
            std::hint::black_box(pairs.iter().any(|&(a, b, u)| (a ^ b).count_ones() <= if u == 1 { 6 } else { 3 }));
        }
        Ok((band, ms(t) / 20.0))
    }).await.unwrap();
    println!(
        "whole claim with banded duplicate check: {band:.2} ms; the old full-scan duplicate query alone: {scan:.2} ms"
    );
}

async fn futures_lite(a: &App, uri: &str, n: usize) -> Vec<(f64, usize)> {
    let mut v = vec![];
    for _ in 0..n {
        v.push(get(a, uri).await);
    }
    v
}
