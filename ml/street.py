"""The independent street test set: our own phone photos, never used for training, tuning or calibration.

  add DIR    import DIR/<vehicle id>/*.jpg (or DIR/unsupported/*.jpg) into data/street, without EXIF, at most 1600 px
  check      how many photos per class, and is anything too close to a Commons photo?
  eval NAME  measure a finished model, with the temperature and threshold already fixed on Commons validation

`data.load_split` refuses this directory, so no training or tuning script can open it by accident.
"""
import argparse, collections, csv, hashlib, json, pathlib, sys
import numpy as np, torch, torchvision
from PIL import Image, ImageOps
from torchvision.transforms import functional as TF

ROOT = pathlib.Path("data/street"); MIN = 10


def index(): return list(csv.DictReader((ROOT / "index.csv").open())) if (ROOT / "index.csv").exists() else []


def embed(paths):
    dev = "cuda" if torch.cuda.is_available() else "cpu"; enc = torchvision.models.resnet50(weights="IMAGENET1K_V2").eval().to(dev); enc.fc = torch.nn.Identity(); out = []
    with torch.inference_mode():
        for p in paths:
            x = TF.resize(TF.pil_to_tensor(Image.open(p).convert("RGB")).float().div(255).to(dev), [224, 224], antialias=True)
            out.append(torch.nn.functional.normalize(enc(TF.normalize(x, (.485, .456, .406), (.229, .224, .225))[None])[0].float(), dim=0).cpu().numpy())
    return np.stack(out)


def add(src):
    ids = {r["id"] for r in csv.DictReader(open("taxonomy/vehicles.csv"))} | {"unsupported"}; rows = index(); have = {r["source_sha256"] for r in rows}; n = 0
    for d in sorted(p for p in pathlib.Path(src).iterdir() if p.is_dir()):
        if d.name not in ids: sys.exit(f"{d.name} is not a vehicle id from taxonomy/vehicles.csv")
        for f in sorted(d.iterdir()):
            if f.suffix.lower() not in (".jpg", ".jpeg", ".png", ".webp"): continue
            h = hashlib.sha256(f.read_bytes()).hexdigest()
            if h in have: continue
            im = ImageOps.exif_transpose(Image.open(f)).convert("RGB"); im.thumbnail((1600, 1600), Image.LANCZOS); t = ROOT / "img" / d.name / f"{h[:16]}.jpg"; t.parent.mkdir(parents=True, exist_ok=True)
            clean = Image.new("RGB", im.size); clean.paste(im); clean.save(t, "JPEG", quality=92)  # a new image carries no metadata
            rows.append({"path": str(t.relative_to(ROOT)), "class": d.name, "source_sha256": h}); have.add(h); n += 1
    ROOT.mkdir(parents=True, exist_ok=True)
    with (ROOT / "index.csv").open("w", newline="") as fh: w = csv.DictWriter(fh, ["path", "class", "source_sha256"]); w.writeheader(); w.writerows(rows)
    print(f"added {n}, total {len(rows)}")


def check():
    rows = index(); c = collections.Counter(r["class"] for r in rows); ids = [r["id"] for r in csv.DictReader(open("taxonomy/vehicles.csv"))]
    for i in ids + ["unsupported"]: print(f"{i:30s} {c[i]:3d}" + ("" if c[i] >= MIN else f"  needs {MIN - c[i]} more"))
    if rows:
        e = np.load("data/pilot/emb.npz"); near = (embed([ROOT / r["path"] for r in rows]) @ e["emb"].astype(np.float32).T).max(1); bad = [r["path"] for r, v in zip(rows, near) if v >= .93]
        print("too close to a Commons photo:", bad or "none"); return bool(bad)


def evaluate(name):
    from evaluate import hierarchy, known, logits, predict
    from data import OTHER
    from train import build
    rows = index(); assert rows, "no street photos yet"
    out = pathlib.Path("artifacts") / name; c = torch.load(out / "best.pt", map_location="cpu", weights_only=True); L = json.loads((out / "labels.json").read_text()); classes = c["classes"]; other = classes[-1] == OTHER
    dev = "cuda" if torch.cuda.is_available() else "cpu"; m = build(c["arch"], len(classes), False); m.load_state_dict(c["model"]); m.eval().to(dev)
    k = [r for r in rows if r["class"] != "unsupported"]; u = [r for r in rows if r["class"] == "unsupported"]; z, y = logits(m, ROOT, k, classes, dev); rep, _ = known(z, y, L["temperature"], L["threshold"], other, classes)
    if u: rep["unsupported"] = {"n": len(u), "false_acceptance_rate": round(float((predict(logits(m, ROOT, u, classes, dev)[0], L["temperature"], other)[1] >= L["threshold"]).mean()), 4)}
    (out / "street.json").write_text(json.dumps(rep, indent=1)); print(json.dumps(rep, indent=1))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter); ap.add_argument("cmd", choices=["add", "check", "eval"]); ap.add_argument("arg", nargs="?"); a = ap.parse_args()
    sys.exit({"add": lambda: add(a.arg), "check": check, "eval": lambda: evaluate(a.arg)}[a.cmd]())
