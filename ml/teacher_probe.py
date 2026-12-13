"""Frozen DINOv2 ViT-S/14 features + linear classifier, compared with the frozen baseline on VALIDATION only.

  1. Features are extracted once (fp16, batch 32: well inside 4 GB) and cached per photo under /var/tmp/autodex/features,
     keyed by sha256 and view, so a rerun or the distillation teacher never recomputes them.
     Train photos: the whole photo and the detector crop, each also mirrored (4 views). Val and unknown photos: the whole
     photo only, through the production resize (data.letterless), exactly as evaluate.py sees them.
  2. The probe is multinomial logistic regression on standardised features. Its weight decay is chosen by 5-fold
     cross-validation over photo groups (photographer / same car) inside the TRAIN split, so validation picks nothing but
     what it also picks for the baseline: the temperature and the acceptance threshold (10% of val-* unsupported cars).
  3. Metrics come from evaluate.py's own functions. Test photos and test-* unsupported cars are never loaded here.

Variants: `probe` (24 classes) and `probe_other` (24 + the "other cars" output, trained like large_other with the same
photographer exclusion). Writes artifacts/teacher_probe/{report.json, provenance.json, probe.pt, probe_other.pt}.
The DINOv2 backbone is never trained.
"""
import collections, json, os, pathlib, sys, time
import numpy as np, torch
from torch.nn import functional as F
from PIL import Image
from sklearn.metrics import roc_auc_score

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from data import OTHER, MEAN, STD, load_split, letterless
import dinov2, evaluate as E

LIMIT = int(os.environ.get("LIMIT", 0)) or None  # smoke test: a few photos per list, separate cache and output
CACHE = pathlib.Path("/var/tmp/autodex/features/dinov2_vits14" + ("_smoke" if LIMIT else "")); OUT = pathlib.Path("artifacts/teacher_probe" + ("_smoke" if LIMIT else ""))
BS, WORKERS = 32, 4
NORM = lambda x: (x - torch.tensor(MEAN).view(3, 1, 1)) / torch.tensor(STD).view(3, 1, 1)


class Views(torch.utils.data.Dataset):
    def __init__(s, items): s.items = items  # (path, box or None, flip)

    def __len__(s): return len(s.items)

    def __getitem__(s, i):
        p, box, flip = s.items[i]; im = Image.open(p).convert("RGB")
        if box:
            x0, y0, x1, y1 = map(float, box.split()); mx, my = .06 * (x1 - x0), .06 * (y1 - y0)
            im = im.crop((int(max(0, x0 - mx)), int(max(0, y0 - my)), int(min(im.width, x1 + mx)), int(min(im.height, y1 + my))))
        im = letterless(im, 224)
        if flip: im = im.transpose(Image.FLIP_LEFT_RIGHT)
        x = torch.from_numpy(np.asarray(im, np.float32) / 255).permute(2, 0, 1)
        return NORM(x)


def features(model, dev, root, rows, views):
    """Returns an array (len(rows), len(views), 768). views: list of (use_box, flip)."""
    CACHE.mkdir(parents=True, exist_ok=True); key = lambda r, v: CACHE / f"{r['sha256']}_{int(v[0])}{int(v[1])}.npy"
    todo = [(r, v) for r in rows for v in views if not key(r, v).exists()]
    if todo:
        dl = torch.utils.data.DataLoader(Views([(pathlib.Path(root) / r["path"], r["box"] if v[0] else None, v[1]) for r, v in todo]), BS, num_workers=WORKERS)
        k = 0; t0 = time.time()
        with torch.inference_mode(), torch.autocast(dev, torch.float16, enabled=dev == "cuda"):
            for x in dl:
                f = model(x.to(dev)).float().cpu().numpy()
                for j in range(len(f)): r, v = todo[k + j]; np.save(key(r, v), f[j].astype(np.float16))
                k += len(f)
        print(f"extracted {len(todo)} views from {root} in {time.time() - t0:.0f}s", flush=True)
    return np.stack([np.stack([np.load(key(r, v)).astype(np.float32) for v in views]) for r in rows])


def fit(X, y, w, wd, ncls, epochs=300):
    """Full-batch multinomial logistic regression (AdamW then LBFGS would be overkill: 768 x 25 parameters)."""
    dev = "cuda" if torch.cuda.is_available() else "cpu"; torch.manual_seed(0)
    X, y, w = (torch.as_tensor(a).to(dev) for a in (X, y, w)); W = torch.zeros(ncls, X.shape[1], device=dev, requires_grad=True); b = torch.zeros(ncls, device=dev, requires_grad=True)
    opt = torch.optim.LBFGS([W, b], lr=1, max_iter=epochs, history_size=20, line_search_fn="strong_wolfe")
    def closure():
        opt.zero_grad(); l = (F.cross_entropy(X @ W.T + b, y, reduction="none") * w).sum() / w.sum() + wd * (W ** 2).sum(); l.backward(); return l
    opt.step(closure); return W.detach().cpu(), b.detach().cpu()


def logits(X, W, b): return (torch.as_tensor(X) @ W.T + b).numpy().astype(np.float64)


def weights(cls, other):
    cnt = collections.Counter(cls)
    if other: cnt[OTHER] = max(1, cnt[OTHER] // 9)  # as train.py: "other" counts like about three ordinary classes
    return np.array([cnt[c] ** -0.5 for c in cls])  # the per-photo sampling weights train.py uses


def folds(groups, k=5):
    u = sorted(set(groups)); rng = np.random.default_rng(0); rng.shuffle(u); f = {g: i % k for i, g in enumerate(u)}
    return np.array([f[g] for g in groups])


def variant(name, other, F_tr, rows_tr, F_va, y_va, F_uv, classes_base, dev_model):
    classes = classes_base + ([OTHER] if other else []); idx = {c: i for i, c in enumerate(classes)}
    keep = [i for i, r in enumerate(rows_tr) if other or r["class"] != OTHER]
    R = [rows_tr[i] for i in keep]; Fv = F_tr[keep]; nv = Fv.shape[1]
    X = Fv.reshape(-1, Fv.shape[-1]); cls = [r["class"] for r in R for _ in range(nv)]; y = np.array([idx[c] for c in cls])
    w = weights(cls, other).astype(np.float32); g = folds([r["group"] for r in R]).repeat(nv)
    mu, sd = X.mean(0), X.std(0) + 1e-6; Xs = ((X - mu) / sd).astype(np.float32)
    cv = {}
    for wd in (1e-6, 1e-5, 1e-4, 1e-3, 1e-2):  # chosen by grouped CV on train: never by validation
        ok = []
        for f in range(5):
            W, b = fit(Xs[g != f], y[g != f], w[g != f], wd, len(classes)); z = logits(Xs[g == f], W, b)
            zz = z[:, :-1] if other else z; m = y[g == f] < len(classes_base); ok.append((zz.argmax(1)[m] == y[g == f][m]))
        cv[wd] = float(np.concatenate(ok).mean()); print(name, "wd", wd, "cv top-1", round(cv[wd], 4), flush=True)
    wd = max(cv, key=cv.get); W, b = fit(Xs, y, w, wd, len(classes))
    zs = lambda A: logits(((A - mu) / sd).astype(np.float32), W, b)
    zv, zu = zs(F_va), zs(F_uv)
    T = min(np.geomspace(0.3, 4, 200), key=lambda t: -np.log(np.maximum(E.softmax(zv / t)[np.arange(len(y_va)), y_va], 1e-12)).mean())
    th = float(np.quantile(E.predict(zu, T, other)[1], 1 - 0.10)) + 1e-6
    rep, _ = E.known(zv, y_va, T, th, other, classes); ck, cu = E.predict(zv, T, other)[1], E.predict(zu, T, other)[1]
    rep["unknown"] = {"n": len(cu), "false_acceptance_rate": round(float((cu >= th).mean()), 4), "fpr95": round(E.fpr95(ck, cu), 4),
                      "auroc": round(float(roc_auc_score(np.r_[np.ones(len(ck)), np.zeros(len(cu))], np.r_[ck, cu])), 4)}
    probe = {"classes": classes, "W": W, "b": b, "mu": torch.tensor(mu), "sd": torch.tensor(sd), "temperature": float(T), "threshold": th, "weight_decay": wd}
    torch.save(probe, OUT / f"{name}.pt")
    return {"classes": len(classes_base), "other_output": other, "train_photos": len(R), "train_views": len(X), "weight_decay": wd,
            "cv_top1_train": {str(k): round(v, 4) for k, v in cv.items()}, "temperature": round(float(T), 3), "threshold": round(th, 4), "val": rep}


def main():
    OUT.mkdir(parents=True, exist_ok=True); dev = "cuda" if torch.cuda.is_available() else "cpu"; t0 = time.time()
    model = dinov2.load(dev)
    if dev == "cuda": model.half()
    prov = dinov2.PROVENANCE | {"source_commit": pathlib.Path(dinov2.PROVENANCE["source_commit_file"]).read_text().strip(), "sha256_verified": True}
    (OUT / "provenance.json").write_text(json.dumps(prov, indent=1))
    tr, va = load_split("data/pilot", "train"), load_split("data/pilot", "val"); classes = sorted({r["class"] for r in tr})
    seen = {r["person"] for r in load_split("data/unknown", None)}
    oth = [r | {"class": OTHER} for r in load_split("data/other", None) if r["person"] not in seen]
    uv = [r for r in load_split("data/unknown", None) if r["class"].startswith("val-")]
    if LIMIT:
        pick = lambda R, k: [r for c in sorted({x["class"] for x in R}) for r in [x for x in R if x["class"] == c][:k]]
        tr, va, oth, uv = pick(tr, LIMIT), pick(va, 2), oth[:LIMIT * 5], uv[:20]
    V4 = [(False, False), (False, True), (True, False), (True, True)]
    F_tr = np.concatenate([features(model, dev, "data/pilot", tr, V4), features(model, dev, "data/other", oth, V4)])
    F_va = features(model, dev, "data/pilot", va, [(False, False)])[:, 0]; F_uv = features(model, dev, "data/unknown", uv, [(False, False)])[:, 0]
    idx = {c: i for i, c in enumerate(classes)}; y_va = np.array([idx[r["class"]] for r in va])
    if dev == "cuda": print("peak GPU memory MB", round(torch.cuda.max_memory_allocated() / 2 ** 20), flush=True)
    rep = {"split_used": "validation only; test never loaded", "provenance": prov, "feature": "class token + mean patch token, 768", "input": "224 px, production resize",
           "gpu_peak_mb": round(torch.cuda.max_memory_allocated() / 2 ** 20) if dev == "cuda" else None}
    for name, other in (("probe", False), ("probe_other", True)):
        rep[name] = variant(name, other, F_tr, tr + oth, F_va, y_va, F_uv, classes, model)
    # End-to-end check of the distillation teacher: images -> dinov2.Teacher must agree with the cached-feature path.
    t = dinov2.Teacher(torch.load(OUT / "probe_other.pt", weights_only=True), dev); sub = va[:64]
    from data import Cars
    x = torch.stack([Cars("data/pilot", sub, classes + [OTHER])[i][0] for i in range(len(sub))]).to(dev)
    with torch.inference_mode(), torch.autocast(dev, torch.float16, enabled=dev == "cuda"): z = t(x).float().cpu().numpy()
    pr = torch.load(OUT / "probe_other.pt", weights_only=True); zc = logits(((F_va[:64] - pr["mu"].numpy()) / pr["sd"].numpy()).astype(np.float32), pr["W"], pr["b"])
    rep["teacher_wrapper_agreement_top1"] = float((z.argmax(1) == zc.argmax(1)).mean()); rep["seconds"] = round(time.time() - t0)
    b = json.load(open("artifacts/large_other_s1/report.json")); rep["baseline_large_other_s1_val"] = {k: b["val"][k] for k in ("top1", "top5", "macro_f1", "calibration", "known_rejected", "accepted_but_wrong", "unknown")}
    rep["baseline_large_other_seeds_val"] = {s: {k: json.load(open(f"artifacts/large_other_{s}/report.json"))["val"][k] for k in ("top1", "macro_f1")} for s in ("s0", "s1", "s2")}
    (OUT / "report.json").write_text(json.dumps(rep, indent=1)); print("saved", OUT / "report.json")


if __name__ == "__main__": main()
