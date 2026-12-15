//! The API contract between the server and the Android app (docs/API.md).
//!
//! Runs one scripted session against the real router, with the development fake model, and checks every answer against
//! `contracts/examples/*.json`: same status, same field names, same JSON types (a null on either side counts as "nullable").
//! The Android mock server (`dev/mock_server.py`) serves those same files, so the app can be built against them alone.
//!
//! Changing a response? Update the server, then regenerate and review the diff:
//!     AUTODEX_WRITE_CONTRACT=1 cargo test --test contract
use autodex_server::{
    App, Config, app, catalog,
    db::{Q, Target},
    devmodel::DevModel,
    open_db,
    routes::router,
    tx,
    vision::{Box4, PlateFinder},
};
use axum::{body::Body, http::Request};
use http_body_util::BodyExt;
use image::{ImageFormat, Rgb, RgbImage};
use serde_json::{Value, json};
use std::{
    io::Cursor,
    path::{Path, PathBuf},
};
use tower::ServiceExt;

struct FakePlates;
impl PlateFinder for FakePlates {
    fn plates(&self, _: &RgbImage) -> autodex_server::vision::Result<Vec<Box4>> {
        Ok(vec![[0.25, 0.5, 0.75, 0.625]])
    }
}

fn dir() -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR")).join("../contracts/examples")
}

/// Same structure: objects with the same keys, values of the same JSON type, null matching anything.
/// Arrays compare their first elements, so an empty example array accepts any list.
fn same_shape(a: &Value, b: &Value, at: &str, out: &mut Vec<String>) {
    match (a, b) {
        (Value::Null, _) | (_, Value::Null) => {}
        (Value::Object(x), Value::Object(y)) => {
            for k in x.keys().filter(|k| !y.contains_key(*k)) {
                out.push(format!("{at}.{k}: only in the server's answer"));
            }
            for k in y.keys().filter(|k| !x.contains_key(*k)) {
                out.push(format!("{at}.{k}: only in the contract"));
            }
            for (k, v) in x {
                if let Some(w) = y.get(k) {
                    same_shape(v, w, &format!("{at}.{k}"), out);
                }
            }
        }
        (Value::Array(x), Value::Array(y)) => {
            if let (Some(p), Some(q)) = (x.first(), y.first()) {
                same_shape(p, q, &format!("{at}[0]"), out)
            }
        }
        (Value::Number(_), Value::Number(_))
        | (Value::String(_), Value::String(_))
        | (Value::Bool(_), Value::Bool(_)) => {}
        _ => out.push(format!("{at}: type differs ({a} vs {b})")),
    }
}

/// Tokens are random; the examples show a fixed placeholder of the same length.
fn scrub(v: &mut Value) {
    match v {
        Value::Object(m) => {
            for (k, x) in m.iter_mut() {
                if k == "token" && x.is_string() {
                    *x = json!("0".repeat(64));
                } else {
                    scrub(x)
                }
            }
        }
        Value::Array(a) => a.iter_mut().for_each(scrub),
        _ => {}
    }
}

struct S {
    app: App,
    write: bool,
    failures: Vec<String>,
}

impl S {
    /// One exchange. `name` is the example file; `route` the path template documented in docs/API.md.
    async fn ex(
        &mut self,
        name: &str,
        method: &str,
        route: &str,
        path: &str,
        token: &str,
        body: Option<Value>,
    ) -> Value {
        let mut r = Request::builder().method(method).uri(path).header("authorization", format!("Bearer {token}"));
        let b = match &body {
            Some(v) => {
                r = r.header("content-type", "application/json");
                Body::from(v.to_string())
            }
            None => Body::empty(),
        };
        self.send(name, method, route, path, r.body(b).unwrap(), body).await
    }

    async fn identify(&mut self, name: &str, token: &str, colour: [u8; 3], seed: u64) -> Value {
        let im = RgbImage::from_fn(320, 240, |x, y| {
            let k = (((x / 16) * 7 + (y / 16) * 13) as u64 * seed % 23) as u8;
            Rgb(colour.map(|c| c.saturating_sub(k)))
        });
        let mut png = vec![];
        im.write_to(&mut Cursor::new(&mut png), ImageFormat::Png).unwrap();
        let mut b = b"--X\r\ncontent-disposition: form-data; name=\"photo\"; filename=\"a.png\"\r\n\r\n".to_vec();
        b.extend(png);
        b.extend(b"\r\n--X--\r\n");
        let r = Request::builder()
            .method("POST")
            .uri("/v1/identify")
            .header("authorization", format!("Bearer {token}"))
            .header("content-type", "multipart/form-data; boundary=X")
            .body(Body::from(b))
            .unwrap();
        self.send(
            name,
            "POST",
            "/v1/identify",
            "/v1/identify",
            r,
            Some(json!({ "multipart": "photo (1 to 4 JPEG/PNG/WebP files), optional region" })),
        )
        .await
    }

    async fn send(
        &mut self,
        name: &str,
        method: &str,
        route: &str,
        path: &str,
        r: Request<Body>,
        body: Option<Value>,
    ) -> Value {
        let resp = router(self.app.clone()).oneshot(r).await.unwrap();
        let status = resp.status().as_u16();
        let bytes = resp.into_body().collect().await.unwrap().to_bytes();
        let got: Value = if bytes.is_empty() { Value::Null } else { serde_json::from_slice(&bytes).unwrap() };
        let mut shown = got.clone();
        scrub(&mut shown);
        let file = dir().join(format!("{name}.json"));
        let mut ex = json!({ "method": method, "route": route, "path": path, "status": status, "response": shown });
        if let Some(b) = body {
            ex["request"] = b;
        }
        if self.write {
            std::fs::write(&file, serde_json::to_string_pretty(&ex).unwrap() + "\n").unwrap();
        } else {
            match std::fs::read(&file).ok().and_then(|b| serde_json::from_slice::<Value>(&b).ok()) {
                None => self.failures.push(format!("{name}: missing or unreadable {}", file.display())),
                Some(want) => {
                    if want["status"] != json!(status) {
                        self.failures.push(format!("{name}: status {status}, contract says {}", want["status"]));
                    }
                    if want["route"] != json!(route) || want["method"] != json!(method) {
                        self.failures.push(format!("{name}: route changed"));
                    }
                    let mut d = vec![];
                    same_shape(&got, &want["response"], name, &mut d);
                    self.failures.extend(d);
                }
            }
        }
        got
    }
}

#[tokio::test]
async fn responses_match_the_contract() {
    let db = open_db(Target::Local(":memory:")).await.unwrap();
    catalog::load_with(&db, Path::new(concat!(env!("CARGO_MANIFEST_DIR"), "/../taxonomy")), false).await.unwrap();
    let ids: Vec<String> =
        db.conn().await.unwrap().list("SELECT id FROM vehicles ORDER BY id", (), |r| r.get(0)).await.unwrap();
    let a = app(
        db,
        Some(Box::new(DevModel::new(ids))),
        Some(Box::new(FakePlates)),
        Config { model_version: Some("fake-dev".into()), ..Default::default() },
    );
    let write = std::env::var("AUTODEX_WRITE_CONTRACT").is_ok_and(|v| v == "1");
    if write {
        std::fs::create_dir_all(dir()).unwrap();
    }
    let mut s = S { app: a.clone(), write, failures: vec![] };
    let pw = "correct horse battery";

    s.ex("about", "GET", "/v1/about", "/v1/about", "", None).await;
    let alice = s
        .ex(
            "register",
            "POST",
            "/v1/auth/register",
            "/v1/auth/register",
            "",
            Some(json!({ "username": "alice", "password": pw })),
        )
        .await["token"]
        .as_str()
        .unwrap()
        .to_string();
    s.ex(
        "register_taken",
        "POST",
        "/v1/auth/register",
        "/v1/auth/register",
        "",
        Some(json!({ "username": "alice", "password": pw })),
    )
    .await;
    s.ex(
        "register_bob",
        "POST",
        "/v1/auth/register",
        "/v1/auth/register",
        "",
        Some(json!({ "username": "bob", "password": pw })),
    )
    .await;
    let bob = s
        .ex("login", "POST", "/v1/auth/login", "/v1/auth/login", "", Some(json!({ "username": "bob", "password": pw })))
        .await["token"]
        .as_str()
        .unwrap()
        .to_string();
    s.ex(
        "login_wrong_password",
        "POST",
        "/v1/auth/login",
        "/v1/auth/login",
        "",
        Some(json!({ "username": "bob", "password": "wrong password!" })),
    )
    .await;
    s.ex("unauthorized", "GET", "/v1/me", "/v1/me", "not-a-token", None).await;
    s.ex("set_region", "PUT", "/v1/me/region", "/v1/me/region", &alice, Some(json!({ "region": "gcc" }))).await;

    let known = s.identify("identify_known", &alice, [230, 30, 30], 3).await;
    let (sid, top) =
        (known["sighting_id"].as_i64().unwrap(), known["predictions"][0]["vehicle_id"].as_str().unwrap().to_string());
    s.ex(
        "claim",
        "POST",
        "/v1/sightings/{id}/claim",
        &format!("/v1/sightings/{sid}/claim"),
        &alice,
        Some(json!({ "vehicle_id": top, "variant_id": null })),
    )
    .await;
    s.ex(
        "claim_again",
        "POST",
        "/v1/sightings/{id}/claim",
        &format!("/v1/sightings/{sid}/claim"),
        &alice,
        Some(json!({ "vehicle_id": top })),
    )
    .await;
    let unknown = s.identify("identify_unknown", &alice, [120, 120, 120], 5).await;
    let uid = unknown["sighting_id"].as_i64().unwrap();
    s.ex(
        "correction",
        "POST",
        "/v1/sightings/{id}/correction",
        &format!("/v1/sightings/{uid}/correction"),
        &alice,
        Some(json!({ "vehicle_id": "ferrari-458", "note": "red, rear view" })),
    )
    .await;
    let other = s.identify("identify_known_2", &alice, [30, 30, 230], 7).await;
    s.ex(
        "delete_sighting",
        "DELETE",
        "/v1/sightings/{id}",
        &format!("/v1/sightings/{}", other["sighting_id"]),
        &alice,
        None,
    )
    .await;

    s.ex("me", "GET", "/v1/me", "/v1/me", &alice, None).await;
    s.ex("pokedex_make", "GET", "/v1/pokedex", "/v1/pokedex?make=Ferrari", &alice, None).await;
    s.ex("pokedex_makes", "GET", "/v1/pokedex/makes", "/v1/pokedex/makes", &alice, None).await;
    s.ex("vehicles_search", "GET", "/v1/vehicles", "/v1/vehicles?q=land%20cruiser", &alice, None).await;
    s.ex("vehicle", "GET", "/v1/vehicles/{id}", &format!("/v1/vehicles/{top}"), &alice, None).await;
    s.ex("garage", "GET", "/v1/garage", "/v1/garage", &alice, None).await;
    s.ex("challenges", "GET", "/v1/challenges", "/v1/challenges", &alice, None).await;
    s.ex("challenges_make", "GET", "/v1/challenges", "/v1/challenges?make=Nissan", &alice, None).await;
    s.ex("pokedex_page", "GET", "/v1/pokedex", "/v1/pokedex?limit=2&after=ferrari-458", &alice, None).await;
    s.ex("pokedex_recognisable", "GET", "/v1/pokedex", "/v1/pokedex?recognisable=1&limit=1", &alice, None).await;
    s.ex("vehicles_search_make", "GET", "/v1/vehicles", "/v1/vehicles?q=patrol&make=Nissan", &alice, None).await;
    s.ex("achievements", "GET", "/v1/achievements", "/v1/achievements", &alice, None).await;

    s.ex("friend_request", "POST", "/v1/friends", "/v1/friends", &alice, Some(json!({ "username": "bob" }))).await;
    s.ex("friend_accept", "POST", "/v1/friends/{name}/accept", "/v1/friends/alice/accept", &bob, None).await;
    s.ex("friends", "GET", "/v1/friends", "/v1/friends", &alice, None).await;
    s.ex("leaderboard", "GET", "/v1/leaderboard", "/v1/leaderboard", &alice, None).await;

    tx(&a, async |c| Ok(c.execute("UPDATE users SET is_moderator = 1 WHERE username = 'bob'", ()).await?))
        .await
        .unwrap();
    s.ex("mod_forbidden", "GET", "/v1/mod/corrections", "/v1/mod/corrections", &alice, None).await;
    let list = s.ex("mod_corrections", "GET", "/v1/mod/corrections", "/v1/mod/corrections", &bob, None).await;
    let kid = list[0]["id"].as_i64().unwrap();
    s.ex(
        "mod_review",
        "POST",
        "/v1/mod/corrections/{id}",
        &format!("/v1/mod/corrections/{kid}"),
        &bob,
        Some(json!({ "approve": true, "vehicle_id": null })),
    )
    .await;

    s.ex("friend_remove", "DELETE", "/v1/friends/{name}", "/v1/friends/bob", &alice, None).await;
    let alice = s
        .ex(
            "change_password",
            "POST",
            "/v1/auth/password",
            "/v1/auth/password",
            &alice,
            Some(json!({ "password": pw, "new_password": "another good password" })),
        )
        .await["token"]
        .as_str()
        .unwrap()
        .to_string();
    s.ex("logout", "POST", "/v1/auth/logout", "/v1/auth/logout", &bob, None).await;
    s.ex("logout_all", "POST", "/v1/auth/logout-all", "/v1/auth/logout-all", &alice, None).await;
    let carol = s
        .ex(
            "register_carol",
            "POST",
            "/v1/auth/register",
            "/v1/auth/register",
            "",
            Some(json!({ "username": "carol", "password": pw })),
        )
        .await["token"]
        .as_str()
        .unwrap()
        .to_string();
    s.ex("delete_me", "DELETE", "/v1/me", "/v1/me", &carol, Some(json!({ "password": pw }))).await;

    assert!(
        s.failures.is_empty(),
        "the API no longer matches contracts/examples (see docs/API.md):\n{}",
        s.failures.join("\n")
    );
}
