//! Usage: bench-rten model.onnx THREADS ITERS. Prints one CSV row.
use rten::{Model, RunOptions, ThreadPool};
use rten_tensor::{AsView, NdTensor};
use std::{hint::black_box, sync::Arc, time::Instant};

fn status(key: &str) -> f64 {
    let s = std::fs::read_to_string("/proc/self/status").unwrap();
    let kb: f64 = s.lines().find(|l| l.starts_with(key)).unwrap().split_whitespace().nth(1).unwrap().parse().unwrap();
    kb / 1024.0
}

fn main() {
    let a: Vec<String> = std::env::args().collect();
    let (threads, iters): (usize, usize) = (a[2].parse().unwrap(), a[3].parse().unwrap());
    let t = Instant::now();
    let model = Model::load_file(&a[1]).unwrap();
    let load = t.elapsed().as_secs_f64() * 1e3;
    // Deterministic pseudo-image; the NCNN harness generates the same values.
    let data: Vec<f32> = (0..3 * 224 * 224).map(|i| ((i * 7919) % 1000) as f32 / 250.0 - 2.0).collect();
    let x = NdTensor::from_data([1, 3, 224, 224], data);
    let pool = Arc::new(ThreadPool::with_num_threads(threads));
    let mut ms = Vec::with_capacity(iters);
    for i in 0..iters + 20 {
        let t = Instant::now();
        let opts = RunOptions::default().with_thread_pool(Some(pool.clone()));
        black_box(model.run_one(x.view().into(), Some(opts)).unwrap());
        if i >= 20 {
            ms.push(t.elapsed().as_secs_f64() * 1e3);
        }
    }
    ms.sort_by(f64::total_cmp);
    println!(
        "rten,{},{threads},{:.2},{:.2},{load:.1},{:.1}",
        a[1],
        ms[iters / 2],
        ms[iters * 95 / 100],
        status("VmHWM")
    );
}
