//! Loads the taxonomy CSVs into the database at startup. Files are ours: plain commas, no quoting.
use rusqlite::{Connection, params};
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

pub fn load(c: &mut Connection, dir: &Path) -> Result<usize, String> {
    let e = |e: rusqlite::Error| e.to_string();
    let t = c.transaction().map_err(e)?;
    let v = rows(&dir.join("vehicles.csv"))?;
    if v.is_empty() { return Err(format!("no vehicles in {}", dir.display())); }
    for r in &v {
        t.execute("INSERT INTO vehicles (id, make, model, generation, year_from, year_to, body) VALUES (?1,?2,?3,?4,?5,?6,?7)
            ON CONFLICT (id) DO UPDATE SET make=?2, model=?3, generation=?4, year_from=?5, year_to=?6, body=?7",
            params![r[0], r[1], r[2], r[3], r[4].parse::<i64>().ok(), r[5].parse::<i64>().ok(), r[6]]).map_err(e)?;
    }
    for (file, sql) in [
        ("rarity.csv", "INSERT INTO rarity (vehicle_id, region, tier) VALUES (?1,?2,CAST(?3 AS INTEGER)) ON CONFLICT DO UPDATE SET tier=excluded.tier"),
        ("variants.csv", "INSERT INTO variants (id, vehicle_id, name) VALUES (?1,?2,?3) ON CONFLICT (id) DO UPDATE SET name=?3"),
        ("specs.csv", "INSERT INTO specs (vehicle_id, key, value, source) VALUES (?1,?2,?3,?4) ON CONFLICT DO UPDATE SET value=?3, source=?4"),
    ] {
        for r in rows(&dir.join(file))? { t.execute(sql, rusqlite::params_from_iter(r.iter())).map_err(|x| format!("{file} {r:?}: {x}"))?; }
    }
    t.commit().map_err(e)?;
    Ok(v.len())
}
