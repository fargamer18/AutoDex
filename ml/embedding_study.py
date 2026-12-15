"""Embedding retrieval study (docs/ML-PIPELINE.md section 5), on VALIDATION only, from cached frozen DINOv2 ViT-S/14 features.

Question: can recognition grow to many cars by adding reference photos to an index, without training a classifier per car?
No model is trained here: a car is named by its nearest reference photos. Features come from the cache that
ml/teacher_probe.py filled (/var/tmp/autodex/features); a missing feature stops the study rather than load the GPU model.
The test split, test-* unsupported cars and the sealed fresh/street sets are never loaded.

Measured on the 24-car pilot validation split:
  - retrieval rules: nearest reference (1-NN), k-NN vote, class prototype (mean embedding); with and without "other cars"
    as negative references;
  - open-set rejection: the acceptance threshold is set so 10% of val-* unsupported cars are accepted (the project rule),
    then supported cars turned away, AUROC and FPR95;
  - references per car: 1, 3, 5, 10, 20 and all training photos, to size data collection for thousands of cars;
  - index size per reference, measured from the array.

    /var/tmp/autodex/venv/bin/python ml/embedding_study.py      -> artifacts/embedding_study/report.json, reports/embedding-study.md
"""
import json, pathlib, sys, time
import numpy as np
from sklearn.metrics import roc_auc_score

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from data import OTHER, load_split
import evaluate as E

CACHE = pathlib.Path("/var/tmp/autodex/features/dinov2_vits14"); OUT = pathlib.Path("artifacts/embedding_study")
FAR = 0.10


def feats(rows, view):
    miss = [r for r in rows if not (CACHE / f"{r['sha256']}_{view}.npy").exists()]
    if miss: raise SystemExit(f"{len(miss)} features missing from {CACHE}: run ml/teacher_probe.py first (GPU)")
    return np.stack([np.load(CACHE / f"{r['sha256']}_{view}.npy").astype(np.float32) for r in rows])


def unit(x): return x / np.linalg.norm(x, axis=1, keepdims=True)


def scores(Q, R, rc, classes, rule, k=5):
    """Per query: a score per class (cosine similarity), from reference matrix R with reference classes rc."""
    S = Q @ R.T
    out = np.full((len(Q), len(classes)), -1.0)
    for j, c in enumerate(classes):
        m = rc == c
        if not m.any(): continue
        if rule == "1nn": out[:, j] = S[:, m].max(1)
        elif rule == "knn": out[:, j] = np.sort(S[:, m], 1)[:, -min(k, m.sum()):].mean(1)
        elif rule == "prototype": out[:, j] = Q @ unit(R[m].mean(0, keepdims=True))[0]
    return out


def evaluate(sv, su, y, ncls, neg_v=None, neg_u=None):
    """sv/su: class scores for supported validation photos / unsupported cars. With negatives ("other" references),
    a query whose best match is an "other" photo is rejected."""
    pv, cv = sv[:, :ncls].argmax(1), sv[:, :ncls].max(1)
    cu = su[:, :ncls].max(1)
    if neg_v is not None: cv = np.where(neg_v > cv, -1, cv); cu = np.where(neg_u > cu, -1, cu)
    th = float(np.quantile(cu, 1 - FAR)) + 1e-6
    acc = cv >= th
    return {"top1": round(float((pv == y).mean()), 4), "top5": round(float(np.mean([y[i] in np.argsort(-sv[i, :ncls])[:5] for i in range(len(y))])), 4),
            "supported_turned_away": round(float(1 - acc.mean()), 4), "accepted_but_wrong": round(float((acc & (pv != y)).mean()), 4),
            "accepted_and_right": round(float((acc & (pv == y)).mean()), 4),
            "unknown_accepted": round(float((cu >= th).mean()), 4), "auroc": round(float(roc_auc_score(np.r_[np.ones(len(cv)), np.zeros(len(cu))], np.r_[cv, cu])), 4),
            "fpr95": round(float(E.fpr95(cv, cu)), 4), "threshold": round(th, 4)}


def main():
    t0 = time.time(); OUT.mkdir(parents=True, exist_ok=True)
    tr, va = load_split("data/pilot", "train"), load_split("data/pilot", "val"); classes = sorted({r["class"] for r in tr})
    seen = {r["person"] for r in load_split("data/unknown", None)}
    oth = [r for r in load_split("data/other", None) if r["person"] not in seen]
    uv = [r for r in load_split("data/unknown", None) if r["class"].startswith("val-")]
    assert not any(r["class"].startswith("test-") for r in uv)
    idx = {c: i for i, c in enumerate(classes)}
    # References: whole photo and the car crop, both unflipped (the cached views "00" and "10"); queries: whole photo.
    R = np.concatenate([feats(tr, "00"), feats(tr, "10")]); rc = np.array([r["class"] for r in tr] * 2)
    N = np.concatenate([feats(oth, "00"), feats(oth, "10")])
    Qv, Qu = feats(va, "00"), feats(uv, "00"); y = np.array([idx[r["class"]] for r in va])
    mu = np.concatenate([R, N]).mean(0)   # centring on reference photos only (no validation statistics)
    R, N, Qv, Qu = (unit(a - mu) for a in (R, N, Qv, Qu))
    rep = {"split_used": "validation only (pilot val, val-* unsupported cars); test and sealed sets never loaded",
           "feature": "frozen DINOv2 ViT-S/14, class token + mean patch token (768), from the teacher-probe cache",
           "queries": {"supported": len(Qv), "unsupported": len(Qu)}, "references": {"photos": len(tr), "vectors": len(R), "other_vectors": len(N)},
           "acceptance_rule": f"threshold so that {FAR:.0%} of unsupported validation cars are accepted", "rules": {}}
    negv, negu = (Qv @ N.T).max(1), (Qu @ N.T).max(1)
    for rule in ("1nn", "knn", "prototype"):
        sv, su = scores(Qv, R, rc, classes, rule), scores(Qu, R, rc, classes, rule)
        rep["rules"][rule] = evaluate(sv, su, y, len(classes))
        rep["rules"][rule + "+other_negatives"] = evaluate(sv, su, y, len(classes), negv, negu)
        print(rule, rep["rules"][rule], flush=True)
    # References per car: random subsets of training photos (both views of each chosen photo), 5 draws each.
    rng = np.random.default_rng(0); photos = np.array([r["class"] for r in tr]); per = {}
    for n in (1, 3, 5, 10, 20, None):
        runs = []
        for d in range(5 if n else 1):
            pick = np.concatenate([rng.permutation(np.flatnonzero(photos == c))[:n] if n else np.flatnonzero(photos == c) for c in classes])
            sel = np.r_[pick, pick + len(tr)]
            runs.append(evaluate(scores(Qv, R[sel], rc[sel], classes, "knn"), scores(Qu, R[sel], rc[sel], classes, "knn"), y, len(classes)))
        per[str(n or "all")] = {k: round(float(np.mean([r[k] for r in runs])), 4) for k in ("top1", "supported_turned_away", "auroc", "fpr95")}
        print("references per car", n or "all", per[str(n or "all")], flush=True)
    rep["references_per_car_knn"] = per
    rep["median_train_photos_per_car"] = int(np.median([np.sum(photos == c) for c in classes]))
    rep["index_bytes_per_reference_fp16"] = int(R.shape[1] * 2)
    rep["index_estimate_6000_cars_x_20_refs_fp16_mb"] = round(6000 * 20 * R.shape[1] * 2 / 2 ** 20, 1)
    rep["baselines_validation"] = {"pilot-v1 fine-tuned MobileNetV3-L": {"top1": 0.905, "supported_turned_away": 0.186, "auroc": 0.938, "fpr95": 0.317},
                                   "DINOv2-S linear probe + other": {"top1": 0.888, "supported_turned_away": 0.292, "auroc": 0.895, "fpr95": 0.427}}
    rep["seconds"] = round(time.time() - t0, 1)
    (OUT / "report.json").write_text(json.dumps(rep, indent=1) + "\n")
    print(json.dumps(rep, indent=1))


if __name__ == "__main__":
    main()
