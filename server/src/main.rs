use autodex_server::{
    Config, app, catalog,
    db::{Q, Target, params},
    open_db,
    routes::router,
    vision::{Classifier, PlateFinder, Rten, RtenPlates},
};
use std::{env::var, net::SocketAddr, path::PathBuf};

fn env(k: &str, d: &str) -> String {
    var(k).unwrap_or_else(|_| d.into())
}

// Few workers: the CPU-heavy parts run on the blocking pool behind semaphores.
#[tokio::main(flavor = "multi_thread", worker_threads = 2)]
async fn main() -> Result<(), Box<dyn std::error::Error>> {
    let path = env("AUTODEX_DB", "autodex.db");
    // A Turso database when AUTODEX_DB_URL is set; the token comes only from the environment and is never printed.
    let target = match var("AUTODEX_DB_URL") {
        Ok(url) => {
            Target::Remote { url, token: var("AUTODEX_DB_TOKEN").map_err(|_| "AUTODEX_DB_URL needs AUTODEX_DB_TOKEN")? }
        }
        Err(_) => Target::Local(&path),
    };
    let remote = matches!(target, Target::Remote { .. });
    let db = open_db(target).await.map_err(|e| format!("{e:?}"))?;
    // The local database has one shared connection, so it is taken per statement: catalog::load needs it too.
    let args: Vec<String> = std::env::args().collect();
    if let [_, cmd, uses, rest @ ..] = &args[..]
        && cmd == "add-invite"
    {
        // Prints the code once; only its hash is kept. Hand it to one tester (or a few, with USES > 1).
        // USES 0 makes a code that does not work yet: prepared for a tester, switched on later with set-invite-uses.
        let n: i64 = uses.parse().map_err(|_| "usage: autodex-server add-invite USES [NOTE]")?;
        if !(0..=100).contains(&n) {
            return Err("USES must be 0 to 100".into());
        }
        let code = autodex_server::auth::new_invite()?;
        db.conn()
            .await?
            .execute(
                "INSERT INTO invites (code_hash, uses_left, note, created_at) VALUES (?1, ?2, ?3, ?4)",
                params![autodex_server::auth::invite_hash(&code), n, rest.join(" "), autodex_server::now()],
            )
            .await?;
        println!("{code}");
        return Ok(());
    }
    if let [_, cmd, note, uses] = &args[..]
        && cmd == "set-invite-uses"
    {
        // Switches prepared codes on (or off) by their note; codes themselves are never stored, so this is how to find them.
        let n: i64 = uses.parse().map_err(|_| "usage: autodex-server set-invite-uses NOTE USES")?;
        if !(0..=100).contains(&n) {
            return Err("USES must be 0 to 100".into());
        }
        let k = db
            .conn()
            .await?
            .execute("UPDATE invites SET uses_left = ?2 WHERE note = ?1", params![note.as_str(), n])
            .await?;
        println!("{k} code(s) now have {n} use(s)");
        return Ok(());
    }
    const USAGE: &str = "usage: autodex-server [migrate | load-catalog | mark-test-data | make-moderator USERNAME | backup FILE | add-invite USES [NOTE] | set-invite-uses NOTE USES]";
    let catalogue = PathBuf::from(env("AUTODEX_CATALOG", "taxonomy"));
    if let [_, cmd] = &args[..] {
        // Opening the database already brought its schema up to date.
        if cmd == "migrate" {
            println!("schema version {}", autodex_server::schema_version(&*db.conn().await?).await?);
            return Ok(());
        }
        if cmd == "mark-test-data" {
            autodex_server::mark_test_data(&*db.conn().await?).await?;
            println!("marked as test data: the real model will refuse this database");
            return Ok(());
        }
        if cmd == "load-catalog" {
            println!("{} vehicles", catalog::load(&db, &catalogue).await?);
            return Ok(());
        }
        return Err(USAGE.into());
    }
    if let [_, cmd, name] = &args[..] {
        if cmd == "backup" {
            // Consistent snapshot of a live database. Fails if the target exists. Turso keeps its own point-in-time copies.
            if remote {
                return Err(
                    "backup works on a local database; for Turso use turso db shell or its point-in-time restore"
                        .into(),
                );
            }
            db.conn().await?.execute("VACUUM INTO ?1", [name.as_str()]).await?;
            return Ok(());
        }
        if cmd != "make-moderator" {
            return Err(USAGE.into());
        }
        let n =
            db.conn().await?.execute("UPDATE users SET is_moderator = 1 WHERE username = ?1", [name.as_str()]).await?;
        return if n == 1 { Ok(()) } else { Err("no such user".into()) };
    }
    let n = catalog::load(&db, &catalogue).await?;
    let (mut classifier, mut plates) = (None, None);
    let test_data = autodex_server::is_test_data(&*db.conn().await?).await?;
    let fake = var("AUTODEX_MODEL_DIR").is_err() && env("AUTODEX_FAKE_MODEL", "0") == "1";
    if let Ok(d) = var("AUTODEX_MODEL_DIR") {
        if test_data {
            return Err("this database is marked as test data (development-model catches): use a fresh database for the real model".into());
        }
        let (d, threads) = (PathBuf::from(d), env("AUTODEX_THREADS", "2").parse()?);
        classifier = Some(Box::new(Rten::load(&d, threads)?) as Box<dyn Classifier>);
        plates = RtenPlates::load(&d, threads)?.map(|p| Box::new(p) as Box<dyn PlateFinder>);
        if plates.is_none() {
            eprintln!("no plates.onnx: the app will ask users to hide plates by hand");
        }
    } else if env("AUTODEX_FAKE_MODEL", "0") == "1" {
        // Development only (docs/DEVELOPMENT.md): answers by colour, so contributors can work without the private weights.
        if !env("AUTODEX_ADDR", "127.0.0.1:8420").starts_with("127.") || env("AUTODEX_REQUIRE_INVITE", "0") == "1" {
            return Err(
                "AUTODEX_FAKE_MODEL=1 is for development: it needs a 127.x address and no AUTODEX_REQUIRE_INVITE"
                    .into(),
            );
        }
        let mut ids: Vec<String> = db
            .conn()
            .await?
            .list("SELECT id FROM vehicles WHERE source = 'pilot' AND retired_at IS NULL ORDER BY id", (), |r| r.get(0))
            .await
            .map_err(|e| format!("{e:?}"))?;
        ids.dedup();
        // Anything caught with the development model is test data: mark the database so the real model never serves it.
        if !test_data {
            autodex_server::mark_test_data(&*db.conn().await?).await?;
        }
        classifier = Some(Box::new(autodex_server::devmodel::DevModel::new(ids)) as Box<dyn Classifier>);
        eprintln!("FAKE MODEL: answers come from photo colour and mean nothing (development only)");
    } else {
        eprintln!("AUTODEX_MODEL_DIR not set: /v1/identify is disabled");
    }
    let model_version = var("AUTODEX_MODEL_DIR")
        .ok()
        .and_then(|d| std::fs::read(PathBuf::from(d).join("model.onnx")).ok())
        .map(|b| <sha2::Sha256 as sha2::Digest>::digest(&b).iter().take(6).map(|x| format!("{x:02x}")).collect())
        .or_else(|| classifier.is_some().then(|| "fake-dev".to_string()));
    let cfg = Config { development: fake, ..Config::from_env(model_version)? };
    if !cfg.require_invite && !env("AUTODEX_ADDR", "127.0.0.1:8420").starts_with("127.") {
        eprintln!("warning: open registration on a non-loopback address; set AUTODEX_REQUIRE_INVITE=1");
    }
    let l = tokio::net::TcpListener::bind(env("AUTODEX_ADDR", "127.0.0.1:8420")).await?;
    eprintln!("listening on {} with {n} vehicles", l.local_addr()?);
    let stop = async {
        let mut t = tokio::signal::unix::signal(tokio::signal::unix::SignalKind::terminate()).expect("signal handler");
        tokio::select! { _ = t.recv() => {}, _ = tokio::signal::ctrl_c() => {} }
    };
    axum::serve(l, router(app(db, classifier, plates, cfg)).into_make_service_with_connect_info::<SocketAddr>())
        .with_graceful_shutdown(stop)
        .await?;
    Ok(())
}
