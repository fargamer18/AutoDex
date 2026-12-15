//! On-device recognition for the Android app, through JNI.
//!
//! Decoding, preprocessing and the known/unknown decision are autodex-core, the same code the server runs, so an offline
//! answer equals the server's for the same model files. An offline answer is a preview only: XP and garage entries still
//! come from the server, which identifies the photos again when the phone is back online.
use autodex_core::{Classifier, MAX_BYTES, PlateFinder, Rten, RtenPlates, combine, decode};
use serde_json::json;
use std::path::Path;

pub mod jni;

/// Bumped whenever an exported function changes. The app refuses a library with another number.
pub const ABI: i32 = 1;
pub const MAX_PHOTOS: usize = 4;

pub struct Engine {
    classifier: Rten,
    plates: Option<RtenPlates>,
}

impl Engine {
    /// `model.onnx` and `labels.json`, plus `plates.onnx` and `plates.json` if plate hiding is wanted. Same layout as the server's model directory.
    pub fn open(dir: &Path, threads: usize) -> Result<Self, String> {
        Ok(Self {
            classifier: Rten::load(dir, threads.clamp(1, 4))?,
            plates: RtenPlates::load(dir, threads.clamp(1, 4))?,
        })
    }

    /// The same JSON fields as the server's identify answer, without a sighting: `known`, `predictions`, `plates`.
    pub fn identify(&self, photos: &[Vec<u8>]) -> Result<String, String> {
        if photos.is_empty() || photos.len() > MAX_PHOTOS {
            return Err("give 1 to 4 photos".into());
        }
        let (mut logits, mut plates) = (vec![], self.plates.as_ref().map(|_| vec![]));
        for p in photos {
            let im = decode(p).map_err(|e| e.to_string())?;
            logits.push(self.classifier.logits(&im).map_err(|e| e.to_string())?);
            if let (Some(f), Some(out)) = (&self.plates, &mut plates) {
                out.push(f.plates(&im).map_err(|e| e.to_string())?);
            }
        }
        let (preds, known) = combine(self.classifier.meta(), &logits);
        let out = json!({ "known": known, "predictions": preds, "plates": plates, "model_note": self.classifier.meta().note }).to_string();
        // JNI's NewStringUTF takes modified UTF-8; ASCII is the same in both. Class ids are ASCII slugs.
        if !out.is_ascii() {
            return Err("non-ASCII label".into());
        }
        Ok(out)
    }
}

/// Size check before a photo is copied out of the Java heap.
pub fn photo_fits(len: usize) -> bool {
    len > 0 && len <= MAX_BYTES
}

#[cfg(test)]
mod tests {
    use super::*;
    /// Set AUTODEX_TEST_MODEL to a model directory (e.g. a copy of the serving one) and AUTODEX_TEST_PHOTO to a car photo.
    fn fixture() -> Option<(Engine, Vec<u8>)> {
        let (m, p) = (std::env::var("AUTODEX_TEST_MODEL").ok()?, std::env::var("AUTODEX_TEST_PHOTO").ok()?);
        Some((Engine::open(Path::new(&m), 1).unwrap(), std::fs::read(p).unwrap()))
    }

    #[test]
    fn same_answer_as_the_server_pipeline() {
        let Some((e, photo)) = fixture() else {
            eprintln!("skipped: AUTODEX_TEST_MODEL / AUTODEX_TEST_PHOTO not set");
            return;
        };
        let got: serde_json::Value = serde_json::from_str(&e.identify(std::slice::from_ref(&photo)).unwrap()).unwrap();
        // The server's steps, written out: decode, logits, combine.
        let im = decode(&photo).unwrap();
        let (p, k) = combine(e.classifier.meta(), &[e.classifier.logits(&im).unwrap()]);
        assert_eq!(got["known"], k);
        let g = got["predictions"].as_array().unwrap();
        assert_eq!(g.len(), p.len());
        // Compared with a tolerance: re-parsing JSON floats can differ from the printed value in the last bit.
        for (a, b) in g.iter().zip(&p) {
            assert!(
                a["vehicle_id"] == b.vehicle_id.as_str()
                    && (a["confidence"].as_f64().unwrap() - b.confidence as f64).abs() < 1e-6
            );
        }
        println!("{got}");
    }

    #[test]
    fn bad_input_is_an_error_not_a_crash() {
        let Some((e, _)) = fixture() else { return };
        assert!(e.identify(&[]).is_err());
        assert!(e.identify(&vec![vec![1, 2, 3]; 5]).is_err());
        assert!(e.identify(&[b"not an image".to_vec()]).is_err());
        assert!(!photo_fits(0) && !photo_fits(MAX_BYTES + 1) && photo_fits(1000));
    }
}
