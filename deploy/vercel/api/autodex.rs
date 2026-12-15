//! AutoDex API as one Vercel function (Rust runtime, beta). The same router as the standalone server, over Turso.
//!
//! Refuses to start unless the settings a public endpoint needs are present: invitation-only registration, shared rate
//! limits, the platform's client-address header, and a database whose schema matches this build. The schema and the
//! catalogue are changed only from the owner's machine (`autodex-server migrate`, `load-catalog`), never on a cold start.
//! No model weights are deployed. AUTODEX_TEST_DEPLOYMENT=1 enables the colour-based development model, so a test
//! deployment can exercise identify and claim; its answers mean nothing, claims pay no XP, and responses say so.
use autodex_server::{
    Config, app, connect_db,
    db::{Q, Target},
    devmodel::DevModel,
    is_test_data,
    routes::router,
    vision::{Classifier, PlateFinder},
};
use std::env::var;
use tower::ServiceBuilder;
use vercel_runtime::{Error, axum::VercelLayer, run};

#[tokio::main]
async fn main() -> Result<(), Error> {
    let url = var("AUTODEX_DB_URL").map_err(|_| "AUTODEX_DB_URL is not set")?;
    let token = var("AUTODEX_DB_TOKEN").map_err(|_| "AUTODEX_DB_TOKEN is not set")?;
    let db = connect_db(Target::Remote { url, token }).await?;
    let test = var("AUTODEX_TEST_DEPLOYMENT").is_ok_and(|v| v == "1");
    // Development catches never mix with real ones: the development model needs a database marked as test data, and
    // a deployment without it refuses such a database (`autodex-server mark-test-data`, owner's machine).
    let marked = is_test_data(&*db.conn().await?).await?;
    if test && !marked {
        return Err("refusing to start: AUTODEX_TEST_DEPLOYMENT needs a database marked as test data".into());
    }
    if !test && marked {
        return Err("refusing to start: this database holds development-model test data; use a fresh one".into());
    }
    let (classifier, plates, version) = if test {
        let ids: Vec<String> = db
            .conn()
            .await?
            .list("SELECT id FROM vehicles WHERE source = 'pilot' AND retired_at IS NULL ORDER BY id", (), |r| r.get(0))
            .await?;
        eprintln!("TEST DEPLOYMENT: development model, answers come from photo colour and mean nothing");
        (Some(Box::new(DevModel::new(ids)) as Box<dyn Classifier>), None, Some("fake-dev".to_string()))
    } else {
        bundled()?
    };
    let cfg = Config { development: test, ..Config::from_env(version)? };
    if !cfg.require_invite {
        return Err("refusing to start: set AUTODEX_REQUIRE_INVITE=1".into());
    }
    if cfg.limit_secret.is_none() {
        return Err("refusing to start: set AUTODEX_LIMIT_SECRET (shared rate limits)".into());
    }
    if cfg.ip_header.is_none() {
        return Err("refusing to start: set AUTODEX_IP_HEADER=x-real-ip".into());
    }
    let mut r = router(app(db, classifier, plates, cfg));
    if test {
        r = r.layer(axum::middleware::from_fn(timing));
    }
    run(ServiceBuilder::new().layer(VercelLayer::new()).service(r)).await
}

/// Test deployments only: time inside the function, resident memory and whether this instance was cold, as a
/// Server-Timing header, so benchmarks can separate server work from the network.
async fn timing(req: axum::extract::Request, next: axum::middleware::Next) -> axum::response::Response {
    static SERVED: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(0);
    let n = SERVED.fetch_add(1, std::sync::atomic::Ordering::Relaxed);
    let t = std::time::Instant::now();
    let mut res = next.run(req).await;
    let rss_mb = std::fs::read_to_string("/proc/self/statm")
        .ok()
        .and_then(|s| s.split_whitespace().nth(1)?.parse::<u64>().ok())
        .map_or(0, |p| p * 4096 / 1_048_576);
    let v = format!("app;dur={:.1}, rss;desc=\"{rss_mb}MB\", served;desc=\"{n}\"", t.elapsed().as_secs_f64() * 1e3);
    if let Ok(h) = v.parse() {
        res.headers_mut().insert("server-timing", h);
    }
    res
}

type Models = (Option<Box<dyn Classifier>>, Option<Box<dyn PlateFinder>>, Option<String>);

/// The real model, when deploy.sh bundled one (only with the owner's confirmation that its hosting rights are settled).
/// RTen loads from files, so the embedded bytes are written to /tmp once per cold start. Without a bundle: no
/// recognition, and /v1/identify answers 503.
#[cfg(bundled_model)]
fn bundled() -> Result<Models, Error> {
    use autodex_server::vision::{Rten, RtenPlates};
    let dir = std::env::temp_dir().join("autodex-model");
    std::fs::create_dir_all(&dir)?;
    let model: &[u8] = include_bytes!("../model/model.onnx");
    std::fs::write(dir.join("model.onnx"), model)?;
    std::fs::write(dir.join("labels.json"), include_bytes!("../model/labels.json"))?;
    #[cfg(bundled_plates)]
    {
        std::fs::write(dir.join("plates.onnx"), include_bytes!("../model/plates.onnx"))?;
        std::fs::write(dir.join("plates.json"), include_bytes!("../model/plates.json"))?;
    }
    let threads = 1; // one vCPU on Hobby
    let c = Rten::load(&dir, threads)?;
    let p = RtenPlates::load(&dir, threads)?;
    let version = <sha2::Sha256 as sha2::Digest>::digest(model).iter().take(6).map(|x| format!("{x:02x}")).collect();
    Ok((Some(Box::new(c) as Box<dyn Classifier>), p.map(|p| Box::new(p) as Box<dyn PlateFinder>), Some(version)))
}

#[cfg(not(bundled_model))]
fn bundled() -> Result<Models, Error> {
    eprintln!("no model bundled: /v1/identify is disabled");
    Ok((None, None, None))
}
