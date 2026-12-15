//! Loads the taxonomy CSVs into the database: at startup of the standalone server, and from the owner's machine with
//! `autodex-server load-catalog` for Turso (never on a serverless cold start).
//!
//! Two sources, kept apart (docs/CATALOGUE.md):
//! - `vehicles.csv`, `specs.csv`, `variants.csv`, `rarity.csv`: the pilot list, the vehicles the model was trained on
//!   (`source = 'pilot'`).
//! - `catalogue/vehicles.csv`, `specs.csv`, `aliases.csv`, `related.csv`, `pilot_wikidata.csv`: the browse-only import
//!   from Wikidata (`source = 'wikidata'`, taxonomy/wikidata_import.py). Optional.
//!
//! Whether a vehicle is recognisable is not stored here: it is whatever the loaded model's classes say.
//! The loader never deletes a vehicle. An imported vehicle that leaves the import is retired (`retired_at`), so garages
//! that refer to it keep working.
use crate::db::Db;
use serde_json::{Value as Json, json};
use std::{
    collections::{HashMap, HashSet},
    path::Path,
};

/// RFC 4180 CSV: quoted fields, doubled quotes, commas and line breaks inside quotes. Imported names contain commas.
pub fn parse_csv(s: &str) -> Result<Vec<Vec<String>>, String> {
    let (mut rows, mut row, mut field, mut quoted, mut chars) =
        (vec![], vec![], String::new(), false, s.chars().peekable());
    while let Some(ch) = chars.next() {
        match (ch, quoted) {
            ('"', true) if chars.peek() == Some(&'"') => {
                chars.next();
                field.push('"');
            }
            ('"', true) => quoted = false,
            ('"', false) if field.is_empty() => quoted = true,
            (',', false) => row.push(std::mem::take(&mut field)),
            ('\r', false) => {}
            ('\n', false) => {
                row.push(std::mem::take(&mut field));
                rows.push(std::mem::take(&mut row));
            }
            (c, _) => field.push(c),
        }
    }
    if quoted {
        return Err("unterminated quoted field".into());
    }
    if !field.is_empty() || !row.is_empty() {
        row.push(field);
        rows.push(row);
    }
    Ok(rows.into_iter().filter(|r| !(r.len() == 1 && r[0].trim().is_empty())).collect())
}

/// Rows of a CSV file as maps from column name, or none if the file does not exist.
fn table(p: &Path) -> Result<Vec<HashMap<String, String>>, String> {
    let s = match std::fs::read_to_string(p) {
        Ok(s) => s,
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => return Ok(vec![]),
        Err(e) => return Err(format!("{}: {e}", p.display())),
    };
    let mut rows = parse_csv(&s).map_err(|e| format!("{}: {e}", p.display()))?.into_iter();
    let head: Vec<String> = rows.next().unwrap_or_default().into_iter().map(|h| h.trim().to_string()).collect();
    rows.enumerate()
        .map(|(i, r)| {
            if r.len() != head.len() {
                return Err(format!("{}: line {}: {} columns, expected {}", p.display(), i + 2, r.len(), head.len()));
            }
            Ok(head.iter().cloned().zip(r.into_iter().map(|x| x.trim().to_string())).collect())
        })
        .collect()
}

/// A column's value, or "" when the file has no such column (older or synthetic files).
fn g<'a>(r: &'a HashMap<String, String>, k: &str) -> &'a str {
    r.get(k).map_or("", String::as_str)
}

/// Search terms: lower case, common Latin accents folded, split at anything that is not a letter or digit.
/// The same function splits a query, so "Citroën" and "citroen" meet.
pub fn terms(text: &str) -> Vec<String> {
    let mut s = String::with_capacity(text.len());
    for c in text.chars().flat_map(char::to_lowercase) {
        s.push(match c {
            'à' | 'á' | 'â' | 'ã' | 'ä' | 'å' | 'ā' => 'a',
            'ç' | 'č' | 'ć' => 'c',
            'è' | 'é' | 'ê' | 'ë' | 'ē' | 'ě' => 'e',
            'ì' | 'í' | 'î' | 'ï' | 'ī' => 'i',
            'ñ' | 'ń' | 'ň' => 'n',
            'ò' | 'ó' | 'ô' | 'õ' | 'ö' | 'ø' | 'ō' | 'ő' => 'o',
            'ù' | 'ú' | 'û' | 'ü' | 'ū' | 'ů' | 'ű' => 'u',
            'ý' | 'ÿ' => 'y',
            'š' | 'ś' | 'ş' => 's',
            'ž' | 'ź' | 'ż' => 'z',
            'ř' => 'r',
            'ł' => 'l',
            'đ' | 'ď' => 'd',
            'ť' | 'ţ' => 't',
            'ğ' => 'g',
            'ß' => 's',
            c if c.is_ascii_alphanumeric() => c,
            _ => ' ',
        });
    }
    let mut v: Vec<String> = s.split_whitespace().map(str::to_string).collect();
    v.dedup();
    v
}

/// Sort order for lists and keyset paging: make, model, first year, id.
pub fn sort_key(make: &str, model: &str, year_from: Option<i64>, id: &str) -> String {
    format!("{}\u{1f}{}\u{1f}{:04}\u{1f}{id}", make.to_lowercase(), model.to_lowercase(), year_from.unwrap_or(0))
}

const CHUNK: usize = 500;

/// Upserts the catalogue in one transaction. Rows travel as JSON parameters that SQLite expands with `json_each`, in
/// chunks, so a Turso load costs a few dozen round trips at any size (one per row took 49 s for 24 vehicles). Unchanged
/// rows are not rewritten: on Turso every written row counts against the monthly allowance. Returns the number of
/// vehicles in the files.
pub async fn load(db: &Db, dir: &Path) -> Result<usize, String> {
    load_with(db, dir, true).await
}

/// `load` with the Wikidata import left out when `imported` is false (tests that need exactly the pilot list).
pub async fn load_with(db: &Db, dir: &Path, imported: bool) -> Result<usize, String> {
    let e = |e: libsql::Error| e.to_string();
    let year = |x: &str| x.parse::<i64>().ok();
    let pilot = table(&dir.join("vehicles.csv"))?;
    if pilot.is_empty() {
        return Err(format!("no vehicles in {}", dir.display()));
    }
    let cat = if imported { dir.join("catalogue") } else { dir.join("catalogue-not-loaded") };
    let imported = table(&cat.join("vehicles.csv"))?;
    // Wikidata id and country of origin for pilot vehicles the import matched.
    let pilot_wd: HashMap<String, (String, String)> = table(&cat.join("pilot_wikidata.csv"))?
        .into_iter()
        .map(|r| (g(&r, "vehicle_id").to_string(), (g(&r, "wikidata").to_string(), g(&r, "origin").to_string())))
        .collect();
    let pilot_field = |id: &str, k: usize| {
        pilot_wd.get(id).map(|p| if k == 0 { p.0.clone() } else { p.1.clone() }).filter(|v| !v.is_empty())
    };
    let mut aliases: HashMap<String, Vec<String>> = HashMap::new();
    for r in table(&cat.join("aliases.csv"))? {
        aliases.entry(g(&r, "vehicle_id").to_string()).or_default().push(g(&r, "alias").to_string());
    }

    let (mut vehicles, mut seen, mut term_rows) = (vec![], HashSet::new(), vec![]);
    for (source, rows) in [("pilot", &pilot), ("wikidata", &imported)] {
        for r in rows {
            let id = &g(r, "id").to_string();
            if id.is_empty() || !seen.insert(id.clone()) {
                return Err(format!("{source}: empty or duplicate vehicle id {id:?}"));
            }
            let opt = |k: &str| r.get(k).filter(|v| !v.is_empty()).cloned();
            let y0 = year(g(r, "year_from"));
            let wikidata = opt("wikidata").or_else(|| pilot_field(id, 0));
            let origin = opt("origin").or_else(|| pilot_field(id, 1));
            vehicles.push(json!([
                id,
                g(r, "make"),
                g(r, "model"),
                g(r, "generation"),
                y0,
                year(g(r, "year_to")),
                g(r, "body"),
                source,
                origin,
                wikidata,
                opt("commons"),
                sort_key(g(r, "make"), g(r, "model"), y0, id)
            ]));
            let mut t: Vec<String> =
                [&g(r, "make"), &g(r, "model"), &g(r, "generation")].iter().flat_map(|x| terms(x)).collect();
            for a in aliases.get(id).into_iter().flatten() {
                t.extend(terms(a));
            }
            t.sort();
            t.dedup();
            term_rows.push((id.clone(), t));
        }
    }
    let known = |v: &str| seen.contains(v);
    // Imported specs leave `source` empty: it is the vehicle's own Wikidata page (keeps specs.csv under the 1 MB file limit).
    let item: HashMap<String, String> = imported
        .iter()
        .map(|r| (g(r, "id").to_string(), g(r, "wikidata").to_string()))
        .filter(|(_, q)| !q.is_empty())
        .collect();
    let mut specs = vec![];
    for (f, own_page) in [(dir.join("specs.csv"), false), (cat.join("specs.csv"), true)] {
        for r in table(&f)? {
            if !known(g(&r, "vehicle_id")) {
                return Err(format!("{}: unknown vehicle {}", f.display(), g(&r, "vehicle_id")));
            }
            let mut source = g(&r, "source").to_string();
            if source.is_empty()
                && own_page
                && let Some(q) = item.get(g(&r, "vehicle_id"))
            {
                source = format!("https://www.wikidata.org/wiki/{q}");
            }
            if source.is_empty() {
                return Err(format!("{}: spec without a source for {}", f.display(), g(&r, "vehicle_id")));
            }
            specs.push(json!([g(&r, "vehicle_id"), g(&r, "key"), g(&r, "value"), source]));
        }
    }
    let rarity = table(&dir.join("rarity.csv"))?
        .into_iter()
        .map(|r| {
            let tier: i64 = g(&r, "tier").parse().map_err(|_| format!("rarity.csv: bad tier: {r:?}"))?;
            Ok(json!([g(&r, "vehicle_id"), g(&r, "region"), tier]))
        })
        .collect::<Result<Vec<Json>, String>>()?;
    let variants: Vec<Json> = table(&dir.join("variants.csv"))?
        .into_iter()
        .map(|r| json!([g(&r, "id"), g(&r, "vehicle_id"), g(&r, "name")]))
        .collect();
    let alias_rows: Vec<Json> =
        aliases.iter().filter(|(v, _)| known(v)).flat_map(|(v, a)| a.iter().map(move |a| json!([v, a]))).collect();
    let related: Vec<Json> = table(&cat.join("related.csv"))?
        .into_iter()
        .filter(|r| known(g(r, "vehicle_id")) && known(g(r, "related_id")))
        .map(|r| json!([g(&r, "vehicle_id"), g(&r, "related_id"), g(&r, "relation")]))
        .collect();

    let c = db.conn().await.map_err(|e| format!("{e:?}"))?;
    let t = c.transaction().await.map_err(e)?;
    let run = async |sql: &str, rows: &[Json]| -> Result<(), String> {
        for part in rows.chunks(CHUNK) {
            t.execute(sql, [Json::Array(part.to_vec()).to_string()])
                .await
                .map_err(|x| format!("{x}: {}", &sql[..60.min(sql.len())]))?;
        }
        Ok(())
    };
    run("INSERT INTO vehicles (id, make, model, generation, year_from, year_to, body, source, origin, wikidata, commons, sort_key)
        SELECT value->>0, value->>1, value->>2, value->>3, value->>4, value->>5, value->>6, value->>7, value->>8, value->>9, value->>10, value->>11
        FROM json_each(?1) WHERE true
        ON CONFLICT (id) DO UPDATE SET make=excluded.make, model=excluded.model, generation=excluded.generation, year_from=excluded.year_from,
          year_to=excluded.year_to, body=excluded.body, source=excluded.source, origin=excluded.origin, wikidata=excluded.wikidata,
          commons=excluded.commons, sort_key=excluded.sort_key, retired_at=NULL
        WHERE make IS NOT excluded.make OR model IS NOT excluded.model OR generation IS NOT excluded.generation
          OR year_from IS NOT excluded.year_from OR year_to IS NOT excluded.year_to OR body IS NOT excluded.body OR source IS NOT excluded.source
          OR origin IS NOT excluded.origin OR wikidata IS NOT excluded.wikidata OR commons IS NOT excluded.commons
          OR sort_key IS NOT excluded.sort_key OR retired_at IS NOT NULL", &vehicles).await?;
    // Retire, never delete: imported vehicles that left the import, and pilot rows that left vehicles.csv.
    let ids: Vec<Json> = seen.iter().map(|i| json!(i)).collect();
    t.execute(
        "UPDATE vehicles SET retired_at = ?2 WHERE retired_at IS NULL AND id NOT IN (SELECT value FROM json_each(?1))",
        libsql::params![Json::Array(ids).to_string(), crate::now()],
    )
    .await
    .map_err(e)?;
    run("INSERT INTO rarity (vehicle_id, region, tier) SELECT value->>0, value->>1, value->>2 FROM json_each(?1) WHERE true
        ON CONFLICT DO UPDATE SET tier=excluded.tier WHERE tier IS NOT excluded.tier", &rarity).await?;
    run("INSERT INTO variants (id, vehicle_id, name) SELECT value->>0, value->>1, value->>2 FROM json_each(?1) WHERE true
        ON CONFLICT (id) DO UPDATE SET name=excluded.name WHERE name IS NOT excluded.name", &variants).await?;
    run("INSERT INTO specs (vehicle_id, key, value, source) SELECT value->>0, value->>1, value->>2, value->>3 FROM json_each(?1) WHERE true
        ON CONFLICT DO UPDATE SET value=excluded.value, source=excluded.source WHERE value IS NOT excluded.value OR source IS NOT excluded.source", &specs).await?;
    run("INSERT INTO vehicle_aliases (vehicle_id, alias) SELECT value->>0, value->>1 FROM json_each(?1) WHERE true ON CONFLICT DO NOTHING", &alias_rows).await?;
    run("INSERT INTO vehicle_related (vehicle_id, related_id, relation) SELECT value->>0, value->>1, value->>2 FROM json_each(?1) WHERE true ON CONFLICT DO NOTHING", &related).await?;
    // Terms per chunk of vehicles: add the new ones, drop the ones those vehicles no longer have.
    for part in term_rows.chunks(CHUNK) {
        let pairs: Vec<Json> = part.iter().flat_map(|(v, ts)| ts.iter().map(move |t| json!([t, v]))).collect();
        let vids: Vec<Json> = part.iter().map(|(v, _)| json!(v)).collect();
        let (pairs, vids) = (Json::Array(pairs).to_string(), Json::Array(vids).to_string());
        t.execute(
            "DELETE FROM vehicle_terms WHERE vehicle_id IN (SELECT value FROM json_each(?1))
            AND NOT EXISTS (SELECT 1 FROM json_each(?2) j WHERE j.value->>0 = term AND j.value->>1 = vehicle_id)",
            [vids, pairs.clone()],
        )
        .await
        .map_err(e)?;
        t.execute("INSERT INTO vehicle_terms (term, vehicle_id) SELECT value->>0, value->>1 FROM json_each(?1) WHERE true ON CONFLICT DO NOTHING", [pairs]).await.map_err(e)?;
    }
    // The make list: totals of vehicles in lists (not retired) and the most common country of origin.
    t.execute("INSERT INTO catalogue_makes (make, total, origin)
        SELECT make, COUNT(*), (SELECT origin FROM vehicles w WHERE w.make = v.make AND w.origin IS NOT NULL AND w.retired_at IS NULL GROUP BY origin ORDER BY COUNT(*) DESC, origin LIMIT 1)
        FROM vehicles v WHERE retired_at IS NULL GROUP BY make
        ON CONFLICT (make) DO UPDATE SET total=excluded.total, origin=excluded.origin WHERE total IS NOT excluded.total OR origin IS NOT excluded.origin", ()).await
        .map_err(e)?;
    t.execute("DELETE FROM catalogue_makes WHERE make NOT IN (SELECT make FROM vehicles WHERE retired_at IS NULL)", ())
        .await
        .map_err(e)?;
    t.commit().await.map_err(e)?;
    Ok(vehicles.len())
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn csv_quotes_and_commas() {
        let r = parse_csv("a,b,c\n\"x, y\",\"say \"\"hi\"\"\",\n\"multi\nline\",2,3\r\n").unwrap();
        assert_eq!(r, vec![vec!["a", "b", "c"], vec!["x, y", "say \"hi\"", ""], vec!["multi\nline", "2", "3"]]);
        assert!(parse_csv("\"open").is_err());
    }
    #[test]
    fn terms_fold_and_split() {
        assert_eq!(terms("Citroën DS (D-series)"), ["citroen", "ds", "d", "series"]);
        assert_eq!(terms("Mercedes-Benz W124 E-Class"), ["mercedes", "benz", "w124", "e", "class"]);
        assert!(terms(" ,;").is_empty());
    }
}
