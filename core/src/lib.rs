//! Untrusted image bytes -> bounded decode -> logits. Nothing here writes to disk.
//! Shared by the server and the on-device library (native/), so both decide the same way from the same model files.
pub mod retrieval;

use image::{
    DynamicImage, ImageDecoder, ImageFormat, ImageReader, Limits, RgbImage,
    imageops::{self, FilterType},
};
use rten::{Model, RunOptions, ThreadPool};
use rten_tensor::{AsView, Layout, NdTensor};
use serde::{Deserialize, Serialize};
use std::{io::Cursor, path::Path, sync::Arc};

#[derive(Debug)]
pub enum Error {
    Bad(&'static str),
    TooLarge,
    Internal(String),
}
pub type Result<T> = std::result::Result<T, Error>;

impl std::fmt::Display for Error {
    fn fmt(&self, f: &mut std::fmt::Formatter) -> std::fmt::Result {
        match self {
            Error::Bad(m) => f.write_str(m),
            Error::TooLarge => f.write_str("image too large"),
            Error::Internal(m) => f.write_str(m),
        }
    }
}

pub const MAX_BYTES: usize = 8 << 20;
/// All photos of one request together.
pub const MAX_UPLOAD: usize = 12 << 20;
pub const MAX_SIDE: u32 = 6000;
pub const MAX_PIXELS: u64 = 16_000_000;

const MEAN: [f32; 3] = [0.485, 0.456, 0.406];
const STD: [f32; 3] = [0.229, 0.224, 0.225];

pub trait Classifier: Send + Sync {
    fn meta(&self) -> &Meta;
    fn logits(&self, im: &RgbImage) -> Result<Vec<f32>>;
}

#[derive(Deserialize, Clone)]
pub struct Meta {
    pub classes: Vec<String>,
    pub temperature: f32,
    pub threshold: f32,
    pub size: u32,
    /// Shown to users when set, e.g. that this is a placeholder model.
    #[serde(default)]
    pub note: Option<String>,
}

pub struct Rten {
    model: Model,
    meta: Meta,
    pool: Arc<ThreadPool>,
}

impl Rten {
    /// Loads `model.onnx` and `labels.json` from a directory.
    pub fn load(dir: &Path, threads: usize) -> std::result::Result<Self, String> {
        let meta: Meta = serde_json::from_slice(&std::fs::read(dir.join("labels.json")).map_err(|e| e.to_string())?)
            .map_err(|e| e.to_string())?;
        if meta.temperature <= 0.0 || meta.classes.len() < 2 {
            return Err("labels.json is invalid".into());
        }
        let s = Self {
            model: Model::load_file(dir.join("model.onnx")).map_err(|e| e.to_string())?,
            meta,
            pool: Arc::new(ThreadPool::with_num_threads(threads)),
        };
        let n = s.logits(&RgbImage::new(s.meta.size, s.meta.size)).map_err(|e| format!("{e:?}"))?.len();
        if n != s.meta.classes.len() {
            return Err(format!("model has {n} outputs, labels.json has {}", s.meta.classes.len()));
        }
        Ok(s)
    }
}

impl Rten {
    /// Resize and normalise. Must stay equal to ml/data.py; ml/parity.py checks it.
    pub fn preprocess(&self, im: &RgbImage) -> NdTensor<f32, 4> {
        let n = self.meta.size as usize;
        // Triangle filtering widens with the downscale factor, as Pillow's BILINEAR does in ml/data.py.
        let im = imageops::resize(im, n as u32, n as u32, FilterType::Triangle);
        let mut x = vec![0f32; 3 * n * n];
        for (i, p) in im.pixels().enumerate() {
            for c in 0..3 {
                x[c * n * n + i] = (p.0[c] as f32 / 255.0 - MEAN[c]) / STD[c];
            }
        }
        NdTensor::from_data([1, 3, n, n], x)
    }

    pub fn infer(&self, x: NdTensor<f32, 4>) -> Result<Vec<f32>> {
        let out = self
            .model
            .run_one(x.view().into(), Some(RunOptions::default().with_thread_pool(Some(self.pool.clone()))))
            .map_err(|e| Error::Internal(e.to_string()))?;
        let out: NdTensor<f32, 2> = out.try_into().map_err(|_| Error::Internal("unexpected model output".into()))?;
        Ok(out.iter().copied().collect())
    }
}

impl Classifier for Rten {
    fn meta(&self) -> &Meta {
        &self.meta
    }
    fn logits(&self, im: &RgbImage) -> Result<Vec<f32>> {
        self.infer(self.preprocess(im))
    }
}

/// Each side of a hidden box grows by this share of its width or height. Same value as PAD in ml/plates.py.
const PLATE_PAD: f32 = 0.12;

/// Left, top, right, bottom as fractions of the photo after EXIF rotation.
pub type Box4 = [f32; 4];

pub trait PlateFinder: Send + Sync {
    fn plates(&self, im: &RgbImage) -> Result<Vec<Box4>>;
}

#[derive(Deserialize)]
struct PlateMeta {
    threshold: f32,
    size: usize,
}

pub struct RtenPlates {
    model: Model,
    meta: PlateMeta,
    pool: Arc<ThreadPool>,
}

impl RtenPlates {
    /// Loads `plates.onnx` and `plates.json`. A directory without them has no detector; a broken one is an error.
    pub fn load(dir: &Path, threads: usize) -> std::result::Result<Option<Self>, String> {
        if !dir.join("plates.onnx").exists() {
            return Ok(None);
        }
        let meta: PlateMeta =
            serde_json::from_slice(&std::fs::read(dir.join("plates.json")).map_err(|e| e.to_string())?)
                .map_err(|e| e.to_string())?;
        if !(0.01..1.0).contains(&meta.threshold) || !meta.size.is_multiple_of(32) || meta.size == 0 {
            return Err("plates.json is invalid".into());
        }
        let s = Self {
            model: Model::load_file(dir.join("plates.onnx")).map_err(|e| e.to_string())?,
            meta,
            pool: Arc::new(ThreadPool::with_num_threads(threads)),
        };
        s.plates(&RgbImage::new(64, 64)).map_err(|e| format!("{e:?}"))?;
        Ok(Some(s))
    }
}

impl PlateFinder for RtenPlates {
    fn plates(&self, im: &RgbImage) -> Result<Vec<Box4>> {
        let n = self.meta.size;
        let k = n as f64 / im.width().max(im.height()) as f64;
        let side = |v: u32| ((v as f64 * k).round_ties_even() as u32).clamp(1, n as u32);
        let (w, h) = (side(im.width()), side(im.height()));
        let small = imageops::resize(im, w, h, FilterType::Triangle);
        let mut x = vec![0f32; 3 * n * n];
        for (px, py, p) in small.enumerate_pixels() {
            for c in 0..3 {
                x[c * n * n + py as usize * n + px as usize] = (p.0[c] as f32 / 255.0 - MEAN[c]) / STD[c];
            }
        }
        let x = NdTensor::from_data([1, 3, n, n], x);
        let out = self
            .model
            .run_one(x.view().into(), Some(RunOptions::default().with_thread_pool(Some(self.pool.clone()))))
            .map_err(|e| Error::Internal(e.to_string()))?;
        let out: NdTensor<f32, 4> =
            out.try_into().map_err(|_| Error::Internal("unexpected plate model output".into()))?;
        let [_, ch, gh, gw] = out.shape();
        if ch != 5 || gh * 8 != n || gw * 8 != n {
            return Err(Error::Internal("unexpected plate model shape".into()));
        }
        Ok(decode_plates(&out.iter().copied().collect::<Vec<_>>(), n / 8, self.meta.threshold, w as f32, h as f32))
    }
}

/// Local maxima of the centre heatmap, each with four log distances in cells. Mirrors `decode` in ml/plates.py.
fn decode_plates(o: &[f32], g: usize, threshold: f32, w: f32, h: f32) -> Vec<Box4> {
    let at = |c: usize, y: usize, x: usize| o[(c * g + y) * g + x];
    let cut = (threshold / (1.0 - threshold)).ln();
    let mut out = vec![];
    for y in 0..g {
        for x in 0..g {
            let z = at(0, y, x);
            if z.is_nan()
                || z < cut
                || (y.saturating_sub(1)..(y + 2).min(g))
                    .any(|j| (x.saturating_sub(1)..(x + 2).min(g)).any(|i| at(0, j, i) > z))
            {
                continue;
            }
            let d = |c| at(c, y, x).exp().min(g as f32) * 8.0;
            let (l, t, r, b) = (d(1), d(2), d(3), d(4));
            let (cx, cy, pw, ph) =
                (x as f32 * 8.0 + 4.0, y as f32 * 8.0 + 4.0, PLATE_PAD * (l + r), PLATE_PAD * (t + b));
            let q = [
                ((cx - l - pw) / w).max(0.0),
                ((cy - t - ph) / h).max(0.0),
                ((cx + r + pw) / w).min(1.0),
                ((cy + b + ph) / h).min(1.0),
            ];
            if q[2] > q[0] && q[3] > q[1] {
                out.push((z, q));
            }
        }
    }
    out.sort_by(|a, b| b.0.total_cmp(&a.0));
    out.into_iter().take(40).map(|v| v.1).collect()
}

/// Decode with hard limits, checking dimensions before allocating pixels. Applies EXIF orientation, then drops all metadata.
pub fn decode(bytes: &[u8]) -> Result<RgbImage> {
    if bytes.len() > MAX_BYTES {
        return Err(Error::TooLarge);
    }
    let fmt = image::guess_format(bytes).map_err(|_| Error::Bad("unsupported image format"))?;
    if !matches!(fmt, ImageFormat::Jpeg | ImageFormat::Png | ImageFormat::WebP) {
        return Err(Error::Bad("unsupported image format"));
    }
    let mut r = ImageReader::with_format(Cursor::new(bytes), fmt);
    let mut l = Limits::default();
    l.max_image_width = Some(MAX_SIDE);
    l.max_image_height = Some(MAX_SIDE);
    l.max_alloc = Some(MAX_PIXELS * 4);
    r.limits(l);
    let map = |e| match e {
        image::ImageError::Limits(_) => Error::TooLarge,
        _ => Error::Bad("corrupt image"),
    };
    let mut d = r.into_decoder().map_err(map)?;
    let (w, h) = d.dimensions();
    if w as u64 * h as u64 > MAX_PIXELS {
        return Err(Error::TooLarge);
    }
    if w.min(h) < 64 {
        return Err(Error::Bad("image too small"));
    }
    let o = d.orientation().map_err(map)?;
    let mut im = DynamicImage::from_decoder(d).map_err(map)?;
    im.apply_orientation(o);
    Ok(im.into_rgb8())
}

/// 64-bit difference hash, stored in SQLite as i64.
pub fn dhash(im: &RgbImage) -> i64 {
    let g = imageops::grayscale(&imageops::resize(im, 9, 8, FilterType::Triangle));
    let mut h = 0u64;
    for y in 0..8 {
        for x in 0..8 {
            h = h << 1 | (g.get_pixel(x + 1, y).0[0] > g.get_pixel(x, y).0[0]) as u64;
        }
    }
    h as i64
}

#[derive(Serialize, Deserialize, Clone, Debug)]
pub struct Prediction {
    pub vehicle_id: String,
    pub confidence: f32,
}

/// Optional last class in labels.json, trained on cars outside the catalogue. Never shown as a prediction.
pub const OTHER: &str = "_other";
/// Alternatives below this are not offered, or a sure Land Cruiser could be claimed as a 1% Ferrari.
const MIN_ALTERNATIVE: f32 = 0.05;

/// Average logits over the angles, apply the calibrated temperature, and decide known/unknown.
pub fn combine(meta: &Meta, logits: &[Vec<f32>]) -> (Vec<Prediction>, bool) {
    let n = logits.len().max(1) as f32;
    let z: Vec<f32> =
        (0..meta.classes.len()).map(|i| logits.iter().map(|l| l[i]).sum::<f32>() / n / meta.temperature).collect();
    let m = z.iter().copied().fold(f32::NEG_INFINITY, f32::max);
    let e: Vec<f32> = z.iter().map(|v| (v - m).exp()).collect();
    let s: f32 = e.iter().sum();
    let mut p: Vec<Prediction> = meta
        .classes
        .iter()
        .zip(e)
        .filter(|(c, _)| *c != OTHER)
        .map(|(c, v)| Prediction { vehicle_id: c.clone(), confidence: v / s })
        .collect();
    p.sort_by(|a, b| b.confidence.total_cmp(&a.confidence));
    let known = p.first().is_some_and(|t| t.confidence >= meta.threshold);
    if !known {
        return (vec![], false);
    }
    p.truncate(3);
    p.retain(|v| v.confidence >= MIN_ALTERNATIVE.min(meta.threshold));
    (p, true)
}

#[cfg(test)]
mod tests {
    use super::*;
    fn meta() -> Meta {
        Meta {
            classes: ["a", "b", "c", "d"].map(String::from).to_vec(),
            temperature: 1.0,
            threshold: 0.6,
            size: 224,
            note: None,
        }
    }
    #[test]
    fn confident_is_known_flat_is_unknown() {
        let (p, k) = combine(&meta(), &[vec![5.0, 0.0, 0.0, 0.0]]);
        assert!(k && p[0].vehicle_id == "a" && p.len() == 1, "far-fetched alternatives are dropped");
        assert_eq!(combine(&meta(), &[vec![5.0, 4.0, 3.5, 0.0]]).0.len(), 3);
        let (p, k) = combine(&meta(), &[vec![0.1, 0.0, 0.0, 0.0]]);
        assert!(!k && p.is_empty());
    }
    #[test]
    fn other_output_means_unknown() {
        let mut m = meta();
        m.classes[3] = OTHER.into();
        assert!(!combine(&m, &[vec![3.0, 0.0, 0.0, 5.0]]).1);
        let (p, k) = combine(&m, &[vec![5.0, 4.0, 3.5, 3.9]]);
        assert!(k || p.is_empty());
        assert!(p.iter().all(|v| v.vehicle_id != OTHER));
    }
    #[test]
    fn second_angle_resolves_ambiguity() {
        let (p, _) = combine(&meta(), &[vec![2.0, 2.1, 0.0, 0.0], vec![4.0, 0.0, 0.0, 0.0]]);
        assert_eq!(p[0].vehicle_id, "a");
    }
    #[test]
    fn plate_boxes_are_decoded_and_clamped() {
        let (g, n) = (4, 16);
        let mut o = vec![-9.0f32; 5 * n];
        o[g + 2] = 3.0; // centre at cell (2, 1) = pixel (20, 12)
        o[g + 1] = 2.0; // weaker neighbour, suppressed
        for c in 1..5 {
            o[c * n + g + 2] = if c % 2 == 1 { 1f32.exp().ln() } else { 0.0 };
        }
        let b = decode_plates(&o, g, 0.5, 32.0, 16.0);
        assert_eq!(b.len(), 1);
        assert!(b[0][0] < b[0][2] && b[0][3] == 1.0 && b[0].iter().all(|v| (0.0..=1.0).contains(v)), "{b:?}");
        assert!(decode_plates(&vec![f32::NAN; 5 * n], g, 0.5, 32.0, 16.0).is_empty());
    }
    #[test]
    fn rejects_garbage_and_bombs() {
        assert!(matches!(decode(b"not an image"), Err(Error::Bad(_))));
        let mut b = vec![];
        RgbImage::new(5000, 4000).write_to(&mut Cursor::new(&mut b), ImageFormat::Png).unwrap();
        assert!(b.len() < MAX_BYTES && matches!(decode(&b), Err(Error::TooLarge)));
    }
}
