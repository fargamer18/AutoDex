use crate::db::{self, Connection, Q, params};
use crate::{
    App,
    auth::{self, ClientIp, Token, User},
    catalog,
    error::{Error, Result},
    game, now, tx, vision,
};
use axum::{
    Json, Router,
    extract::{DefaultBodyLimit, Multipart, Path, Query, State},
    http::StatusCode,
    routing::{delete, get, post, put},
};
use serde::Deserialize;
use serde_json::{Value, json};

const REGIONS: [&str; 5] = ["gcc", "europe", "north_america", "asia_pacific", "global"];
const MAX_PHOTOS: usize = 4;

pub fn router(app: App) -> Router {
    Router::new()
        .route("/v1/identify", post(identify).layer(DefaultBodyLimit::max(vision::MAX_UPLOAD)))
        .route("/health", get(|| async { "ok" }))
        .route("/v1/about", get(about))
        .route("/v1/auth/register", post(register))
        .route("/v1/auth/login", post(login))
        .route("/v1/auth/logout", post(logout))
        .route("/v1/auth/password", post(change_password))
        .route("/v1/auth/logout-all", post(logout_all))
        .route("/v1/me", get(me).delete(delete_me))
        .route("/v1/me/region", put(set_region))
        .route("/v1/pokedex", get(pokedex))
        .route("/v1/pokedex/makes", get(makes))
        .route("/v1/vehicles", get(search))
        .route("/v1/vehicles/{id}", get(vehicle))
        .route("/v1/garage", get(garage))
        .route("/v1/challenges", get(challenges))
        .route("/v1/achievements", get(achievements))
        .route("/v1/sightings/{id}/claim", post(claim))
        .route("/v1/sightings/{id}/correction", post(correct))
        .route("/v1/sightings/{id}", delete(delete_sighting))
        .route("/v1/friends", get(friends).post(add_friend))
        .route("/v1/friends/{name}/accept", post(accept_friend))
        .route("/v1/friends/{name}", delete(remove_friend))
        .route("/v1/leaderboard", get(leaderboard))
        .route("/v1/mod/corrections", get(mod_list))
        .route("/v1/mod/corrections/{id}", post(mod_review))
        .layer(DefaultBodyLimit::max(16384))
        .with_state(app)
}

#[derive(Deserialize)]
struct Creds {
    username: String,
    password: String,
    #[serde(default)]
    invite: Option<String>,
}

async fn register(
    State(app): State<App>,
    ClientIp(ip): ClientIp,
    Json(c): Json<Creds>,
) -> Result<(StatusCode, Json<Value>)> {
    crate::limit::check(&app, format!("r{ip}"), 5.0, 3600.0).await?;
    Ok((StatusCode::CREATED, Json(json!({ "token": auth::register(&app, c.username, c.password, c.invite).await? }))))
}

async fn login(State(app): State<App>, ClientIp(ip): ClientIp, Json(c): Json<Creds>) -> Result<Json<Value>> {
    if !auth::valid_username(&c.username) {
        return Err(Error::Unauthorized);
    }
    // Per address and per (address, account). No account-wide lockout: that would let anyone lock out a victim.
    crate::limit::check(&app, format!("l{ip}"), 20.0, 600.0).await?;
    crate::limit::check(&app, format!("l{ip}/{}", c.username.to_lowercase()), 6.0, 600.0).await?;
    Ok(Json(json!({ "token": auth::login(&app, c.username, c.password).await? })))
}

async fn logout(State(app): State<App>, Token(h): Token) -> Result<StatusCode> {
    tx(&app, async move |c| Ok(c.execute("DELETE FROM sessions WHERE token_hash = ?1", [h]).await?)).await?;
    Ok(StatusCode::NO_CONTENT)
}

/// Ends every session of the account, this one included: "sign out everywhere".
async fn logout_all(State(app): State<App>, u: User) -> Result<StatusCode> {
    tx(&app, async move |c| Ok(c.execute("DELETE FROM sessions WHERE user_id = ?1", [u.id]).await?)).await?;
    Ok(StatusCode::NO_CONTENT)
}

async fn about(State(app): State<App>) -> Json<Value> {
    Json(
        json!({ "recognition": app.classifier.is_some(), "plate_hiding": app.plates.is_some(), "model_note": app.classifier.as_ref().and_then(|c| c.meta().note.clone()), "classes": app.classifier.as_ref().map_or(0, |c| c.meta().classes.iter().filter(|c| *c != vision::OTHER).count()), "donation_url": app.cfg.donation_url, "regions": REGIONS,
        "registration": if app.cfg.require_invite { "invite" } else { "open" }, "model_version": app.cfg.model_version,
        // True when the development model answers: identifications mean nothing and claims pay no XP.
        "development": app.cfg.development }),
    )
}

async fn me(State(app): State<App>, u: User) -> Result<Json<Value>> {
    tx(&app, async move |c| {
        let xp = game::xp(c, u.id).await?;
        let (name, unique, region, at): (String, i64, Option<String>, Option<i64>) = c.query_row("SELECT username, (SELECT COUNT(DISTINCT vehicle_id) FROM sightings WHERE user_id = ?1 AND claimed_at IS NOT NULL), region, region_at FROM users WHERE id = ?1", [u.id], |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?, r.get(3)?))).await?;
        Ok(Json(json!({ "username": name, "xp": xp, "level": game::level(xp), "unique_vehicles": unique, "moderator": u.moderator,
            "region": region, "region_change_after": at.map(|t| t + game::REGION_CHANGE_SECS) })))
    }).await
}

#[derive(Deserialize)]
struct Password {
    password: String,
}

/// Needs the password as well as the session, so a stolen token cannot erase the account.
async fn delete_me(State(app): State<App>, u: User, Json(q): Json<Password>) -> Result<StatusCode> {
    crate::limit::check(&app, format!("p{}", u.id), 5.0, 3600.0).await?;
    auth::confirm(&app, u.id, q.password).await?;
    tx(&app, async move |c| Ok(c.execute("DELETE FROM users WHERE id = ?1", [u.id]).await?)).await?;
    Ok(StatusCode::NO_CONTENT)
}

#[derive(Deserialize)]
struct NewPassword {
    password: String,
    new_password: String,
}

async fn change_password(State(app): State<App>, u: User, Json(q): Json<NewPassword>) -> Result<Json<Value>> {
    crate::limit::check(&app, format!("p{}", u.id), 5.0, 3600.0).await?;
    Ok(Json(json!({ "token": auth::change_password(&app, u.id, q.password, q.new_password).await? })))
}

#[derive(Deserialize)]
struct RegionReq {
    region: String,
}

/// The region sets game tiers, and tiers differ by region, so it is part of the account and changes at most once a week.
/// Before, each identification named its own region and a user could pick whichever paid most.
async fn set_region(State(app): State<App>, u: User, Json(q): Json<RegionReq>) -> Result<Json<Value>> {
    if !REGIONS.contains(&q.region.as_str()) {
        return Err(Error::Bad("unknown region"));
    }
    tx(&app, async move |c| {
        let (cur, at): (Option<String>, Option<i64>) = c
            .query_row("SELECT region, region_at FROM users WHERE id = ?1", [u.id], |r| Ok((r.get(0)?, r.get(1)?)))
            .await?;
        if cur.as_deref() == Some(q.region.as_str()) {
            return Ok(Json(json!({ "region": cur, "region_change_after": at.map(|t| t + game::REGION_CHANGE_SECS) })));
        }
        if cur.is_some() && at.is_some_and(|t| now() - t < game::REGION_CHANGE_SECS) {
            return Err(Error::Conflict("the region can change once a week"));
        }
        c.execute(
            "UPDATE users SET region = ?2, region_at = ?3 WHERE id = ?1",
            params![u.id, q.region.as_str(), now()],
        )
        .await?;
        Ok(Json(json!({ "region": q.region, "region_change_after": now() + game::REGION_CHANGE_SECS })))
    })
    .await
}

/// The region to use for an identification. The first one named becomes the account's region.
async fn resolve_region(c: &Connection, user: i64, asked: Option<String>) -> Result<String> {
    let cur: Option<String> = c.query_row("SELECT region FROM users WHERE id = ?1", [user], |r| r.get(0)).await?;
    match (asked, cur) {
        (Some(a), Some(c)) if a != c => Err(Error::Conflict("this account's region is different; change it under Me")),
        (Some(a), None) => {
            c.execute("UPDATE users SET region = ?2, region_at = ?3 WHERE id = ?1", params![user, a.as_str(), now()])
                .await?;
            Ok(a)
        }
        (_, Some(c)) => Ok(c),
        (None, None) => Ok("global".into()),
    }
}

async fn list(
    c: &Connection,
    sql: &str,
    p: impl libsql::params::IntoParams,
    f: impl FnMut(&db::Row) -> libsql::Result<Value>,
) -> Result<Json<Value>> {
    Ok(Json(Value::Array(c.list(sql, p, f).await?)))
}

/// The loaded model's class names as a JSON array, for `json_each` in queries: a vehicle is recognisable exactly when the
/// model can name it. Empty when no model is loaded.
fn classes(app: &App) -> String {
    Value::from(
        app.classifier
            .as_ref()
            .map_or(vec![], |c| c.meta().classes.iter().filter(|c| *c != vision::OTHER).cloned().collect::<Vec<_>>()),
    )
    .to_string()
}

const PAGE: i64 = 200;
const PAGE_MAX: i64 = 500;

#[derive(Deserialize)]
struct DexQuery {
    make: Option<String>,
    recognisable: Option<u8>,
    after: Option<String>,
    limit: Option<i64>,
}

/// Catalogue pages in a stable order (make, model, first year). `make` filters to one manufacturer, `recognisable=1` to
/// the vehicles the model can name, `after` continues after that vehicle id, `limit` is 1 to 500 (default 200). A client
/// that gets `limit` rows asks again with `after` = the last id. Retired vehicles are left out.
async fn pokedex(State(app): State<App>, u: User, Query(q): Query<DexQuery>) -> Result<Json<Value>> {
    let limit = q.limit.unwrap_or(PAGE);
    if !(1..=PAGE_MAX).contains(&limit) {
        return Err(Error::Bad("limit must be 1 to 500"));
    }
    let cls = classes(&app);
    tx(&app, async move |c| {
        let after: String = match &q.after {
            Some(id) => c.query_opt("SELECT sort_key FROM vehicles WHERE id = ?1", [id.as_str()], |r| r.get(0)).await?.ok_or(Error::Bad("unknown vehicle in after"))?,
            None => String::new(),
        };
        list(c, "SELECT v.id, v.make, v.model, v.generation, v.year_from, v.year_to, v.body, v.origin,
            v.id IN (SELECT value FROM json_each(?5)), (SELECT COUNT(*) FROM sightings s WHERE s.vehicle_id = v.id AND s.user_id = ?1 AND s.claimed_at IS NOT NULL),
            (SELECT MIN(s.claimed_at) FROM sightings s WHERE s.vehicle_id = v.id AND s.user_id = ?1 AND s.claimed_at IS NOT NULL)
            FROM vehicles v WHERE v.retired_at IS NULL AND (?2 IS NULL OR v.make = ?2) AND v.sort_key > ?3
              AND (?6 = 0 OR v.id IN (SELECT value FROM json_each(?5)))
            ORDER BY v.sort_key LIMIT ?4",
            params![u.id, q.make, after, limit, cls, q.recognisable.unwrap_or(0) as i64], |r| Ok(json!({
            "id": r.get::<String>(0)?, "make": r.get::<String>(1)?, "model": r.get::<String>(2)?, "generation": r.get::<String>(3)?,
            "year_from": r.get::<Option<i64>>(4)?, "year_to": r.get::<Option<i64>>(5)?, "body": r.get::<String>(6)?, "origin": r.get::<Option<String>>(7)?,
            "recognisable": r.get::<i64>(8)? == 1, "times_caught": r.get::<i64>(9)?, "first_caught_at": r.get::<Option<i64>>(10)? }))).await
    }).await
}

/// One row per manufacturer: vehicles in the catalogue, how many the model can name, how many this user has caught, and
/// the country of origin most of its vehicles have in Wikidata. Reads the per-make table the loader keeps, the user's own
/// catches and the model's classes; never the whole catalogue.
async fn makes(State(app): State<App>, u: User) -> Result<Json<Value>> {
    let cls = classes(&app);
    tx(&app, async move |c| list(c, "WITH rec AS (SELECT v.make, COUNT(*) AS n FROM json_each(?2) j JOIN vehicles v ON v.id = j.value WHERE v.retired_at IS NULL GROUP BY v.make),
            caught AS (SELECT v.make, COUNT(DISTINCT s.vehicle_id) AS n FROM sightings s JOIN vehicles v ON v.id = s.vehicle_id
                       WHERE s.user_id = ?1 AND s.claimed_at IS NOT NULL AND v.retired_at IS NULL GROUP BY v.make)
        SELECT m.make, m.total, m.origin, coalesce(rec.n, 0), coalesce(caught.n, 0) FROM catalogue_makes m
        LEFT JOIN rec ON rec.make = m.make LEFT JOIN caught ON caught.make = m.make ORDER BY m.make", params![u.id, cls], |r| Ok(json!({ "make": r.get::<String>(0)?, "total": r.get::<i64>(1)?,
            "origin": r.get::<Option<String>>(2)?, "recognisable": r.get::<i64>(3)?, "caught": r.get::<i64>(4)? }))).await).await
}

#[derive(Deserialize)]
struct SearchQuery {
    q: String,
    make: Option<String>,
}

/// Name search for pickers, at most 30 results, recognisable vehicles first. Each query word must be the start of a word
/// of the make, model, generation or an alias (market names from Wikidata), accents ignored. `make` narrows to one
/// manufacturer. Uses the term index, so it reads the matching rows only.
async fn search(State(app): State<App>, _u: User, Query(q): Query<SearchQuery>) -> Result<Json<Value>> {
    if q.q.chars().count() > 60 {
        return Err(Error::Bad("give 1 to 60 characters"));
    }
    let mut words = catalog::terms(&q.q);
    words.truncate(4);
    if words.is_empty() {
        return Err(Error::Bad("give 1 to 60 characters"));
    }
    // The longest word drives the index range: it matches the fewest terms.
    words.sort_by_key(|w| std::cmp::Reverse(w.len()));
    let cls = classes(&app);
    tx(&app, async move |c| {
        // Terms are lower-case ASCII letters and digits, all below '~', so [w, w~) is exactly "starts with w".
        let more: String = (1..words.len()).map(|i| format!(" AND EXISTS (SELECT 1 FROM vehicle_terms t WHERE t.vehicle_id = v.id AND t.term >= ?{a} AND t.term < ?{a} || '~')", a = 4 + i)).collect();
        let sql = format!("SELECT DISTINCT v.id, v.make, v.model, v.generation, v.year_from, v.year_to, v.id IN (SELECT value FROM json_each(?2)) AS rec, v.sort_key
            FROM vehicle_terms t0 JOIN vehicles v ON v.id = t0.vehicle_id
            WHERE t0.term >= ?4 AND t0.term < ?4 || '~' AND v.retired_at IS NULL AND (?3 IS NULL OR v.make = ?3){more}
            ORDER BY rec DESC, v.sort_key LIMIT ?1");
        let p: Vec<db::Value> = [30i64.into(), cls.into(), q.make.map_or(db::Value::Null, Into::into)].into_iter().chain(words.iter().map(|w| w.clone().into())).collect();
        list(c, &sql, p, |r| Ok(json!({ "id": r.get::<String>(0)?, "make": r.get::<String>(1)?, "model": r.get::<String>(2)?,
            "generation": r.get::<String>(3)?, "year_from": r.get::<Option<i64>>(4)?, "year_to": r.get::<Option<i64>>(5)?, "recognisable": r.get::<i64>(6)? == 1 }))).await
    }).await
}

async fn vehicle(State(app): State<App>, _u: User, Path(id): Path<String>) -> Result<Json<Value>> {
    let recognisable = app.classifier.as_ref().is_some_and(|c| c.meta().classes.contains(&id));
    tx(&app, async move |c| {
        let mut v = c.query_row("SELECT make, model, generation, year_from, year_to, body, origin, wikidata, source, retired_at FROM vehicles WHERE id = ?1", [id.as_str()], |r| Ok(json!({
            "id": id, "make": r.get::<String>(0)?, "model": r.get::<String>(1)?, "generation": r.get::<String>(2)?,
            "year_from": r.get::<Option<i64>>(3)?, "year_to": r.get::<Option<i64>>(4)?, "body": r.get::<String>(5)?,
            "origin": r.get::<Option<String>>(6)?, "wikidata": r.get::<Option<String>>(7)?.map(|q| format!("https://www.wikidata.org/wiki/{q}")),
            "catalogue_source": r.get::<String>(8)?, "retired": r.get::<Option<i64>>(9)?.is_some() }))).await?;
        v["recognisable"] = json!(recognisable);
        v["specs"] = list(c, "SELECT key, value, source FROM specs WHERE vehicle_id = ?1", [id.as_str()], |r| Ok(json!({ "key": r.get::<String>(0)?, "value": r.get::<String>(1)?, "source": r.get::<String>(2)? }))).await?.0;
        v["variants"] = list(c, "SELECT id, name FROM variants WHERE vehicle_id = ?1 ORDER BY name", [id.as_str()], |r| Ok(json!({ "id": r.get::<String>(0)?, "name": r.get::<String>(1)? }))).await?.0;
        v["aliases"] = list(c, "SELECT alias FROM vehicle_aliases WHERE vehicle_id = ?1 ORDER BY alias", [id.as_str()], |r| Ok(json!(r.get::<String>(0)?))).await?.0;
        v["related"] = list(c, "SELECT r.related_id, r.relation, w.make, w.model, w.generation FROM vehicle_related r JOIN vehicles w ON w.id = r.related_id WHERE r.vehicle_id = ?1 ORDER BY w.sort_key",
            [id.as_str()], |r| Ok(json!({ "id": r.get::<String>(0)?, "relation": r.get::<String>(1)?, "make": r.get::<String>(2)?, "model": r.get::<String>(3)?, "generation": r.get::<String>(4)? }))).await?.0;
        v["rarity"] = list(c, "SELECT region, tier FROM rarity WHERE vehicle_id = ?1", [id.as_str()], |r| Ok(json!({ "region": r.get::<String>(0)?, "tier": r.get::<i64>(1)? }))).await?.0;
        // Tiers are a game rule we chose, not measured rarity. Clients must say so.
        v["rarity_basis"] = json!("editorial");
        Ok(Json(v))
    }).await
}

async fn garage(State(app): State<App>, u: User) -> Result<Json<Value>> {
    tx(&app, async move |c| list(c, "SELECT s.id, s.vehicle_id, v.make, v.model, v.generation, s.variant_id, s.region, s.claimed_at FROM sightings s JOIN vehicles v ON v.id = s.vehicle_id
        WHERE s.user_id = ?1 AND s.claimed_at IS NOT NULL ORDER BY s.claimed_at DESC, s.id DESC LIMIT 500", [u.id], |r| Ok(json!({
        "sighting_id": r.get::<i64>(0)?, "vehicle_id": r.get::<String>(1)?, "make": r.get::<String>(2)?, "model": r.get::<String>(3)?, "generation": r.get::<String>(4)?,
        "variant_id": r.get::<Option<String>>(5)?, "region": r.get::<String>(6)?, "claimed_at": r.get::<i64>(7)? }))).await).await
}

#[derive(Deserialize)]
struct ChallengeQuery {
    make: Option<String>,
}

/// Sets the user has started, or every set of one manufacturer with `?make=`: a full list is thousands long.
async fn challenges(State(app): State<App>, u: User, Query(q): Query<ChallengeQuery>) -> Result<Json<Value>> {
    tx(&app, async move |c| Ok(Json(json!(game::challenges(c, u.id, q.make.as_deref()).await?)))).await
}

async fn achievements(State(app): State<App>, u: User) -> Result<Json<Value>> {
    tx(&app, async move |c| {
        list(c, "SELECT key, earned_at FROM user_achievements WHERE user_id = ?1 ORDER BY earned_at", [u.id], |r| {
            Ok(json!({ "key": r.get::<String>(0)?, "earned_at": r.get::<i64>(1)? }))
        })
        .await
    })
    .await
}

/// `plates` in the answer lists, per photo, the boxes the phone must hide; null means no detector is installed. Boxes are not stored.
/// Multipart: `region` (optional, before or after photos) and 1-4 `photo` parts showing the same car from different angles.
async fn identify(State(app): State<App>, u: User, mut form: Multipart) -> Result<Json<Value>> {
    if app.classifier.is_none() {
        return Err(Error::Unavailable("no recognition model installed"));
    }
    crate::limit::check(&app, format!("i{}", u.id), 20.0, 300.0).await?;
    // Taken before buffering, so waiting uploads stay in the socket instead of in memory.
    let _upload = app.upload_slots.acquire().await.map_err(|e| Error::Internal(e.to_string()))?;
    let read = async {
        let (mut region, mut photos) = (None, vec![]);
        while let Some(f) = form.next_field().await.map_err(|_| Error::Bad("malformed upload"))? {
            match f.name() {
                Some("region") => region = Some(f.text().await.map_err(|_| Error::Bad("malformed upload"))?),
                Some("photo") => {
                    if photos.len() == MAX_PHOTOS {
                        return Err(Error::Bad("at most 4 photos"));
                    }
                    let b = f.bytes().await.map_err(|_| Error::TooLarge)?;
                    if b.len() > vision::MAX_BYTES {
                        return Err(Error::TooLarge);
                    }
                    photos.push(b);
                }
                _ => return Err(Error::Bad("unknown field")),
            }
        }
        Ok((region, photos))
    };
    let (region, photos) = tokio::time::timeout(std::time::Duration::from_secs(20), read)
        .await
        .map_err(|_| Error::Bad("upload too slow"))??;
    if photos.is_empty() {
        return Err(Error::Bad("no photo"));
    }
    if region.as_deref().is_some_and(|r| !REGIONS.contains(&r)) {
        return Err(Error::Bad("unknown region"));
    }
    // Settled before inference, so a refused region costs no model time.
    let region = tx(&app, async move |c| resolve_region(c, u.id, region).await).await?;
    let _slot = app.vision_slots.acquire().await.map_err(|e| Error::Internal(e.to_string()))?;
    let a = app.clone();
    let (preds, known, hashes, plates) = tokio::task::spawn_blocking(move || -> Result<_> {
        let cl = a.classifier.as_ref().ok_or(Error::Unavailable("no recognition model installed"))?;
        let (mut logits, mut hashes, mut plates) = (vec![], vec![], a.plates.is_some().then(Vec::new));
        for p in photos {
            let im = vision::decode(&p)?;
            drop(p);
            logits.push(cl.logits(&im)?);
            hashes.push(vision::dhash(&im));
            if let (Some(f), Some(out)) = (&a.plates, &mut plates) {
                out.push(f.plates(&im)?);
            }
        }
        let (p, k) = vision::combine(cl.meta(), &logits);
        Ok((p, k, hashes, plates))
    })
    .await
    .map_err(|e| Error::Internal(e.to_string()))??;
    let dev = app.cfg.development;
    tx(&app, async move |c| {
        let t = now();
        // Abandoned identifications expire, everyone's, unless a correction is still waiting on them. Bounded per call.
        c.execute("DELETE FROM sightings WHERE id IN (SELECT id FROM sightings s WHERE claimed_at IS NULL AND created_at < ?1
            AND NOT EXISTS (SELECT 1 FROM corrections k WHERE k.sighting_id = s.id AND k.status = 'pending') LIMIT 200)", [t - 86400]).await?;
        c.execute("INSERT INTO sightings (user_id, region, created_at, predictions, known) VALUES (?1, ?2, ?3, ?4, ?5)", params![u.id, region, t, serde_json::to_string(&preds).unwrap_or_default(), known]).await?;
        let id = c.last_insert_rowid();
        for h in &hashes { c.execute("INSERT INTO photo_hashes (sighting_id, dhash, created_at) VALUES (?1, ?2, ?3)", params![id, h, t]).await?; }
        let mut out = vec![];
        for p in &preds {
            let v = c.query_opt("SELECT make, model, generation, year_from, year_to FROM vehicles WHERE id = ?1", [p.vehicle_id.as_str()], |r| Ok(json!({
                "vehicle_id": p.vehicle_id, "confidence": p.confidence, "make": r.get::<String>(0)?, "model": r.get::<String>(1)?, "generation": r.get::<String>(2)?,
                "year_from": r.get::<Option<i64>>(3)?, "year_to": r.get::<Option<i64>>(4)? }))).await?
                .ok_or_else(|| Error::Internal(format!("class {} missing from catalogue", p.vehicle_id)))?;
            out.push(v);
        }
        Ok(Json(json!({ "sighting_id": id, "known": known, "predictions": out, "plates": plates, "development": dev })))
    }).await
}

#[derive(Deserialize)]
struct ClaimReq {
    vehicle_id: String,
    variant_id: Option<String>,
}

async fn claim(State(app): State<App>, u: User, Path(id): Path<i64>, Json(q): Json<ClaimReq>) -> Result<Json<Value>> {
    let dev = app.cfg.development;
    tx(&app, async move |c| {
        let (preds, known, at): (String, bool, i64) = c
            .query_row(
                "SELECT predictions, known, created_at FROM sightings WHERE id = ?1 AND user_id = ?2",
                params![id, u.id],
                |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?)),
            )
            .await?;
        if now() - at > game::CLAIM_WINDOW {
            return Err(Error::Conflict("identification expired"));
        }
        if !known {
            return Err(Error::Conflict("vehicle was not recognised; submit a correction instead"));
        }
        let preds: Vec<vision::Prediction> =
            serde_json::from_str(&preds).map_err(|e| Error::Internal(e.to_string()))?;
        if !preds.iter().any(|p| p.vehicle_id == q.vehicle_id) {
            return Err(Error::Bad("vehicle is not among the predictions; submit a correction instead"));
        }
        Ok(Json(json!(
            game::claim(c, u.id, id, &q.vehicle_id, q.variant_id.as_deref(), Some(&preds[0].vehicle_id), dev).await?
        )))
    })
    .await
}

async fn delete_sighting(State(app): State<App>, u: User, Path(id): Path<i64>) -> Result<StatusCode> {
    // Claimed entries stay in the hash index, otherwise delete-and-resubmit would farm XP.
    let n = tx(&app, async move |c| {
        Ok(c.execute("DELETE FROM sightings WHERE id = ?1 AND user_id = ?2 AND claimed_at IS NULL", params![id, u.id])
            .await?)
    })
    .await?;
    if n == 0 { Err(Error::NotFound) } else { Ok(StatusCode::NO_CONTENT) }
}

#[derive(Deserialize)]
struct CorrectReq {
    vehicle_id: Option<String>,
    #[serde(default)]
    note: String,
}

async fn correct(
    State(app): State<App>,
    u: User,
    Path(id): Path<i64>,
    Json(q): Json<CorrectReq>,
) -> Result<StatusCode> {
    if q.note.len() > 300 || (q.vehicle_id.is_none() && q.note.trim().is_empty()) {
        return Err(Error::Bad("give a vehicle or a note of at most 300 bytes"));
    }
    tx(&app, async move |c| {
        c.query_row("SELECT 1 FROM sightings WHERE id = ?1 AND user_id = ?2", params![id, u.id], |_| Ok(())).await?;
        if let Some(v) = &q.vehicle_id { c.query_row("SELECT 1 FROM vehicles WHERE id = ?1 AND retired_at IS NULL", [v.as_str()], |_| Ok(())).await.map_err(|_| Error::Bad("unknown vehicle"))?; }
        let open: i64 = c.query_row("SELECT COUNT(*) FROM corrections k JOIN sightings s ON s.id = k.sighting_id WHERE s.user_id = ?1 AND k.status = 'pending'", [u.id], |r| r.get(0)).await?;
        if open >= 20 { return Err(Error::TooMany); }
        let n = c.execute("INSERT INTO corrections (sighting_id, vehicle_id, note, created_at) VALUES (?1, ?2, ?3, ?4) ON CONFLICT DO NOTHING", params![id, q.vehicle_id, q.note.trim(), now()]).await?;
        if n == 0 { Err(Error::Conflict("already corrected")) } else { Ok(StatusCode::CREATED) }
    }).await
}

async fn mod_list(State(app): State<App>, u: User) -> Result<Json<Value>> {
    if !u.moderator {
        return Err(Error::Forbidden);
    }
    tx(&app, async move |c| list(c, "SELECT k.id, k.vehicle_id, k.note, s.predictions, k.created_at FROM corrections k JOIN sightings s ON s.id = k.sighting_id WHERE k.status = 'pending' AND s.user_id <> ?1 ORDER BY k.id LIMIT 100", [u.id], |r| Ok(json!({
        "id": r.get::<i64>(0)?, "vehicle_id": r.get::<Option<String>>(1)?, "note": r.get::<String>(2)?, "predictions": serde_json::from_str::<Value>(&r.get::<String>(3)?).unwrap_or_default(), "created_at": r.get::<i64>(4)? }))).await).await
}

#[derive(Deserialize)]
struct Review {
    approve: bool,
    vehicle_id: Option<String>,
}

/// Approval claims the sighting for its owner. It never feeds training data; see docs/SECURITY.md.
async fn mod_review(
    State(app): State<App>,
    u: User,
    Path(id): Path<i64>,
    Json(q): Json<Review>,
) -> Result<Json<Value>> {
    if !u.moderator {
        return Err(Error::Forbidden);
    }
    let dev = app.cfg.development;
    tx(&app, async move |c| {
        let (sid, owner, suggested, claimed): (i64, i64, Option<String>, bool) = c.query_row("SELECT s.id, s.user_id, k.vehicle_id, s.claimed_at IS NOT NULL FROM corrections k JOIN sightings s ON s.id = k.sighting_id WHERE k.id = ?1 AND k.status = 'pending'", [id], |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?, r.get(3)?))).await?;
        if owner == u.id { return Err(Error::Forbidden); }
        let mut out = Value::Null;
        if q.approve {
            let v = q.vehicle_id.or(suggested).ok_or(Error::Bad("choose a vehicle"))?;
            c.query_row("SELECT 1 FROM vehicles WHERE id = ?1 AND retired_at IS NULL", [v.as_str()], |_| Ok(())).await.map_err(|_| Error::Bad("unknown vehicle"))?;
            if claimed {
                // A corrected garage entry earns no catch XP, but can complete a set.
                c.execute("UPDATE sightings SET vehicle_id = ?2, variant_id = NULL WHERE id = ?1", params![sid, v.as_str()]).await?;
                let (xp, new) = if dev { (0, vec![]) } else { game::award(c, owner, &v).await? };
                out = json!({ "xp_awarded": xp, "new_achievements": new });
            }
            else { out = json!(game::claim(c, owner, sid, &v, None, None, dev).await?); }
            c.execute("UPDATE corrections SET vehicle_id = ?2 WHERE id = ?1", params![id, v.as_str()]).await?;
        }
        c.execute("UPDATE corrections SET status = ?2, reviewed_by = ?3 WHERE id = ?1", params![id, if q.approve { "approved" } else { "rejected" }, u.id]).await?;
        Ok(Json(out))
    }).await
}

#[derive(Deserialize)]
struct FriendReq {
    username: String,
}

async fn user_id(c: &Connection, name: &str) -> Result<i64> {
    c.query_row("SELECT id FROM users WHERE username = ?1", [name], |r| r.get(0)).await
}

async fn add_friend(State(app): State<App>, u: User, Json(q): Json<FriendReq>) -> Result<StatusCode> {
    crate::limit::check(&app, format!("f{}", u.id), 20.0, 3600.0).await?;
    tx(&app, async move |c| {
        let o = user_id(c, &q.username).await?;
        if o == u.id {
            return Err(Error::Bad("cannot befriend yourself"));
        }
        // If they already asked us, this accepts their request.
        if c.execute("UPDATE friends SET accepted = 1 WHERE requester = ?1 AND addressee = ?2", params![o, u.id])
            .await?
            == 0
        {
            c.execute(
                "INSERT INTO friends (requester, addressee) VALUES (?1, ?2) ON CONFLICT DO NOTHING",
                params![u.id, o],
            )
            .await?;
        }
        Ok(StatusCode::CREATED)
    })
    .await
}

async fn accept_friend(State(app): State<App>, u: User, Path(name): Path<String>) -> Result<StatusCode> {
    let n = tx(&app, async move |c| {
        Ok(c.execute(
            "UPDATE friends SET accepted = 1 WHERE requester = ?1 AND addressee = ?2",
            params![user_id(c, &name).await?, u.id],
        )
        .await?)
    })
    .await?;
    if n == 0 { Err(Error::NotFound) } else { Ok(StatusCode::NO_CONTENT) }
}

async fn remove_friend(State(app): State<App>, u: User, Path(name): Path<String>) -> Result<StatusCode> {
    tx(&app, async move |c| {
        let o = user_id(c, &name).await?;
        Ok(c.execute(
            "DELETE FROM friends WHERE (requester = ?1 AND addressee = ?2) OR (requester = ?2 AND addressee = ?1)",
            params![u.id, o],
        )
        .await?)
    })
    .await?;
    Ok(StatusCode::NO_CONTENT)
}

async fn friends(State(app): State<App>, u: User) -> Result<Json<Value>> {
    tx(&app, async move |c| list(c, "SELECT u.username, f.accepted, f.addressee = ?1 FROM friends f JOIN users u ON u.id = CASE WHEN f.requester = ?1 THEN f.addressee ELSE f.requester END WHERE ?1 IN (f.requester, f.addressee) ORDER BY u.username", [u.id], |r| Ok(json!({
        "username": r.get::<String>(0)?, "accepted": r.get::<bool>(1)?, "incoming": r.get::<bool>(2)? }))).await).await
}

async fn leaderboard(State(app): State<App>, u: User) -> Result<Json<Value>> {
    // The region is shown to friends: it is self-declared and sets tiers, so a visible "Elsewhere" for a Gulf driver is
    // the check a friends-only board can make without asking anyone for their location.
    tx(&app, async move |c| list(c, "SELECT u.username, COALESCE((SELECT SUM(amount) FROM xp_events x WHERE x.user_id = u.id), 0) AS xp, u.region,
        (SELECT COUNT(DISTINCT vehicle_id) FROM sightings s WHERE s.user_id = u.id AND s.claimed_at IS NOT NULL) FROM users u
        WHERE u.id = ?1 OR u.id IN (SELECT addressee FROM friends WHERE requester = ?1 AND accepted = 1 UNION SELECT requester FROM friends WHERE addressee = ?1 AND accepted = 1)
        ORDER BY xp DESC, u.username LIMIT 200", [u.id], |r| { let xp: i64 = r.get(1)?; Ok(json!({ "username": r.get::<String>(0)?, "xp": xp, "level": game::level(xp), "region": r.get::<Option<String>>(2)?, "unique_vehicles": r.get::<i64>(3)? })) }).await).await
}
