use crate::db::{Q, params};
use crate::{
    App,
    error::{Error, Result},
    now, tx,
};
use argon2::{
    Argon2,
    password_hash::{PasswordHasher, PasswordVerifier, phc::PasswordHash},
};
use axum::{
    extract::{ConnectInfo, FromRequestParts},
    http::request::Parts,
};
use sha2::{Digest, Sha256};
use std::{
    net::{IpAddr, SocketAddr},
    sync::OnceLock,
};

const SESSION_SECS: i64 = 90 * 86400;
/// Sessions an account may hold. Logging in on an eleventh device ends the session closest to expiry, so forgotten or
/// stolen tokens do not pile up indefinitely.
pub const MAX_SESSIONS: i64 = 10;

pub struct User {
    pub id: i64,
    pub moderator: bool,
}

fn token_hash(t: &str) -> Vec<u8> {
    Sha256::digest(t.as_bytes()).to_vec()
}

impl FromRequestParts<App> for User {
    type Rejection = Error;
    async fn from_request_parts(p: &mut Parts, app: &App) -> Result<Self> {
        let h = token_hash(bearer(p).ok_or(Error::Unauthorized)?);
        let u = tx(app, async move |c| Ok(c.query_opt(
            "SELECT u.id, u.is_moderator FROM sessions s JOIN users u ON u.id = s.user_id WHERE s.token_hash = ?1 AND s.expires_at > ?2",
            params![h, now()], |r| Ok(User { id: r.get(0)?, moderator: r.get(1)? })).await?)).await?.ok_or(Error::Unauthorized)?;
        if !app.limits.allow(format!("u{}", u.id), 120.0, 60.0) {
            return Err(Error::TooMany);
        }
        Ok(u)
    }
}

fn bearer(p: &Parts) -> Option<&str> {
    p.headers.get("authorization")?.to_str().ok()?.strip_prefix("Bearer ")
}

/// Extractor for the raw token, used only by logout.
pub struct Token(pub Vec<u8>);
impl FromRequestParts<App> for Token {
    type Rejection = Error;
    async fn from_request_parts(p: &mut Parts, _: &App) -> Result<Self> {
        bearer(p).map(|t| Token(token_hash(t))).ok_or(Error::Unauthorized)
    }
}

pub struct ClientIp(pub String);
impl FromRequestParts<App> for ClientIp {
    type Rejection = Error;
    async fn from_request_parts(p: &mut Parts, app: &App) -> Result<Self> {
        // Behind our own proxy the last X-Forwarded-For entry is the one the proxy appended; earlier ones are client-controlled.
        let fwd = app
            .cfg
            .trust_proxy
            .then(|| {
                p.headers
                    .get_all("x-forwarded-for")
                    .iter()
                    .next_back()?
                    .to_str()
                    .ok()?
                    .rsplit(',')
                    .next()?
                    .trim()
                    .parse::<IpAddr>()
                    .ok()
            })
            .flatten();
        // A platform header (Vercel's x-real-ip) is set by the platform's edge, which overwrites any value the client sent.
        let platform = app
            .cfg
            .ip_header
            .as_ref()
            .map(|h| p.headers.get(h.as_str()).and_then(|v| v.to_str().ok()?.trim().parse::<IpAddr>().ok()));
        let ip = match platform {
            Some(ip) => ip,
            None => fwd.or_else(|| p.extensions.get::<ConnectInfo<SocketAddr>>().map(|c| c.0.ip())),
        };
        Ok(ClientIp(match ip {
            // One IPv6 customer controls at least a /64.
            Some(IpAddr::V6(a)) if a.to_ipv4_mapped().is_none() => format!("{:x?}", &a.segments()[..4]),
            Some(a) => a.to_canonical().to_string(),
            None => "unknown".into(),
        }))
    }
}

pub fn valid_username(u: &str) -> bool {
    (3..=24).contains(&u.len()) && u.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'_')
}

async fn argon<T: Send + 'static>(app: &App, f: impl FnOnce(Argon2<'static>) -> T + Send + 'static) -> Result<T> {
    let _slot = app.hash_slots.acquire().await.map_err(|e| Error::Internal(e.to_string()))?;
    tokio::task::spawn_blocking(move || f(Argon2::default())).await.map_err(|e| Error::Internal(e.to_string()))
}

fn check_password(p: &str) -> Result<()> {
    if (10..=128).contains(&p.len()) { Ok(()) } else { Err(Error::Bad("password must be 10 to 128 bytes")) }
}

/// Invitation codes are shown grouped (abcd-efgh-jkmn); spaces, dashes and case do not matter when typed.
pub fn invite_hash(code: &str) -> Vec<u8> {
    let c: String = code.chars().filter(|c| c.is_ascii_alphanumeric()).collect::<String>().to_ascii_lowercase();
    Sha256::digest(format!("autodex-invite:{c}").as_bytes()).to_vec()
}

/// A new code with about 59 bits of entropy, from an alphabet without look-alike characters.
pub fn new_invite() -> std::result::Result<String, getrandom::Error> {
    const A: &[u8] = b"abcdefghjkmnpqrstuvwxyz23456789";
    let mut b = [0u8; 12];
    getrandom::fill(&mut b)?;
    let s: Vec<char> = b.iter().map(|x| A[*x as usize % A.len()] as char).collect();
    Ok(s.chunks(4).map(|c| c.iter().collect::<String>()).collect::<Vec<_>>().join("-"))
}

pub async fn register(app: &App, username: String, password: String, invite: Option<String>) -> Result<String> {
    if !valid_username(&username) {
        return Err(Error::Bad("username must be 3-24 letters, digits or _"));
    }
    check_password(&password)?;
    let invite = if app.cfg.require_invite {
        Some(invite_hash(&invite.ok_or(Error::Bad("an invitation code is needed"))?))
    } else {
        None
    };
    let hash = argon(app, move |a| a.hash_password(password.as_bytes()).map(|h| h.to_string()))
        .await?
        .map_err(|e| Error::Internal(e.to_string()))?;
    let id = tx(app, async move |c| {
        // Same transaction as the insert: a taken username rolls the use back, and two sign-ups cannot share a last use.
        if let Some(h) = &invite
            && c.execute(
                "UPDATE invites SET uses_left = uses_left - 1 WHERE code_hash = ?1 AND uses_left > 0",
                [h.as_slice()],
            )
            .await?
                == 0
        {
            return Err(Error::Bad("invitation code is not valid or used up"));
        }
        let n = c
            .execute(
                "INSERT INTO users (username, password_hash, created_at) VALUES (?1, ?2, ?3) ON CONFLICT DO NOTHING",
                params![username, hash, now()],
            )
            .await?;
        if n == 0 { Err(Error::Conflict("username taken")) } else { Ok(c.last_insert_rowid()) }
    })
    .await?;
    new_session(app, id).await
}

pub async fn login(app: &App, username: String, password: String) -> Result<String> {
    check_password(&password).map_err(|_| Error::Unauthorized)?;
    let row: Option<(i64, String)> = tx(app, async move |c| {
        c.query_opt("SELECT id, password_hash FROM users WHERE username = ?1", [username], |r| {
            Ok((r.get(0)?, r.get(1)?))
        })
        .await
    })
    .await?;
    let id = argon(app, move |a| {
        // Unknown users still cost one hash, so timing does not reveal which usernames exist.
        static DUMMY: OnceLock<String> = OnceLock::new();
        let (id, hash) = match row {
            Some((i, h)) => (Some(i), h),
            None => (
                None,
                DUMMY
                    .get_or_init(|| a.hash_password(b"dummy password").map(|h| h.to_string()).unwrap_or_default())
                    .clone(),
            ),
        };
        let ok = PasswordHash::new(&hash).is_ok_and(|h| a.verify_password(password.as_bytes(), &h).is_ok());
        id.filter(|_| ok)
    })
    .await?
    .ok_or(Error::Unauthorized)?;
    new_session(app, id).await
}

/// Is `password` this user's current one? Used where a stolen session token alone must not be enough.
pub async fn confirm(app: &App, user: i64, password: String) -> Result<()> {
    check_password(&password).map_err(|_| Error::Bad("wrong password"))?;
    let hash: String = tx(app, async move |c| {
        c.query_row("SELECT password_hash FROM users WHERE id = ?1", [user], |r| r.get(0)).await
    })
    .await?;
    let ok =
        argon(app, move |a| PasswordHash::new(&hash).is_ok_and(|h| a.verify_password(password.as_bytes(), &h).is_ok()))
            .await?;
    // 400, not 401: a client treats 401 as "session gone" and logs the user out.
    if ok { Ok(()) } else { Err(Error::Bad("wrong password")) }
}

/// New password; every session of the account ends, including stolen ones, and the caller gets a fresh one.
pub async fn change_password(app: &App, user: i64, old: String, new: String) -> Result<String> {
    check_password(&new)?;
    confirm(app, user, old).await?;
    let hash = argon(app, move |a| a.hash_password(new.as_bytes()).map(|h| h.to_string()))
        .await?
        .map_err(|e| Error::Internal(e.to_string()))?;
    tx(app, async move |c| {
        c.execute("UPDATE users SET password_hash = ?2 WHERE id = ?1", params![user, hash]).await?;
        c.execute("DELETE FROM sessions WHERE user_id = ?1", [user]).await?;
        Ok(())
    })
    .await?;
    new_session(app, user).await
}

/// For tests: a session without the login route's rate limits.
#[doc(hidden)]
pub async fn session_for_test(app: &App, user: i64) -> String {
    new_session(app, user).await.expect("session")
}

async fn new_session(app: &App, user: i64) -> Result<String> {
    let mut b = [0u8; 32];
    getrandom::fill(&mut b).map_err(|e| Error::Internal(e.to_string()))?;
    let token: String = b.iter().map(|x| format!("{x:02x}")).collect();
    let h = token_hash(&token);
    tx(app, async move |c| {
        c.execute("DELETE FROM sessions WHERE expires_at <= ?1", [now()]).await?;
        c.execute("INSERT INTO sessions (token_hash, user_id, expires_at) VALUES (?1, ?2, ?3)", params![h.clone(), user, now() + SESSION_SECS]).await?;
        // The new session is always kept; of the others, the newest MAX_SESSIONS - 1.
        c.execute("DELETE FROM sessions WHERE user_id = ?1 AND token_hash <> ?2 AND token_hash NOT IN
            (SELECT token_hash FROM sessions WHERE user_id = ?1 AND token_hash <> ?2 ORDER BY expires_at DESC, token_hash LIMIT ?3)", params![user, h, MAX_SESSIONS - 1]).await?;
        Ok(())
    }).await?;
    Ok(token)
}
