//! Runs photos through the production decode, resize and inference path. Usage: classify MODEL_DIR < lines of "path<TAB>class".
//! stdout: one line per photo, "path<TAB>class<TAB>logits"; compare with ml/parity.py. stderr: accuracy and time per stage.
use autodex_server::vision::{self, Classifier, PlateFinder, Rten, RtenPlates};
use std::{
    io::{BufRead, Write},
    path::Path,
    time::Instant,
};

fn main() {
    let dir = std::env::args().nth(1).expect("model dir");
    let threads = std::env::var("AUTODEX_THREADS").ok().and_then(|v| v.parse().ok()).unwrap_or(2);
    let m = Rten::load(Path::new(&dir), threads).expect("model");
    let plates = RtenPlates::load(Path::new(&dir), threads).expect("plate model");
    let (mut n, mut ok, mut known) = (0u32, 0u32, 0u32);
    let mut ms: [Vec<f64>; 5] = Default::default();
    let mut out = std::io::BufWriter::new(std::io::stdout().lock());
    for l in std::io::stdin().lock().lines() {
        let l = l.expect("stdin");
        let (p, c) = l.split_once('\t').expect("tab-separated");
        let b = std::fs::read(p).expect(p);
        let mut t = Instant::now();
        let mut lap = |i: usize| {
            ms[i].push(t.elapsed().as_secs_f64() * 1e3);
            t = Instant::now();
        };
        let im = vision::decode(&b).expect("decode");
        lap(0);
        let x = m.preprocess(&im);
        lap(1);
        let z = m.infer(x).expect("infer");
        lap(2);
        vision::dhash(&im);
        lap(3);
        if let Some(f) = &plates {
            f.plates(&im).expect("plates");
            lap(4);
        }
        writeln!(out, "{p}\t{c}\t{}", z.iter().map(|v| format!("{v:.5}")).collect::<Vec<_>>().join(" "))
            .expect("stdout");
        let (pred, k) = vision::combine(m.meta(), &[z]);
        n += 1;
        ok += pred.first().is_some_and(|p| p.vehicle_id == c) as u32;
        known += k as u32;
    }
    let f = n.max(1) as f64;
    eprintln!("n={n} accepted={:.4} accepted_and_right={:.4}", known as f64 / f, ok as f64 / f);
    for (name, v) in ["decode", "preprocess", "inference", "hash", "plates"].iter().zip(&mut ms) {
        if v.is_empty() {
            continue;
        }
        v.sort_by(f64::total_cmp);
        let q = |p: f64| v[((v.len() as f64 * p) as usize).min(v.len() - 1)];
        eprintln!("{name:10} p50={:.2} p95={:.2} p99={:.2} ms", q(0.50), q(0.95), q(0.99));
    }
}
