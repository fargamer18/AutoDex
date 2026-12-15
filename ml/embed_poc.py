"""Embedding recognition proof of concept (owner approval 2026-12-15): can cars be recognised by nearest reference photos,
so that new cars are added by adding photos, not by retraining?

Data already on disk, nothing downloaded or crawled:
  seen classes   pilot (24 cars) and other (60 cars): their train photos may train an embedding head;
  novel classes  hardneg (18 cars, neighbouring generations of the pilot cars): never used to train any backbone or head
                 here or before (pilot-v1 predates them), so they are added through reference photos alone;
  unknown        val-* unsupported cars (rejection on validation); test-* only in the final, one-time test stage.
References always come from train splits and queries from val (or test) splits; the splits are grouped by source photo,
and queries within dHash distance 6 of any reference are dropped and counted. Every choice is made on validation; the test
split is read once, in `final`, for the configurations chosen on validation. The sealed fresh/street sets are never opened.
Retrieval runs through the production Rust index (core/examples/retrieval_eval.rs): FP16 vectors, k-NN-mean scoring.

Stages (each saves its outputs and is skipped when they exist, so the run can stop and resume at any point):
  extract   frozen features per backbone (GPU), /var/tmp/autodex/features/poc/<backbone>.npz
  heads     embedding heads on frozen features: supervised contrastive, batch-hard triplet, feature distillation from
            DINOv2 (PCA target); 128/256/512 dimensions
  eval      every configuration on validation, plus references per car 1/5/10/20/50
  final     chosen configurations on the test split, once
  cost      CPU time per embedding (PC, 1 thread) and index size/search time at 6,000 vehicles (synthetic vectors)
  report    artifacts/embed_poc/report.json (reports/embedding-recognition.md is written from it)

    TORCH_HOME=/var/tmp/autodex/torch /var/tmp/autodex/venv/bin/python ml/embed_poc.py all
"""
import csv, json, os, pathlib, subprocess, sys, tempfile, time
import numpy as np, torch, torch.nn as nn, torch.nn.functional as F, torchvision
from PIL import Image
from sklearn.metrics import roc_auc_score

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from data import MEAN, STD, letterless, load_split

ROOT = pathlib.Path(__file__).resolve().parents[1]; os.chdir(ROOT)
FEAT = pathlib.Path("/var/tmp/autodex/features/poc"); DINO_CACHE = pathlib.Path("/var/tmp/autodex/features/dinov2_vits14")
OUT = pathlib.Path("artifacts/embed_poc"); HEADS = OUT / "heads"; EVAL = OUT / "eval"
RUST = pathlib.Path(os.environ.get("RETRIEVAL_EVAL", "core/target/release/examples/retrieval_eval"))  # cargo build --release --example retrieval_eval
FAR, K, DHASH_MIN = 0.10, 5, 6
DIMS = (128, 256, 512); COUNTS = (1, 5, 10, 20, 50); SEEDS = (0, 1, 2)
VIEWS_TRAIN = ((0, 0), (0, 1), (1, 0), (1, 1))  # (detector crop, mirrored); queries and references use (0, 0): the whole photo
dev = "cuda" if torch.cuda.is_available() else "cpu"


# ---------- data ----------
def rows():
    """All photos with their role. Unknown cars: val-* (and test-* for the final stage) by class prefix."""
    out = []
    for ds, role in (("pilot", "seen"), ("other", "seen"), ("hardneg", "novel")):
        for r in load_split(f"data/{ds}", None): out.append(r | {"ds": ds, "role": role})
    for r in load_split("data/unknown", None):
        out.append(r | {"ds": "unknown", "role": "unknown", "split": "val" if r["class"].startswith("val-") else "test"})
    return out


def names():
    """vehicle id -> (make, model, generation), from the existing labels only."""
    makes = sorted({r["make"] for r in csv.DictReader(open("taxonomy/catalogue/vehicles.csv"))} | {"Mercedes-Benz", "Land Rover", "Alfa Romeo", "Aston Martin", "Rolls-Royce"}, key=len, reverse=True)
    out = {r["id"]: (r["make"], r["model"], r["generation"] or r["model"]) for f in ("taxonomy/vehicles.csv", "taxonomy/pilot_unknown.csv") for r in csv.DictReader(open(f))}
    for f in ("taxonomy/pilot_other.csv", "taxonomy/pilot_hardneg.csv"):
        for r in csv.DictReader(open(f)):
            cat = r["category"]; gen = cat[cat.index("(") + 1:cat.rindex(")")] if "(" in cat else ""; base = cat.split(" (")[0]
            make = next((m for m in makes if base == m or base.startswith(m + " ")), base.split(" ")[0])
            model = base[len(make):].strip() or base
            out[r["id"]] = (make, model, gen or model)
    return out | LEVELS


# Make / model / generation for experiment-only classes whose category text does not split cleanly ("BMW E21" is a 3 Series
# generation). Used only to score make- and model-level accuracy here; nothing is written to the catalogue. Conservative:
# where the naming is disputed (W124), the generation stands as its own model, which can only lower model-level accuracy.
LEVELS = {
    "hn-bmw-e21": ("BMW", "3 Series", "E21"), "hn-bmw-e90": ("BMW", "3 Series", "E90"),
    "hn-porsche-996": ("Porsche", "911", "996"), "hn-porsche-997": ("Porsche", "911", "997"),
    "hn-porsche-986": ("Porsche", "Boxster/Cayman", "986"), "hn-porsche-987": ("Porsche", "Boxster/Cayman", "987"),
    "hn-porsche-982": ("Porsche", "Boxster/Cayman", "982"),
    "hn-mustang-iv": ("Ford", "Mustang", "IV"), "hn-mustang-vii": ("Ford", "Mustang", "VII"),
    "other-bmw-f10": ("BMW", "5 Series", "F10"), "other-bmw-f15": ("BMW", "X5", "F15"), "other-audi-a4-b8": ("Audi", "A4", "B8"),
    "other-mercedes-benz-w204": ("Mercedes-Benz", "C-Class", "W204"), "other-mercedes-benz-w205": ("Mercedes-Benz", "C-Class", "W205"),
    "other-mercedes-benz-w212": ("Mercedes-Benz", "E-Class", "W212"), "other-chevrolet-corvette-c7": ("Chevrolet", "Corvette", "C7"),
    "other-mazda3-bm": ("Mazda", "Mazda3", "BM"), "other-volkswagen-passat-b8": ("Volkswagen", "Passat", "B8"),
    "other-renault-clio-iv": ("Renault", "Clio", "IV"), "other-range-rover-sport": ("Land Rover", "Range Rover Sport", "Range Rover Sport"),
}


class Views(torch.utils.data.Dataset):
    def __init__(s, items): s.items = items
    def __len__(s): return len(s.items)
    def __getitem__(s, i):
        p, box, flip = s.items[i]; im = Image.open(p).convert("RGB")
        if box:
            x0, y0, x1, y1 = map(float, box.split()); mx, my = .06 * (x1 - x0), .06 * (y1 - y0)
            im = im.crop((int(max(0, x0 - mx)), int(max(0, y0 - my)), int(min(im.width, x1 + mx)), int(min(im.height, y1 + my))))
        im = letterless(im, 224)
        if flip: im = im.transpose(Image.FLIP_LEFT_RIGHT)
        x = torch.from_numpy(np.asarray(im, np.float32) / 255).permute(2, 0, 1)
        return (x - torch.tensor(MEAN).view(3, 1, 1)) / torch.tensor(STD).view(3, 1, 1)


# ---------- backbones ----------
def mobilenet(arch, ckpt=None):
    """Penultimate features (after the 1280/1024-unit layer and its activation), the classifier's input."""
    if ckpt:
        c = torch.load(ckpt, map_location="cpu", weights_only=False)
        m = getattr(torchvision.models, c["arch"])(weights=None); m.classifier[-1] = nn.Linear(m.classifier[-1].in_features, len(c["classes"]))
        m.load_state_dict(c["model"])
    else:
        m = getattr(torchvision.models, arch)(weights="DEFAULT")
    m.classifier = m.classifier[:-1]  # Linear, Hardswish, Dropout (inactive in eval)
    return m


BACKBONES = {  # name: (builder, provenance note)
    "dinov2_vits14": (None, "DINOv2 ViT-S/14, Apache-2.0, frozen; 768 = class token + mean patch token (as in teacher_probe)"),
    "mnv3l_pilotv1": (lambda: mobilenet("mobilenet_v3_large", "artifacts/baseline/pilot-v1/model/best.pt"), "frozen baseline pilot-v1 (ImageNet start, trained on the 24 cars + other)"),
    "mnv3l_imagenet": (lambda: mobilenet("mobilenet_v3_large"), "torchvision ImageNet weights, not fine-tuned"),
    "mnv3s_imagenet": (lambda: mobilenet("mobilenet_v3_small"), "torchvision ImageNet weights, not fine-tuned"),
    "mnv3l_scratch": (lambda: mobilenet("mobilenet_v3_large", "artifacts/scratch_large_other_s0/best.pt"), "random start, trained on the 24 cars + other (no ImageNet)"),
    "mnv3l_distilled": (lambda: mobilenet("mobilenet_v3_large", "artifacts/distill_dinov2_large_other_s0/best.pt"), "random start + DINOv2 teacher (no ImageNet)"),
}


def extract(R):
    FEAT.mkdir(parents=True, exist_ok=True)
    need = [(r, v) for r in R for v in (VIEWS_TRAIN if r["split"] == "train" and r["role"] == "seen" else ((0, 0),))]
    for name, (build, _) in BACKBONES.items():
        f = FEAT / f"{name}.npz"
        if f.exists(): continue
        t0 = time.time(); keys = [f"{r['sha256']}_{v[0]}{v[1]}" for r, v in need]
        if name == "dinov2_vits14":
            import dinov2
            todo = [i for i, k in enumerate(keys) if not (DINO_CACHE / f"{k}.npy").exists()]
            if todo:
                m = dinov2.load(dev)
                dl = torch.utils.data.DataLoader(Views([(f"data/{need[i][0]['ds']}/{need[i][0]['path']}", need[i][0]["box"] if need[i][1][0] else None, need[i][1][1]) for i in todo]), 32, num_workers=4)
                k = 0
                with torch.inference_mode(), torch.autocast(dev, torch.float16, enabled=dev == "cuda"):
                    for x in dl:
                        y = m(x.to(dev)).float().cpu().numpy()
                        for j in range(len(y)): np.save(DINO_CACHE / f"{keys[todo[k + j]]}.npy", y[j].astype(np.float16))
                        k += len(y)
                del m
            X = np.stack([np.load(DINO_CACHE / f"{k}.npy") for k in keys]).astype(np.float16)
        else:
            m = build().eval().to(dev); out = []
            dl = torch.utils.data.DataLoader(Views([(f"data/{r['ds']}/{r['path']}", r["box"] if v[0] else None, v[1]) for r, v in need]), 64, num_workers=4)
            with torch.inference_mode(), torch.autocast(dev, torch.float16, enabled=dev == "cuda"):
                for x in dl: out.append(m(x.to(dev)).float().cpu().numpy().astype(np.float16))
            X = np.concatenate(out); del m
        np.savez(f, keys=np.array(keys), X=X); torch.cuda.empty_cache()
        print(f"extract {name}: {len(keys)} views, dim {X.shape[1]}, {time.time() - t0:.0f}s", flush=True)


def load_feats(name):
    z = np.load(FEAT / f"{name}.npz"); return dict(zip(z["keys"].tolist(), range(len(z["keys"])))), z["X"].astype(np.float32)


def unit(x): return x / np.maximum(np.linalg.norm(x, axis=-1, keepdims=True), 1e-12)


# ---------- heads ----------
class Head(nn.Module):
    def __init__(s, din, d, mu, sd):
        super().__init__(); s.register_buffer("mu", torch.as_tensor(mu)); s.register_buffer("sd", torch.as_tensor(sd))
        s.net = nn.Sequential(nn.Linear(din, 1024), nn.GELU(), nn.Dropout(0.1), nn.Linear(1024, d))
    def forward(s, x): return F.normalize(s.net((x - s.mu) / s.sd), dim=-1)


def supcon(z, y, t=0.1):
    s = z @ z.T / t; eye = torch.eye(len(y), device=z.device, dtype=torch.bool); s = s.masked_fill(eye, -1e9)
    pos = (y[:, None] == y[None]) & ~eye; lp = s - torch.logsumexp(s, 1, keepdim=True)
    return -((lp * pos).sum(1) / pos.sum(1).clamp(min=1))[pos.any(1)].mean()


def triplet(z, y, margin=0.2):
    d = 1 - z @ z.T; same = y[:, None] == y[None]; eye = torch.eye(len(y), device=z.device, dtype=torch.bool)
    hp = d.masked_fill(~same | eye, -1).max(1).values; hn = d.masked_fill(same, 9).min(1).values
    ok = (same & ~eye).any(1); return F.relu(hp - hn + margin)[ok].mean()


def train_head(bb, loss, d, R, seed=0, steps=3000):
    """Seen classes' train photos, 4 views each (crop and mirror: the only augmentation frozen features allow)."""
    f = HEADS / f"{bb}_{loss}_{d}.pt"
    if f.exists(): return
    idx, X = load_feats(bb); tr = [r for r in R if r["role"] == "seen" and r["split"] == "train"]
    cls = sorted({r["class"] for r in tr}); ci = {c: i for i, c in enumerate(cls)}
    rows_ = [(idx[f"{r['sha256']}_{v[0]}{v[1]}"], ci[r["class"]], r["sha256"]) for r in tr for v in VIEWS_TRAIN]
    Xt = torch.tensor(X[[i for i, _, _ in rows_]]); yt = torch.tensor([c for _, c, _ in rows_])
    mu, sd = Xt.mean(0), Xt.std(0) + 1e-6; torch.manual_seed(seed); np.random.seed(seed)
    if loss == "distill":  # target: DINOv2 features of the same view, PCA to d dimensions (fitted on these train views)
        di, DX = load_feats("dinov2_vits14"); T = torch.tensor(DX[[di[f"{r['sha256']}_{v[0]}{v[1]}"] for r in tr for v in VIEWS_TRAIN]])
        Tm = T.mean(0); _, _, V = torch.linalg.svd(T - Tm, full_matrices=False); P = V[:d].T
        tgt = F.normalize((T - Tm) @ P, dim=-1)
    h = Head(X.shape[1], d, mu, sd).to(dev); opt = torch.optim.AdamW(h.parameters(), 1e-3, weight_decay=1e-4)
    sch = torch.optim.lr_scheduler.OneCycleLR(opt, 1e-3, total_steps=steps); by = [np.where(yt.numpy() == c)[0] for c in range(len(cls))]
    Xd, yd = Xt.to(dev), yt.to(dev); t0 = time.time()
    for step in range(steps):
        if loss == "distill": b = torch.randint(0, len(Xd), (256,), device=dev); l = (1 - (h(Xd[b]) * tgt.to(dev)[b]).sum(1)).mean()
        else:  # P classes x 4 samples, so every anchor has positives
            cs = np.random.choice(len(cls), 64, replace=False); b = torch.tensor(np.concatenate([np.random.choice(by[c], 4, replace=len(by[c]) < 4) for c in cs]), device=dev)
            z = h(Xd[b]); l = supcon(z, yd[b]) if loss == "supcon" else triplet(z, yd[b])
        opt.zero_grad(); l.backward(); opt.step(); sch.step()
    h.eval().cpu(); torch.save({"state": h.state_dict(), "din": X.shape[1], "d": d, "classes": cls, "loss": loss, "backbone": bb, "steps": steps, "seconds": round(time.time() - t0, 1)}, f)
    print(f"head {bb} {loss} {d}: {time.time() - t0:.0f}s, final loss {l.item():.3f}", flush=True)


def embedder(cfg):
    """cfg: (backbone, kind, d). kind: raw (L2-normalised features), pca (unsupervised, fitted on references), or a head."""
    bb, kind, d = cfg; idx, X = load_feats(bb)
    if kind in ("raw", "pca"): return idx, X, None
    c = torch.load(HEADS / f"{bb}_{kind}_{d}.pt", weights_only=False); h = Head(c["din"], d, torch.zeros(c["din"]), torch.ones(c["din"])); h.load_state_dict(c["state"]); h.eval()
    with torch.inference_mode(): E = h(torch.tensor(X)).numpy()
    return idx, E, None


# ---------- evaluation through the Rust index ----------
def rust_search(ref_ids, Rv, Qv, k=K, top=5, scoring="mean"):
    fd, name = tempfile.mkstemp(suffix=".bin", prefix="embed_poc_"); os.close(fd); p = pathlib.Path(name)
    with p.open("wb") as f:
        f.write(np.array([Rv.shape[1], len(ref_ids)], "<u4").tobytes())
        for i in ref_ids: b = i.encode(); f.write(np.array([len(b)], "<u2").tobytes() + b)
        f.write(np.ascontiguousarray(Rv, "<f4").tobytes()); f.write(np.array([len(Qv)], "<u4").tobytes()); f.write(np.ascontiguousarray(Qv, "<f4").tobytes())
    r = subprocess.run([str(RUST), str(p), str(k), str(top), scoring], capture_output=True, text=True, check=True); p.unlink()
    ans = [[(l.split("\t")[i], float(l.split("\t")[i + 1])) for i in range(0, len(l.split("\t")), 2)] for l in r.stdout.splitlines()]
    return ans, json.loads(r.stderr.strip().splitlines()[-1])


def no_leak(qs, refs):
    """Drops queries whose dHash is within DHASH_MIN bits of any reference (near-duplicates across the split)."""
    h = lambda rs: np.array([int(r["dhash"], 16) for r in rs], np.uint64)
    q, r = h(qs), h(refs); near = np.zeros(len(q), bool)
    for i in range(0, len(q), 256): near[i:i + 256] = (np.bitwise_count(q[i:i + 256, None] ^ r[None]) <= DHASH_MIN).any(1)
    return [x for x, n in zip(qs, near) if not n], int(near.sum())


def evaluate(cfg, R, split="val", per_class=None, seed=0, nm=None, cars=None, k=K, scoring="mean"):
    """References: train photos of every seen and novel car (optionally per_class of them). Queries: `split` photos."""
    idx, E, _ = embedder(cfg); bb, kind, d = cfg
    refs = [r for r in R if r["role"] in ("seen", "novel") and r["split"] == "train" and (cars is None or r["class"] in cars)]
    if per_class:
        rng = np.random.default_rng(seed); by = {}
        for r in refs: by.setdefault(r["class"], []).append(r)
        refs = [r for c in sorted(by) for r in (list(rng.permutation(np.array(by[c], dtype=object))[:per_class]))]
    qs = [r for r in R if r["split"] == split and (r["role"] == "unknown" or (r["role"] in ("seen", "novel") and (cars is None or r["class"] in cars)))]
    qs, dropped = no_leak(qs, refs)
    Rv = E[[idx[f"{r['sha256']}_00"] for r in refs]]; Qv = E[[idx[f"{r['sha256']}_00"] for r in qs]]
    if kind == "raw": Rv, Qv = unit(Rv), unit(Qv)
    if kind == "pca":
        m = Rv.mean(0); _, _, V = np.linalg.svd(Rv - m, full_matrices=False); Rv, Qv = unit((Rv - m) @ V[:d].T), unit((Qv - m) @ V[:d].T)
    ans, timing = rust_search([r["class"] for r in refs], Rv, Qv, k=k, scoring=scoring)
    return score(qs, ans, nm) | {"k": k, "scoring": scoring, "queries_dropped_near_duplicate": dropped, "references": len(refs), "rust": timing}


def score(qs, ans, nm, th=None, groups=("seen", "novel", "pilot", "other", "hardneg")):
    role = np.array([q["role"] for q in qs]); top1 = np.array([a[0][0] for a in ans]); s1 = np.array([a[0][1] for a in ans]); y = np.array([q["class"] for q in qs])
    u = role == "unknown"; th = float(np.quantile(s1[u], 1 - FAR)) + 1e-6 if th is None else th
    out = {"threshold": round(th, 4)}
    for grp in groups:
        m = (role == grp) if grp in ("seen", "novel") else np.array([q["ds"] == grp for q in qs])
        if not m.any(): continue
        ok = top1[m] == y[m]; acc = s1[m] >= th; pr = list(zip(top1[m], y[m])); idx_ = np.where(m)[0]
        lv = {"make": np.mean([nm[a][0] == nm[b][0] for a, b in pr]), "model": np.mean([nm[a][:2] == nm[b][:2] for a, b in pr]), "generation": ok.mean()}
        out[grp] = {"n": int(m.sum()), "top1": round(float(ok.mean()), 4), "top5": round(float(np.mean([y[i] in [v for v, _ in ans[i]] for i in idx_])), 4),
                    **{k: round(float(v), 4) for k, v in lv.items()}, "turned_away": round(float(1 - acc.mean()), 4), "accepted_and_right": round(float((ok & acc).mean()), 4)}
    k = ~u; lab = np.r_[np.ones(k.sum()), np.zeros(u.sum())]; sc = np.r_[s1[k], s1[u]]
    out["unknown"] = {"n": int(u.sum()), "accepted": round(float((s1[u] >= th).mean()), 4), "auroc": round(float(roc_auc_score(lab, sc)), 4),
                      "fpr95": round(float((s1[u] >= np.quantile(s1[k], 0.05)).mean()), 4)}
    # Visually similar pairs: each novel neighbouring generation and the pilot car it is confused with.
    pairs = {r["id"]: r["confused_with"] for r in csv.DictReader(open("taxonomy/pilot_hardneg.csv"))}
    a = [(t, p) for t, p in zip(y, top1) if t in pairs]; b = [(t, p) for t, p in zip(y, top1) if t in pairs.values()]
    out["similar_pairs"] = {"novel_named_as_partner": round(float(np.mean([p == pairs[t] for t, p in a])), 4) if a else None,
                            "partner_named_as_novel": round(float(np.mean([p in pairs and pairs[p] == t for t, p in b])), 4) if b else None}
    return out


CONFIGS_RAW = [(bb, "raw", 0) for bb in BACKBONES] + [(bb, "pca", d) for bb in ("dinov2_vits14", "mnv3l_pilotv1", "mnv3l_imagenet") for d in DIMS]
HEAD_BACKBONES = ("dinov2_vits14", "mnv3l_pilotv1", "mnv3l_imagenet", "mnv3l_distilled")
CONFIGS_HEAD = [(bb, l, d) for bb in HEAD_BACKBONES for l in ("supcon", "triplet") + (("distill",) if bb != "dinov2_vits14" else ()) for d in DIMS]


def cfgname(c): return f"{c[0]}_{c[1]}" + (f"_{c[2]}" if c[2] else "")


def run_eval(R, nm):
    EVAL.mkdir(parents=True, exist_ok=True)
    for c in CONFIGS_RAW + CONFIGS_HEAD:
        f = EVAL / f"{cfgname(c)}.json"
        if not f.exists(): t0 = time.time(); f.write_text(json.dumps(evaluate(c, R, nm=nm) | {"config": cfgname(c)}, indent=1)); print(f"eval {cfgname(c)} {time.time() - t0:.0f}s", flush=True)
    best = choose()
    for c in best:
        f = EVAL / f"counts_{cfgname(c)}.json"
        if f.exists(): continue
        res = {str(n): [evaluate(c, R, per_class=n, seed=s, nm=nm) for s in SEEDS] for n in COUNTS}
        f.write_text(json.dumps(res, indent=1)); print(f"counts {cfgname(c)} done", flush=True)
    # Gallery size: how accuracy falls as cars are added (24 pilot -> 50 -> all 102). The 50 add 26 cars drawn at random
    # (3 draws) from the other and look-alike sets; queries come only from cars in the gallery.
    pilot = sorted({r["class"] for r in R if r["ds"] == "pilot"}); rest = sorted({r["class"] for r in R if r["ds"] in ("other", "hardneg")})
    for c in best:  # scoring rule: mean of the 5 nearest (production default) against the single nearest photo
        f = EVAL / f"k1_{cfgname(c)}.json"
        if not f.exists(): f.write_text(json.dumps(evaluate(c, R, nm=nm, k=1) | {"config": cfgname(c)}, indent=1))
    for c in best:
        f = EVAL / f"scale_{cfgname(c)}.json"
        if f.exists(): continue
        res = {"24": [evaluate(c, R, nm=nm, cars=set(pilot))],
               "50": [evaluate(c, R, nm=nm, cars=set(pilot) | set(np.random.default_rng(s).choice(rest, 26, replace=False))) for s in SEEDS],
               str(len(pilot) + len(rest)): [evaluate(c, R, nm=nm)]}
        f.write_text(json.dumps(res, indent=1)); print(f"scale {cfgname(c)} done", flush=True)


SCORINGS = [(5, "mean"), (1, "mean"), (5, "adaptive:2"), (5, "adaptive:3"), (5, "adaptive:4"), (5, "cap:5"), (5, "cap:10")]


def run_scoring(R, nm):
    """Issue #65 (owner-approved 2026-12-15): fair scoring when cars have unequal reference counts. Validation only, on the
    proof-of-concept embeddings: mean of 5 (production default), k = 1, adaptive k (per = 2/3/4), and capped indexes
    (5/10 references per car). The test split is not read."""
    for c in choose():
        f = EVAL / f"scoring_{cfgname(c)}.json"
        if f.exists(): continue
        res = {f"k{k}_{m}": evaluate(c, R, nm=nm, k=k, scoring=m) for k, m in SCORINGS}
        f.write_text(json.dumps(res, indent=1)); print(f"scoring {cfgname(c)} done", flush=True)


def key_metric(e):
    """Validation score used to choose: accepted-and-right over seen and novel queries, novel weighted equally."""
    return (e["seen"]["accepted_and_right"] + e["novel"]["accepted_and_right"]) / 2


def choose():
    """The best configuration overall, the best per backbone family that can run on a phone today (MobileNet), and the
    raw DINOv2 and raw pilot-v1 references. Chosen on validation only."""
    ev = {json.loads(p.read_text())["config"]: json.loads(p.read_text()) for p in EVAL.glob("*.json") if not p.name.startswith(("counts_", "final", "scale_", "k1_"))}
    allc = {cfgname(c): c for c in CONFIGS_RAW + CONFIGS_HEAD}
    best = max(ev, key=lambda n: key_metric(ev[n])); mob = max((n for n in ev if n.startswith("mnv3")), key=lambda n: key_metric(ev[n]))
    return [allc[n] for n in dict.fromkeys([best, mob, "dinov2_vits14_raw", "mnv3l_pilotv1_raw"])]


def final(R, nm):
    """Test split, once: references = train photos; threshold = the one fixed on validation."""
    f = EVAL / "final.json"
    if f.exists(): return
    out = {}
    for c in choose():
        v = json.loads((EVAL / f"{cfgname(c)}.json").read_text())
        idx, E, _ = embedder(c); bb, kind, d = c
        refs = [r for r in R if r["role"] in ("seen", "novel") and r["split"] == "train"]
        qs = [r for r in R if r["split"] == "test" and r["role"] in ("seen", "novel", "unknown")]
        qs, dropped = no_leak(qs, refs)
        Rv = E[[idx[f"{r['sha256']}_00"] for r in refs]]
        missing = [q for q in qs if f"{q['sha256']}_00" not in idx]
        if missing: raise SystemExit(f"{len(missing)} test features missing: extract covers every split")
        Qv = E[[idx[f"{r['sha256']}_00"] for r in qs]]
        if kind == "raw": Rv, Qv = unit(Rv), unit(Qv)
        if kind == "pca":
            m = Rv.mean(0); _, _, V = np.linalg.svd(Rv - m, full_matrices=False); Rv, Qv = unit((Rv - m) @ V[:d].T), unit((Qv - m) @ V[:d].T)
        ans, timing = rust_search([r["class"] for r in refs], Rv, Qv)
        out[cfgname(c)] = score(qs, ans, nm, th=v["threshold"]) | {"queries_dropped_near_duplicate": dropped, "rust": timing}
    f.write_text(json.dumps(out, indent=1)); print("final (test, once) done", flush=True)


# ---------- cost ----------
def cost():
    f = OUT / "cost.json"
    if f.exists(): return
    torch.set_num_threads(1); x = torch.randn(1, 3, 224, 224); out = {"note": "PC CPU (Ryzen 7 4800H), 1 thread, batch 1, FP32 PyTorch; not a phone figure"}
    for name, (build, _) in BACKBONES.items():
        if name in ("mnv3l_scratch", "mnv3l_distilled"): continue  # same architecture as mnv3l_*
        import dinov2
        m = (dinov2.load("cpu") if name == "dinov2_vits14" else build()).eval(); t = []
        with torch.inference_mode():
            for i in range(25):
                s = time.perf_counter(); m(x); t.append((time.perf_counter() - s) * 1e3)
        out[name] = {"params_m": round(sum(p.numel() for p in m.parameters()) / 1e6, 2), "ms_p50": round(float(np.median(t[5:])), 1)}
    rng = np.random.default_rng(0); out["index_6000"] = {}
    for d in DIMS:
        for refs in (5, 10, 20):
            n = 6000 * refs; Rv = rng.standard_normal((n, d), dtype=np.float32); Qv = rng.standard_normal((50, d), dtype=np.float32)
            _, t = rust_search([f"v{i // refs}" for i in range(n)], Rv, Qv)
            out["index_6000"][f"{d}d_{refs}refs"] = {"mb": round(t["vector_bytes"] / 1e6, 1), "search_ms_p50": t["search_ms_p50"], "search_ms_p95": t["search_ms_p95"]}
    f.write_text(json.dumps(out, indent=1)); print("cost done", flush=True)


def main():
    stage = sys.argv[1] if len(sys.argv) > 1 else "all"; R = rows(); nm = names(); OUT.mkdir(parents=True, exist_ok=True); HEADS.mkdir(parents=True, exist_ok=True)
    missing = sorted({r["class"] for r in R if r["role"] != "unknown" or r["split"] == "val"} - set(nm))
    if missing: raise SystemExit(f"no make/model/generation for {missing}")
    if stage in ("extract", "all"): extract(R)
    if stage in ("heads", "all"):
        for c in CONFIGS_HEAD: train_head(*c, R)
    if stage in ("eval", "all"): run_eval(R, nm)
    if stage in ("final", "all"): final(R, nm)
    if stage == "scoring": run_scoring(R, nm)  # not in "all": issue #65, run on its own
    if stage in ("cost", "all"): cost()
    (OUT / "names.json").write_text(json.dumps({k: list(v) for k, v in sorted(nm.items())}, indent=0))


if __name__ == "__main__":
    main()
