//! Reference index for retrieval-based recognition (docs/ML-PIPELINE.md §5): the route from 24 recognised cars toward
//! thousands without retraining a classifier for every added car. Shared by the server and the phone library, like the
//! rest of `core/`.
//!
//! - References are L2-normalised embeddings, several per vehicle, stored as FP16 (2 bytes per value): 6,000 vehicles x
//!   10 references x 256 dimensions is about 30 MB.
//! - A query is scored per vehicle by the mean cosine similarity of its `k` best references (the best method in
//!   reports/embedding-study.md, validation: 76.0% top-1 vs 73.3% for the single nearest reference).
//! - Search is flat (every reference is compared). `flat_search_timing` measures whether that is fast enough.
//!
//! Not wired into the server: no embedding model exists yet, and accuracy and rejection must first beat the softmax
//! baseline on the same classes (ML-PIPELINE.md §5). The acceptance threshold is chosen on validation, as for every model.

use std::collections::HashMap;

/// One vehicle's score for a query: mean similarity of its best `k` references (cosine, -1..1).
#[derive(Debug, Clone, PartialEq)]
pub struct Match {
    pub vehicle_id: String,
    pub score: f32,
}

/// How a vehicle's score is formed from its references' similarities to the query.
#[derive(Debug, Clone, Copy, PartialEq)]
pub enum Scoring {
    /// Mean of the `k` best references (fewer if the vehicle has fewer). Favours vehicles with many references.
    MeanTopK(usize),
    /// Mean of the best `clamp(round(n / per), 1, k)` references, `n` = the vehicle's reference count: a car with few
    /// photos is judged on its best one(s), not on an average that includes its weak ones (issue #65, option B).
    Adaptive { k: usize, per: usize },
}

#[derive(Debug, Default)]
pub struct RefIndex {
    dim: usize,
    vehicles: Vec<String>,
    by_id: HashMap<String, u32>,
    labels: Vec<u32>,
    /// FP16 bits, `dim` per reference, row-major.
    vecs: Vec<u16>,
}

const MAGIC: &[u8; 8] = b"ADXREF1\0";

impl RefIndex {
    pub fn new(dim: usize) -> Self {
        assert!(dim > 0, "embedding dimension must be positive");
        Self { dim, ..Default::default() }
    }

    pub fn dim(&self) -> usize {
        self.dim
    }
    pub fn len(&self) -> usize {
        self.labels.len()
    }
    pub fn is_empty(&self) -> bool {
        self.labels.is_empty()
    }
    pub fn vehicles(&self) -> usize {
        self.vehicles.len()
    }
    /// Bytes held by the vectors (the bulk of the index in memory and on disk).
    pub fn vector_bytes(&self) -> usize {
        self.vecs.len() * 2
    }

    /// Adds one reference embedding for `vehicle_id`. It is normalised here, so callers pass raw model outputs.
    pub fn add(&mut self, vehicle_id: &str, embedding: &[f32]) -> Result<(), String> {
        if embedding.len() != self.dim {
            return Err(format!("embedding has {} values, index expects {}", embedding.len(), self.dim));
        }
        let norm = embedding.iter().map(|v| v * v).sum::<f32>().sqrt();
        if !norm.is_finite() || norm == 0.0 {
            return Err("embedding is zero or not finite".into());
        }
        let label = match self.by_id.get(vehicle_id) {
            Some(&l) => l,
            None => {
                let l = self.vehicles.len() as u32;
                self.vehicles.push(vehicle_id.to_string());
                self.by_id.insert(vehicle_id.to_string(), l);
                l
            }
        };
        self.labels.push(label);
        self.vecs.extend(embedding.iter().map(|v| f32_to_f16(v / norm)));
        Ok(())
    }

    /// Number of references held for each vehicle, in index order.
    pub fn refs_per_vehicle(&self) -> Vec<usize> {
        let mut n = vec![0; self.vehicles.len()];
        for &l in &self.labels {
            n[l as usize] += 1;
        }
        n
    }

    /// A copy keeping at most `max` references per vehicle (the first ones added), so cars with many photos are not
    /// favoured by k-nearest scoring (issue #65, option A). Deterministic: depends only on insertion order.
    pub fn capped(&self, max: usize) -> Self {
        let mut out = Self::new(self.dim);
        let mut kept = vec![0usize; self.vehicles.len()];
        for (row, &l) in self.vecs.chunks_exact(self.dim).zip(&self.labels) {
            if kept[l as usize] < max {
                kept[l as usize] += 1;
                let id = &self.vehicles[l as usize];
                let label = *out.by_id.entry(id.clone()).or_insert_with(|| {
                    out.vehicles.push(id.clone());
                    (out.vehicles.len() - 1) as u32
                });
                out.labels.push(label);
                out.vecs.extend_from_slice(row);
            }
        }
        out
    }

    /// The `top` best vehicles for `query`, each scored by the mean of its `k` most similar references (fewer if the
    /// vehicle has fewer). Highest score first; ties keep index order.
    pub fn search(&self, query: &[f32], k: usize, top: usize) -> Result<Vec<Match>, String> {
        self.search_with(query, Scoring::MeanTopK(k), top)
    }

    /// Like `search`, with a choice of scoring rule (issue #65).
    pub fn search_with(&self, query: &[f32], scoring: Scoring, top: usize) -> Result<Vec<Match>, String> {
        if query.len() != self.dim {
            return Err(format!("query has {} values, index expects {}", query.len(), self.dim));
        }
        let norm = query.iter().map(|v| v * v).sum::<f32>().sqrt();
        if !norm.is_finite() || norm == 0.0 {
            return Err("query is zero or not finite".into());
        }
        let q: Vec<f32> = query.iter().map(|v| v / norm).collect();
        // Per-vehicle k: the same k for all, or one that shrinks with the vehicle's reference count.
        let ks: Vec<usize> = match scoring {
            Scoring::MeanTopK(k) => vec![k.max(1); self.vehicles.len()],
            Scoring::Adaptive { k, per } => {
                let per = per.max(1);
                self.refs_per_vehicle().iter().map(|&n| ((n + per / 2) / per).clamp(1, k.max(1))).collect()
            }
        };
        let k = ks.iter().copied().max().unwrap_or(1);
        let lut = f16_table();
        // Best k similarities per vehicle, kept sorted descending (k is small: a few references).
        let mut best: Vec<Vec<f32>> = vec![Vec::with_capacity(k); self.vehicles.len()];
        for (row, &label) in self.vecs.chunks_exact(self.dim).zip(&self.labels) {
            let s = dot(row, &q, lut);
            let (b, kv) = (&mut best[label as usize], ks[label as usize]);
            if b.len() < kv || s > b[b.len() - 1] {
                let at = b.partition_point(|&v| v >= s);
                b.insert(at, s);
                b.truncate(kv);
            }
        }
        let mut out: Vec<Match> = best
            .iter()
            .enumerate()
            .filter(|(_, b)| !b.is_empty())
            .map(|(i, b)| Match { vehicle_id: self.vehicles[i].clone(), score: b.iter().sum::<f32>() / b.len() as f32 })
            .collect();
        out.sort_by(|a, b| b.score.total_cmp(&a.score));
        out.truncate(top);
        Ok(out)
    }

    /// File format (little-endian): magic, dim u32, vehicles u32, references u32, each vehicle id as u16 length + UTF-8,
    /// one u32 label per reference, then the FP16 vectors.
    pub fn to_bytes(&self) -> Vec<u8> {
        let mut b = Vec::with_capacity(20 + self.labels.len() * (4 + 2 * self.dim));
        b.extend_from_slice(MAGIC);
        for n in [self.dim, self.vehicles.len(), self.labels.len()] {
            b.extend_from_slice(&(n as u32).to_le_bytes());
        }
        for v in &self.vehicles {
            b.extend_from_slice(&(v.len() as u16).to_le_bytes());
            b.extend_from_slice(v.as_bytes());
        }
        for l in &self.labels {
            b.extend_from_slice(&l.to_le_bytes());
        }
        for h in &self.vecs {
            b.extend_from_slice(&h.to_le_bytes());
        }
        b
    }

    /// Reads `to_bytes` output. Every length is checked against the input, so a damaged or hostile file is refused
    /// instead of causing a huge allocation or a panic.
    pub fn from_bytes(b: &[u8]) -> Result<Self, String> {
        let mut r = Reader { b, at: 0 };
        if r.take(8)? != MAGIC {
            return Err("not an AutoDex reference index".into());
        }
        let (dim, nv, nr) = (r.u32()? as usize, r.u32()? as usize, r.u32()? as usize);
        if dim == 0 || dim > 4096 {
            return Err(format!("implausible dimension {dim}"));
        }
        let need = nr.checked_mul(4 + 2 * dim).ok_or("size overflow")?;
        if nv > nr || need > b.len() {
            return Err("index is shorter than its header says".into());
        }
        let mut ix = RefIndex::new(dim);
        for _ in 0..nv {
            let n = r.u16()? as usize;
            let id = std::str::from_utf8(r.take(n)?).map_err(|_| "vehicle id is not UTF-8")?.to_string();
            if ix.by_id.insert(id.clone(), ix.vehicles.len() as u32).is_some() {
                return Err(format!("duplicate vehicle id {id}"));
            }
            ix.vehicles.push(id);
        }
        ix.labels = (0..nr).map(|_| r.u32()).collect::<Result<_, _>>()?;
        if ix.labels.iter().any(|&l| l as usize >= nv) {
            return Err("reference label out of range".into());
        }
        ix.vecs = (0..nr * dim).map(|_| r.u16()).collect::<Result<_, _>>()?;
        if r.at != b.len() {
            return Err("trailing bytes after the index".into());
        }
        Ok(ix)
    }
}

struct Reader<'a> {
    b: &'a [u8],
    at: usize,
}

impl Reader<'_> {
    fn take(&mut self, n: usize) -> Result<&[u8], String> {
        let end = self.at.checked_add(n).filter(|&e| e <= self.b.len()).ok_or("index is truncated")?;
        let s = &self.b[self.at..end];
        self.at = end;
        Ok(s)
    }
    fn u16(&mut self) -> Result<u16, String> {
        Ok(u16::from_le_bytes(self.take(2)?.try_into().unwrap()))
    }
    fn u32(&mut self) -> Result<u32, String> {
        Ok(u32::from_le_bytes(self.take(4)?.try_into().unwrap()))
    }
}

/// IEEE 754 half precision, round to nearest even. Embedding values are normalised (|v| <= 1), so the range is never
/// a concern in practice; overflow still saturates to infinity and tiny values become subnormals or zero.
pub fn f32_to_f16(v: f32) -> u16 {
    let x = v.to_bits();
    let sign = ((x >> 16) & 0x8000) as u16;
    let exp = ((x >> 23) & 0xff) as i32;
    let man = x & 0x7f_ffff;
    if exp == 0xff {
        return sign | 0x7c00 | if man != 0 { 0x200 } else { 0 };
    }
    let e = exp - 127 + 15;
    if e >= 0x1f {
        return sign | 0x7c00;
    }
    if e <= 0 {
        if e < -10 {
            return sign;
        }
        let m = man | 0x80_0000;
        let shift = (14 - e) as u32;
        let half = 1u32 << (shift - 1);
        let rest = m & ((1 << shift) - 1);
        let mut h = (m >> shift) as u16;
        if rest > half || (rest == half && h & 1 == 1) {
            h += 1;
        }
        return sign | h;
    }
    let mut h = ((e as u32) << 10 | (man >> 13)) as u16;
    let rest = man & 0x1fff;
    if rest > 0x1000 || (rest == 0x1000 && h & 1 == 1) {
        h += 1; // may carry into the exponent, which is the correct rounding
    }
    sign | h
}

/// Dot product of an FP16 row with an f32 query. Eight independent sums let the compiler vectorise (one running sum
/// cannot be reordered under IEEE rules); measured 4.7x faster on the PC (`flat_search_timing`).
fn dot(row: &[u16], q: &[f32], lut: &[f32]) -> f32 {
    let mut acc = [0f32; 8];
    let ((rc, rr), (qc, qr)) = (row.as_chunks::<8>(), q.as_chunks::<8>());
    for (r, x) in rc.iter().zip(qc) {
        for i in 0..8 {
            acc[i] += lut[r[i] as usize] * x[i];
        }
    }
    let tail: f32 = rr.iter().zip(qr).map(|(&h, &x)| lut[h as usize] * x).sum();
    acc.iter().sum::<f32>() + tail
}

/// All 65,536 half values decoded once (256 KB): the search loop then does a table read instead of bit manipulation.
fn f16_table() -> &'static [f32] {
    static T: std::sync::OnceLock<Vec<f32>> = std::sync::OnceLock::new();
    T.get_or_init(|| (0..=u16::MAX).map(f16_to_f32).collect())
}

pub fn f16_to_f32(h: u16) -> f32 {
    let sign = ((h & 0x8000) as u32) << 16;
    let exp = ((h >> 10) & 0x1f) as u32;
    let man = (h & 0x3ff) as u32;
    let bits = match (exp, man) {
        (0, 0) => sign,
        (0, _) => {
            // subnormal: normalise
            let mut e = 127 - 15 + 1;
            let mut m = man;
            while m & 0x400 == 0 {
                m <<= 1;
                e -= 1;
            }
            sign | (e << 23) | ((m & 0x3ff) << 13)
        }
        (0x1f, 0) => sign | 0x7f80_0000,
        (0x1f, _) => sign | 0x7fc0_0000,
        _ => sign | ((exp + 127 - 15) << 23) | (man << 13),
    };
    f32::from_bits(bits)
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Deterministic pseudo-random vectors (xorshift), so tests need no data and no extra crate.
    fn rng(seed: u64) -> impl FnMut() -> f32 {
        let mut s = seed.max(1);
        move || {
            s ^= s << 13;
            s ^= s >> 7;
            s ^= s << 17;
            (s >> 40) as f32 / (1u64 << 24) as f32 * 2.0 - 1.0
        }
    }

    #[test]
    fn f16_round_trip() {
        for v in [0.0f32, -0.0, 1.0, -1.0, 0.5, 0.1, -0.333, 1e-5, 6.1e-5, 65504.0, 1e6] {
            let back = f16_to_f32(f32_to_f16(v));
            let tol = (v.abs() * 1e-3).max(6e-8);
            assert!(v.abs() > 65504.0 && back.is_infinite() || (back - v).abs() <= tol, "{v} -> {back}");
        }
        assert!(f16_to_f32(f32_to_f16(f32::NAN)).is_nan());
        // Every finite half value survives f16 -> f32 -> f16 exactly.
        for h in 0..=0xffffu16 {
            if (h >> 10) & 0x1f != 0x1f {
                assert_eq!(f32_to_f16(f16_to_f32(h)), h, "{h:#06x}");
            }
        }
    }

    #[test]
    fn nearest_vehicle_wins_and_scores_average_the_best_k() {
        let mut ix = RefIndex::new(3);
        ix.add("a", &[1.0, 0.0, 0.0]).unwrap();
        ix.add("a", &[0.0, 1.0, 0.0]).unwrap();
        ix.add("b", &[0.9, 0.1, 0.0]).unwrap();
        ix.add("c", &[0.0, 0.0, 1.0]).unwrap();
        // k = 1: "a" has an exact match.
        let r = ix.search(&[2.0, 0.0, 0.0], 1, 3).unwrap();
        assert_eq!(r[0].vehicle_id, "a");
        assert!((r[0].score - 1.0).abs() < 1e-3);
        assert_eq!(r[1].vehicle_id, "b");
        // k = 2: "a" averages 1.0 and 0.0, so "b" (one reference, 0.994) comes first.
        let r = ix.search(&[1.0, 0.0, 0.0], 2, 2).unwrap();
        assert_eq!(r.iter().map(|m| m.vehicle_id.as_str()).collect::<Vec<_>>(), ["b", "a"]);
        assert!((r[1].score - 0.5).abs() < 1e-3);
    }

    #[test]
    fn bad_input_is_refused() {
        let mut ix = RefIndex::new(2);
        assert!(ix.add("a", &[1.0]).is_err());
        assert!(ix.add("a", &[0.0, 0.0]).is_err());
        assert!(ix.add("a", &[f32::NAN, 1.0]).is_err());
        ix.add("a", &[1.0, 0.0]).unwrap();
        assert!(ix.search(&[1.0, 0.0, 0.0], 1, 1).is_err());
        assert!(ix.search(&[0.0, 0.0], 1, 1).is_err());
    }

    #[test]
    fn file_round_trip_and_damage() {
        let mut r = rng(7);
        let mut ix = RefIndex::new(16);
        for v in 0..20 {
            for _ in 0..3 {
                let e: Vec<f32> = (0..16).map(|_| r()).collect();
                ix.add(&format!("vehicle-{v}"), &e).unwrap();
            }
        }
        let b = ix.to_bytes();
        let back = RefIndex::from_bytes(&b).unwrap();
        let q: Vec<f32> = (0..16).map(|_| r()).collect();
        assert_eq!(ix.search(&q, 3, 5).unwrap(), back.search(&q, 3, 5).unwrap());
        assert_eq!((back.len(), back.vehicles(), back.dim()), (60, 20, 16));
        // Truncated, trailing bytes, wrong magic, labels out of range: all refused, no panic.
        for n in [0, 7, 20, b.len() - 1] {
            assert!(RefIndex::from_bytes(&b[..n]).is_err(), "truncated at {n}");
        }
        let mut t = b.clone();
        t.push(0);
        assert!(RefIndex::from_bytes(&t).is_err());
        let mut m = b.clone();
        m[0] = b'X';
        assert!(RefIndex::from_bytes(&m).is_err());
        let mut huge = b.clone();
        huge[16..20].copy_from_slice(&u32::MAX.to_le_bytes()); // reference count
        assert!(RefIndex::from_bytes(&huge).is_err());
    }

    /// Flat-search timing at the planned scale (docs/ML-PIPELINE.md §5: 6,000 vehicles x 10 references x 256 values).
    /// Synthetic vectors: this measures speed and memory, not accuracy. On demand, on the PC:
    ///   cargo test --release --lib retrieval -- --ignored --nocapture
    #[test]
    #[ignore]
    fn flat_search_timing() {
        let (vehicles, refs, dim) = (6000, 10, 256);
        let mut r = rng(42);
        let mut ix = RefIndex::new(dim);
        let mut e = vec![0f32; dim];
        for v in 0..vehicles {
            let id = format!("v{v}");
            for _ in 0..refs {
                e.iter_mut().for_each(|x| *x = r());
                ix.add(&id, &e).unwrap();
            }
        }
        let q: Vec<Vec<f32>> = (0..50).map(|_| (0..dim).map(|_| r()).collect()).collect();
        let mut t = vec![];
        for x in &q {
            let s = std::time::Instant::now();
            std::hint::black_box(ix.search(x, 5, 5).unwrap());
            t.push(s.elapsed().as_secs_f64() * 1000.0);
        }
        t.sort_by(f64::total_cmp);
        let bytes = ix.to_bytes().len();
        println!(
            "flat search, {} references x {dim} (FP16, {:.1} MB vectors, file {:.1} MB): p50 {:.1} ms, p95 {:.1} ms, 1 thread",
            ix.len(),
            ix.vector_bytes() as f64 / 1e6,
            bytes as f64 / 1e6,
            t[t.len() / 2],
            t[t.len() * 95 / 100]
        );
    }

    /// Issue #65: a car with many near-ish references outscores a car with one very close reference under mean-of-k;
    /// both remedies let the close one win.
    #[test]
    fn reference_count_bias_and_its_remedies() {
        let dim = 4;
        let mut ix = RefIndex::new(dim);
        let q = [1.0, 0.0, 0.0, 0.0];
        // "many": 20 references at cosine ~0.8 to the query. "few": one at ~0.97 and four far ones (~0).
        for _ in 0..20 {
            ix.add("many", &[0.8, 0.6, 0.0, 0.0]).unwrap();
        }
        ix.add("few", &[0.97, 0.0, 0.243, 0.0]).unwrap();
        for _ in 0..4 {
            ix.add("few", &[0.0, 0.0, 0.0, 1.0]).unwrap();
        }
        assert_eq!(ix.refs_per_vehicle(), vec![20, 5]);
        assert_eq!(ix.search(&q, 5, 1).unwrap()[0].vehicle_id, "many"); // the bias
        let a = ix.search_with(&q, Scoring::Adaptive { k: 5, per: 4 }, 2).unwrap();
        assert_eq!(a[0].vehicle_id, "few"); // few: k = round(5/4) = 1
        assert!((a[0].score - 0.97).abs() < 0.01 && (a[1].score - 0.8).abs() < 0.01);
        assert_eq!(ix.search_with(&q, Scoring::MeanTopK(5), 2).unwrap(), ix.search(&q, 5, 2).unwrap());
        // k = 1 for everyone is the per = huge limit
        assert_eq!(ix.search_with(&q, Scoring::Adaptive { k: 5, per: 1000 }, 1).unwrap()[0].vehicle_id, "few");
    }

    #[test]
    fn capped_keeps_first_references_per_vehicle() {
        let mut ix = RefIndex::new(2);
        for i in 0..7 {
            ix.add("a", &[1.0, i as f32]).unwrap();
        }
        ix.add("b", &[0.0, 1.0]).unwrap();
        let c = ix.capped(3);
        assert_eq!((c.len(), c.vehicles(), c.refs_per_vehicle()), (4, 2, vec![3, 1]));
        assert_eq!(&c.vecs[..6], &ix.vecs[..6]); // the first three of "a", bit for bit
        assert_eq!(c.capped(3).to_bytes(), c.to_bytes());
    }
}
