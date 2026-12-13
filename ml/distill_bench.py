"""FP16 export and benchmark of the distilled student next to the frozen baseline, through the server's own code.

1. Exports artifacts/<student>/best.pt with ml/export.py (FP32, FP16, INT8, NCNN; FP16 is the deployment format).
2. For the student's FP16 file and a COPY of the frozen baseline's FP16 file (artifacts/baseline/pilot-v1 is never written):
   accuracy and PyTorch parity on val and test via ml/parity.py (server decode/resize/inference, 1 thread), stage latency
   p50/p95/p99, file size, and peak resident memory of the classifier process (getrusage of the child, classifier only:
   no plate model in these directories). Temperature and threshold come from each model's labels.json, set on validation.
The sealed fresh set and the street set are not loaded. Writes artifacts/distill/bench.json.
Usage: python ml/distill_bench.py STUDENT_NAME"""
import json, os, pathlib, re, resource, shutil, subprocess, sys

R = pathlib.Path(__file__).resolve().parents[1]; os.chdir(R); PY = sys.executable; D = R / "artifacts/distill"
BIN = os.environ.get("CARGO_TARGET_DIR", "/var/tmp/autodex/target") + "/release/examples/classify"
name = sys.argv[1]; ex = D / "export"


def serve_dir(dst, onnx, labels):
    if dst.exists(): shutil.rmtree(dst)
    dst.mkdir(parents=True); shutil.copy(onnx, dst / "model.onnx"); shutil.copy(labels, dst / "labels.json"); return dst


def peak_rss_mb(model_dir, split):
    rows = [l.split(",") for l in open("data/pilot/split.csv").read().splitlines()[1:]]
    inp = "".join(f"data/pilot/{r[0]}\t{r[1]}\n" for r in rows if r[3] == split)
    # A fresh interpreter, so the only child whose peak is reported is the classifier.
    code = ("import resource,subprocess,sys; subprocess.run([sys.argv[1], sys.argv[2]], input=sys.stdin.read(), text=True, capture_output=True, check=True);"
            "print(resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss)")
    r = subprocess.run([PY, "-c", code, BIN, str(model_dir)], input=inp, text=True, capture_output=True, check=True, env=os.environ | {"AUTODEX_THREADS": "1"})
    return round(int(r.stdout.strip()) / 1024, 1)


def bench(ckpt_name, model_dir):
    out = {"file_mb": round((model_dir / "model.onnx").stat().st_size / 1e6, 2)}
    for split in ("val", "test"):
        r = subprocess.run([PY, "ml/parity.py", "--name", ckpt_name, "--model", str(model_dir), "--split", split, "--report-only"],
                           capture_output=True, text=True, env=os.environ | {"AUTODEX_THREADS": "1"})
        if r.returncode: sys.exit(r.stdout + r.stderr)
        out[split] = json.loads((model_dir / f"parity_{split}.json").read_text())
        out[split]["server_accept"] = {k: float(v) for k, v in re.findall(r"(accepted|accepted_and_right)=([\d.]+)", r.stdout)}
        if split == "test":
            out["latency_ms_1_thread"] = {m[1]: {"p50": float(m[2]), "p95": float(m[3]), "p99": float(m[4])} for m in re.finditer(r"^(\w+)\s+p50=([\d.]+) p95=([\d.]+) p99=([\d.]+)", r.stdout, re.M)}
    out["peak_rss_mb_classifier_test_split"] = peak_rss_mb(model_dir, "test"); return out


def main():
    subprocess.run([PY, "ml/export.py", "--ckpt", f"artifacts/{name}/best.pt", "--out", str(ex)], check=True)
    res = {"student": name, "note": "PC (Ryzen 7 4800H), server code, 1 thread. Not phone numbers."}
    s = serve_dir(D / "serve_f16", ex / "model_f16.onnx", R / f"artifacts/{name}/labels.json")
    res["student_f16"] = bench(name, s)
    res["student_f32_file_mb"] = round((ex / "model_f32.onnx").stat().st_size / 1e6, 2)
    # Baseline: copy of the frozen pilot-v1 FP16 file, parity against its own checkpoint (artifacts/large_other_s1 = pilot-v1 model).
    b = serve_dir(D / "baseline_f16", R / "artifacts/baseline/pilot-v1/serve_f16/model.onnx", R / "artifacts/baseline/pilot-v1/serve_f16/labels.json")
    res["baseline_f16"] = bench("large_other_s1", b)
    (D / "bench.json").write_text(json.dumps(res, indent=1)); print(json.dumps({k: v for k, v in res.items()}, indent=1)[:3000])


if __name__ == "__main__": main()
