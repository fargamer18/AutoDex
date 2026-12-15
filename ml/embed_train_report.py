#!/usr/bin/env python3
"""Writes reports/embedding-training-63.md from artifacts/embed_train/ (history.json, meta.json, final.json). Measured
figures only; every figure says where it was measured."""
import json, pathlib

A = pathlib.Path("artifacts/embed_train"); H = json.loads((A / "history.json").read_text()); M = json.loads((A / "meta.json").read_text())
F = json.loads((A / "final.json").read_text()); T, C = F["test"], F["cost"]; pc = lambda v: "-" if v is None else f"{100 * v:.1f}%"
g = lambda d, k, m: pc(d.get(k, {}).get(m)) if k in d else "-"
L = ["# Issue #63: metric learning with 100 withheld cars (stage 500)", "",
     f"Single approved run (owner, 2026-12-15). Start: frozen baseline pilot-v1 (sha256 `{M['start_sha256'][:12]}…`, unchanged: "
     f"{F['baseline_unchanged']}). {len(M['classes'])} cars trained, {len(M['withheld'])} withheld (never trained; added as references only), "
     f"{M['train_photos']} training photos, {M['epochs']} epochs x {M['steps_per_epoch']} steps, batch {M['batch']}, {M['dim']}-d, {M['loss']}.",
     f"Epoch {F['epoch_chosen']} and scoring rule `{F['scoring_chosen_on_val']}` chosen on validation; threshold fixed on validation "
     "(10% of unknown val cars accepted). The test split was read once. PC (Ryzen 7 4800H + NVIDIA laptop GPU); no phone figures.", "",
     "## Test split (once)", "", "| Group | Queries | Top-1 | Top-5 | Turned away | Accepted and right |", "|---|---|---|---|---|---|"]
for k, name in (("seen", "trained cars"), ("withheld", "withheld cars (references only)"), ("hardneg", "look-alikes (references only)"), ("pilot", "pilot 24"), ("stage500", "stage-500 trained")):
    if k in T: L.append(f"| {name} | {T[k]['n']} | {pc(T[k]['top1'])} | {pc(T[k]['top5'])} | {pc(T[k]['turned_away'])} | {pc(T[k]['accepted_and_right'])} |")
u = T["unknown"]
L += ["", f"Unknown cars: {u['n']} queries, accepted {pc(u['accepted'])} (rejected {pc(1 - u['accepted'])}), AUROC {u['auroc']}, FPR at 95% known {pc(u['fpr95'])}.",
      "Supported-car rejection = the 'turned away' column (known cars below the threshold).", "",
      "## Cost (PC, not phone)", "", f"- Parameters {C['params_m']} M; FP16 weights {C['fp16_weights_mb']} MB; embedding {C['embed_ms_p50']} ms p50 ({C['where']}).",
      f"- RAM: {C['embed_process_peak_rss_mb']} MB peak resident for a PyTorch process that loads the model and embeds one photo; {C['same_process_after_imports_only_mb']} MB of it is the imports alone (PC). The production runtime (RTen) differs.",
      f"- Index: {T['references']} references = {C['index_vectors_mb_actual']} MB FP16 vectors; projected 6,000 cars x 20 = {C['index_vectors_mb_6000_cars_x_20']} MB.",
      f"- Rust index search: p50 {F['rust_index']['search_ms_p50']} ms, p95 {F['rust_index']['search_ms_p95']} ms per query (PC, 1 thread).", "",
      "## Validation: scoring rules (#65)", "", "| Rule | Seen acc.&right | Novel acc.&right | Unknown accepted |", "|---|---|---|---|"]
for n, v in F["val"].items(): L.append(f"| {n} | {pc(v['seen']['accepted_and_right'])} | {pc(v['novel']['accepted_and_right'])} | {pc(v['unknown']['accepted'])} |")
L += ["", "## Training history (validation every 5 epochs)", "", "| Epoch | Loss | Seconds | Key (val) |", "|---|---|---|---|"]
L += [f"| {h['epoch']} | {h['loss']} | {h['seconds']} | {h.get('key', '')} |" for h in H]
L += ["", "No further training run was started. Raw results: artifacts/embed_train/final.json (not in git)."]
pathlib.Path("reports/embedding-training-63.md").write_text("\n".join(L) + "\n"); print("wrote reports/embedding-training-63.md")
