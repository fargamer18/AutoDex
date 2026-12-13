"""Tune on validation, then report validation and test separately. Writes report.json, labels.json and confusion.csv.

Validation chooses the temperature and the acceptance threshold, using val-* unknown cars. Test photos and test-* unknown
cars (different models) are only measured. Photos go through the same resize as in production.
"""
import argparse, csv, json, pathlib
import numpy as np, torch
from sklearn.metrics import f1_score, roc_auc_score
from data import OTHER, Cars, load_split
from train import build


def logits(m, root, rows, classes, dev, view="full"):
    dl = torch.utils.data.DataLoader(Cars(root, rows, classes, view=view), 64, num_workers=8)
    with torch.inference_mode(): o = [(m(x.to(dev)).float().cpu(), y) for x, y in dl]
    return torch.cat([a for a, _ in o]).numpy().astype(np.float64), torch.cat([b for _, b in o]).numpy()


def softmax(z): e = np.exp(z - z.max(1, keepdims=True)); return e / e.sum(1, keepdims=True)


def ece(conf, ok, bins=10):
    b = np.minimum((conf * bins).astype(int), bins - 1)
    return float(sum(abs(conf[b == i].mean() - ok[b == i].mean()) * (b == i).mean() for i in range(bins) if (b == i).any()))


def boot(ok, n=2000):
    r = np.random.default_rng(0); a = np.asarray(ok, float)
    return [round(float(v), 3) for v in np.percentile(r.choice(a, (n, len(a))).mean(1), [2.5, 97.5])]


def predict(z, T, other):
    """Class ranking over catalogue classes and the confidence the server uses. Mirrors `combine` in server/src/vision.rs."""
    p = softmax(z / T); p = p[:, :-1] if other else p  # probability given to "other" is simply missing from the rest
    return p, p.max(1)


def fpr95(known, unknown):
    """Share of unsupported cars still accepted at the threshold that keeps 95% of supported ones."""
    return float((unknown >= np.quantile(known, 0.05)).mean())


def hierarchy(p, y, names):
    """Accuracy at each level: the class probabilities are summed over a manufacturer or model, then the best one is taken."""
    v = {r["id"]: r for r in csv.DictReader(open("taxonomy/vehicles.csv"))}; out = {}
    for level, key in (("manufacturer", lambda r: r["make"]), ("model", lambda r: (r["make"], r["model"])), ("generation", lambda r: r["id"])):
        k = [key(v[n]) for n in names]; u = sorted(set(k)); g = np.array([u.index(x) for x in k]); q = np.zeros((len(p), len(u))); np.add.at(q.T, g, p.T); ok = q.argmax(1) == g[y]
        out[level] = {"accuracy": round(float(ok.mean()), 4), "ci95": boot(ok), "groups": len(u)}
    # Given the right model, how often is the generation right too? This isolates the fine-grained part of the problem.
    k = [(v[n]["make"], v[n]["model"]) for n in names]; top = p.argmax(1); same = np.array([k[a] == k[b] for a, b in zip(top, y)]); many = np.array([k.count(k[b]) > 1 for b in y]); w = same & many
    out["generation_given_model"] = {"accuracy": round(float((top == y)[w].mean()), 4), "n": int(w.sum())}; return out


def known(z, y, T, th, other, classes):
    p, c = predict(z, T, other); order = np.argsort(-p, 1); ok = order[:, 0] == y; names = [k for k in classes if k != OTHER]; acc = c >= th
    nll = lambda t: float(-np.log(np.maximum(softmax(z / t)[np.arange(len(y)), y], 1e-12)).mean())
    return {"n": len(y), "top1": round(float(ok.mean()), 4), "top1_ci95": boot(ok), "top3": round(float((order[:, :3] == y[:, None]).any(1).mean()), 4),
            "top5": round(float((order[:, :5] == y[:, None]).any(1).mean()), 4), "macro_f1": round(float(f1_score(y, order[:, 0], average="macro")), 4),
            "calibration": {"ece_raw": round(ece(predict(z, 1, other)[1], ok), 4), "ece_scaled": round(ece(c, ok), 4), "nll_raw": round(nll(1), 4), "nll_scaled": round(nll(T), 4)},
            "hierarchy": hierarchy(p, y, names), "known_rejected": round(1 - float(acc.mean()), 4),
            "accepted": round(float(acc.mean()), 4), "top1_of_accepted": round(float(ok[acc].mean()), 4) if acc.any() else None, "accepted_but_wrong": round(float((acc & ~ok).mean()), 4),
            "per_class": {names[k]: {"top1": round(float(ok[y == k].mean()), 3), "n": int((y == k).sum())} for k in sorted(set(y.tolist()))}}, order[:, 0]


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--name", required=True); ap.add_argument("--set", default="pilot"); ap.add_argument("--unknown", default="unknown")
    ap.add_argument("--max-far", type=float, default=0.10, help="highest share of unsupported validation cars that may be accepted")
    a = ap.parse_args(); out = pathlib.Path("artifacts") / a.name; root = f"data/{a.set}"; dev = "cuda" if torch.cuda.is_available() else "cpu"
    c = torch.load(out / "best.pt", map_location="cpu", weights_only=True); classes = c["classes"]; other = classes[-1] == OTHER
    m = build(c["arch"], len(classes), False); m.load_state_dict(c["model"]); m.eval().to(dev)
    urows = load_split(f"data/{a.unknown}", None); U = {s: [r for r in urows if r["class"].startswith(s + "-")] for s in ("val", "test")}
    Z = {s: logits(m, root, load_split(root, s), classes, dev) for s in ("val", "test")}; ZU = {s: logits(m, f"data/{a.unknown}", U[s], classes, dev)[0] for s in U}
    zv, yv = Z["val"]; T = min(np.geomspace(0.3, 4, 200), key=lambda t: -np.log(np.maximum(softmax(zv / t)[np.arange(len(yv)), yv], 1e-12)).mean())
    th = float(np.quantile(predict(ZU["val"], T, other)[1], 1 - a.max_far)) + 1e-6  # the lowest threshold that meets the target on validation
    rep = {"arch": c["arch"], "classes": len(classes) - other, "other_output": other, "temperature": round(float(T), 3), "threshold": round(th, 4), "max_far_target": a.max_far}
    for s in ("val", "test"):
        z, y = Z[s]; rep[s], top = known(z, y, T, th, other, classes); ck, cu = predict(z, T, other)[1], predict(ZU[s], T, other)[1]; cl = np.array([r["class"] for r in U[s]])
        rep[s]["unknown"] = {"n": len(cu), "false_acceptance_rate": round(float((cu >= th).mean()), 4), "far_ci95": boot(cu >= th), "fpr95": round(fpr95(ck, cu), 4), "auroc": round(float(roc_auc_score(np.r_[np.ones(len(ck)), np.zeros(len(cu))], np.r_[ck, cu])), 4),
                             "far_per_class": {k: round(float((cu[cl == k] >= th).mean()), 3) for k in sorted(set(cl))}}
        if s == "test":
            names = classes[:len(classes) - other]; C = np.zeros((len(names), len(names)), int); np.add.at(C, (y, top), 1)
            with (out / "confusion.csv").open("w", newline="") as f: w = csv.writer(f); w.writerow(["true \\ predicted", *names]); w.writerows([n, *r] for n, r in zip(names, C.tolist()))
            off = [(int(C[i, j]), names[i], names[j]) for i in range(len(names)) for j in range(len(names)) if i != j and C[i, j]]; rep["test_confusions"] = [f"{x} -> {w}: {n}" for n, x, w in sorted(off, reverse=True)[:12]]
            # How the false acceptance target trades against real cars turned away. Reported, not used for tuning.
            rep["test_tradeoff"] = [{"threshold": round(float(t), 3), "far": round(float((cu >= t).mean()), 3), "known_accepted": round(float((ck >= t).mean()), 3)} for t in (.3, .4, .5, .6, .7, .8, .9, .95)]
    (out / "report.json").write_text(json.dumps(rep, indent=1)); (out / "labels.json").write_text(json.dumps({"classes": classes, "temperature": float(T), "threshold": th, "size": 224}))
    print(json.dumps({k: v for k, v in rep.items() if k not in ("val", "test")} | {s: {k: v for k, v in rep[s].items() if k != "per_class"} for s in ("val", "test")}, indent=1))


if __name__ == "__main__": main()
