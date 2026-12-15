//! On-device benchmark: the same decode, preprocess, inference and plate code as the server, compiled for the phone.
//! Usage: ondevice MODEL_DIR THREADS < lines of "path<TAB>class". Prints one JSON line with accuracy and stage timings.
use autodex_core as vision;

use std::{io::BufRead, path::Path, time::Instant};
use vision::{Classifier, PlateFinder};

fn main() {
    let a: Vec<String> = std::env::args().collect();
    let threads: usize = a.get(2).and_then(|v| v.parse().ok()).unwrap_or(1);
    let start = Instant::now();
    let t = Instant::now();
    let m = vision::Rten::load(Path::new(&a[1]), threads).expect("model");
    let plates = vision::RtenPlates::load(Path::new(&a[1]), threads).expect("plate model");
    let load_ms = t.elapsed().as_secs_f64() * 1e3;
    let (mut n, mut ok, mut known) = (0u32, 0u32, 0u32);
    let mut ms: [Vec<f64>; 5] = Default::default();
    for l in std::io::stdin().lock().lines() {
        let l = l.expect("stdin");
        let (p, c) = l.split_once('\t').expect("tab-separated");
        let b = std::fs::read(p).expect("photo");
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
        let (pred, k) = vision::combine(m.meta(), &[z]);
        n += 1;
        ok += pred.first().is_some_and(|p| p.vehicle_id == c) as u32;
        known += k as u32;
    }
    let mut st = serde_json::Map::new();
    for (name, v) in ["decode", "preprocess", "inference", "hash", "plates"].iter().zip(&mut ms) {
        if v.is_empty() {
            continue;
        }
        v.sort_by(f64::total_cmp);
        let q = |p: f64| (v[((v.len() as f64 * p) as usize).min(v.len() - 1)] * 100.0).round() / 100.0;
        st.insert(name.to_string(), serde_json::json!({"p50": q(0.5), "p95": q(0.95), "p99": q(0.99)}));
    }
    let f = n.max(1) as f64;
    let wall = start.elapsed().as_secs_f64();
    let cpu: f64 = std::fs::read_to_string("/proc/self/stat")
        .ok()
        .and_then(|s| {
            let v: Vec<f64> =
                s.rsplit(')').next()?.split_whitespace().skip(11).take(2).filter_map(|x| x.parse().ok()).collect();
            Some(v.iter().sum::<f64>() / 100.0)
        })
        .unwrap_or(0.0);
    let peak_kb: u64 = std::fs::read_to_string("/proc/self/status")
        .ok()
        .and_then(|s| {
            s.lines().find(|l| l.starts_with("VmHWM:")).and_then(|l| l.split_whitespace().nth(1)?.parse().ok())
        })
        .unwrap_or(0);
    println!(
        "{}",
        serde_json::json!({"photos": n, "threads": threads, "model_load_ms": (load_ms * 10.0).round() / 10.0,
        "wall_s": (wall * 100.0).round() / 100.0, "cpu_s": (cpu * 100.0).round() / 100.0, "cores_busy": (cpu / wall * 100.0).round() / 100.0, "peak_rss_mb": (peak_kb as f64 / 102.4).round() / 10.0, "accepted": known as f64 / f, "accepted_and_right": ok as f64 / f, "stages_ms": st})
    );
}
