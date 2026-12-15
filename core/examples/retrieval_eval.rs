//! Runs the production reference index (`autodex_core::retrieval`) over embeddings written by `ml/embed_poc.py`, so the
//! embedding experiments measure the same FP16 storage and k-NN-mean scoring the server and phone would use.
//!
//!   retrieval_eval INPUT K TOP [SCORING] > answers.tsv
//!
//! SCORING (issue #65): `mean` (default, mean of the K best), `adaptive:PER` (per-vehicle k = clamp(round(n/PER), 1, K)),
//! `cap:N` (keep the first N references per vehicle, then mean of the K best).
//!
//! INPUT (little-endian): dim u32, references u32, then per reference a u16 length + UTF-8 vehicle id, then the reference
//! vectors (f32, dim each), then queries u32 and the query vectors (f32). Output: one line per query with TOP pairs
//! "vehicle<TAB>score". stderr: index size and search time per query (p50/p95, one thread).
use autodex_core::retrieval::{RefIndex, Scoring};
use std::{
    io::{BufWriter, Read, Write},
    time::Instant,
};

fn main() {
    let a: Vec<String> = std::env::args().collect();
    let (path, k, top) = (&a[1], a[2].parse::<usize>().unwrap(), a[3].parse::<usize>().unwrap());
    let mut b = vec![];
    std::fs::File::open(path).unwrap().read_to_end(&mut b).unwrap();
    let mut at = 0usize;
    let mut take = |n: usize| {
        let s = &b[at..at + n];
        at += n;
        s.to_vec()
    };
    let u32_ = |s: Vec<u8>| u32::from_le_bytes(s.try_into().unwrap()) as usize;
    let dim = u32_(take(4));
    let nref = u32_(take(4));
    let ids: Vec<String> = (0..nref)
        .map(|_| {
            let n = u16::from_le_bytes(take(2).try_into().unwrap()) as usize;
            String::from_utf8(take(n)).unwrap()
        })
        .collect();
    let floats = |s: Vec<u8>| s.as_chunks::<4>().0.iter().map(|c| f32::from_le_bytes(*c)).collect::<Vec<f32>>();
    let refs = floats(take(nref * dim * 4));
    let nq = u32_(take(4));
    let qs = floats(take(nq * dim * 4));

    let mut ix = RefIndex::new(dim);
    for (id, v) in ids.iter().zip(refs.chunks_exact(dim)) {
        ix.add(id, v).unwrap();
    }
    let mode = a.get(4).map(String::as_str).unwrap_or("mean");
    let scoring = match mode.split_once(':') {
        Some(("adaptive", per)) => Scoring::Adaptive { k, per: per.parse().unwrap() },
        Some(("cap", n)) => {
            ix = ix.capped(n.parse().unwrap());
            Scoring::MeanTopK(k)
        }
        None if mode == "mean" => Scoring::MeanTopK(k),
        _ => panic!("unknown scoring {mode}: mean, adaptive:PER or cap:N"),
    };
    let mut out = BufWriter::new(std::io::stdout().lock());
    let mut t = Vec::with_capacity(nq);
    for q in qs.chunks_exact(dim) {
        let s = Instant::now();
        let m = ix.search_with(q, scoring, top).unwrap();
        t.push(s.elapsed().as_secs_f64() * 1e3);
        let line: Vec<String> = m.iter().map(|m| format!("{}\t{:.6}", m.vehicle_id, m.score)).collect();
        writeln!(out, "{}", line.join("\t")).unwrap();
    }
    t.sort_by(f64::total_cmp);
    let p = |q: f64| t.get(((t.len() as f64 - 1.0) * q) as usize).copied().unwrap_or(0.0);
    eprintln!(
        "{{\"references\": {}, \"vehicles\": {}, \"dim\": {dim}, \"vector_bytes\": {}, \"queries\": {nq}, \"search_ms_p50\": {:.4}, \"search_ms_p95\": {:.4}}}",
        ix.len(),
        ix.vehicles(),
        ix.vector_bytes(),
        p(0.5),
        p(0.95)
    );
}
