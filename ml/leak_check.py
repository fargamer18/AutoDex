"""Leak check for a sealed evaluation set: writes data/<set>/clean.csv and artifacts/phase2/<set>_leak.json.

A photo is dropped when it matches any photo of the other sets by sha256 or by dHash within 6 bits, or when its photographer
appears in any of them (all splits), so the set has unseen cars, unseen files and unseen photographers.
Usage: leak_check.py SET --against pilot unknown other hardneg
"""
import argparse, collections, csv, json, pathlib


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("set"); ap.add_argument("--against", nargs="+", required=True)
    # --people-from-splits val test: photographers are taken only from those splits of the other sets (for a training set:
    # nobody whose photos evaluate anything appears in training). Default: every split (for an evaluation set).
    ap.add_argument("--people-from-splits", nargs="+"); a = ap.parse_args()
    rd = lambda s: list(csv.DictReader((pathlib.Path("data") / s / "split.csv").open()))
    rows = rd(a.set); every = [r for s in a.against for r in rd(s)]
    sha = {r["sha256"] for r in every}; hashes = [int(r["dhash"], 16) for r in every]; people = {r["person"] for r in every if r["person"] and (not a.people_from_splits or r["split"] in a.people_from_splits)}
    keep, why = [], collections.Counter()
    for r in rows:
        h = int(r["dhash"], 16)
        if r["sha256"] in sha: why["same file as an existing photo"] += 1
        elif any(bin(h ^ o).count("1") <= 6 for o in hashes): why["near-identical to an existing photo"] += 1
        elif r["person"] and r["person"] in people: why["photographer already in another set"] += 1
        elif not r["person"]: why["photographer unknown"] += 1
        else: keep.append(r)
    with (pathlib.Path("data") / a.set / "clean.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, list(rows[0])); w.writeheader(); w.writerows(keep)
    out = {"set": a.set, "against": a.against, "people_from_splits": a.people_from_splits or "all", "photos": len(rows), "kept": len(keep), "dropped": dict(why), "per_class": dict(collections.Counter(r["class"] for r in keep))}
    json.dump(out, open(f"artifacts/phase2/{a.set}_leak.json", "w"), indent=1); print(json.dumps(out, indent=1))


if __name__ == "__main__": main()
