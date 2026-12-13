"""Export the selected model in every format and lay out one server directory per format: artifacts/pilot/serve_{f32,f16,int8}."""
import json, pathlib, shutil, subprocess, sys

A = pathlib.Path("artifacts"); name = json.loads((A / "pilot/selected.json").read_text())["name"]; ex = A / "pilot/export"
subprocess.run([sys.executable, "ml/export.py", "--ckpt", str(A / name / "best.pt"), "--out", str(ex)], check=True)
for f in ("f32", "f16", "int8"):
    d = A / f"pilot/serve_{f}"; d.mkdir(exist_ok=True); shutil.copy(ex / f"model_{f}.onnx", d / "model.onnx"); shutil.copy(A / name / "labels.json", d)
    for p in ("plates.onnx", "plates.json"): shutil.copy(A / "plates" / p, d)
print("packaged", name)
