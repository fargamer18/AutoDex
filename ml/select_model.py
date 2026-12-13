"""Choose the configuration and seed to deploy, from validation results only. Writes artifacts/pilot/selected.json.

Score: share of supported validation photos that are accepted and right, with the threshold already set so that at most 10%
of unsupported validation cars are accepted. It rewards accuracy and rejection together. Test numbers are not looked at.
"""
import json, pathlib, statistics as st, sys

A = pathlib.Path("artifacts"); score = lambda r: r["val"]["accepted"] - r["val"]["accepted_but_wrong"]
runs = {c: {s: json.loads((A / f"{c}_s{s}/report.json").read_text()) for s in (0, 1, 2)} for c in sys.argv[1:]}
means = {c: st.mean(map(score, v.values())) for c, v in runs.items()}; best = max(means, key=means.get); seed = max(runs[best], key=lambda s: score(runs[best][s]))
(A / "pilot").mkdir(exist_ok=True); out = {"config": best, "seed": seed, "name": f"{best}_s{seed}", "validation_score": {c: round(v, 4) for c, v in means.items()}}
(A / "pilot/selected.json").write_text(json.dumps(out, indent=1)); print(out)
