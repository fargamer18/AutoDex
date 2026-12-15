#!/usr/bin/env python3
"""After ml/prepare.py on the stage-500 sets (issues #62, #64): put each unknown model wholly into the split its list names
(taxonomy/stage500_unknown.csv: val or test, never both), and report per-car counts. Writes data/stage500u/split.csv
(prepare.py's file is kept as split.prepare.csv) and artifacts/stage500/counts.json. Cars below 20 training references are
listed, not padded."""
import collections, csv, json, pathlib

ROOT = pathlib.Path("data"); OUT = pathlib.Path("artifacts/stage500"); OUT.mkdir(parents=True, exist_ok=True)
want = {r["id"]: r["split"] for r in csv.DictReader(open("taxonomy/stage500_unknown.csv"))}
u = ROOT / "stage500u"; src = u / "split.prepare.csv"
if not src.exists(): (u / "split.csv").rename(src)
rows = list(csv.DictReader(src.open()))
for r in rows: r["split"] = want[r["class"]]
with (u / "split.csv").open("w", newline="") as f:
    w = csv.DictWriter(f, rows[0].keys()); w.writeheader(); w.writerows(rows)
k = list(csv.DictReader((ROOT / "stage500/split.csv").open()))
per = collections.defaultdict(collections.Counter)
for r in k: per[r["class"]][r["split"]] += 1
listed = [r["id"] for r in csv.DictReader(open("taxonomy/stage500.csv"))]
low = sorted(c for c in listed if per[c]["train"] < 20)
um = collections.defaultdict(set)
for r in rows: um[r["split"]].add(r["class"])
rep = {"learn_cars_listed": len(listed), "learn_cars_with_photos": sum(1 for c in listed if sum(per[c].values())),
       "learn_cars_with_20_train_refs": len(listed) - len(low), "below_20_train_refs": {c: dict(per[c]) for c in low},
       "learn_photos": {s: sum(p[s] for p in per.values()) for s in ("train", "val", "test")},
       "unknown_models": {s: len(v) for s, v in um.items()}, "unknown_photos": dict(collections.Counter(r["split"] for r in rows)),
       "unknown_models_in_both_splits": sorted(um["val"] & um["test"])}
(OUT / "counts.json").write_text(json.dumps(rep, indent=1)); print(json.dumps({k: v for k, v in rep.items() if k != "below_20_train_refs"}))
if rep["unknown_models_in_both_splits"]: raise SystemExit("an unknown model is in both splits")
