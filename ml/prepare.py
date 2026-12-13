"""Clean a downloaded set and write data/<set>/split.csv.

* COCO detector finds the dominant vehicle; photos without one are dropped (interiors, parts).
* Photos are joined into groups, and a whole group goes to one split. Two photos are joined when they share
    - the photographer (author or uploader), over all days and classes: covers sessions and cars someone shot repeatedly;
    - a registration plate written in the title, within a class: the same physical car by different people;
    - near-identical pixels (dHash) or a near-identical embedding: re-uploads, crops, the same scene.
  Two strangers photographing the same car, with nothing in the titles to say so, can still be missed.
"""
import argparse, collections, csv, hashlib, json, pathlib, re, sqlite3
import numpy as np, torch, torchvision
from PIL import Image
from torchvision.models import detection as D
from torchvision.transforms import functional as TF


VEHICLE = {3, 6, 8}  # COCO car, bus, truck


def dhash(im):
    a = np.asarray(im.convert("L").resize((9, 8), Image.BILINEAR), dtype=np.int16)
    return int("".join("1" if b else "0" for b in (a[:, 1:] > a[:, :-1]).ravel()), 2)


class DSU(dict):
    def find(s, x):
        s.setdefault(x, x)
        while s[x] != x:
            s[x] = s[s[x]]; x = s[x]
        return x
    def union(s, a, b): s[s.find(a)] = s.find(b)


# British formats only: AB12 CDE, A123 BCD, ABC 123D. Anything looser mostly matches chassis and trim codes (FJA300W, HDJ80).
PLATE = re.compile(r"\b([A-Z]{2}\d{2} ?[A-Z]{3}|[A-HJ-NP-Y]\d{1,3} ?[A-Z]{3}|[A-Z]{3} ?\d{1,3}[A-HJ-NP-Y])\b")


def plates(title): return {m.replace(" ", "") for m in PLATE.findall(title)} - {m for m in PLATE.findall(title) if re.match(r"(FJA|VJA|VJH|GRJ|UZJ|FZJ|HZJ|VDJ|HDJ|URJ|KZJ|PZJ|BJ)", m)}


def person(s):
    return re.sub(r"\W+", "", re.sub(r"\bfrom\b.*|@.*|\(.*|commonswiki|https?:.*", "", s or "", flags=re.I)).lower()


def join(rows, emb, max_ham=6, min_cos=0.93):
    """Union-find over the reasons above. Returns the DSU and how many unions each reason caused."""
    dsu, why = DSU(), collections.Counter()
    def tie(a, b, reason):
        if dsu.find(a) != dsu.find(b): dsu.union(a, b); why[reason] += 1
    authors = collections.defaultdict(set)
    for r in rows: authors[r["uploader"]].add(person(r["author"]))
    for i, r in enumerate(rows):
        dsu.find(i); a, u = person(r["author"]), r["uploader"]
        if a: tie(("a", a), i, "photographer")
        # Transfer bots upload for hundreds of people; their account says nothing about the photographer.
        if not a or len(authors[u]) <= 5: tie(("u", u), i, "photographer")
    seen = collections.defaultdict(list)
    for i, r in enumerate(rows):
        for p in plates(r["title"]): seen[r["class"], p].append(i)
    for (_, p), ii in seen.items():
        if len(ii) <= 12:  # a token on more photos than that is a model code, not a plate
            for j in ii[1:]: tie(ii[0], j, "plate in title")
    hs = np.array([r["hash"] for r in rows], dtype=np.uint64)
    for i in range(len(rows)):
        cos = emb[i + 1:] @ emb[i]; ham = np.bitwise_count(hs[i + 1:] ^ hs[i])
        for j in np.nonzero((cos >= min_cos) | ((ham <= max_ham) & (cos >= 0.8)))[0] + i + 1: tie(i, int(j), "near-duplicate")
    return dsu, why


def assign(groups, total, want):
    """Greedy stratified assignment in a deterministic order: largest group first, then by hash."""
    have = collections.defaultdict(collections.Counter); where = {}
    for g, rs in sorted(groups.items(), key=lambda kv: (-len(kv[1]), hashlib.sha1(kv[0].encode()).hexdigest())):
        c = collections.Counter(r["class"] for r in rs)
        deficit = lambda s: sum(n * (want[s] - have[s][k] / total[k]) / want[s] for k, n in c.items())
        s = max(want, key=deficit); have[s].update(c); where[g] = s
    return where, have


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--set", default="pilot")
    ap.add_argument("--min-area", type=float, default=0.12); a = ap.parse_args(); root = pathlib.Path("data") / a.set
    db = sqlite3.connect(root / "collect.db"); db.row_factory = sqlite3.Row
    meta = [dict(r) for r in db.execute("SELECT p.*, f.sha256 FROM photos p JOIN files f USING (class, pageid) WHERE f.status = 'ok' ORDER BY class, pageid")]
    filed = collections.Counter(r["pageid"] for r in db.execute("SELECT pageid FROM photos"))  # filed under two classes = two cars = ambiguous label
    dev = "cuda" if torch.cuda.is_available() else "cpu"
    det = D.fasterrcnn_mobilenet_v3_large_320_fpn(weights="DEFAULT").eval().to(dev)
    enc = torchvision.models.resnet50(weights="IMAGENET1K_V2").eval().to(dev); enc.fc = torch.nn.Identity()
    rows, emb, drop, per = [], [], collections.Counter(), collections.defaultdict(collections.Counter)
    for r in meta:
        f = root / "img" / r["class"] / f"{r['pageid']}.jpg"
        def out(why): drop[why] += 1; per[r["class"]][why] += 1
        if filed[r["pageid"]] != 1: out("ambiguous"); continue
        try: im = Image.open(f).convert("RGB")
        except OSError: out("corrupt"); continue
        x = TF.pil_to_tensor(im).float().div(255).to(dev)
        with torch.inference_mode():
            o = det([x])[0]; W, H = im.size; best = None
            for b, l, s in zip(o["boxes"].tolist(), o["labels"].tolist(), o["scores"].tolist()):
                ar = (b[2] - b[0]) * (b[3] - b[1]) / (W * H)
                if l in VEHICLE and s > 0.6 and (best is None or ar > best[0]): best = (ar, b)
            if best is None or best[0] < a.min_area: out("no dominant vehicle"); continue
            y = TF.normalize(TF.resize(x, [224, 224], antialias=True), (.485, .456, .406), (.229, .224, .225))[None]
            emb.append(torch.nn.functional.normalize(enc(y)[0].float(), dim=0).cpu().numpy())
        rows.append(r | {"path": str(f.relative_to(root)), "box": " ".join(f"{v:.0f}" for v in best[1]), "hash": dhash(im)})
    emb = np.stack(emb); dsu, why = join(rows, emb); groups = collections.defaultdict(list)
    name = {}  # a stable name for a group: the smallest page id in it
    for i, r in enumerate(rows): g = dsu.find(i); name[g] = min(name.get(g, r["pageid"]), r["pageid"])
    for i, r in enumerate(rows): r["group"] = str(name[dsu.find(i)]); groups[r["group"]].append(r)
    total = collections.Counter(r["class"] for r in rows); want = {"train": .70, "val": .15, "test": .15}
    where, have = assign(groups, total, want)
    for r in rows: r["split"] = where[r["group"]]
    with (root / "split.csv").open("w", newline="") as fh:
        wr = csv.DictWriter(fh, ["path", "class", "box", "split", "group", "dhash", "sha256", "person"]); wr.writeheader()
        for r in rows: wr.writerow({k: r[k] for k in ("path", "class", "box", "split", "group", "sha256")} | {"dhash": f"{r['hash']:016x}", "person": person(r["author"]) or person(r["uploader"])})
    # Audit: how close does the closest training photo come to each test photo?
    sp = np.array([r["split"] for r in rows]); near = (emb[sp == "test"] @ emb[sp == "train"].T).max(1) if (sp == "test").any() else np.zeros(1)
    rep = {"downloaded": len(meta), "kept": len(rows), "dropped": dict(drop), "groups": len(groups), "largest_groups": sorted(map(len, groups.values()), reverse=True)[:5], "unions": dict(why),
           "splits": {s: sum(have[s].values()) for s in want}, "groups_per_split": dict(collections.Counter(where.values())),
           "test_to_train_cosine": {"p50": round(float(np.median(near)), 3), "p99": round(float(np.percentile(near, 99)), 3), "max": round(float(near.max()), 3)},
           "per_class": {k: {s: have[s][k] for s in want} | {"dropped": sum(per[k].values())} for k in sorted(total)}}
    (root / "prepare.json").write_text(json.dumps(rep, indent=1)); np.savez_compressed(root / "emb.npz", emb=emb.astype(np.float16), path=[r["path"] for r in rows])
    for k, v in rep.pop("per_class").items(): print(f"{k:32s}", *(f"{s}={n:3d}" for s, n in v.items()))
    print(json.dumps(rep, indent=1))


if __name__ == "__main__": main()
