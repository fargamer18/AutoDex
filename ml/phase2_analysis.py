"""Phase 2 analyses of the frozen pilot-v1 model, without retraining. Writes artifacts/phase2/analysis.json.

1. Embedding-based rejection: compares the shipped rule (top probability) with distance in the model's own feature space
   (nearest training photos, class centres, Mahalanobis). Every method is tuned on validation (val-* unsupported cars)
   and only then measured on test (test-* unsupported cars, different models).
2. Hierarchy back-off: when the generation is uncertain but manufacturer and model are not, answer at model level.
3. Second angle: two photos from one photographic group (same uploader, usually the same car) combined as the server does.
4. Hard negatives: which unsupported models sit closest to which supported car in feature space.
The street set is never read.
"""
import argparse, collections, csv, json, pathlib
import numpy as np, torch
from sklearn.metrics import roc_auc_score
from data import OTHER, Cars, load_split
from evaluate import fpr95, softmax
from train import build


def feats(m, root, rows, classes, dev):
    """Penultimate features and logits, through the deployment resize."""
    dl = torch.utils.data.DataLoader(Cars(root, rows, classes, view="full"), 64, num_workers=6)
    F, Z = [], []
    with torch.inference_mode():
        for x, _ in dl:
            x = x.to(dev); h = m.avgpool(m.features(x)).flatten(1); f = m.classifier[:-1](h)
            F.append(f.float().cpu()); Z.append(m.classifier[-1](f).float().cpu())
    return torch.cat(F).numpy().astype(np.float64), torch.cat(Z).numpy().astype(np.float64)


def rates(known, unknown, far=0.10, th=None):
    """Scores where higher = more likely supported. Threshold: the lowest one that accepts at most `far` unsupported."""
    if th is None: th = float(np.quantile(unknown, 1 - far)) + 1e-9
    return th, {"auroc": round(float(roc_auc_score(np.r_[np.ones(len(known)), np.zeros(len(unknown))], np.r_[known, unknown])), 4),
                "fpr95": round(fpr95(known, unknown), 4), "far": round(float((unknown >= th).mean()), 4), "known_rejected": round(float((known < th).mean()), 4)}


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--name", default="large_other_s1"); ap.add_argument("--out", default="artifacts/phase2/analysis.json"); a = ap.parse_args()
    dev = "cuda" if torch.cuda.is_available() else "cpu"
    c = torch.load(f"artifacts/{a.name}/best.pt", map_location="cpu", weights_only=True); classes = c["classes"]; other = classes[-1] == OTHER
    lab = json.load(open(f"artifacts/{a.name}/labels.json")); T = lab["temperature"]; TH = lab["threshold"]
    m = build(c["arch"], len(classes), False); m.load_state_dict(c["model"]); m.eval().to(dev)
    root = pathlib.Path("data/pilot"); R = {s: load_split(root, s) for s in ("train", "val", "test")}
    U = collections.defaultdict(list)
    for r in load_split("data/unknown", None): U[r["class"].split("-")[0]].append(r)
    E = {s: feats(m, root, R[s], classes, dev) for s in R}; EU = {s: feats(m, "data/unknown", U[s], classes, dev) for s in ("val", "test")}
    idx = {k: i for i, k in enumerate(classes)}; Y = {s: np.array([idx[r["class"]] for r in R[s]]) for s in R}
    out = {"model": a.name, "photos": {s: len(R[s]) for s in R} | {f"unknown_{s}": len(U[s]) for s in ("val", "test")}}

    # 1. Rejection scores. Each: f(features, logits) -> higher means supported.
    nrm = lambda f: f / np.linalg.norm(f, axis=1, keepdims=True)
    tr = nrm(E["train"][0]); ytr = Y["train"]; K = len(classes) - other
    cen = nrm(np.stack([tr[ytr == k].mean(0) for k in range(K)]))
    mu = np.stack([E["train"][0][ytr == k].mean(0) for k in range(K)]); d = E["train"][0] - mu[ytr]
    P = np.linalg.pinv(np.cov(d.T) + 1e-3 * np.eye(d.shape[1]))
    def knn(f, k): s = nrm(f) @ tr.T; return np.sort(s, 1)[:, -k:].mean(1)
    msp = lambda f, z: softmax(z / T)[:, :K].max(1)
    methods = {"top_probability (shipped)": msp,
               "nearest_training_photo_cosine": lambda f, z: knn(f, 1),
               "mean_of_10_nearest_cosine": lambda f, z: knn(f, 10),
               "class_centre_cosine": lambda f, z: (nrm(f) @ cen.T).max(1),
               "mahalanobis_shared_covariance": lambda f, z: -np.min(np.einsum("nkd,de,nke->nk", f[:, None] - mu[None], P, f[:, None] - mu[None]), 1),
               "top_probability x 10_nearest": lambda f, z: msp(f, z) * np.clip(knn(f, 10), 0, None)}
    rej = {}
    for n, fn in methods.items():
        th, v = rates(fn(*E["val"]), fn(*EU["val"]))
        _, t = rates(fn(*E["test"]), fn(*EU["test"]), th=th)
        rej[n] = {"val": v, "test": t}
    out["rejection"] = rej; out["rejection_note"] = "threshold set on validation to accept at most 10% of val-* unsupported cars, then applied unchanged to test"

    # 2. Hierarchy back-off on top of the shipped rule.
    veh = {r["id"]: r for r in csv.DictReader(open("taxonomy/vehicles.csv"))}
    key = [(veh[k]["make"], veh[k]["model"]) for k in classes[:K]]; groups = sorted(set(key)); gi = np.array([groups.index(k) for k in key])
    hb = {}
    for s in ("val", "test"):
        p = softmax(E[s][1] / T)[:, :K]; pu = softmax(EU[s][1] / T)[:, :K]
        def agg(p): q = np.zeros((len(p), len(groups))); np.add.at(q.T, gi, p.T); return q
        q, qu = agg(p), agg(pu); y = Y[s]
        gen_ok = p.max(1) >= TH; mod_ok = (~gen_ok) & (q.max(1) >= TH)
        hb[s] = {"answered_generation": round(float(gen_ok.mean()), 4), "generation_right_when_answered": round(float((p.argmax(1) == y)[gen_ok].mean()), 4),
                 "answered_model_only": round(float(mod_ok.mean()), 4), "model_right_when_model_only": round(float((q.argmax(1) == gi[y])[mod_ok].mean()), 4) if mod_ok.any() else None,
                 "unsupported_given_model_only": round(float(((pu.max(1) < TH) & (qu.max(1) >= TH)).mean()), 4)}
    out["hierarchy_backoff"] = hb

    # 3. Second angle: pairs of photos of one class from one photographic group.
    sa = {}
    for s in ("val", "test"):
        z = E[s][1]; by = collections.defaultdict(list)
        for i, r in enumerate(R[s]): by[(r["group"], r["class"])].append(i)
        pairs = [(v[i], v[i + 1]) for v in by.values() for i in range(0, len(v) - 1, 2)]
        zu = EU[s][1]; byu = collections.defaultdict(list)
        for i, r in enumerate(U[s]): byu[(r["group"], r["class"])].append(i)
        upairs = [(v[i], v[i + 1]) for v in byu.values() for i in range(0, len(v) - 1, 2)]
        if not pairs: continue
        one = lambda zz: softmax(zz / T)[:, :K]
        a_, b_ = map(list, zip(*pairs)); y = Y[s][a_]
        p1 = one(z[a_]); p2 = one((z[a_] + z[b_]) / 2)
        ua, ub = (map(list, zip(*upairs)) if upairs else ([], []))
        sa[s] = {"pairs": len(pairs), "unsupported_pairs": len(upairs),
                 "one_photo": {"accepted_and_right": round(float(((p1.max(1) >= TH) & (p1.argmax(1) == y)).mean()), 4), "accepted_but_wrong": round(float(((p1.max(1) >= TH) & (p1.argmax(1) != y)).mean()), 4)},
                 "two_photos": {"accepted_and_right": round(float(((p2.max(1) >= TH) & (p2.argmax(1) == y)).mean()), 4), "accepted_but_wrong": round(float(((p2.max(1) >= TH) & (p2.argmax(1) != y)).mean()), 4)}}
        if upairs:
            sa[s]["one_photo"]["unsupported_accepted"] = round(float((one(zu[ua]).max(1) >= TH).mean()), 4)
            sa[s]["two_photos"]["unsupported_accepted"] = round(float((one((zu[ua] + zu[ub]) / 2).max(1) >= TH).mean()), 4)
    out["second_angle"] = sa; out["second_angle_note"] = "pairs come from one uploader's photos of one model, usually but not always the same car; real second-angle shots are needed to confirm"

    # 4. Hard negatives: for each unsupported model, the supported car it is nearest to and how often it is accepted.
    hn = []
    for s in ("val", "test"):
        f = nrm(EU[s][0]); p = softmax(EU[s][1] / T)[:, :K]
        for u in sorted({r["class"] for r in U[s]}):
            i = [j for j, r in enumerate(U[s]) if r["class"] == u]; sim = f[i] @ cen.T
            near = np.bincount(sim.argmax(1), minlength=K)
            hn.append({"unsupported": u, "photos": len(i), "accepted": round(float((p[i].max(1) >= TH).mean()), 3),
                       "nearest_supported": classes[int(near.argmax())], "share_nearest": round(float(near.max() / len(i)), 3), "mean_cosine_to_it": round(float(sim.max(1).mean()), 3)})
    out["hard_negatives"] = sorted(hn, key=lambda h: -h["accepted"])
    pathlib.Path(a.out).parent.mkdir(parents=True, exist_ok=True); pathlib.Path(a.out).write_text(json.dumps(out, indent=1)); print(json.dumps(out)[:3000])


if __name__ == "__main__":
    main()
