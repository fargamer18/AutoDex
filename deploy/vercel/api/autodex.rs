//! AutoDex API as one Vercel function (Rust runtime, beta). The same router as the standalone server, over Turso.
//!
//! Refuses to start unless the settings a public endpoint needs are present: invitation-only registration, shared rate
//! limits, the platform's client-address header, and a database whose schema matches this build. The schema and the
//! catalogue are changed only from the owner's machine (`autodex-server migrate`, `load-catalog`), never on a cold start.
//! No model weights are deployed. AUTODEX_TEST_DEPLOYMENT=1 enables the colour-based development model, so a test
//! deployment can exercise identify/claim/XP; its answers mean nothing and /v1/about says so.
use autodex_server::{Config, app, connect_db, db::{Q, Target}, devmodel::DevModel, routes::router, vision::Classifier};
use std::env::var;
use tower::ServiceBuilder;
use vercel_runtime::{Error, axum::VercelLayer, run};

#[tokio::main]
async fn main() -> Result<(), Error> {
    let url = var("AUTODEX_DB_URL").map_err(|_| "AUTODEX_DB_URL is not set")?;
    let token = var("AUTODEX_DB_TOKEN").map_err(|_| "AUTODEX_DB_TOKEN is not set")?;
    let db = connect_db(Target::Remote { url, token }).await?;
    let test = var("AUTODEX_TEST_DEPLOYMENT").is_ok_and(|v| v == "1");
    let classifier = if test {
        let ids: Vec<String> = db.conn().await?.list("SELECT id FROM vehicles ORDER BY id", (), |r| r.get(0)).await?;
        eprintln!("TEST DEPLOYMENT: development model, answers come from photo colour and mean nothing");
        Some(Box::new(DevModel::new(ids)) as Box<dyn Classifier>)
    } else { None };
    let cfg = Config::from_env(test.then(|| "fake-dev".to_string()))?;
    if !cfg.require_invite { return Err("refusing to start: set AUTODEX_REQUIRE_INVITE=1".into()); }
    if cfg.limit_secret.is_none() { return Err("refusing to start: set AUTODEX_LIMIT_SECRET (shared rate limits)".into()); }
    if cfg.ip_header.is_none() { return Err("refusing to start: set AUTODEX_IP_HEADER=x-real-ip".into()); }
    let mut r = router(app(db, classifier, None, cfg));
    if test { r = r.layer(axum::middleware::from_fn(timing)); }
    run(ServiceBuilder::new().layer(VercelLayer::new()).service(r)).await
}

/// Test deployments only: time inside the function, resident memory and whether this instance was cold, as a
/// Server-Timing header, so benchmarks can separate server work from the network.
async fn timing(req: axum::extract::Request, next: axum::middleware::Next) -> axum::response::Response {
    static SERVED: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(0);
    let n = SERVED.fetch_add(1, std::sync::atomic::Ordering::Relaxed);
    let t = std::time::Instant::now();
    let mut res = next.run(req).await;
    let rss_mb = std::fs::read_to_string("/proc/self/statm").ok().and_then(|s| s.split_whitespace().nth(1)?.parse::<u64>().ok()).map_or(0, |p| p * 4096 / 1_048_576);
    let v = format!("app;dur={:.1}, rss;desc=\"{rss_mb}MB\", served;desc=\"{n}\"", t.elapsed().as_secs_f64() * 1e3);
    if let Ok(h) = v.parse() { res.headers_mut().insert("server-timing", h); }
    res
}
