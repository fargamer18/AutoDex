//! A stand-in classifier for development without model weights (`AUTODEX_FAKE_MODEL=1`).
//!
//! It never looks at shapes, only at the photo's average colour, so its answers mean nothing about cars. That is the point:
//! contributors can run the whole identify → claim → XP flow, the Android app and the tests without the private weights.
//! A strongly coloured photo maps to one catalogue vehicle by hue; a grey, dark or washed-out photo is "not recognised".
//! `main.rs` refuses to start it on anything but a loopback address or with invitation codes on (a sign of a real server).
use crate::vision::{Classifier, Meta, Result};
use image::RgbImage;

pub struct DevModel(Meta);

impl DevModel {
    /// `classes` are catalogue vehicle ids, in a fixed order (the caller sorts them).
    pub fn new(classes: Vec<String>) -> Self {
        Self(Meta {
            classes,
            temperature: 1.0,
            threshold: 0.6,
            size: 224,
            note: Some(
                "Development fake model: it picks a car from the photo's colour. Answers are meaningless.".into(),
            ),
        })
    }

    /// The class index a colour maps to, or None for "not recognised". Public so tests and docs can predict answers.
    pub fn class_for(&self, rgb: [f32; 3]) -> Option<usize> {
        let n = self.0.classes.len();
        let (mx, mn) = (rgb.iter().copied().fold(0.0, f32::max), rgb.iter().copied().fold(255.0, f32::min));
        if n == 0 || mx < 40.0 || (mx - mn) / mx < 0.35 {
            return None;
        }
        let d = mx - mn;
        let h = if mx == rgb[0] {
            ((rgb[1] - rgb[2]) / d).rem_euclid(6.0)
        } else if mx == rgb[1] {
            (rgb[2] - rgb[0]) / d + 2.0
        } else {
            (rgb[0] - rgb[1]) / d + 4.0
        };
        Some(((h / 6.0 * n as f32) as usize).min(n - 1))
    }
}

impl Classifier for DevModel {
    fn meta(&self) -> &Meta {
        &self.0
    }
    fn logits(&self, im: &RgbImage) -> Result<Vec<f32>> {
        let n = self.0.classes.len();
        let px = (im.width() as f32 * im.height() as f32).max(1.0);
        let mut s = [0f32; 3];
        for p in im.pixels() {
            for (acc, v) in s.iter_mut().zip(p.0) {
                *acc += v as f32;
            }
        }
        let mut out = vec![0.0; n];
        // A confident first choice and two alternatives, like a real model's top three.
        if let Some(i) = self.class_for(s.map(|v| v / px)) {
            for (k, v) in [9.0, 7.0, 6.5].into_iter().enumerate() {
                out[(i + k) % n] = v;
            }
        }
        Ok(out)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::vision::combine;
    use image::Rgb;

    fn model() -> DevModel {
        DevModel::new((0..24).map(|i| format!("car{i:02}")).collect())
    }

    #[test]
    fn strong_colours_are_known_grey_is_not() {
        let m = model();
        let red = RgbImage::from_pixel(64, 64, Rgb([230, 20, 20]));
        let (p, known) = combine(m.meta(), &[m.logits(&red).unwrap()]);
        assert!(
            known && p[0].vehicle_id == "car00" && p.len() == 3,
            "{:?}",
            p.iter().map(|x| &x.vehicle_id).collect::<Vec<_>>()
        );
        let grey = RgbImage::from_pixel(64, 64, Rgb([128, 128, 128]));
        assert!(!combine(m.meta(), &[m.logits(&grey).unwrap()]).1);
        let dark = RgbImage::from_pixel(64, 64, Rgb([30, 0, 0]));
        assert!(!combine(m.meta(), &[m.logits(&dark).unwrap()]).1);
    }

    #[test]
    fn hues_spread_over_the_catalogue() {
        let m = model();
        let hit: std::collections::BTreeSet<usize> = (0..360)
            .map(|h| {
                let h = h as f32 / 60.0;
                let x = 255.0 * (1.0 - (h % 2.0 - 1.0).abs());
                let rgb = match h as u32 {
                    0 => [255.0, x, 0.0],
                    1 => [x, 255.0, 0.0],
                    2 => [0.0, 255.0, x],
                    3 => [0.0, x, 255.0],
                    4 => [x, 0.0, 255.0],
                    _ => [255.0, 0.0, x],
                };
                m.class_for(rgb).unwrap()
            })
            .collect();
        assert_eq!(hit.len(), 24);
    }
}
