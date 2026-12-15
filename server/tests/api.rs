use autodex_server::{
    App, Config, app, catalog,
    db::{Q, Target, params},
    open_db,
    routes::router,
    tx,
    vision::{Box4, Classifier, Meta, PlateFinder},
};
use axum::{
    body::Body,
    http::{Request, StatusCode},
};
use http_body_util::BodyExt;
use image::{ImageFormat, Rgb, RgbImage};
use serde_json::{Value, json};
use std::{io::Cursor, path::Path};
use tower::ServiceExt;

/// Red images are confidently class 0 (J70); everything else is flat, i.e. unknown.
struct Fake(Meta);
impl Classifier for Fake {
    fn meta(&self) -> &Meta {
        &self.0
    }
    fn logits(&self, im: &RgbImage) -> autodex_server::vision::Result<Vec<f32>> {
        let red = im.pixels().map(|p| p.0[0] as u64).sum::<u64>() / (im.width() * im.height()) as u64 > 200;
        Ok(if red { vec![9.0, 7.0, 6.5, 0.0] } else { vec![0.0; 4] })
    }
}

struct FakePlates;
impl PlateFinder for FakePlates {
    fn plates(&self, _: &RgbImage) -> autodex_server::vision::Result<Vec<Box4>> {
        Ok(vec![[0.25, 0.5, 0.75, 0.625]])
    }
}

async fn setup() -> App {
    let db = open_db(Target::Local(":memory:")).await.unwrap();
    assert_eq!(catalog::load_with(&db, Path::new("../taxonomy"), false).await.unwrap(), 24);
    let classes = ["toyota-land-cruiser-j70", "toyota-land-cruiser-j80", "nissan-patrol-y60", "ferrari-458"]
        .map(String::from)
        .to_vec();
    app(
        db,
        Some(Box::new(Fake(Meta {
            classes,
            temperature: 1.0,
            threshold: 0.6,
            size: 224,
            note: Some("test model".into()),
        }))),
        Some(Box::new(FakePlates)),
        Config { trust_proxy: true, ..Default::default() },
    )
}

async fn call(a: &App, method: &str, uri: &str, token: &str, ct: &str, body: Vec<u8>) -> (StatusCode, Value) {
    let r = Request::builder()
        .method(method)
        .uri(uri)
        .header("authorization", format!("Bearer {token}"))
        .header("content-type", ct)
        .body(Body::from(body))
        .unwrap();
    let r = router(a.clone()).oneshot(r).await.unwrap();
    let s = r.status();
    let b = r.into_body().collect().await.unwrap().to_bytes();
    (s, serde_json::from_slice(&b).unwrap_or(Value::Null))
}
async fn js(a: &App, m: &str, u: &str, t: &str, v: Value) -> (StatusCode, Value) {
    call(a, m, u, t, "application/json", v.to_string().into_bytes()).await
}
async fn get(a: &App, u: &str, t: &str) -> (StatusCode, Value) {
    call(a, "GET", u, t, "application/json", vec![]).await
}
async fn user(a: &App, n: &str) -> String {
    let (s, v) = js(a, "POST", "/v1/auth/register", "", json!({"username": n, "password": "correct horse"})).await;
    assert_eq!(s, StatusCode::CREATED, "{v}");
    v["token"].as_str().unwrap().into()
}
/// `seed` varies the pattern so each seed has its own perceptual hash.
fn photo(red: bool, seed: u64) -> Vec<u8> {
    let im = RgbImage::from_fn(180, 160, |x, y| {
        let cell = (x / 20) as u64 * 31 + (y / 20) as u64 * 17 + 1;
        let v = (cell.wrapping_mul(seed.wrapping_mul(0x9E37_79B9_7F4A_7C15) | 1) >> 57) as u8;
        if red { Rgb([255, v, v]) } else { Rgb([v, v, v]) }
    });
    let mut b = vec![];
    im.write_to(&mut Cursor::new(&mut b), ImageFormat::Png).unwrap();
    b
}
async fn identify(a: &App, t: &str, photos: &[Vec<u8>]) -> (StatusCode, Value) {
    identify_in(a, t, photos, Some("gcc")).await
}
async fn identify_in(a: &App, t: &str, photos: &[Vec<u8>], region: Option<&str>) -> (StatusCode, Value) {
    let mut b = region.map_or(vec![], |r| {
        format!("--X\r\ncontent-disposition: form-data; name=\"region\"\r\n\r\n{r}\r\n").into_bytes()
    });
    for p in photos {
        b.extend(b"--X\r\ncontent-disposition: form-data; name=\"photo\"; filename=\"a\"\r\n\r\n");
        b.extend(p);
        b.extend(b"\r\n");
    }
    b.extend(b"--X--\r\n");
    call(a, "POST", "/v1/identify", t, "multipart/form-data; boundary=X", b).await
}
async fn claim(a: &App, t: &str, sid: &Value, v: &str) -> (StatusCode, Value) {
    js(a, "POST", &format!("/v1/sightings/{sid}/claim"), t, json!({"vehicle_id": v, "xp": 99999})).await
}

#[tokio::test]
async fn catch_flow_xp_and_duplicates() {
    let a = setup().await;
    let (t, o) = (user(&a, "alice").await, user(&a, "bob").await);
    let (s, v) = identify(&a, &t, &[photo(true, 1), photo(true, 2)]).await;
    assert_eq!((s, &v["known"]), (StatusCode::OK, &json!(true)), "{v}");
    assert_eq!(v["predictions"].as_array().unwrap().len(), 3);
    let sid = &v["sighting_id"];
    // Another user cannot see or claim it; a class outside the top three is refused.
    assert_eq!(claim(&a, &o, sid, "toyota-land-cruiser-j70").await.0, StatusCode::NOT_FOUND);
    assert_eq!(claim(&a, &t, sid, "ferrari-458").await.0, StatusCode::BAD_REQUEST);
    // Tier 1 in the GCC = 10, plus first_catch = 20. The client-sent xp field is ignored.
    let (s, v) = claim(&a, &t, sid, "toyota-land-cruiser-j70").await;
    assert_eq!((s, &v["xp_awarded"], &v["first_catch"]), (StatusCode::OK, &json!(30), &json!(true)), "{v}");
    assert_eq!(claim(&a, &t, sid, "toyota-land-cruiser-j70").await.0, StatusCode::CONFLICT);
    // Same photo again, by the owner and by someone else.
    for who in [&t, &o] {
        let (_, v) = identify(&a, who, &[photo(true, 2)]).await;
        assert_eq!(claim(&a, who, &v["sighting_id"], "toyota-land-cruiser-j70").await.0, StatusCode::CONFLICT);
    }
    // A different photo of a vehicle already owned is worth a tenth.
    let (_, v) = identify(&a, &t, &[photo(true, 3)]).await;
    assert_eq!(claim(&a, &t, &v["sighting_id"], "toyota-land-cruiser-j70").await.1["xp_awarded"], 1);
    let me = get(&a, "/v1/me", &t).await.1;
    assert_eq!((&me["xp"], &me["unique_vehicles"]), (&json!(31), &json!(1)));
    let dex = get(&a, "/v1/pokedex", &t).await.1;
    assert_eq!(dex.as_array().unwrap().iter().filter(|v| v["times_caught"] == 2).count(), 1);
    assert_eq!(get(&a, "/v1/garage", &o).await.1, json!([]));
}

#[tokio::test]
async fn unknown_needs_moderated_correction() {
    let a = setup().await;
    let (t, m) = (user(&a, "alice").await, user(&a, "mod").await);
    let (_, v) = identify(&a, &t, &[photo(false, 1)]).await;
    assert_eq!((&v["known"], &v["predictions"]), (&json!(false), &json!([])));
    let sid = &v["sighting_id"];
    assert_eq!(claim(&a, &t, sid, "toyota-land-cruiser-j70").await.0, StatusCode::CONFLICT);
    let url = format!("/v1/sightings/{sid}/correction");
    assert_eq!(js(&a, "POST", &url, &m, json!({"vehicle_id": "ferrari-458"})).await.0, StatusCode::NOT_FOUND);
    assert_eq!(js(&a, "POST", &url, &t, json!({"vehicle_id": "ferrari-458"})).await.0, StatusCode::CREATED);
    assert_eq!(get(&a, "/v1/me", &t).await.1["xp"], 0);
    assert_eq!(get(&a, "/v1/mod/corrections", &t).await.0, StatusCode::FORBIDDEN);
    assert_eq!(js(&a, "POST", "/v1/mod/corrections/1", &t, json!({"approve": true})).await.0, StatusCode::FORBIDDEN);
    tx(&a, async |c| Ok(c.execute("UPDATE users SET is_moderator = 1", ()).await?)).await.unwrap();
    // Even a moderator cannot approve their own correction.
    assert_eq!(js(&a, "POST", "/v1/mod/corrections/1", &t, json!({"approve": true})).await.0, StatusCode::FORBIDDEN);
    let (s, v) = js(&a, "POST", "/v1/mod/corrections/1", &m, json!({"approve": true})).await;
    assert_eq!((s, &v["tier"]), (StatusCode::OK, &json!(4)), "{v}");
    assert_eq!(get(&a, "/v1/garage", &t).await.1[0]["vehicle_id"], "ferrari-458");
}

#[tokio::test]
async fn friends_and_leaderboard_are_mutual() {
    let a = setup().await;
    let (t, o) = (user(&a, "alice").await, user(&a, "bob").await);
    assert_eq!(js(&a, "POST", "/v1/friends", &t, json!({"username": "bob"})).await.0, StatusCode::CREATED);
    assert_eq!(get(&a, "/v1/leaderboard", &t).await.1.as_array().unwrap().len(), 1);
    // The requester cannot accept their own request.
    assert_eq!(js(&a, "POST", "/v1/friends/bob/accept", &t, json!({})).await.0, StatusCode::NOT_FOUND);
    assert_eq!(js(&a, "POST", "/v1/friends/alice/accept", &o, json!({})).await.0, StatusCode::NO_CONTENT);
    let board = get(&a, "/v1/leaderboard", &t).await.1;
    assert_eq!(board.as_array().unwrap().len(), 2);
    // Regions are visible to friends; an account that never identified has none.
    assert!(board.as_array().unwrap().iter().all(|p| p.get("region").is_some_and(|r| r.is_null())), "{board}");
}

#[tokio::test]
async fn auth_rules() {
    let a = setup().await;
    let t = user(&a, "alice").await;
    for u in ["/v1/me", "/v1/garage", "/v1/pokedex", "/v1/leaderboard", "/v1/mod/corrections"] {
        assert_eq!(get(&a, u, "").await.0, StatusCode::UNAUTHORIZED, "{u}");
    }
    let login = |p: &'static str, n: &'static str| {
        let a = a.clone();
        async move { js(&a, "POST", "/v1/auth/login", "", json!({"username": n, "password": p})).await.0 }
    };
    assert_eq!(login("correct horse", "ALICE").await, StatusCode::OK);
    assert_eq!(login("wrong password", "nobody").await, StatusCode::UNAUTHORIZED);
    assert_eq!(login("correct horse", "' OR 1=1 --").await, StatusCode::UNAUTHORIZED);
    assert_eq!(
        js(&a, "POST", "/v1/auth/register", "", json!({"username": "Alice", "password": "correct horse"})).await.0,
        StatusCode::CONFLICT
    );
    assert_eq!(
        js(&a, "POST", "/v1/auth/register", "", json!({"username": "carol", "password": "short"})).await.0,
        StatusCode::BAD_REQUEST
    );
    let mut last = StatusCode::OK;
    for _ in 0..7 {
        last = login("wrong password", "alice").await;
    }
    assert_eq!(last, StatusCode::TOO_MANY_REQUESTS);
    assert_eq!(js(&a, "POST", "/v1/auth/logout", &t, json!({})).await.0, StatusCode::NO_CONTENT);
    assert_eq!(get(&a, "/v1/me", &t).await.0, StatusCode::UNAUTHORIZED);
}

#[tokio::test]
async fn bad_uploads_and_account_deletion() {
    let a = setup().await;
    let t = user(&a, "alice").await;
    assert_eq!(identify(&a, &t, &[]).await.0, StatusCode::BAD_REQUEST);
    assert_eq!(identify(&a, &t, &[b"<svg/>".to_vec()]).await.0, StatusCode::BAD_REQUEST);
    assert_eq!(identify(&a, &t, &vec![photo(true, 1); 5]).await.0, StatusCode::BAD_REQUEST);
    assert!(identify(&a, &t, &[vec![0; 13 << 20]]).await.0.is_client_error());
    let (_, v) = identify(&a, &t, &[photo(true, 1)]).await;
    claim(&a, &t, &v["sighting_id"], "toyota-land-cruiser-j70").await;
    // A session alone cannot delete the account: the password is needed too, and a wrong one is not a logout (401).
    assert_eq!(call(&a, "DELETE", "/v1/me", &t, "application/json", vec![]).await.0, StatusCode::BAD_REQUEST);
    assert_eq!(js(&a, "DELETE", "/v1/me", &t, json!({"password": "wrong password"})).await.0, StatusCode::BAD_REQUEST);
    assert_eq!(get(&a, "/v1/me", &t).await.0, StatusCode::OK);
    assert_eq!(js(&a, "DELETE", "/v1/me", &t, json!({"password": "correct horse"})).await.0, StatusCode::NO_CONTENT);
    for table in ["users", "sessions", "sightings", "photo_hashes", "photo_bands", "xp_events", "user_achievements"] {
        let n: i64 =
            tx(&a, async move |c| Ok(c.query_row(&format!("SELECT COUNT(*) FROM {table}"), (), |r| r.get(0)).await?))
                .await
                .unwrap();
        assert_eq!(n, 0, "{table}");
    }
}

fn jpeg() -> Vec<u8> {
    let mut b = vec![];
    image::load_from_memory(&photo(true, 7)).unwrap().write_to(&mut Cursor::new(&mut b), ImageFormat::Jpeg).unwrap();
    b
}
/// A JPEG whose EXIF holds an orientation, a camera model and a GPS block, all carrying `mark`.
fn jpeg_with_exif(mark: &[u8; 16]) -> Vec<u8> {
    let mut t = b"Exif\0\0II*\0\x08\0\0\0\x03\0".to_vec();
    t.extend(b"\x10\x01\x02\0\x10\0\0\0\x32\0\0\0"); // Model, ASCII, 16 bytes at offset 50
    t.extend(b"\x12\x01\x03\0\x01\0\0\0\x06\0\0\0"); // Orientation 6: rotate 90 degrees
    t.extend(b"\x25\x88\x04\0\x01\0\0\0\x42\0\0\0"); // GPS IFD at offset 66
    t.extend([0; 4]);
    t.extend(mark);
    t.extend(b"\x01\0\x1b\0\x02\0\x10\0\0\0\x54\0\0\0\0\0\0\0"); // GPSProcessingMethod, 16 bytes at offset 84
    t.extend(mark);
    let j = jpeg();
    let mut o = j[..2].to_vec();
    o.extend([0xff, 0xe1]);
    o.extend(((t.len() + 2) as u16).to_be_bytes());
    o.extend(t);
    o.extend(&j[2..]);
    o
}

#[tokio::test]
async fn every_private_route_needs_a_live_session() {
    let a = setup().await;
    let t = user(&a, "alice").await;
    let routes = [
        ("POST", "/v1/identify"),
        ("GET", "/v1/me"),
        ("DELETE", "/v1/me"),
        ("GET", "/v1/pokedex"),
        ("GET", "/v1/vehicles/ferrari-458"),
        ("GET", "/v1/garage"),
        ("GET", "/v1/challenges"),
        ("GET", "/v1/achievements"),
        ("POST", "/v1/sightings/1/claim"),
        ("POST", "/v1/sightings/1/correction"),
        ("DELETE", "/v1/sightings/1"),
        ("GET", "/v1/friends"),
        ("POST", "/v1/friends"),
        ("POST", "/v1/friends/alice/accept"),
        ("DELETE", "/v1/friends/alice"),
        ("GET", "/v1/leaderboard"),
        ("GET", "/v1/mod/corrections"),
        ("POST", "/v1/mod/corrections/1"),
        ("POST", "/v1/auth/password"),
        ("POST", "/v1/auth/logout-all"),
        ("PUT", "/v1/me/region"),
        ("GET", "/v1/pokedex/makes"),
        ("GET", "/v1/vehicles?q=toyota"),
        ("GET", "/v1/pokedex?make=Toyota"),
    ];
    tx(&a, async |c| {
        c.execute("INSERT INTO sessions SELECT x'00', user_id, 1 FROM sessions", ()).await?;
        Ok(())
    })
    .await
    .unwrap();
    for (m, u) in routes {
        for tok in ["", "nonsense", &t[..63], &t.to_uppercase(), "' OR 1=1 --"] {
            assert_eq!(
                call(&a, m, u, tok, "application/json", b"{}".to_vec()).await.0,
                StatusCode::UNAUTHORIZED,
                "{m} {u} {tok}"
            );
        }
    }
    tx(&a, async |c| Ok(c.execute("UPDATE sessions SET expires_at = 1", ()).await?)).await.unwrap();
    for (m, u) in routes {
        assert_eq!(
            call(&a, m, u, &t, "application/json", b"{}".to_vec()).await.0,
            StatusCode::UNAUTHORIZED,
            "expired: {m} {u}"
        );
    }
}

#[tokio::test]
async fn users_cannot_touch_each_other_or_promote_themselves() {
    let a = setup().await;
    let (s, v) = js(
        &a,
        "POST",
        "/v1/auth/register",
        "",
        json!({"username": "mallory", "password": "correct horse", "is_moderator": true, "moderator": 1}),
    )
    .await;
    assert_eq!(s, StatusCode::CREATED);
    let (bad, t) = (v["token"].as_str().unwrap().to_string(), user(&a, "alice").await);
    assert_eq!(get(&a, "/v1/me", &bad).await.1["moderator"], false);
    assert_eq!(get(&a, "/v1/mod/corrections", &bad).await.0, StatusCode::FORBIDDEN);
    let (_, v) = identify(&a, &t, &[photo(true, 1)]).await;
    let url = format!("/v1/sightings/{}", v["sighting_id"]);
    assert_eq!(get(&a, &url, &bad).await.0, StatusCode::METHOD_NOT_ALLOWED);
    assert_eq!(call(&a, "DELETE", &url, &bad, "application/json", vec![]).await.0, StatusCode::NOT_FOUND);
    assert_eq!(
        js(&a, "POST", &format!("{url}/correction"), &bad, json!({"note": "mine"})).await.0,
        StatusCode::NOT_FOUND
    );
    // Friend lists and leaderboards show nothing about strangers, and nobody can accept on another's behalf.
    js(&a, "POST", "/v1/friends", &t, json!({"username": "mallory"})).await;
    let eve = user(&a, "eve").await;
    assert_eq!(js(&a, "POST", "/v1/friends/alice/accept", &eve, json!({})).await.0, StatusCode::NOT_FOUND);
    assert_eq!(get(&a, "/v1/friends", &eve).await.1, json!([]));
    assert_eq!(get(&a, "/v1/leaderboard", &eve).await.1.as_array().unwrap().len(), 1);
    assert_eq!(call(&a, "DELETE", &url, &t, "application/json", vec![]).await.0, StatusCode::NO_CONTENT);
}

#[tokio::test]
async fn malformed_and_oversized_uploads_are_client_errors() {
    let a = setup().await;
    let fresh = || async {
        tx(&a, async |c| Ok(c.execute("DELETE FROM users", ()).await?)).await.unwrap();
    };
    // A PNG and a JPEG header claiming huge dimensions, without the pixels.
    let mut png = photo(true, 1);
    png[16..24].copy_from_slice(&[0, 0, 0xff, 0xff, 0, 0, 0xff, 0xff]);
    let mut big = jpeg();
    let sof = big.windows(2).position(|w| w == [0xff, 0xc0]).unwrap();
    big[sof + 5..sof + 9].fill(0xff);
    let mut huge = jpeg();
    huge.resize((8 << 20) + 1, 0);
    let mut tiny = vec![];
    RgbImage::new(10, 10).write_to(&mut Cursor::new(&mut tiny), ImageFormat::Png).unwrap();
    let files: [(&str, Vec<u8>); 9] = [
        ("empty", vec![]),
        ("text", b"hello".to_vec()),
        ("gif", b"GIF89a\x01\0\x01\0\0\0\0;".to_vec()),
        ("zip", b"PK\x03\x04".to_vec()),
        ("html", b"<html>".to_vec()),
        ("png bomb", png),
        ("jpeg bomb", big),
        ("over 8 MB", huge),
        ("tiny", tiny),
    ];
    for (i, (name, f)) in files.into_iter().enumerate() {
        fresh().await;
        let t = tx_user(&a, &format!("u{i}x")).await;
        let (s, _) = identify(&a, &t, &[f]).await;
        assert!(s.is_client_error(), "{name}: {s}");
    }
    fresh().await;
    let t = tx_user(&a, "forms").await;
    for (ct, b) in [
        ("application/json", &b"{}"[..]),
        ("multipart/form-data", b"x"),
        ("multipart/form-data; boundary=X", b""),
        ("multipart/form-data; boundary=X", b"--X\r\ncontent-disposition: form-data; name=\"photo\"\r\n\r\nabc"),
        (
            "multipart/form-data; boundary=X",
            b"--X\r\ncontent-disposition: form-data; name=\"admin\"\r\n\r\n1\r\n--X--\r\n",
        ),
        (
            "multipart/form-data; boundary=X",
            b"--X\r\ncontent-disposition: form-data; name=\"region\"\r\n\r\n'; DROP TABLE users\r\n--X--\r\n",
        ),
    ] {
        let (s, _) = call(&a, "POST", "/v1/identify", &t, ct, b.to_vec()).await;
        assert!(s.is_client_error(), "{ct} {:?}: {s}", String::from_utf8_lossy(b));
    }
    // JSON bodies are limited too.
    assert!(
        js(&a, "POST", "/v1/auth/login", "", json!({"username": "a".repeat(20000), "password": "x"}))
            .await
            .0
            .is_client_error()
    );
}
/// Inserts an account directly: registration is rate limited per address.
async fn tx_user(a: &App, name: &str) -> String {
    let (tok, name) = (format!("{name:x<64}"), name.to_string());
    let h = <sha2::Sha256 as sha2::Digest>::digest(tok.as_bytes()).to_vec();
    tx(a, async move |c| {
        c.execute("INSERT INTO users (username, password_hash, created_at) VALUES (?1, 'x', 0)", [name]).await?;
        c.execute(
            "INSERT INTO sessions (token_hash, user_id, expires_at) VALUES (?1, ?2, 99999999999)",
            params![h, c.last_insert_rowid()],
        )
        .await?;
        Ok(())
    })
    .await
    .unwrap();
    tok
}

#[test]
fn mutated_images_never_panic_the_decoder() {
    let mut webp = vec![];
    image::load_from_memory(&photo(true, 3)).unwrap().write_to(&mut Cursor::new(&mut webp), ImageFormat::WebP).unwrap();
    let mut r = 0x2545_F491_4F6C_DD1Du64;
    let mut rnd = || {
        r ^= r << 13;
        r ^= r >> 7;
        r ^= r << 17;
        r as usize
    };
    for src in [jpeg(), jpeg_with_exif(b"MARKERMARKERMARK"), photo(true, 3), webp] {
        for i in 0..1500 {
            let mut b = src.clone();
            for _ in 0..1 + rnd() % 8 {
                let n = b.len();
                let at = if i % 2 == 0 { rnd() % n } else { rnd() % 200.min(n) };
                b[at] = rnd() as u8;
            }
            if i % 3 == 0 {
                b.truncate(rnd() % b.len());
            }
            let _ = autodex_server::vision::decode(&b);
        }
    }
}

#[tokio::test]
async fn exif_is_applied_then_never_stored() {
    let a = setup().await;
    let t = user(&a, "alice").await;
    let mark = b"SECRETLOCATION42";
    let j = jpeg_with_exif(mark);
    assert!(j.windows(16).filter(|w| w == mark).count() == 2);
    let im = autodex_server::vision::decode(&j).unwrap();
    assert_eq!(im.dimensions(), (160, 180)); // 180x160 turned by orientation 6: the EXIF block really was parsed
    let (s, v) = identify(&a, &t, &[j]).await;
    assert_eq!(s, StatusCode::OK, "{v}");
    claim(&a, &t, &v["sighting_id"], "toyota-land-cruiser-j70").await;
    let dump = tx(&a, async |c| {
        // every row of every table, as bytes
        let names: Vec<String> =
            c.list("SELECT name FROM sqlite_master WHERE type = 'table'", (), |r| r.get(0)).await?;
        let mut out = vec![];
        for n in names {
            let mut rows = c.query(&format!("SELECT * FROM {n}"), ()).await?;
            let k = rows.column_count();
            while let Some(r) = rows.next().await? {
                for i in 0..k {
                    match r.get_value(i)? {
                        autodex_server::db::Value::Text(b) => out.extend(b.into_bytes()),
                        autodex_server::db::Value::Blob(b) => out.extend(b),
                        v => out.extend(format!("{v:?}").bytes()),
                    }
                }
            }
        }
        Ok(out)
    })
    .await
    .unwrap();
    assert!(dump.len() > 10_000 && !dump.windows(16).any(|w| w == mark));
    assert!(!v.to_string().contains("SECRET"));
    assert!(!dump.windows(3).any(|w| w == [0xff, 0xd8, 0xff]), "the database holds a JPEG");
}

#[tokio::test]
async fn plates_specs_and_rarity_are_reported_honestly() {
    let a = setup().await;
    let t = user(&a, "alice").await;
    let (_, v) = identify(&a, &t, &[photo(true, 1), photo(true, 2)]).await;
    assert_eq!(v["plates"], json!([[[0.25, 0.5, 0.75, 0.625]], [[0.25, 0.5, 0.75, 0.625]]]));
    let vehicles = get(&a, "/v1/pokedex", &t).await.1;
    for v in vehicles.as_array().unwrap() {
        let d = get(&a, &format!("/v1/vehicles/{}", v["id"].as_str().unwrap()), &t).await.1;
        assert_eq!(d["rarity_basis"], "editorial");
        let specs = d["specs"].as_array().unwrap();
        assert!(specs.len() >= 2 && specs.iter().all(|s| s["source"].as_str().unwrap().starts_with("https://")), "{d}");
    }
}

async fn xp_of(a: &App, t: &str) -> i64 {
    get(a, "/v1/me", t).await.1["xp"].as_i64().unwrap()
}
async fn age(a: &App, sql: &'static str, secs: i64) {
    tx(a, async move |c| Ok(c.execute(sql, [secs]).await?)).await.unwrap();
}

#[tokio::test]
async fn region_belongs_to_the_account() {
    let a = setup().await;
    let t = user(&a, "alice").await;
    assert_eq!(get(&a, "/v1/me", &t).await.1["region"], Value::Null);
    // The first identification sets it; naming another region later is refused instead of paying that region's tiers.
    assert_eq!(identify(&a, &t, &[photo(true, 1)]).await.0, StatusCode::OK);
    assert_eq!(get(&a, "/v1/me", &t).await.1["region"], "gcc");
    assert_eq!(identify_in(&a, &t, &[photo(true, 2)], Some("europe")).await.0, StatusCode::CONFLICT);
    let (s, v) = identify_in(&a, &t, &[photo(true, 3)], None).await;
    assert_eq!(s, StatusCode::OK);
    let (_, c) = claim(&a, &t, &v["sighting_id"], "toyota-land-cruiser-j70").await;
    assert_eq!(c["tier"], 1, "GCC tier, not the global 3: {c}");
    // Changing it is allowed once a week.
    assert_eq!(js(&a, "PUT", "/v1/me/region", &t, json!({"region": "gcc"})).await.0, StatusCode::OK);
    assert_eq!(js(&a, "PUT", "/v1/me/region", &t, json!({"region": "europe"})).await.0, StatusCode::CONFLICT);
    assert_eq!(js(&a, "PUT", "/v1/me/region", &t, json!({"region": "mars"})).await.0, StatusCode::BAD_REQUEST);
    age(&a, "UPDATE users SET region_at = region_at - ?1", 8 * 86400).await;
    let (s, v) = js(&a, "PUT", "/v1/me/region", &t, json!({"region": "europe"})).await;
    assert_eq!((s, &v["region"]), (StatusCode::OK, &json!("europe")));
    assert_eq!(js(&a, "PUT", "/v1/me/region", &t, json!({"region": "gcc"})).await.0, StatusCode::CONFLICT);
    assert_eq!(identify_in(&a, &t, &[photo(true, 4)], Some("europe")).await.0, StatusCode::OK);
}

#[tokio::test]
async fn picking_a_rarer_alternative_pays_the_first_choice() {
    let a = setup().await;
    let t = user(&a, "alice").await;
    // The fake model's first choice is J70 (GCC tier 1, 10 XP); J80 is offered second (GCC tier 2, 25 XP).
    let (_, v) = identify(&a, &t, &[photo(true, 1)]).await;
    assert_eq!(v["predictions"][0]["vehicle_id"], "toyota-land-cruiser-j70");
    let (s, c) = claim(&a, &t, &v["sighting_id"], "toyota-land-cruiser-j80").await;
    assert_eq!((s, &c["tier"], &c["xp_awarded"]), (StatusCode::OK, &json!(2), &json!(10 + 20)), "{c}");
    assert_eq!(
        get(&a, "/v1/garage", &t).await.1[0]["vehicle_id"],
        "toyota-land-cruiser-j80",
        "the user's choice is kept"
    );
}

#[tokio::test]
async fn repeat_catches_of_one_car_pay_three_times_a_day() {
    let a = setup().await;
    let t = user(&a, "alice").await;
    let mut got = vec![];
    for seed in 21..26 {
        let (_, v) = identify(&a, &t, &[photo(true, seed)]).await;
        let (s, c) = claim(&a, &t, &v["sighting_id"], "toyota-land-cruiser-j70").await;
        assert_eq!(s, StatusCode::OK, "seed {seed}: {c}");
        got.push(c["xp_awarded"].as_i64().unwrap());
    }
    assert_eq!(got, [10 + 20, 1, 1, 0, 0]);
    // A day later the next one pays again.
    age(&a, "UPDATE sightings SET claimed_at = claimed_at - ?1", 86401).await;
    let (_, v) = identify(&a, &t, &[photo(true, 26)]).await;
    assert_eq!(claim(&a, &t, &v["sighting_id"], "toyota-land-cruiser-j70").await.1["xp_awarded"], 1);
}

#[tokio::test]
async fn achievements_are_paid_even_after_the_daily_cap() {
    let a = setup().await;
    let t = user(&a, "alice").await;
    tx(&a, async |c| Ok(c.execute("INSERT INTO xp_events (user_id, amount, reason, created_at) SELECT id, 1000, 'catch', strftime('%s') FROM users", ()).await?)).await.unwrap();
    let (_, v) = identify(&a, &t, &[photo(true, 1)]).await;
    let (_, c) = claim(&a, &t, &v["sighting_id"], "toyota-land-cruiser-j70").await;
    assert_eq!(
        (&c["xp_awarded"], &c["new_achievements"]),
        (&json!(20), &json!(["first_catch"])),
        "catch XP capped, achievement not: {c}"
    );
    assert_eq!(xp_of(&a, &t).await, 1020);
}

#[tokio::test]
async fn completing_a_set_pays_once() {
    let a = setup().await;
    let t = user(&a, "alice").await;
    // Ford Mustang: generations I and V form a "generation" set. Claim both through a moderator, as the fake model only knows J70.
    let m = user(&a, "mod").await;
    tx(&a, async |c| Ok(c.execute("UPDATE users SET is_moderator = 1 WHERE username = 'mod'", ()).await?))
        .await
        .unwrap();
    let mustangs: Vec<String> = tx(&a, async |c| {
        c.list("SELECT id FROM vehicles WHERE make = 'Ford' AND model = 'Mustang'", (), |r| r.get(0)).await
    })
    .await
    .unwrap();
    assert!(mustangs.len() >= 2, "{mustangs:?}");
    let mut last = Value::Null;
    for (i, v) in mustangs.iter().enumerate() {
        let (_, s) = identify(&a, &t, &[photo(false, 40 + i as u64)]).await;
        js(&a, "POST", &format!("/v1/sightings/{}/correction", s["sighting_id"]), &t, json!({"vehicle_id": v})).await;
        let id: i64 = tx(&a, async |c| Ok(c.query_row("SELECT MAX(id) FROM corrections", (), |r| r.get(0)).await?))
            .await
            .unwrap();
        last = js(&a, "POST", &format!("/v1/mod/corrections/{id}"), &m, json!({"approve": true})).await.1;
    }
    assert!(
        last["new_achievements"].as_array().unwrap().iter().any(|k| k == "challenge:generation:Ford Mustang"),
        "{last}"
    );
    let ach = get(&a, "/v1/achievements", &t).await.1;
    assert_eq!(ach.as_array().unwrap().iter().filter(|k| k["key"] == "challenge:generation:Ford Mustang").count(), 1);
}

#[tokio::test]
async fn password_change_ends_every_session() {
    let a = setup().await;
    let t1 = user(&a, "alice").await;
    let t2 = js(&a, "POST", "/v1/auth/login", "", json!({"username": "alice", "password": "correct horse"})).await.1["token"].as_str().unwrap().to_string();
    let (s, _) = js(
        &a,
        "POST",
        "/v1/auth/password",
        &t1,
        json!({"password": "wrong password", "new_password": "battery staple"}),
    )
    .await;
    assert_eq!(s, StatusCode::BAD_REQUEST);
    assert_eq!(get(&a, "/v1/me", &t2).await.0, StatusCode::OK);
    assert_eq!(
        js(&a, "POST", "/v1/auth/password", &t1, json!({"password": "correct horse", "new_password": "short"})).await.0,
        StatusCode::BAD_REQUEST
    );
    let (s, v) = js(
        &a,
        "POST",
        "/v1/auth/password",
        &t1,
        json!({"password": "correct horse", "new_password": "battery staple"}),
    )
    .await;
    assert_eq!(s, StatusCode::OK);
    let t3 = v["token"].as_str().unwrap();
    for old in [&t1, &t2] {
        assert_eq!(get(&a, "/v1/me", old).await.0, StatusCode::UNAUTHORIZED);
    }
    assert_eq!(get(&a, "/v1/me", t3).await.0, StatusCode::OK);
    let login = |p: &'static str| {
        let a = a.clone();
        async move { js(&a, "POST", "/v1/auth/login", "", json!({"username": "alice", "password": p})).await.0 }
    };
    assert_eq!(
        (login("correct horse").await, login("battery staple").await),
        (StatusCode::UNAUTHORIZED, StatusCode::OK)
    );
}

#[tokio::test]
async fn abandoned_identifications_expire_for_everyone() {
    let a = setup().await;
    let (t, o, m) = (user(&a, "alice").await, user(&a, "bob").await, user(&a, "mod").await);
    let mut sids = vec![];
    for i in 0..3 {
        sids.push(identify(&a, &t, &[photo(false, 60 + i)]).await.1["sighting_id"].clone());
    }
    // One waits for a moderator, one was rejected, one was never followed up.
    for s in &sids[..2] {
        js(&a, "POST", &format!("/v1/sightings/{s}/correction"), &t, json!({"note": "a red car"})).await;
    }
    tx(&a, async |c| Ok(c.execute("UPDATE users SET is_moderator = 1 WHERE username = 'mod'", ()).await?))
        .await
        .unwrap();
    assert_eq!(js(&a, "POST", "/v1/mod/corrections/2", &m, json!({"approve": false})).await.0, StatusCode::OK);
    age(&a, "UPDATE sightings SET created_at = created_at - ?1", 86401).await;
    // Someone else's identification is enough to clear them: alice never comes back.
    identify(&a, &o, &[photo(false, 70)]).await;
    let left: Vec<(i64, String)> = tx(&a, async |c| {
        c.list("SELECT s.id, u.username FROM sightings s JOIN users u ON u.id = s.user_id ORDER BY s.id", (), |r| {
            Ok((r.get(0)?, r.get(1)?))
        })
        .await
    })
    .await
    .unwrap();
    // Row ids of expired sightings can be reused (no AUTOINCREMENT), so compare owners, not ids.
    assert_eq!(left, [(sids[0].as_i64().unwrap(), "alice".into()), (left[1].0, "bob".into())]);
    let hashes: i64 =
        tx(&a, async |c| Ok(c.query_row("SELECT COUNT(*) FROM photo_hashes", (), |r| r.get(0)).await?)).await.unwrap();
    assert_eq!(hashes, 2);
}

#[tokio::test]
async fn catalogue_can_be_browsed_by_make_and_searched() {
    let a = setup().await;
    let t = user(&a, "alice").await;
    let (_, v) = identify(&a, &t, &[photo(true, 1)]).await;
    claim(&a, &t, &v["sighting_id"], "toyota-land-cruiser-j70").await;
    let makes = get(&a, "/v1/pokedex/makes", &t).await.1;
    let toyota = makes.as_array().unwrap().iter().find(|m| m["make"] == "Toyota").unwrap();
    assert_eq!((&toyota["total"], &toyota["caught"]), (&json!(8), &json!(1)));
    assert_eq!(makes.as_array().unwrap().iter().map(|m| m["total"].as_i64().unwrap()).sum::<i64>(), 24);
    let dex = get(&a, "/v1/pokedex?make=Toyota", &t).await.1;
    assert!(dex.as_array().unwrap().len() == 8 && dex.as_array().unwrap().iter().all(|v| v["make"] == "Toyota"));
    let hits = |q: &str| {
        let (a, t, q) = (a.clone(), t.clone(), q.to_string());
        async move { get(&a, &format!("/v1/vehicles?q={q}"), &t).await }
    };
    let (s, r) = hits("land%20cru").await;
    assert!(
        s == StatusCode::OK
            && r.as_array().unwrap().len() >= 4
            && r.as_array().unwrap().iter().all(|v| v["model"] == "Land Cruiser"),
        "{r}"
    );
    assert_eq!(hits("ruiser").await.1, json!([]), "words match from their start");
    // LIKE wildcards are literal text, not patterns.
    assert_eq!(hits("%25").await.0, StatusCode::BAD_REQUEST);
    assert_eq!(hits("_").await.0, StatusCode::BAD_REQUEST);
    assert_eq!(hits("").await.0, StatusCode::BAD_REQUEST);
    assert_eq!(hits(&"a".repeat(61)).await.0, StatusCode::BAD_REQUEST);
}

/// A database made by the previous release opens, gains the new columns, and has its claimed photos in the band index.
#[tokio::test]
async fn old_databases_are_migrated() {
    let dir = std::env::temp_dir().join(format!("autodex-migrate-{}", std::process::id()));
    std::fs::create_dir_all(&dir).unwrap();
    let path = dir.join("old.db");
    let _ = std::fs::remove_file(&path);
    let path = path.to_str().unwrap();
    {
        let c = libsql::Builder::new_local(path).build().await.unwrap().connect().unwrap();
        c.execute_batch(include_str!("fixtures/schema_v0.sql")).await.unwrap();
        c.execute_batch("INSERT INTO users (id, username, password_hash, created_at) VALUES (1, 'old', 'x', 0);
            INSERT INTO sightings (id, user_id, region, created_at, predictions, known, claimed_at) VALUES (1, 1, 'gcc', 0, '[]', 1, 5), (2, 1, 'gcc', 0, '[]', 1, NULL);
            INSERT INTO photo_hashes VALUES (1, -81985529216486896, 0), (2, 42, 0);").await.unwrap();
    }
    for _ in 0..2 {
        // twice: the second open must not migrate again
        let db = open_db(Target::Local(path)).await.unwrap();
        let c = db.conn().await.unwrap();
        // Every migration ran, recorded both ways (the pragma for local tools, the meta row for Turso).
        assert_eq!(c.query_row("PRAGMA user_version", (), |r| r.get::<i64>(0)).await.unwrap(), 3);
        assert_eq!(
            c.query_row("SELECT value FROM meta WHERE key = 'schema'", (), |r| r.get::<i64>(0)).await.unwrap(),
            3
        );
        let keys: Vec<i64> = c.list("SELECT key FROM photo_bands ORDER BY key", (), |r| r.get(0)).await.unwrap();
        let mut want = autodex_server::game::band_keys(-81985529216486896).to_vec();
        want.sort();
        assert_eq!(keys, want, "only the claimed photo, all four bands");
        assert_eq!(c.query_row("SELECT region FROM users", (), |r| r.get::<Option<String>>(0)).await.unwrap(), None);
        let idx: String =
            c.query_row("SELECT sql FROM sqlite_master WHERE name = 'xp_user'", (), |r| r.get(0)).await.unwrap();
        assert!(idx.contains("reason"), "{idx}");
        assert!(
            c.query_row("SELECT COUNT(*) FROM sqlite_master WHERE name = 'photo_hashes_time'", (), |r| r.get::<i64>(0))
                .await
                .unwrap()
                == 0
        );
    }
    std::fs::remove_dir_all(&dir).unwrap();
}

#[tokio::test]
async fn sessions_are_capped_and_can_all_be_ended() {
    let a = setup().await;
    let first = user(&a, "alice").await;
    let mut toks = vec![first.clone()];
    for _ in 0..autodex_server::auth::MAX_SESSIONS {
        // Straight to the session code: the login route's own limit (6 per address and account) would stop the loop.
        let id: i64 = tx(&a, async |c| Ok(c.query_row("SELECT id FROM users", (), |r| r.get(0)).await?)).await.unwrap();
        tx(&a, async |c| Ok(c.execute("UPDATE sessions SET expires_at = expires_at - 10", ()).await?)).await.unwrap(); // older ones expire first
        toks.push(autodex_server::auth::session_for_test(&a, id).await);
    }
    let n: i64 =
        tx(&a, async |c| Ok(c.query_row("SELECT COUNT(*) FROM sessions", (), |r| r.get(0)).await?)).await.unwrap();
    assert_eq!(n, autodex_server::auth::MAX_SESSIONS);
    assert_eq!(get(&a, "/v1/me", &first).await.0, StatusCode::UNAUTHORIZED, "the oldest session ended");
    assert_eq!(get(&a, "/v1/me", toks.last().unwrap()).await.0, StatusCode::OK);
    assert_eq!(js(&a, "POST", "/v1/auth/logout-all", toks.last().unwrap(), json!({})).await.0, StatusCode::NO_CONTENT);
    for t in &toks {
        assert_eq!(get(&a, "/v1/me", t).await.0, StatusCode::UNAUTHORIZED);
    }
}

/// Claims race each other from many tasks at once. Each claim is one IMMEDIATE transaction behind the database lock, so
/// they cannot interleave: duplicate detection, the daily cap, the per-vehicle repeat limit and one-off achievements hold.
#[tokio::test(flavor = "multi_thread", worker_threads = 4)]
async fn concurrent_claims_cannot_bypass_limits() {
    let a = setup().await;
    let t = user(&a, "alice").await;
    // Same photo in 8 sightings: exactly one claim may succeed.
    let mut sids = vec![];
    for _ in 0..8 {
        sids.push(identify(&a, &t, &[photo(true, 90)]).await.1["sighting_id"].clone());
    }
    let runs = sids.iter().map(|s| {
        let (a, t, s) = (a.clone(), t.clone(), s.clone());
        tokio::spawn(async move { claim(&a, &t, &s, "toyota-land-cruiser-j70").await.0 })
    });
    let codes: Vec<StatusCode> = futures_join(runs).await;
    assert_eq!(codes.iter().filter(|c| **c == StatusCode::OK).count(), 1, "{codes:?}");
    // Distinct photos, 995 catch XP already today: total catch XP stays at the cap, and first_catch is paid once.
    let b = user(&a, "bob").await;
    tx(&a, async |c| Ok(c.execute("INSERT INTO xp_events (user_id, amount, reason, created_at) SELECT id, 995, 'catch', strftime('%s') FROM users WHERE username = 'bob'", ()).await?)).await.unwrap();
    let mut sids = vec![];
    for seed in 100..110 {
        sids.push(identify(&a, &b, &[photo(true, seed)]).await.1["sighting_id"].clone());
    }
    let runs = sids.iter().map(|s| {
        let (a, t, s) = (a.clone(), b.clone(), s.clone());
        tokio::spawn(async move { claim(&a, &t, &s, "toyota-land-cruiser-j70").await.0 })
    });
    let codes = futures_join(runs).await;
    let ok = codes.iter().filter(|c| **c == StatusCode::OK).count();
    let (catch, first, paid): (i64, i64, i64) = tx(&a, async |c| Ok(c.query_row("SELECT
        (SELECT SUM(amount) FROM xp_events x JOIN users u ON u.id = x.user_id WHERE u.username = 'bob' AND reason = 'catch'),
        (SELECT COUNT(*) FROM user_achievements k JOIN users u ON u.id = k.user_id WHERE u.username = 'bob' AND key = 'first_catch'),
        (SELECT COUNT(*) FROM xp_events x JOIN users u ON u.id = x.user_id WHERE u.username = 'bob' AND reason = 'catch')", (), |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?))).await?)).await.unwrap();
    assert!(ok >= 8, "distinct photos mostly succeed: {codes:?}");
    assert_eq!((catch, first), (1000, 1), "cap and one-off achievement held");
    assert!(paid <= 1 + 3, "the 995 seed plus at most 3 paid catches of one car: {paid}");
}

async fn futures_join<T>(h: impl Iterator<Item = tokio::task::JoinHandle<T>>) -> Vec<T> {
    let mut out = vec![];
    for j in h.collect::<Vec<_>>() {
        out.push(j.await.unwrap());
    }
    out
}

#[tokio::test]
async fn invitation_codes_gate_registration() {
    let db = open_db(Target::Local(":memory:")).await.unwrap();
    catalog::load(&db, Path::new("../taxonomy")).await.unwrap();
    let code = autodex_server::auth::new_invite().unwrap();
    assert!(code.len() == 14 && code.chars().filter(|c| *c == '-').count() == 2, "{code}");
    db.conn()
        .await
        .unwrap()
        .execute(
            "INSERT INTO invites (code_hash, uses_left, created_at) VALUES (?1, 2, 0)",
            [autodex_server::auth::invite_hash(&code)],
        )
        .await
        .unwrap();
    let a = app(db, None, None, Config { trust_proxy: true, require_invite: true, ..Default::default() });
    let reg = |n: &str, inv: Option<&str>| {
        let (a, body) = (a.clone(), json!({"username": n, "password": "correct horse", "invite": inv}));
        async move { js(&a, "POST", "/v1/auth/register", "", body).await.0 }
    };
    assert_eq!(get(&a, "/v1/about", "").await.1["registration"], "invite");
    assert_eq!(reg("alice", None).await, StatusCode::BAD_REQUEST); // (5 sign-ups an hour per address: this test uses exactly 5)
    // Case, spaces and dashes do not matter.
    assert_eq!(reg("alice", Some(&code.to_uppercase().replace('-', " "))).await, StatusCode::CREATED);
    // A taken username does not use the code up.
    assert_eq!(reg("ALICE", Some(&code)).await, StatusCode::CONFLICT);
    assert_eq!(reg("bob", Some(&code)).await, StatusCode::CREATED);
    assert_eq!(reg("carol", Some(&code)).await, StatusCode::BAD_REQUEST, "both uses gone");
    let left: i64 =
        tx(&a, async |c| Ok(c.query_row("SELECT uses_left FROM invites", (), |r| r.get(0)).await?)).await.unwrap();
    assert_eq!(left, 0);
    // An open server ignores the field.
    assert_eq!(get(&setup().await, "/v1/about", "").await.1["registration"], "open");
}

/// Serverless mode: the account limits live in the database, so they hold across instances (two apps sharing one
/// database here), the client address comes from the platform header, and no address or username is stored in clear.
#[tokio::test]
async fn shared_limits_hold_across_instances() {
    let dir = std::env::temp_dir().join(format!("autodex-shared-{}", std::process::id()));
    std::fs::create_dir_all(&dir).unwrap();
    let path = dir.join("s.db");
    let _ = std::fs::remove_file(&path);
    let path = path.to_str().unwrap();
    let cfg = || Config {
        limit_secret: Some(b"test secret".to_vec()),
        ip_header: Some("x-real-ip".into()),
        ..Default::default()
    };
    let db = open_db(Target::Local(path)).await.unwrap();
    catalog::load(&db, Path::new("../taxonomy")).await.unwrap();
    let a1 = app(db, None, None, cfg());
    let a2 = app(open_db(Target::Local(path)).await.unwrap(), None, None, cfg());
    let login = |a: &App, ip: &'static str| {
        let r = Request::builder()
            .method("POST")
            .uri("/v1/auth/login")
            .header("content-type", "application/json")
            .header("x-real-ip", ip)
            .header("x-forwarded-for", "9.9.9.9") // ignored: only the platform header counts
            .body(Body::from(json!({"username": "victim_name", "password": "wrong password"}).to_string()))
            .unwrap();
        let a = a.clone();
        async move { router(a).oneshot(r).await.unwrap().status() }
    };
    // 6 tries per address and account, wherever they land.
    for i in 0..6 {
        assert_eq!(login(if i % 2 == 0 { &a1 } else { &a2 }, "203.0.113.7").await, StatusCode::UNAUTHORIZED, "try {i}");
    }
    assert_eq!(login(&a1, "203.0.113.7").await, StatusCode::TOO_MANY_REQUESTS);
    assert_eq!(login(&a2, "203.0.113.7").await, StatusCode::TOO_MANY_REQUESTS);
    assert_eq!(login(&a2, "198.51.100.1").await, StatusCode::UNAUTHORIZED, "another address has its own bucket");
    let dump: Vec<Vec<u8>> =
        tx(&a1, async |c| c.list("SELECT key FROM rate_limits", (), |r| r.get(0)).await).await.unwrap();
    assert!(!dump.is_empty());
    for k in &dump {
        assert!(!k.windows(11).any(|w| w == b"203.0.113.7") && !k.windows(11).any(|w| w == b"victim_name"));
    }
    std::fs::remove_dir_all(&dir).unwrap();
}

/// The bucket statement refills over time and never goes above the burst.
#[tokio::test]
async fn shared_bucket_refills() {
    let db = open_db(Target::Local(":memory:")).await.unwrap();
    let c = db.conn().await.unwrap();
    let take = |t: f64| {
        let c = &c;
        async move { c.execute(autodex_server::limit::SHARED_BUCKET, params![vec![1u8], 2.0, t, 10.0]).await.unwrap() == 1 }
    };
    assert!(take(0.0).await && take(0.0).await && !take(0.0).await, "burst of 2");
    assert!(!take(4.9).await, "one token takes 5 s");
    assert!(take(5.1).await && !take(5.1).await);
    assert!(
        take(1000.0).await && take(1000.0).await && !take(1000.0).await,
        "a long wait refills to the burst, not beyond"
    );
}

/// With the development model a claim goes through every check but pays nothing: no XP, no achievements, and every
/// answer says it came from the development model.
#[tokio::test]
async fn development_claims_pay_nothing() {
    let db = open_db(Target::Local(":memory:")).await.unwrap();
    catalog::load(&db, Path::new("../taxonomy")).await.unwrap();
    let classes = ["toyota-land-cruiser-j70", "toyota-land-cruiser-j80", "nissan-patrol-y60", "ferrari-458"]
        .map(String::from)
        .to_vec();
    let a = app(
        db,
        Some(Box::new(Fake(Meta { classes, temperature: 1.0, threshold: 0.6, size: 224, note: None }))),
        None,
        Config { trust_proxy: true, development: true, ..Default::default() },
    );
    assert_eq!(get(&a, "/v1/about", "").await.1["development"], true);
    let t = user(&a, "alice").await;
    let (s, v) = identify(&a, &t, &[photo(true, 1)]).await;
    assert_eq!(s, StatusCode::OK, "{v}");
    assert_eq!(v["development"], true);
    let (s, c) = js(
        &a,
        "POST",
        &format!("/v1/sightings/{}/claim", v["sighting_id"]),
        &t,
        json!({"vehicle_id": "toyota-land-cruiser-j70"}),
    )
    .await;
    assert_eq!(s, StatusCode::OK, "{c}");
    assert_eq!(
        (c["xp_awarded"].as_i64(), c["development"].as_bool(), c["new_achievements"].as_array().map(Vec::len)),
        (Some(0), Some(true), Some(0))
    );
    let (_, me) = get(&a, "/v1/me", &t).await;
    assert_eq!(me["xp"], 0);
    assert_eq!(get(&a, "/v1/achievements", &t).await.1, json!([]));
    // The checks still hold: a second claim is refused, and so is the same photo again.
    assert_eq!(
        js(
            &a,
            "POST",
            &format!("/v1/sightings/{}/claim", v["sighting_id"]),
            &t,
            json!({"vehicle_id": "toyota-land-cruiser-j70"})
        )
        .await
        .0,
        StatusCode::CONFLICT
    );
    let (_, v2) = identify(&a, &t, &[photo(true, 1)]).await;
    assert_eq!(
        js(
            &a,
            "POST",
            &format!("/v1/sightings/{}/claim", v2["sighting_id"]),
            &t,
            json!({"vehicle_id": "toyota-land-cruiser-j70"})
        )
        .await
        .0,
        StatusCode::CONFLICT
    );
    // The normal test app (development off) still pays.
    let b = setup().await;
    assert_eq!(get(&b, "/v1/about", "").await.1["development"], false);
}

/// A database marked as test data stays marked, and the mark is visible to the start-up checks.
#[tokio::test]
async fn test_data_mark() {
    let db = open_db(Target::Local(":memory:")).await.unwrap();
    let c = db.conn().await.unwrap();
    assert!(!autodex_server::is_test_data(&c).await.unwrap());
    autodex_server::mark_test_data(&c).await.unwrap();
    autodex_server::mark_test_data(&c).await.unwrap();
    assert!(autodex_server::is_test_data(&c).await.unwrap());
}

/// A copy of the pilot taxonomy plus a small browse-only import, written to a temporary directory.
fn catalogue_dir(name: &str, with_alfa: bool) -> std::path::PathBuf {
    let d = std::env::temp_dir().join(format!("autodex-cat-{name}-{}", std::process::id()));
    std::fs::create_dir_all(d.join("catalogue")).unwrap();
    for f in ["vehicles.csv", "specs.csv", "variants.csv", "rarity.csv"] {
        std::fs::copy(Path::new("../taxonomy").join(f), d.join(f)).unwrap();
    }
    let mut v = String::from(
        "id,make,model,generation,year_from,year_to,body,origin,wikidata,commons\n\
        toyota-corolla-e210,Toyota,Corolla,E210,2018,,hatchback,Japan,Q55533476,Toyota Corolla (E210)\n\
        ford-model-t-runabout,Ford,\"Model T, Runabout\",,1909,1927,,United States,Q1000001,\n\
        citroen-ds,Citroën,DS,,1955,1975,sedan,France,Q1000002,\n",
    );
    if with_alfa {
        v.push_str("alfa-romeo-159,Alfa Romeo,159,,2005,2011,sedan,Italy,Q1610,\n");
    }
    std::fs::write(d.join("catalogue/vehicles.csv"), v).unwrap();
    std::fs::write(d.join("catalogue/aliases.csv"), "vehicle_id,alias\ntoyota-corolla-e210,Toyota Levin\n").unwrap();
    std::fs::write(
        d.join("catalogue/specs.csv"),
        "vehicle_id,key,value,source\ntoyota-corolla-e210,Length,\"4,630 mm\",https://www.wikidata.org/wiki/Q55533476\n\
        citroen-ds,Length,\"4,800 mm\",\n",
    )
    .unwrap();
    std::fs::write(
        d.join("catalogue/related.csv"),
        "vehicle_id,related_id,relation\ncitroen-ds,ford-model-t-runabout,based_on\n",
    )
    .unwrap();
    std::fs::write(
        d.join("catalogue/pilot_wikidata.csv"),
        "vehicle_id,wikidata,origin\ntoyota-land-cruiser-j70,Q1062386,Japan\n",
    )
    .unwrap();
    d
}

/// The imported catalogue is browse-only: listed, paged, searched and correctable, never offered by the model, and
/// labelled as not recognisable. Vehicles that leave the import are retired, not deleted.
#[tokio::test]
async fn imported_catalogue_is_browse_only_paged_and_searchable() {
    let a = setup().await;
    let d = catalogue_dir("browse", true);
    assert_eq!(catalog::load(&a.db, &d).await.unwrap(), 28);
    let t = user(&a, "alice").await;
    let makes = get(&a, "/v1/pokedex/makes", &t).await.1;
    let toyota = makes.as_array().unwrap().iter().find(|m| m["make"] == "Toyota").unwrap();
    assert_eq!(
        (&toyota["total"], &toyota["recognisable"], &toyota["origin"]),
        (&json!(9), &json!(2), &json!("Japan")),
        "{toyota}"
    );
    assert_eq!(makes.as_array().unwrap().iter().map(|m| m["total"].as_i64().unwrap()).sum::<i64>(), 28);
    let dex = get(&a, "/v1/pokedex?make=Toyota", &t).await.1;
    let rec = |id: &str| dex.as_array().unwrap().iter().find(|v| v["id"] == id).unwrap()["recognisable"].clone();
    assert_eq!((rec("toyota-land-cruiser-j70"), rec("toyota-corolla-e210")), (json!(true), json!(false)));
    // Keyset pages cover everything once, in order.
    let (mut all, mut after) = (vec![], String::new());
    loop {
        let page = get(&a, &format!("/v1/pokedex?limit=10{after}"), &t).await.1;
        let p = page.as_array().unwrap().clone();
        all.extend(p.iter().map(|v| v["id"].as_str().unwrap().to_string()));
        if p.len() < 10 {
            break;
        }
        after = format!("&after={}", p.last().unwrap()["id"].as_str().unwrap());
    }
    let mut uniq = all.clone();
    uniq.sort();
    uniq.dedup();
    assert_eq!((all.len(), uniq.len()), (28, 28));
    assert_eq!(get(&a, "/v1/pokedex?recognisable=1", &t).await.1.as_array().unwrap().len(), 4);
    assert_eq!(get(&a, "/v1/pokedex?limit=0", &t).await.0, StatusCode::BAD_REQUEST);
    assert_eq!(get(&a, "/v1/pokedex?after=nope", &t).await.0, StatusCode::BAD_REQUEST);
    // Search: aliases, folded accents, comma names, make filter; recognisable vehicles first.
    let ids =
        |r: Value| r.as_array().unwrap().iter().map(|v| v["id"].as_str().unwrap().to_string()).collect::<Vec<_>>();
    assert_eq!(ids(get(&a, "/v1/vehicles?q=levin", &t).await.1), ["toyota-corolla-e210"]);
    assert_eq!(ids(get(&a, "/v1/vehicles?q=citroen", &t).await.1), ["citroen-ds"]);
    assert_eq!(ids(get(&a, "/v1/vehicles?q=runabout%20model", &t).await.1), ["ford-model-t-runabout"]);
    let toy = get(&a, "/v1/vehicles?q=toyota", &t).await.1;
    assert_eq!(toy[0]["recognisable"], json!(true));
    assert_eq!(toy.as_array().unwrap().last().unwrap()["recognisable"], json!(false));
    assert!(ids(get(&a, "/v1/vehicles?q=e210&make=Ford", &t).await.1).is_empty());
    // Details say where the data came from and that the model cannot name it.
    let v = get(&a, "/v1/vehicles/toyota-corolla-e210", &t).await.1;
    assert_eq!(
        (&v["recognisable"], &v["catalogue_source"], &v["aliases"]),
        (&json!(false), &json!("wikidata"), &json!(["Toyota Levin"]))
    );
    assert_eq!(
        (&v["specs"][0]["value"], &v["wikidata"]),
        (&json!("4,630 mm"), &json!("https://www.wikidata.org/wiki/Q55533476"))
    );
    let ds = get(&a, "/v1/vehicles/citroen-ds", &t).await.1;
    assert_eq!(ds["related"][0]["id"], json!("ford-model-t-runabout"));
    // An imported spec with an empty source is credited to the vehicle's own Wikidata page.
    assert_eq!(ds["specs"][0]["source"], json!("https://www.wikidata.org/wiki/Q1000002"));
    assert_eq!(
        get(&a, "/v1/vehicles/toyota-land-cruiser-j70", &t).await.1["wikidata"],
        json!("https://www.wikidata.org/wiki/Q1062386")
    );
    // A catalogue-only vehicle can be reached through a correction, as before.
    let (_, s) = identify(&a, &t, &[photo(false, 77)]).await;
    assert_eq!(
        js(
            &a,
            "POST",
            &format!("/v1/sightings/{}/correction", s["sighting_id"]),
            &t,
            json!({"vehicle_id": "alfa-romeo-159"})
        )
        .await
        .0,
        StatusCode::CREATED
    );
    // Leaving the import retires: gone from lists and search, refused for new corrections, still readable.
    let d2 = catalogue_dir("retire", false);
    assert_eq!(catalog::load(&a.db, &d2).await.unwrap(), 27);
    assert!(ids(get(&a, "/v1/vehicles?q=alfa", &t).await.1).is_empty());
    assert!(get(&a, "/v1/pokedex/makes", &t).await.1.as_array().unwrap().iter().all(|m| m["make"] != "Alfa Romeo"));
    assert_eq!(get(&a, "/v1/vehicles/alfa-romeo-159", &t).await.1["retired"], json!(true));
    let (_, s) = identify(&a, &t, &[photo(false, 78)]).await;
    assert_eq!(
        js(
            &a,
            "POST",
            &format!("/v1/sightings/{}/correction", s["sighting_id"]),
            &t,
            json!({"vehicle_id": "alfa-romeo-159"})
        )
        .await
        .0,
        StatusCode::BAD_REQUEST
    );
    // Coming back un-retires it.
    assert_eq!(catalog::load(&a.db, &d).await.unwrap(), 28);
    assert_eq!(get(&a, "/v1/vehicles/alfa-romeo-159", &t).await.1["retired"], json!(false));
    for x in [d, d2] {
        std::fs::remove_dir_all(x).unwrap();
    }
}

/// Challenges list the sets a user has started; `?make=` lists every set of a manufacturer.
#[tokio::test]
async fn challenges_follow_the_garage_or_one_make() {
    let a = setup().await;
    let t = user(&a, "alice").await;
    assert_eq!(get(&a, "/v1/challenges", &t).await.1, json!([]));
    let toyota = get(&a, "/v1/challenges?make=Toyota", &t).await.1;
    assert!(
        toyota
            .as_array()
            .unwrap()
            .iter()
            .any(|c| c["key"] == "challenge:make:Toyota" && c["total"] == 8 && c["have"] == 0),
        "{toyota}"
    );
    let (_, v) = identify(&a, &t, &[photo(true, 1)]).await;
    claim(&a, &t, &v["sighting_id"], "toyota-land-cruiser-j70").await;
    let mine = get(&a, "/v1/challenges", &t).await.1;
    let keys: Vec<&str> = mine.as_array().unwrap().iter().map(|c| c["key"].as_str().unwrap()).collect();
    assert_eq!(keys, ["challenge:make:Toyota", "challenge:generation:Toyota Land Cruiser"], "{mine}");
    assert_eq!(mine[0]["have"], json!(1));
}

/// The real taxonomy, Wikidata import included, loads: ids unique, every spec sourced, every reference known.
#[tokio::test]
async fn real_taxonomy_with_import_loads() {
    let db = open_db(Target::Local(":memory:")).await.unwrap();
    let n = catalog::load(&db, Path::new("../taxonomy")).await.unwrap();
    assert!(n >= 24, "{n}");
    let c = db.conn().await.unwrap();
    let pilot: i64 =
        c.query_row("SELECT COUNT(*) FROM vehicles WHERE source = 'pilot'", (), |r| r.get(0)).await.unwrap();
    assert_eq!(pilot, 24, "the recognised list is unchanged by the import");
}
