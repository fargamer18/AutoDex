"""Regenerate specs.csv from English Wikipedia infoboxes. Every row cites the exact article revision it was read from.

Usage: python taxonomy/build_specs.py [--cache FILE]   (one API request; review the diff before committing)
Values are copied, and inches and pounds converted, never estimated. A field missing from the infobox stays missing.
"""
import argparse, csv, json, pathlib, re, urllib.parse, urllib.request

LC, P = "Toyota Land Cruiser", "Porsche 911 (%s)"
# vehicle id -> (article, infobox names). With several infoboxes each value is prefixed by its infobox's name.
SRC = {
    "toyota-land-cruiser-j70": ("Toyota Land Cruiser (J70)", None), "toyota-land-cruiser-j80": (LC, ["J80"]), "toyota-land-cruiser-j100": (LC, ["J100"]),
    "toyota-land-cruiser-j200": (LC, ["J200"]), "toyota-land-cruiser-j300": (LC, ["J300"]), "nissan-patrol-y60": ("Nissan Patrol", ["Fourth generation"]),
    "nissan-patrol-y61": ("Nissan Patrol", ["Fifth generation"]), "nissan-patrol-y62": ("Nissan Patrol", ["Sixth generation"]),
    "toyota-camry-xv40": ("Toyota Camry (XV40)", None), "toyota-camry-xv50": ("Toyota Camry (XV50)", None), "toyota-camry-xv70": ("Toyota Camry (XV70)", None),
    "ford-mustang-i": ("Ford Mustang (first generation)", ["Mustang 1964½–1966", "Mustang 1967–1968", "Mustang 1969–1970", "Mustang 1971–1973"]),
    "ford-mustang-v": ("Ford Mustang (fifth generation)", ["2005–2009 Mustang (S197)", "2010–2014 Mustang (S197 II)"]), "ford-mustang-vi": ("Ford Mustang (sixth generation)", None),
    "bmw-3-series-e30": ("BMW 3 Series (E30)", None), "bmw-3-series-e46": ("BMW 3 Series (E46)", None), "bmw-3-series-g20": ("BMW 3 Series (G20)", None),
    "porsche-911-964": (P % "964", None), "porsche-911-993": (P % "993", None), "porsche-911-991": (P % "991", None), "porsche-911-992": (P % "992", None),
    "mercedes-g-class-w463": ("Mercedes-Benz G-Class", ["W463"]), "lamborghini-aventador": ("Lamborghini Aventador", None), "ferrari-458": ("Ferrari 458", None)}
# The J70 article and the Land Cruiser article give different lengths and heights, so neither is published.
SKIP = {("toyota-land-cruiser-j70", "length"), ("toyota-land-cruiser-j70", "height")}
KEYS = {"production": "Production", "wheelbase": "Wheelbase", "length": "Length", "width": "Width", "height": "Height", "weight": "Weight"}


def split(b):
    """Top-level '|' fields of a template body."""
    out, depth, cur, i = [], 0, "", 0
    while i < len(b):
        two = b[i:i + 2]
        if two in ("{{", "[["): depth += 1; cur += two; i += 2
        elif two in ("}}", "]]"): depth -= 1; cur += two; i += 2
        elif b[i] == "|" and not depth: out.append(cur); cur = ""; i += 1
        else: cur += b[i]; i += 1
    return out + [cur]


def infoboxes(t):
    t = re.sub(r"<ref[^>]*/>|<ref.*?</ref>|<!--.*?-->", "", t, flags=re.S)
    for m in re.finditer(r"\{\{\s*Infobox (?:automobile|car)", t, re.I):
        depth, i = 0, m.start()
        while True:
            two = t[i:i + 2]; i += 2 if two in ("{{", "}}") else 1; depth += (two == "{{") - (two == "}}")
            if not depth: break
        yield {k.strip().lower(): re.sub(r"\s+", " ", v).strip() for k, v in (x.split("=", 1) for x in split(t[m.start() + 2:i - 2]) if "=" in x)}


def convert(m):
    """{{convert|4890|mm|in|1}} -> '4890 mm'; inches and pounds become mm and kg."""
    nums, unit = [], None
    for a in (x.strip() for x in m.group(1).split("|")):
        if unit is None and re.fullmatch(r"[\d,.]+(\s*[-–]\s*[\d,.]+)?", a): nums += [float(x.replace(",", "")) for x in re.split(r"[-–]", a)]
        elif unit is None and re.fullmatch(r"[a-z]+", a): unit = a
    k, u = {"mm": (1, "mm"), "in": (25.4, "mm"), "kg": (1, "kg"), "lb": (.45359237, "kg"), "lbs": (.45359237, "kg")}[unit]
    return "–".join(f"{n * k:.0f}" for n in nums) + " " + u


def plain(v):
    v = re.sub(r"\{\{(?:convert|cvt)\|([^{}]*)\}\}", convert, v, flags=re.I); v = re.sub(r"\{\{abbr\|([^{}|]*)\|[^{}]*\}\}", r"\1", v)
    m = re.fullmatch(r"(.*?)\{\{(?:unbulleted list|ubl|plainlist)\s*\|(.*)\}\}(.*)", v, re.S | re.I)
    if m: v = m[1] + "; ".join(x.strip() for x in split(m[2]) if x.strip()) + m[3]
    v = re.sub(r"<br ?/?>", "; ", v).replace("&ndash;", "–").replace("'''", ""); v = re.sub(r"\[\[(?:[^\]|]*\|)?([^\]]*)\]\]", r"\1", v)
    return re.sub(r":;", ":", re.sub(r"\s+;", ";", re.sub(r"\s+", " ", re.sub(r"(?<!\d\d), ", "/", v)))).replace(",", "").strip(" ;")  # the server's CSV has no quoting


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--cache"); a = ap.parse_args()
    if a.cache: d = json.load(open(a.cache))
    else:
        q = dict(action="query", format="json", formatversion=2, prop="revisions", rvprop="ids|content", rvslots="main", maxlag=5, titles="|".join(sorted({s for s, _ in SRC.values()})))
        d = json.load(urllib.request.urlopen(urllib.request.Request("https://en.wikipedia.org/w/api.php?" + urllib.parse.urlencode(q), headers={"User-Agent": "car-spec-reader/0.1 (python-urllib)"}), timeout=60))
    pages = {p["title"]: p["revisions"][0] for p in d["query"]["pages"]}; rows = []
    for vid, (title, names) in SRC.items():
        rev = pages[title]; bx = list(infoboxes(rev["slots"]["main"]["content"])); bx = bx[:1] if names is None else [b for n in names for b in bx if b.get("name") == n][:len(names)]
        assert len(bx) == len(names or [1]), vid
        for k, label in KEYS.items():
            vals = [(b.get("name", ""), plain(b.get(k) or b.get("curb_weight", "") if k == "weight" else b.get(k, ""))) for b in bx]; vals = [(n, v) for n, v in vals if v]
            if not vals or (vid, k) in SKIP: continue
            same = len({v for _, v in vals}) == 1 and len(vals) == len(bx)
            v = vals[0][1] if same else "; ".join(f"{re.sub(r'^Mustang | Mustang', '', n)}: {v}" for n, v in vals)
            assert not re.search(r"[{}|\[\],]", v), (vid, k, v); rows.append([vid, label, v, f"https://en.wikipedia.org/w/index.php?oldid={rev['revid']}"])
    with (pathlib.Path(__file__).parent / "specs.csv").open("w", newline="") as fh:
        w = csv.writer(fh, lineterminator="\n"); w.writerow(["vehicle_id", "key", "value", "source"]); w.writerows(rows)
    print(len(rows), "specs for", len({r[0] for r in rows}), "vehicles")


if __name__ == "__main__": main()
