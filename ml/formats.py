"""Accuracy, parity with PyTorch and stage timings of each format, through the server's own code. Writes artifacts/pilot/formats.json."""
import json, os, pathlib, re, subprocess, sys

A = pathlib.Path("artifacts/pilot"); name = json.loads((A / "selected.json").read_text())["name"]; out = {}
for f in ("f32", "f16", "int8"):
    d = A / f"serve_{f}"; out[f] = {"file_mb": round((d / "model.onnx").stat().st_size / 1e6, 2)}
    for split in ("val", "test"):
        r = subprocess.run([sys.executable, "ml/parity.py", "--name", name, "--model", str(d), "--split", split, "--report-only"], capture_output=True, text=True, env=os.environ | {"AUTODEX_THREADS": "1"})
        if r.returncode: sys.exit(r.stdout + r.stderr)
        out[f][split] = json.loads((d / f"parity_{split}.json").read_text())
    out[f]["timing_ms_1_thread"] = {m[1]: {"p50": float(m[2]), "p95": float(m[3]), "p99": float(m[4])} for m in re.finditer(r"^(\w+)\s+p50=([\d.]+) p95=([\d.]+) p99=([\d.]+)", r.stdout, re.M)}
(A / "formats.json").write_text(json.dumps(out, indent=1)); print(json.dumps(out, indent=1))
# Float formats must agree with PyTorch; INT8 is reported but not a deployment candidate.
sys.exit(any(out[f][s]["server"]["same_top1_as_pytorch"] < .97 for f in ("f32", "f16") for s in ("val", "test")))
