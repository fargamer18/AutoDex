//! Loads the taxonomy CSVs into the database at startup. Files are ours: plain commas, no quoting.
use crate::db::Db;
use serde_json::{Value as Json, json};
use std::path::Path;

fn rows(p: &Path) -> Result<Vec<Vec<String>>, String> {
    let s = match std::fs::read_to_string(p) {
        Ok(s) => s,
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => return Ok(vec![]),
        Err(e) => return Err(format!("{}: {e}", p.display())),
    };
    let mut l = s.lines().filter(|l| !l.trim().is_empty());
    let n = l.next().map_or(0, |h| h.split(',').count());
    l.map(|l| {
        let f: Vec<String> = l.split(',').map(|x| x.trim().to_string()).collect();
        if f.len() == n { Ok(f) } else { Err(format!("{}: wrong column count: {l}", p.display())) }
    }).collect()
}

/// Upserts the catalogue in one transaction, one statement per file: the rows travel as a single JSON parameter that
/// SQLite expands with `json_each`, so a Turso load costs four round trips at any catalogue size (one per row took 49 s
/// for 24 vehicles from the owner's machine). Unchanged rows are not rewritten: on Turso every written row counts
/// against the monthly allowance.
pub async fn load(db: &Db, dir: &Path) -> Result<usize, String> {
    let e = |e: libsql::Error| e.to_string();
    let v = rows(&dir.join("vehicles.csv"))?;
    if v.is_empty() { return Err(format!("no vehicles in {}", dir.display())); }
    let year = |x: &str| x.parse::<i64>().ok().map_or(Json::Null, Json::from);
    let vehicles: Vec<Json> = v.iter().map(|r| json!([r[0], r[1], r[2], r[3], year(&r[4]), year(&r[5]), r[6]])).collect();
    let rarity = rows(&dir.join("rarity.csv"))?.into_iter().map(|r| {
        let tier: i64 = r[2].parse().map_err(|_| format!("rarity.csv: bad tier: {r:?}"))?;
        Ok(json!([r[0], r[1], tier]))
    }).collect::<Result<Vec<Json>, String>>()?;
    let strings = |file: &str| rows(&dir.join(file)).map(|v| v.into_iter().map(Json::from).collect::<Vec<Json>>());
    let c = db.conn().await.map_err(|e| format!("{e:?}"))?;
    let t = c.transaction().await.map_err(e)?;
    for (file, data, sql) in [
        ("vehicles.csv", vehicles, "INSERT INTO vehicles (id, make, model, generation, year_from, year_to, body)
            SELECT value->>0, value->>1, value->>2, value->>3, value->>4, value->>5, value->>6 FROM json_each(?1) WHERE true
            ON CONFLICT (id) DO UPDATE SET make=excluded.make, model=excluded.model, generation=excluded.generation,
              year_from=excluded.year_from, year_to=excluded.year_to, body=excluded.body
            WHERE make IS NOT excluded.make OR model IS NOT excluded.model OR generation IS NOT excluded.generation
              OR year_from IS NOT excluded.year_from OR year_to IS NOT excluded.year_to OR body IS NOT excluded.body"),
        ("rarity.csv", rarity, "INSERT INTO rarity (vehicle_id, region, tier) SELECT value->>0, value->>1, value->>2 FROM json_each(?1) WHERE true
            ON CONFLICT DO UPDATE SET tier=excluded.tier WHERE tier IS NOT excluded.tier"),
        ("variants.csv", strings("variants.csv")?, "INSERT INTO variants (id, vehicle_id, name) SELECT value->>0, value->>1, value->>2 FROM json_each(?1) WHERE true
            ON CONFLICT (id) DO UPDATE SET name=excluded.name WHERE name IS NOT excluded.name"),
        ("specs.csv", strings("specs.csv")?, "INSERT INTO specs (vehicle_id, key, value, source) SELECT value->>0, value->>1, value->>2, value->>3 FROM json_each(?1) WHERE true
            ON CONFLICT DO UPDATE SET value=excluded.value, source=excluded.source WHERE value IS NOT excluded.value OR source IS NOT excluded.source"),
    ] {
        if data.is_empty() { continue; }
        t.execute(sql, [Json::Array(data).to_string()]).await.map_err(|x| format!("{file}: {x}"))?;
    }
    t.commit().await.map_err(e)?;
    Ok(v.len())
}
