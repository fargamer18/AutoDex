"""Upload-size study on NATIVE phone photos (replaces the upscaled-thumbnail result of bench/resize.py for any size decision).

  resize_native.py DIR     DIR/<vehicle id>/*.jpg (supported cars; DIR/unsupported/*.jpg allowed), straight from the
                           phone camera, long side >= 2000 px. Optional DIR/plates.csv: file,x0,y0,x1,y1 (0-1, one row per
                           plate) for real plate recall; without it, plate boxes are compared with those found at native size.

This is a DEVELOPMENT pool for choosing a deployment setting. It must not overlap the sealed street set: any photo whose
sha256 is also in data/street is refused. Photos are read in place and never copied; only aggregates are written
(artifacts/phase2/resize_native.json). Same measurements as bench/resize.py, plus the native size.
"""
import csv, hashlib, io, json, pathlib, sys, tempfile
import numpy as np, torch
from PIL import Image, ImageOps

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent)); sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "ml"))
import resize as R
import plates as P

MIN_SIDE = 2000


def main():
    d = pathlib.Path(sys.argv[1]); files = sorted(p for p in d.glob("*/*") if p.suffix.lower() in (".jpg", ".jpeg"))
    street = set()
    if (R.ROOT / "data/street").exists():
        street = {hashlib.sha256(p.read_bytes()).hexdigest() for p in (R.ROOT / "data/street").rglob("*.jpg")}
    rows, small = [], 0
    for p in files:
        assert hashlib.sha256(p.read_bytes()).hexdigest() not in street, f"{p} is in the sealed street set"
        im = ImageOps.exif_transpose(Image.open(p))
        if max(im.size) < MIN_SIDE: small += 1; continue
        rows.append({"file": p, "class": p.parent.name, "long": max(im.size)})
    assert rows, f"no photos with a long side >= {MIN_SIDE} px in {d}"
    out = {"photos": len(rows), "skipped_below_min_side": small, "long_side_px": {"median": int(np.median([r["long"] for r in rows])), "min": min(r["long"] for r in rows)}, "classify": {}, "plates": {}}
    sup = [r for r in rows if r["class"] != "unsupported"]
    assert sup, "need at least one supported-car photo"
    with tempfile.TemporaryDirectory(dir="/var/tmp/autodex") as tmp:  # resize.classify reads data/pilot paths, so feed it absolute files
        for s in (None,) + R.SIZES:
            lines = []
            for i, r in enumerate(sup):
                im = ImageOps.exif_transpose(Image.open(r["file"])).convert("RGB"); f = pathlib.Path(tmp) / f"{i}.jpg"
                f.write_bytes(R.jpeg(R.shrink(im, s) if s else im)); lines.append(f"{f}\t{r['class']}")
            out["classify"][str(s or "native")] = R.run_classify(lines, tmp); print(s, out["classify"][str(s or "native")], flush=True)
    th = json.load(open(R.ROOT / "artifacts/plates/plates.json"))["threshold"]
    m = P.Net(pretrained=False); m.load_state_dict(torch.load(R.ROOT / "artifacts/plates/last.pt", map_location="cpu", weights_only=True)["m"]); m.eval()
    gt = {}
    if (d / "plates.csv").exists():
        for x in csv.DictReader(open(d / "plates.csv")): gt.setdefault(x["file"], []).append([float(x[k]) for k in ("x0", "y0", "x1", "y1")] + [0])
    found = {}
    for s in (None,) + R.SIZES:
        rs = []
        with torch.inference_mode():
            for r in rows:
                im = ImageOps.exif_transpose(Image.open(r["file"])).convert("RGB")
                if s: im = Image.open(io.BytesIO(R.jpeg(R.shrink(im, s))))
                x, w, h = P.letterbox(im.convert("RGB")); rs.append((m(x[None])[0].float(), w, h, gt.get(str(r["file"].relative_to(d)), [])))
        k = str(s or "native"); found[k] = [P.decode(o, th, w, h) for o, w, h, _ in rs]
        out["plates"][k] = (P.score(rs, th) if gt else {}) | {"boxes_per_photo": round(float(np.mean([len(f) for f in found[k]])), 3)}
    if not gt:  # agreement with native-size detections: a stand-in for recall when no plates are labelled
        nat = found["native"]
        for k in found:
            hit = [P.covered(list(q) + [0], g) >= .5 for f, g in zip(nat, found[k]) for _, q in f]
            out["plates"][k]["native_boxes_found_again"] = round(float(np.mean(hit)), 4) if hit else None
    out["plate_ground_truth"] = bool(gt)
    (R.ROOT / "artifacts/phase2/resize_native.json").write_text(json.dumps(out, indent=1)); print("saved artifacts/phase2/resize_native.json")


if __name__ == "__main__":
    main()
