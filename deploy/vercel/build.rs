//! A real model is compiled in only when deploy.sh has put one in model/ (it does so only with AUTODEX_WEIGHTS_CLEARED=1).
fn main() {
    println!("cargo::rustc-check-cfg=cfg(bundled_model)");
    println!("cargo::rustc-check-cfg=cfg(bundled_plates)");
    println!("cargo::rerun-if-changed=model");
    let has = |f: &str| std::path::Path::new("model").join(f).exists();
    if has("model.onnx") && has("labels.json") {
        println!("cargo::rustc-cfg=bundled_model");
    }
    if has("plates.onnx") && has("plates.json") {
        println!("cargo::rustc-cfg=bundled_plates");
    }
}
