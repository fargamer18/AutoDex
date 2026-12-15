#!/usr/bin/env python3
"""Issue #63, the single approved metric-learning run (owner, 2026-12-15; conditional on ops/stage500_gate.sh passing):
can cars never trained on be recognised through reference embeddings alone, without retraining?

  train   MobileNetV3-Large from the frozen baseline pilot-v1 (read only; a copy of its weights is the start), 256-d embedding,
          supervised contrastive loss, class-balanced batches (64 cars x 4 photos), AMP. Seen cars: pilot (24), other (60) and
          the stage-500 cars except 100 withheld. Withheld (100 stage-500 cars) and look-alikes (hardneg, 18) are never
          trained on: they enter through reference photos only. Checkpoint every epoch (resumable); validation every 5 epochs;
          best.pt chosen on validation.
  final   on validation only: the scoring rule (#65 candidates) and the threshold (10% of unknown val cars accepted); then
          the test split once. Accuracy (seen / withheld / look-alikes), unknown-car rejection, supported-car rejection,
          retrieval latency, model size, RAM, reference-index size.
  smoke   2 short epochs on the existing sets only, into a scratch folder: checks the code paths, measures nothing.
References come from train splits, queries from val/test; queries near-identical to a reference are dropped (dHash).
The sealed fresh/street sets are never opened. Outputs: artifacts/embed_train/ (git-ignored), report via ml/embed_train_report.py.
"""
import csv, hashlib, json, os, pathlib, random, resource, subprocess, sys, tempfile, time
import numpy as np, torch, torch.nn as nn, torch.nn.functional as F
from PIL import Image

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import embed_poc as P  # data rows, names, views, backbone builder, Rust index search, scoring (same protocol)

BASE_CKPT = "artifacts/baseline/pilot-v1/model/best.pt"
EPOCHS, P_CARS, K_PHOTOS, DIM, EVAL_EVERY, N_WITHHELD, SEED = 40, 32, 4, 256, 5, 100, 63
# GTX 1650 Ti (3.6 GB): batch 128 fits; fp16 MobileNetV3 gives NaN for batches of 100 or more on this GPU (measured
# 2026-12-15; fine at 64 and in fp32), so every forward pass runs in chunks of CHUNK.
CHUNK = 64
dev = P.dev


def sha(p): return hashlib.sha256(pathlib.Path(p).read_bytes()).hexdigest()


def stage_rows(withheld):
    """Existing sets (as in the proof of concept) plus the leak-checked stage-500 sets."""
    R = P.rows()
    for r in csv.DictReader(open("data/stage500/clean.csv")):
        w = r["class"] in withheld
        R.append(r | {"ds": "withheld" if w else "stage500", "role": "novel" if w else "seen"})
    for r in csv.DictReader(open("data/stage500u/clean.csv")):
        R.append(r | {"ds": "stage500u", "role": "unknown"})
    return R


def names():
    nm = P.names(); cat = {r["id"]: r for r in csv.DictReader(open("taxonomy/catalogue/vehicles.csv"))}
    for f in ("taxonomy/stage500.csv", "taxonomy/stage500_unknown.csv"):
        for r in csv.DictReader(open(f)):
            c = cat[r["id"].split("-", 1)[1]]; nm[r["id"]] = (c["make"], c["model"], c["generation"] or c["model"])
    return nm


def choose_withheld(out):
    f = out / "withheld.json"
    if f.exists(): return set(json.loads(f.read_text()))
    k = list(csv.DictReader(open("data/stage500/clean.csv"))); n = {}
    for r in k: n.setdefault(r["class"], {"train": 0, "val": 0, "test": 0})[r["split"]] += 1
    ok = sorted(c for c, v in n.items() if v["train"] >= 20 and v["val"] >= 3 and v["test"] >= 3)
    w = sorted(random.Random(SEED).sample(ok, min(N_WITHHELD, len(ok)))); f.write_text(json.dumps(w)); return set(w)


class Train(torch.utils.data.Dataset):
    """Training views: detector crop or whole photo, random crop, mirror, mild colour change."""
    def __init__(s, items): s.items = items
    def __len__(s): return len(s.items)
    def __getitem__(s, i):
        p, box = s.items[i]; im = Image.open(p).convert("RGB"); rnd = random.Random()
        if box and rnd.random() < 0.5:
            x0, y0, x1, y1 = map(float, box.split()); mx, my = .06 * (x1 - x0), .06 * (y1 - y0)
            im = im.crop((int(max(0, x0 - mx)), int(max(0, y0 - my)), int(min(im.width, x1 + mx)), int(min(im.height, y1 + my))))
        im = P.letterless(im, 256); x0, y0 = rnd.randint(0, 32), rnd.randint(0, 32); im = im.crop((x0, y0, x0 + 224, y0 + 224))
        if rnd.random() < 0.5: im = im.transpose(Image.FLIP_LEFT_RIGHT)
        x = torch.from_numpy(np.asarray(im, np.float32) / 255).permute(2, 0, 1)
        x = x * (1 + 0.2 * (rnd.random() - 0.5)) + 0.1 * (rnd.random() - 0.5)
        return (x.clamp(0, 1) - torch.tensor(P.MEAN).view(3, 1, 1)) / torch.tensor(P.STD).view(3, 1, 1)


class Balanced(torch.utils.data.Sampler):
    """Batches of P cars x K photos; an epoch covers about every training photo once."""
    def __init__(s, labels, steps, seed):
        s.by = {}; s.steps, s.seed = steps, seed
        for i, y in enumerate(labels): s.by.setdefault(y, []).append(i)
        s.cls = sorted(s.by)
    def __len__(s): return s.steps
    def __iter__(s):
        g = random.Random(s.seed)
        for _ in range(s.steps):
            yield [i for c in g.sample(s.cls, min(P_CARS, len(s.cls))) for i in g.choices(s.by[c], k=K_PHOTOS)]


class Embedder(nn.Module):
    def __init__(s, backbone, d=DIM):
        super().__init__(); s.b = backbone; s.h = nn.Linear(1280, d)
    def forward(s, x): return F.normalize(s.h(s.b(x)).float(), dim=-1)


def build():
    return Embedder(P.mobilenet("mobilenet_v3_large", BASE_CKPT))


def embed(m, R, ds_root=lambda r: f"data/{'stage500' if r['ds'] == 'withheld' else r['ds']}/{r['path']}"):
    dl = torch.utils.data.DataLoader(P.Views([(ds_root(r), None, 0) for r in R]), CHUNK, num_workers=6)
    out = []; m.eval()
    with torch.inference_mode(), torch.autocast(dev, torch.float16, enabled=dev == "cuda"):
        for x in dl: out.append(m(x.to(dev)).float().cpu().numpy())
    E = np.concatenate(out) if out else np.zeros((0, DIM), np.float32)
    if not np.isfinite(E).all(): raise SystemExit(f"{int((~np.isfinite(E)).any(1).sum())} embeddings are not finite")
    return E


def evaluate(m, R, nm, split="val", k=P.K, scoring="mean", th=None, cache=None):
    refs = [r for r in R if r["role"] in ("seen", "novel") and r["split"] == "train"]
    qs = [r for r in R if r["split"] == split and r["role"] in ("seen", "novel", "unknown")]
    qs, dropped = P.no_leak(qs, refs)
    if cache is None: cache = {}
    if "E" not in cache: cache["E"] = (embed(m, refs), embed(m, qs))
    Rv, Qv = cache["E"]
    ans, timing = P.rust_search([r["class"] for r in refs], Rv, Qv, k=k, scoring=scoring)
    out = P.score(qs, ans, nm, th=th, groups=("seen", "novel", "pilot", "other", "hardneg", "stage500", "withheld"))
    return out | {"k": k, "scoring": scoring, "queries_dropped_near_duplicate": dropped, "references": len(refs), "rust": timing}


def train(out, smoke=False):
    out.mkdir(parents=True, exist_ok=True)
    withheld = set() if smoke else choose_withheld(out)
    R = P.rows() if smoke else stage_rows(withheld); nm = P.names() if smoke else names()
    tr = [r for r in R if r["role"] == "seen" and r["split"] == "train"]
    if smoke: tr = tr[:2000]; R = [r for r in R if r["split"] != "train"] + tr
    cls = sorted({r["class"] for r in tr}); y = [cls.index(r["class"]) for r in tr]
    items = [(f"data/{r['ds']}/{r['path']}", r["box"]) for r in tr]
    steps = 5 if smoke else max(1, len(tr) // (P_CARS * K_PHOTOS)); epochs = 2 if smoke else EPOCHS
    m = build().to(dev)
    opt = torch.optim.AdamW([{"params": m.b.parameters(), "lr": 1e-4}, {"params": m.h.parameters(), "lr": 1e-3}], weight_decay=1e-4)
    sch = torch.optim.lr_scheduler.OneCycleLR(opt, max_lr=[1e-4, 1e-3], total_steps=steps * epochs, pct_start=max(0.1, 3 / (steps * epochs)))
    scaler = torch.amp.GradScaler(enabled=dev == "cuda"); ep0, hist, best = 0, [], -1.0
    last = out / "last.pt"
    if last.exists():
        c = torch.load(last, map_location="cpu", weights_only=False)
        m.load_state_dict(c["model"]); opt.load_state_dict(c["opt"]); sch.load_state_dict(c["sch"]); scaler.load_state_dict(c["scaler"])
        ep0, hist, best = c["epoch"], c["hist"], c["best"]; print(f"resumed after epoch {ep0}", flush=True)
    meta = {"classes": cls, "withheld": sorted(withheld), "train_photos": len(tr), "steps_per_epoch": steps, "epochs": epochs,
            "start": BASE_CKPT, "start_sha256": sha(BASE_CKPT), "batch": f"{P_CARS} cars x {K_PHOTOS} photos", "dim": DIM, "loss": "supcon t=0.1"}
    (out / "meta.json").write_text(json.dumps(meta, indent=1))
    for ep in range(ep0, epochs):
        m.train(); t0 = time.time(); ls = []; bad = 0
        dl = torch.utils.data.DataLoader(Train(items), batch_sampler=Balanced(y, steps, SEED * 1000 + ep), num_workers=6)
        yt = torch.tensor(y)
        for bi, idx in zip(dl, Balanced(y, steps, SEED * 1000 + ep)):
            with torch.autocast(dev, torch.float16, enabled=dev == "cuda"):
                z = torch.cat([m(c) for c in bi.to(dev, non_blocking=True).split(CHUNK)])
            l = P.supcon(z, yt[idx].to(dev)); opt.zero_grad(set_to_none=True)
            if not torch.isfinite(l): bad += 1; sch.step(); continue
            scaler.scale(l).backward(); scaler.step(opt); scaler.update(); sch.step(); ls.append(l.item())
        if bad > steps // 20: raise SystemExit(f"epoch {ep + 1}: {bad} of {steps} steps had a non-finite loss; stopped")
        h = {"epoch": ep + 1, "loss": round(float(np.mean(ls)), 4), "seconds": round(time.time() - t0, 1), "nonfinite_steps": bad}
        if (ep + 1) % EVAL_EVERY == 0 or ep + 1 == epochs:
            e = evaluate(m, R, nm); h["val"] = {k: e[k] for k in ("seen", "novel", "unknown") if k in e}; h["key"] = round(P.key_metric(e), 4)
            if h["key"] > best: best = h["key"]; torch.save({"model": m.state_dict(), "epoch": ep + 1, "val": e, "meta": meta}, out / "best.pt")
        hist.append(h); print(json.dumps(h), flush=True)
        tmp = out / "last.tmp"; torch.save({"model": m.state_dict(), "opt": opt.state_dict(), "sch": sch.state_dict(), "scaler": scaler.state_dict(), "epoch": ep + 1, "hist": hist, "best": best}, tmp); tmp.rename(last)
    (out / "history.json").write_text(json.dumps(hist, indent=1))
    if sha(BASE_CKPT) != meta["start_sha256"]: raise SystemExit("the frozen baseline changed during training")


def cost(m, refs_n, out):
    """PC figures (Ryzen 7 4800H), not phone figures."""
    m = m.cpu().eval(); torch.set_num_threads(1); x = torch.randn(1, 3, 224, 224); t = []
    with torch.inference_mode():
        for i in range(30): s = time.perf_counter(); m(x); t.append((time.perf_counter() - s) * 1e3)
    params = sum(p.numel() for p in m.parameters())
    f = out / "model_fp16.pt"; torch.save({k: v.half() for k, v in m.state_dict().items()}, f)
    # RAM: a fresh process that loads the FP16 weights and embeds one photo (peak resident set).
    code = (f"import sys,torch,resource;sys.path.insert(0,'ml');import embed_train as T;m=T.build();"
            f"m.load_state_dict({{k:v.float() for k,v in torch.load('{f}').items()}});m.eval();torch.set_num_threads(1);"
            f"[m(torch.randn(1,3,224,224)) for _ in range(3)];print(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)")
    run = lambda c: int(subprocess.run([sys.executable, "-c", c], capture_output=True, text=True, check=True, env=os.environ | {"CUDA_VISIBLE_DEVICES": ""}).stdout.split()[-1])
    rss = run(code); base = run("import sys,torch,resource;sys.path.insert(0,'ml');import embed_train;print(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)")
    return {"where": "PC CPU, 1 thread, batch 1, FP32 PyTorch (not a phone figure)", "params_m": round(params / 1e6, 2),
            "fp16_weights_mb": round(f.stat().st_size / 1e6, 2), "embed_ms_p50": round(float(np.median(t[5:])), 1),
            "embed_process_peak_rss_mb": round(rss / 1024, 1), "same_process_after_imports_only_mb": round(base / 1024, 1),
            "rss_note": "PyTorch process on the PC; the production runtime (RTen, FP16) is measured separately in core/", "index_vectors_mb_actual": round(refs_n * DIM * 2 / 1e6, 2),
            "index_vectors_mb_6000_cars_x_20": round(6000 * 20 * DIM * 2 / 1e6, 1)}


def final(out):
    f = out / "final.json"
    if f.exists(): return
    c = torch.load(out / "best.pt", map_location="cpu", weights_only=False); m = build(); m.load_state_dict(c["model"]); m.to(dev)
    withheld = set(c["meta"]["withheld"]); R = stage_rows(withheld); nm = names(); cache = {}
    # Validation only: scoring rule (#65 candidates) and threshold.
    val = {f"k{k}_{s}": evaluate(m, R, nm, k=k, scoring=s, cache=cache) for k, s in P.SCORINGS}
    pick = max(val, key=lambda n: P.key_metric(val[n])); k, s = next((k, s) for k, s in P.SCORINGS if f"k{k}_{s}" == pick)
    test = evaluate(m, R, nm, split="test", k=k, scoring=s, th=val[pick]["threshold"])  # the test split, once
    refs_n = val[pick]["references"]
    # Retrieval RAM: peak RSS of the Rust index driver on the real references.
    res = {"epoch_chosen": c["epoch"], "scoring_chosen_on_val": pick, "val": val, "test": test, "cost": cost(m, refs_n, out),
           "rust_index": test["rust"], "baseline_unchanged": sha(BASE_CKPT) == c["meta"]["start_sha256"]}
    f.write_text(json.dumps(res, indent=1)); print("final done", flush=True)


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "train"
    if cmd == "smoke":
        d = pathlib.Path(tempfile.mkdtemp(prefix="embed_train_smoke_")); train(d, smoke=True)
        c = torch.load(d / "best.pt", map_location="cpu", weights_only=False); m = build(); m.load_state_dict(c["model"]); m.to(dev)
        R = P.rows(); tr = [r for r in R if r["role"] == "seen" and r["split"] == "train"][:2000]; R = [r for r in R if r["split"] != "train"] + tr
        cache = {}; e = {f"k{k}_{sc}": evaluate(m, R, P.names(), k=k, scoring=sc, cache=cache)["unknown"]["accepted"] for k, sc in P.SCORINGS}
        print("smoke scoring paths ok:", e); print("smoke cost ok:", cost(m, 2000, d))
        import shutil; shutil.rmtree(d); print("smoke ok (measures nothing)"); return
    out = pathlib.Path("artifacts/embed_train")
    if cmd == "train": train(out)
    if cmd in ("train", "final"): final(out)


if __name__ == "__main__": main()
