"""Keep the hard-negative set out of every evaluation: writes data/hardneg/clean.csv and artifacts/phase2/hardneg.json.

The models in taxonomy/pilot_hardneg.csv were chosen to be neighbours of the 24 supported cars, never the val-/test-
unsupported models themselves (Lexus LX J200, Prado J150, Porsche 981, BMW E36/F30) nor their badge twins. A photo is
dropped when it matches any photo of the pilot, unknown or other sets by sha256 or by dHash within 6 bits, or when its
photographer appears in the unknown set or in the pilot val/test splits. Nothing here trains a model.
"""
import csv, json, pathlib, collections

D = pathlib.Path("data")


def rows(s):
    p = D / s / "split.csv"
    return list(csv.DictReader(p.open())) if p.exists() else []


def main():
    hn = rows("hardneg"); assert hn, "run prepare.py --set hardneg first"
    held = rows("unknown") + [r for r in rows("pilot") if r["split"] in ("val", "test")]
    every = rows("pilot") + rows("unknown") + rows("other")
    sha = {r["sha256"] for r in every}; hashes = [int(r["dhash"], 16) for r in every]
    people = {r["person"] for r in held if r["person"]}
    keep, why = [], collections.Counter()
    for r in hn:
        h = int(r["dhash"], 16)
        if r["sha256"] in sha: why["same file as an existing photo"] += 1
        elif any(bin(h ^ o).count("1") <= 6 for o in hashes): why["near-identical to an existing photo"] += 1
        elif r["person"] and r["person"] in people: why["photographer in an evaluation split"] += 1
        else: keep.append(r)
    with (D / "hardneg/clean.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, list(hn[0])); w.writeheader(); w.writerows(keep)
    out = {"photos": len(hn), "kept": len(keep), "dropped": dict(why), "per_class": dict(collections.Counter(r["class"] for r in keep))}
    pathlib.Path("artifacts/phase2").mkdir(parents=True, exist_ok=True)
    json.dump(out, open("artifacts/phase2/hardneg.json", "w"), indent=1); print(json.dumps(out, indent=1))


if __name__ == "__main__": main()
