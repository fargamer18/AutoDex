#!/usr/bin/env python3
"""Stage-500 selection (issues #62 and #64, owner-approved 2026-12-15). Offline: reads the Wikidata catalogue
(taxonomy/catalogue/vehicles.csv, never modified) and the cached sitelink counts (data/catalogue/wikidata/items.jsonl).

  python3 ml/stage500_select.py        -> taxonomy/stage500.csv          400 cars to learn (id, category, pick)
                                          taxonomy/stage500_unknown.csv  300 unknown-car models (id, category, split)

Rules
- Only catalogue vehicles with a Commons category.
- No buses or lorries (BUS_TRUCK).
- One vehicle per model (make + model): a model-family category contains its generations' photos, so two rows of one model
  would share photos and labels.
- No model shared with any existing set: pilot (vehicles.csv), other, look-alikes (hardneg), the unknown val/test sets and the
  sealed fresh set, so nothing sealed is collected and no model straddles known and unknown.
- 400 to learn: the 300 best-linked (Wikidata sitelinks = how widely a car is known) plus 100 drawn at random from the rest,
  so rare and exotic cars are in too. 100 of the 400 are withheld from training by issue #63 itself, not here.
- 300 unknown models from what is left (different models from the 400), split by model 150 val / 150 test.
Deterministic (fixed seed). Prints counts; the lists are for the owner to review and are published with the report.
"""
import csv, json, pathlib, random, re, unicodedata

ROOT = pathlib.Path(__file__).resolve().parents[1]; T = ROOT / "taxonomy"
N_TOP, N_RARE, N_UNKNOWN, SEED = 300, 100, 300, 500
# Buses and lorries are not cars (the catalogue keeps some, e.g. Wrightbus); makes that build only such vehicles.
BUS_TRUCK = re.compile(r"\b(wrightbus|ud trucks|scania|iveco|daf trucks|kenworth|peterbilt|freightliner|mack trucks|alexander dennis|optare|setra|neoplan|van hool|kamaz|tatra|bus|coach|lorry|truck)\b", re.I)


def norm(s): return re.sub(r"[^a-z0-9]+", " ", unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()).strip()
def model_key(text): return norm(re.sub(r"\s*\(.*?\)\s*$", "", text))  # "Toyota Corolla (E210)" -> "toyota corolla"


def existing():
    """Model keys and categories already used by any set (including the sealed fresh set)."""
    keys, cats = set(), set()
    for f in ("vehicles.csv", "pilot_other.csv", "pilot_hardneg.csv", "pilot_unknown.csv", "fresh_unknown.csv"):
        for r in csv.DictReader(open(T / f)):
            cats.add(norm(r["category"])); keys.add(model_key(r["category"]))
            if r.get("make") and r.get("model"): keys.add(norm(f"{r['make']} {r['model']}"))
    return keys, cats


def main():
    cat = list(csv.DictReader(open(T / "catalogue/vehicles.csv")))
    links = {}
    for l in open(ROOT / "data/catalogue/wikidata/items.jsonl"):
        e = json.loads(l); links[e["id"]] = e.get("sitelinks", 0)
    used_keys, used_cats = existing()
    pool, seen, dropped = [], set(), {"no_commons_category": 0, "bus_or_truck": 0, "model_in_existing_set": 0, "second_row_of_a_model": 0}
    for r in sorted(cat, key=lambda r: (-links.get(r["wikidata"], 0), r["id"])):
        k = norm(f"{r['make']} {r['model']}")
        if not r["commons"]: dropped["no_commons_category"] += 1; continue
        if BUS_TRUCK.search(f"{r['make']} {r['model']}"): dropped["bus_or_truck"] += 1; continue
        if k in used_keys or model_key(r["commons"]) in used_keys or norm(r["commons"]) in used_cats: dropped["model_in_existing_set"] += 1; continue
        if k in seen: dropped["second_row_of_a_model"] += 1; continue
        seen.add(k); pool.append(r | {"sitelinks": links.get(r["wikidata"], 0)})
    rng = random.Random(SEED)
    top, rest = pool[:N_TOP], pool[N_TOP:]
    rare = rng.sample(rest, N_RARE); left = [r for r in rest if r not in rare]
    unknown = rng.sample(left, N_UNKNOWN)
    with open(T / "stage500.csv", "w", newline="") as f:
        w = csv.writer(f); w.writerow(["id", "category", "pick", "sitelinks", "wikidata"])
        for r, pick in [(r, "top") for r in top] + [(r, "random") for r in sorted(rare, key=lambda r: r["id"])]:
            w.writerow([f"s5-{r['id']}", r["commons"], pick, r["sitelinks"], r["wikidata"]])
    order = sorted(unknown, key=lambda r: r["id"]); rng.shuffle(order)
    with open(T / "stage500_unknown.csv", "w", newline="") as f:
        w = csv.writer(f); w.writerow(["id", "category", "split", "sitelinks", "wikidata"])
        for i, r in enumerate(order):
            w.writerow([f"u5-{r['id']}", r["commons"], "val" if i < N_UNKNOWN // 2 else "test", r["sitelinks"], r["wikidata"]])
    print(json.dumps({"catalogue": len(cat), "eligible_models": len(pool), "dropped": dropped, "learn_top": len(top),
                      "learn_random": len(rare), "unknown": len(unknown),
                      "sitelinks_top_min": top[-1]["sitelinks"], "sitelinks_random_median": sorted(r["sitelinks"] for r in rare)[N_RARE // 2]}))


if __name__ == "__main__": main()
