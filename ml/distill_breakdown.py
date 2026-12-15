"""Per-class and hierarchy breakdown of the distillation comparison (reports/distillation-breakdown-2026-12-15.md).

Reads only the saved evaluation outputs (report.json and confusion.csv of each model). It loads no photos and runs no model,
so it does not read the test split again. Usage: python3 ml/distill_breakdown.py  (prints the tables in Markdown)."""
import csv
import json
from math import comb

M = {"Baseline pilot-v1": "artifacts/baseline/pilot-v1/model", "Distilled": "artifacts/distill_dinov2_large_other_s0", "Scratch": "artifacts/scratch_large_other_s0"}
R = {k: json.load(open(v + "/report.json")) for k, v in M.items()}
for k, r in R.items(): print(k, r["test"]["top1"], r["test"]["n"], r["arch"])
print("\n| Level | " + " | ".join(M) + " |\n|---|---|---|---|")
for lv in ["manufacturer", "model", "generation", "generation_given_model"]:
    print(f"| {lv} | " + " | ".join(f"{R[k]['test']['hierarchy'][lv]['accuracy']*100:.1f}%" + (f" ({R[k]['test']['hierarchy'][lv]['ci95'][0]*100:.1f}–{R[k]['test']['hierarchy'][lv]['ci95'][1]*100:.1f})" if 'ci95' in R[k]['test']['hierarchy'][lv] else "") for k in M) + " |")
pc = {k: r["test"]["per_class"] for k, r in R.items()}
rows = sorted(pc["Baseline pilot-v1"], key=lambda c: pc["Distilled"][c]["top1"] - pc["Baseline pilot-v1"][c]["top1"])
print("\n| Car | n | Baseline | Distilled | Scratch | Distilled − baseline | Distilled − scratch |\n|---|---|---|---|---|---|---|")
for c in rows:
    b, d, s = (pc[k][c]["top1"] * 100 for k in M)
    print(f"| {c} | {pc['Distilled'][c]['n']} | {b:.0f}% | {d:.0f}% | {s:.0f}% | {d-b:+.0f} | {d-s:+.0f} |")
dw = sum(1 for c in rows if pc["Distilled"][c]["top1"] > pc["Scratch"][c]["top1"]); dl = sum(1 for c in rows if pc["Distilled"][c]["top1"] < pc["Scratch"][c]["top1"])
bw = sum(1 for c in rows if pc["Distilled"][c]["top1"] >= pc["Baseline pilot-v1"][c]["top1"])
print(f"\ndistilled>scratch in {dw}/24, < in {dl}/24; distilled>=baseline in {bw}/24")
# within-family confusion share (errors that stay inside the same make+model family)
fam = lambda c: c.rsplit("-", 1)[0]
for k, v in M.items():
    rd = list(csv.reader(open(v + "/confusion.csv"))); hdr = rd[0][1:]
    err = same = 0
    for r in rd[1:]:
        t = r[0]
        for p, n in zip(hdr, map(int, r[1:])):
            if p != t and n: err += n; same += n if fam(p) == fam(t) else 0
    print(k, "errors", err, "same family", same, f"{same/err*100:.0f}%")
for k in M: u = R[k]["test"]["unknown"]; print(k, "unknown far per class", u.get("far_per_class"))
n = dw + dl; p = 2 * sum(comb(n, i) for i in range(max(dw, dl), n + 1)) / 2 ** n
print(f"sign test distilled vs scratch over classes (ties dropped): {dw} better, {dl} worse, two-sided p = {p:.4f}")
