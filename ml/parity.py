"""Does production see what PyTorch sees? Runs the same photos through Pillow + PyTorch, Pillow + ONNX Runtime and the
server's own code (examples/classify: image crate + RTen), and fails if predictions differ on more than 1% of photos.

Usage: python ml/parity.py --name NAME --model DIR
"""
import argparse, json, os, pathlib, subprocess, sys
import numpy as np, onnxruntime as ort, torch

from data import Cars, load_split
from train import build

BIN = os.environ.get("CARGO_TARGET_DIR", "/var/tmp/autodex/target") + "/release/examples/classify"


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--name", required=True); ap.add_argument("--model", required=True); ap.add_argument("--set", default="pilot"); ap.add_argument("--split", default="val"); ap.add_argument("--report-only", action="store_true"); a = ap.parse_args()
    root = pathlib.Path("data") / a.set; rows = load_split(root, a.split); c = torch.load(f"artifacts/{a.name}/best.pt", map_location="cpu", weights_only=True)
    m = build(c["arch"], len(c["classes"]), False); m.load_state_dict(c["model"]); m.eval(); ds = Cars(root, rows, c["classes"]); xs = [ds[i][0][None] for i in range(len(ds))]
    with torch.inference_mode(): pt = torch.cat([m(x) for x in xs]).numpy()
    s = ort.InferenceSession(f"{a.model}/model.onnx", providers=["CPUExecutionProvider"]); on = np.concatenate([s.run(None, {"input": x.numpy()})[0] for x in xs])
    r = subprocess.run([BIN, a.model], input="".join(f"{root / q['path']}\t{q['class']}\n" for q in rows), capture_output=True, text=True, check=True)
    rs = np.array([[float(v) for v in l.split("\t")[2].split()] for l in r.stdout.splitlines()]); assert rs.shape == pt.shape
    y = np.array([ds.idx[rows[i]["class"]] for i in range(len(rows))]); sm = lambda z: np.exp(z - z.max(1, keepdims=True)) / np.exp(z - z.max(1, keepdims=True)).sum(1, keepdims=True); rep = {"photos": len(rows), "split": a.split}
    for n, z in (("pytorch", pt), ("onnxruntime", on), ("server", rs)):
        rep[n] = {"top1": round(float((z.argmax(1) == y).mean()), 4)} | ({} if z is pt else {"same_top1_as_pytorch": round(float((z.argmax(1) == pt.argmax(1)).mean()), 4), "max_logit_diff": round(float(abs(z - pt).max()), 4),
                  "mean_logit_diff": round(float(abs(z - pt).mean()), 5), "max_probability_diff": round(float(abs(sm(z) - sm(pt)).max()), 4)})
    print(json.dumps(rep, indent=1)); print(r.stderr); pathlib.Path(f"{a.model}/parity_{a.split}.json").write_text(json.dumps(rep, indent=1))
    sys.exit(not a.report_only and min(rep[n]["same_top1_as_pytorch"] for n in ("onnxruntime", "server")) < .99)


if __name__ == "__main__": main()
