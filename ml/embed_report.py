"""Tables for reports/embedding-recognition.md, from the saved results of ml/embed_poc.py (artifacts/embed_poc/). Reads JSON
only; computes nothing new.   python3 ml/embed_report.py  -> artifacts/embed_poc/tables.md"""
import json, pathlib, statistics as st

D = pathlib.Path("artifacts/embed_poc"); E = D / "eval"
pc = lambda x: f"{100 * x:.1f}"


def row(name, e):
    s, n, u = e["seen"], e["novel"], e["unknown"]
    return (f"| {name} | {pc(s['top1'])} | {pc(s['make'])} / {pc(s['model'])} | {pc(n['top1'])} | {pc(n['make'])} / {pc(n['model'])} | "
            f"{pc(s['accepted_and_right'])} | {pc(n['accepted_and_right'])} | {u['auroc']:.3f} | {pc(u['fpr95'])} | "
            f"{pc(e['similar_pairs']['novel_named_as_partner'])} | {e['rust']['vector_bytes'] // e['rust']['references']} |")


HEAD = ("| Configuration | Seen top-1 | Seen make / model | Novel top-1 | Novel make / model | Seen accepted+right | Novel accepted+right | "
        "Unknown AUROC | FPR95 | Novel named as its look-alike | Bytes / ref |\n|---|---|---|---|---|---|---|---|---|---|---|")


def main():
    ev = {json.loads(p.read_text())["config"]: json.loads(p.read_text()) for p in sorted(E.glob("*.json")) if not p.name.startswith(("counts_", "final", "scale_", "k1_"))}
    key = lambda e: (e["seen"]["accepted_and_right"] + e["novel"]["accepted_and_right"]) / 2
    out = ["## Validation, every configuration (sorted by the selection score)\n", HEAD]
    out += [row(n, ev[n]) for n in sorted(ev, key=lambda n: -key(ev[n]))]
    any_ = next(iter(ev.values()))
    out.append(f"\nQueries: seen {any_['seen']['n']}, novel {any_['novel']['n']}, unknown {any_['unknown']['n']}; "
               f"{any_['queries_dropped_near_duplicate']} dropped as near-duplicates of a reference; references {any_['references']}.\n")
    for p in sorted(E.glob("counts_*.json")):
        c = json.loads(p.read_text()); out += [f"\n## References per car: {p.stem[7:]} (validation, mean of 3 draws; min-max)\n",
                                             "| Refs / car | Seen top-1 | Novel top-1 | Novel make | Unknown AUROC | Seen accepted+right |\n|---|---|---|---|---|---|"]
        for n, runs in c.items():
            f = lambda g: [r[g[0]][g[1]] for r in runs]
            m = lambda v: f"{pc(st.mean(v))} ({pc(min(v))}-{pc(max(v))})"
            out.append(f"| {n} | {m(f(('seen', 'top1')))} | {m(f(('novel', 'top1')))} | {m(f(('novel', 'make')))} | "
                       f"{st.mean(f(('unknown', 'auroc'))):.3f} | {m(f(('seen', 'accepted_and_right')))} |")
    out += ["\n## Scoring rule: mean of 5 nearest (default) against the single nearest photo (validation)\n",
            "| Configuration | k | Seen top-1 | Pilot top-1 | Other top-1 | Novel top-1 | Unknown AUROC |\n|---|---|---|---|---|---|---|"]
    for p in sorted(E.glob("k1_*.json")):
        for e in (ev[p.stem[3:]], json.loads(p.read_text())):
            out.append(f"| {p.stem[3:]} | {e.get('k', 5)} | {pc(e['seen']['top1'])} | {pc(e['pilot']['top1'])} | {pc(e['other']['top1'])} | {pc(e['novel']['top1'])} | {e['unknown']['auroc']:.3f} |")
    for p in sorted(E.glob("scale_*.json")):
        c = json.loads(p.read_text()); out += [f"\n## Gallery size: {p.stem[6:]} (validation; 50 = pilot + 26 random cars, 3 draws)\n",
                                             "| Cars in gallery | Recognised-car top-1 | Make | Model | Unknown AUROC | Accepted+right |\n|---|---|---|---|---|---|"]
        for n, runs in c.items():
            g = lambda e: {k: (e["seen"]["n"] * e["seen"][k] + (e["novel"]["n"] * e["novel"][k] if "novel" in e else 0)) / (e["seen"]["n"] + e.get("novel", {"n": 0})["n"]) for k in ("top1", "make", "model", "accepted_and_right")}
            v = [g(e) for e in runs]; m = lambda k: pc(st.mean(x[k] for x in v))
            out.append(f"| {n} | {m('top1')} | {m('make')} | {m('model')} | {st.mean(e['unknown']['auroc'] for e in runs):.3f} | {m('accepted_and_right')} |")
    if (E / "final.json").exists():
        out += ["\n## Test split, read once (thresholds from validation)\n", HEAD]
        out += [row(n, e) for n, e in json.loads((E / "final.json").read_text()).items()]
    if (D / "cost.json").exists():
        c = json.loads((D / "cost.json").read_text()); out += [f"\n## Cost ({c['note']})\n", "| Backbone | Parameters (M) | ms p50 |\n|---|---|---|"]
        out += [f"| {k} | {v['params_m']} | {v['ms_p50']} |" for k, v in c.items() if isinstance(v, dict) and "params_m" in v]
        out += ["\n| Index at 6,000 vehicles | Vectors (MB) | Search p50 (ms) | p95 |\n|---|---|---|---|"]
        out += [f"| {k} | {v['mb']} | {v['search_ms_p50']:.2f} | {v['search_ms_p95']:.2f} |" for k, v in c["index_6000"].items()]
    (D / "tables.md").write_text("\n".join(out) + "\n"); print(f"wrote {D / 'tables.md'}")


if __name__ == "__main__":
    main()
