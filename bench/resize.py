"""Upload size study: the phone shrinks a photo to S px on its long side before sending. For S in 640, 960, 1280, 1600 it
measures, on this PC with the server's own code (1 thread): stage latency, recognition (accepted and right), and plate
recall with the plate threshold chosen on validation. Writes artifacts/phase2/resize.json.

Limits, stated in the output: the car test photos are Wikimedia thumbnails and the plate test photos are 768 px, so larger
sizes are made by upscaling. That measures latency faithfully but cannot show accuracy gains from real extra detail.
Both models shrink their input (cars to 224 px, plates to 512 px), so above 512 px they see almost the same pixels.
"""
import io, json, os, pathlib, re, subprocess, sys, tempfile
import numpy as np, torch
from PIL import Image

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "ml"))
from data import load_split
import plates as P

ROOT = pathlib.Path(__file__).resolve().parents[1]; SIZES = (640, 960, 1280, 1600)
CLASSIFY = os.environ.get("CLASSIFY", "/var/tmp/autodex/target/release/examples/classify"); MODEL = ROOT / "artifacts/pilot/serve_f16"


def shrink(im, s):
    k = s / max(im.size); return im.resize((max(1, round(im.width * k)), max(1, round(im.height * k))), Image.BICUBIC)


def jpeg(im):
    b = io.BytesIO(); im.save(b, "JPEG", quality=90); return b.getvalue()


def classify(rows, s, tmp):
    lines = []
    for i, r in enumerate(rows):
        im = Image.open(ROOT / "data/pilot" / r["path"]).convert("RGB")
        f = pathlib.Path(tmp) / f"{i}.jpg"; f.write_bytes(jpeg(shrink(im, s) if s else im)); lines.append(f"{f}\t{r['class']}")
    return run_classify(lines, tmp)


def run_classify(lines, tmp):
    """Runs the server's classify example (1 thread) on 'file<TAB>class' lines; deletes the files in tmp afterwards."""
    p = subprocess.run([CLASSIFY, str(MODEL)], input="\n".join(lines) + "\n", capture_output=True, text=True, timeout=1800, env=os.environ | {"AUTODEX_THREADS": "1"})
    if p.returncode: raise SystemExit(p.stderr[-2000:])
    e = p.stderr; out = {"accepted_and_right": float(re.search(r"accepted_and_right=([\d.]+)", e)[1]), "accepted": float(re.search(r" accepted=([\d.]+)", e)[1])}
    for m in re.finditer(r"^(\w+)\s+p50=([\d.]+) p95=([\d.]+) p99=([\d.]+) ms", e, re.M): out[m[1]] = {"p50": float(m[2]), "p95": float(m[3]), "p99": float(m[4])}
    for f in pathlib.Path(tmp).iterdir(): f.unlink()
    return out


def main():
    torch.set_num_threads(4)
    lim = int(os.environ.get("LIMIT", 0)) or None
    rows = load_split(ROOT / "data/pilot", "test")[:lim]; src = [max(Image.open(ROOT / "data/pilot" / r["path"]).size) for r in rows]
    out = {"car_test_photos": len(rows), "car_source_long_side_px": {"median": int(np.median(src)), "max": int(max(src))}, "classify": {}, "plates": {}}
    with tempfile.TemporaryDirectory(dir="/var/tmp/autodex") as tmp:
        out["classify"]["as_stored"] = classify(rows, None, tmp)
        for s in SIZES: out["classify"][str(s)] = classify(rows, s, tmp) | {"upscaled_share": round(float(np.mean([s > v for v in src])), 3)}; print(s, out["classify"][str(s)], flush=True)
    th = json.load(open(ROOT / "artifacts/plates/plates.json"))["threshold"]
    m = P.Net(pretrained=False); m.load_state_dict(torch.load(ROOT / "artifacts/plates/last.pt", map_location="cpu", weights_only=True)["m"]); m.eval()
    items = P.load(pathlib.Path("/var/tmp/autodex/oi"), "test")[:lim]
    for s in (None,) + SIZES:
        rs = []
        with torch.inference_mode():
            for f, b in items:
                im = Image.open(io.BytesIO(jpeg(shrink(Image.open(f).convert("RGB"), s)))) if s else Image.open(f).convert("RGB")
                x, w, h = P.letterbox(im.convert("RGB")); rs.append((m(x[None])[0].float(), w, h, b))
        out["plates"][str(s or "as_stored")] = P.score(rs, th); print(s, out["plates"][str(s or "as_stored")], flush=True)
    out["plate_test_photos"] = len(items); out["plate_source_long_side_px"] = 768
    (ROOT / "artifacts/phase2").mkdir(parents=True, exist_ok=True); (ROOT / f"artifacts/phase2/resize{'_smoke' if lim else ''}.json").write_text(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
