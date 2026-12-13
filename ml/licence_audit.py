"""Fail unless every photo in use has an allowed licence and the details that licence makes us give. Prints a summary.

Covers the Commons sets (from collect.db) and, with --plates DIR, the Open Images photos behind the plate detector.
"""
import argparse, collections, csv, pathlib, re, sqlite3, sys
from collect_commons import LICENCE_OK

FREE = re.compile(r"^(cc0|pd|public domain|no restrictions)", re.I)  # no attribution duty


def problems(r):
    """What is missing for one photo: a list of strings."""
    out = [] if LICENCE_OK.match(r["licence"] or "") else [f"licence {r['licence']!r} is not allowed"]
    if FREE.match(r["licence"] or ""): return out
    if not (r["author"] or r["attribution"] or r["uploader"]): out.append("no author")
    if not (r["licence_url"] or "").startswith("http") and not re.match(r"attribution", r["licence"], re.I): out.append("no licence link")
    if not (r["page"] or "").startswith("https://commons.wikimedia.org/"): out.append("no source page")
    return out


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("sets", nargs="+"); ap.add_argument("--plates"); a = ap.parse_args(); bad = 0
    for s in a.sets:
        c = sqlite3.connect(f"data/{s}/collect.db"); c.row_factory = sqlite3.Row; n = collections.Counter(); files = {str(p.relative_to(f"data/{s}/img")) for p in pathlib.Path(f"data/{s}/img").glob("*/*.jpg")}
        for r in c.execute("SELECT p.*, f.sha256 FROM photos p JOIN files f USING (class, pageid) WHERE f.status = 'ok'"):
            files.discard(f"{r['class']}/{r['pageid']}.jpg"); n[re.sub(r"[ -]?\d.*", "", r["licence"])] += 1
            if p := problems(r): bad += 1; print(f"  {s}/{r['class']}/{r['pageid']}: {'; '.join(p)}")
        print(f"{s}: {sum(n.values())} photos, {dict(n)}, {len(files)} files without a record"); bad += len(files)
        if files: print("  ", sorted(files)[:5])
    if a.plates:
        for s in ("train", "validation", "test"):
            have = {p.stem for p in pathlib.Path(a.plates, "img", s).glob("*.jpg")}; rows = {r["ImageID"]: r for r in csv.DictReader(pathlib.Path(a.plates, f"{s}-rights.csv").open())}
            miss = [i for i in have if i not in rows or not rows[i]["License"].startswith("https://creativecommons.org/licenses/by/") or not (rows[i]["Author"] or rows[i]["OriginalLandingURL"])]
            print(f"Open Images {s}: {len(have)} photos, {dict(collections.Counter(rows[i]['License'] for i in have if i in rows))}, {len(miss)} with missing details"); bad += len(miss)
    print("OK" if not bad else f"{bad} PROBLEMS"); return bad > 0


if __name__ == "__main__": sys.exit(main())
