#!/usr/bin/env python3
"""Catalogue import from Wikidata (CC0): approved by the owner on 2026-12-14 (5,000-6,000 vehicles, browse-only).

Two stages, so the network part runs once and the selection can be rerun and reviewed offline:

    python3 -I taxonomy/wikidata_import.py fetch    # network: SPARQL id list, then wbgetentities in batches of 50
    python3 -I taxonomy/wikidata_import.py build    # offline: writes taxonomy/catalogue/*.csv and a selection report

fetch keeps to 10 requests a minute (the project's Wikimedia limit), sends no contact details, and resumes from the cache in
data/catalogue/wikidata/ (not in git). build never invents a value: a field Wikidata does not have stays empty, every spec
links to the item it came from, and items without an English label or a make are skipped and counted.

Catalogue size and recognition are separate: nothing written here is recognisable. The 24 recognised vehicles stay in
taxonomy/vehicles.csv; an imported item that is one of them is not duplicated, its Wikidata id is recorded instead.
"""
import csv, json, math, re, sys, time, unicodedata, urllib.parse, urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / "data/catalogue/wikidata"
OUT = ROOT / "taxonomy/catalogue"
UA = "AutoDexCatalogueImport/0.1 (private catalogue tool; python-urllib)"
GAP = 6.0           # seconds between requests: 10 a minute
CAP = 6000          # catalogue target 5,000-6,000 imported vehicles
CAR_MODEL = "Q3231690"

# --- network -------------------------------------------------------------------------------------------------------------
_last = [0.0]
def get(url, params):
    wait = _last[0] + GAP - time.time()
    if wait > 0: time.sleep(wait)
    req = urllib.request.Request(url + "?" + urllib.parse.urlencode(params), headers={"User-Agent": UA, "Accept": "application/json"})
    for attempt in range(5):
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                _last[0] = time.time()
                return json.load(r)
        except urllib.error.HTTPError as e:
            _last[0] = time.time()
            if e.code not in (429, 500, 502, 503, 504): raise
            time.sleep(int(e.headers.get("Retry-After") or 60) * (attempt + 1))
        except (urllib.error.URLError, TimeoutError):
            _last[0] = time.time(); time.sleep(60 * (attempt + 1))
    raise SystemExit(f"giving up on {url}")

def compact(e):
    """Only what build needs: English label and aliases, sitelink count, and claim values (with year precision for times)."""
    claims = {}
    for p, cs in e.get("claims", {}).items():
        vals = []
        for c in cs:
            if c.get("rank") == "deprecated": continue
            v = c["mainsnak"].get("datavalue", {}).get("value")
            if isinstance(v, dict):
                if "id" in v: v = v["id"]
                elif "time" in v: v = {"t": v["time"], "p": v["precision"]}
                elif "amount" in v: v = {"a": v["amount"], "u": v.get("unit", "1").rsplit("/", 1)[-1]}
                else: continue
            if v is not None: vals.append(v)
        if vals: claims[p] = vals
    return {"id": e["id"], "label": e.get("labels", {}).get("en", {}).get("value"),
            "aliases": [a["value"] for a in e.get("aliases", {}).get("en", [])], "sitelinks": len(e.get("sitelinks", {})), "claims": claims}

def fetch_entities(ids, path, props):
    done = set()
    if path.exists():
        done = {json.loads(l)["id"] for l in path.open()}
    todo = [i for i in ids if i not in done]
    print(f"{path.name}: {len(done)} cached, {len(todo)} to fetch ({math.ceil(len(todo) / 50)} requests)", flush=True)
    with path.open("a") as f:
        for k in range(0, len(todo), 50):
            d = get("https://www.wikidata.org/w/api.php", {"action": "wbgetentities", "ids": "|".join(todo[k:k + 50]),
                    "props": props, "languages": "en", "format": "json"})
            for e in d.get("entities", {}).values():
                if "missing" in e: continue
                f.write(json.dumps(compact(e), ensure_ascii=False) + "\n")
            f.flush()
            if k // 50 % 20 == 0: print(f"  {k + 50} / {len(todo)}", flush=True)

def fetch():
    CACHE.mkdir(parents=True, exist_ok=True)
    idf = CACHE / "ids.json"
    if not idf.exists():
        d = get("https://query.wikidata.org/sparql", {"query": f"SELECT ?m WHERE {{ ?m wdt:P31 wd:{CAR_MODEL} . }}", "format": "json"})
        ids = sorted({b["m"]["value"].rsplit("/", 1)[-1] for b in d["results"]["bindings"]}, key=lambda q: int(q[1:]))
        idf.write_text(json.dumps({"fetched": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "ids": ids}))
    ids = json.loads(idf.read_text())["ids"]
    items = CACHE / "items.jsonl"
    fetch_entities(ids, items, "labels|aliases|claims|sitelinks")
    # Referenced entities: makes, series, body classes, countries, engines, plants. Labels and country only.
    have = set(ids); refs = set()
    for l in items.open():
        c = json.loads(l)["claims"]
        for p in ("P176", "P1716", "P179", "P279", "P495", "P516", "P1071", "P144"):
            refs.update(v for v in c.get(p, []) if isinstance(v, str))
    fetch_entities(sorted(refs - have, key=lambda q: int(q[1:])), CACHE / "refs.jsonl", "labels|claims")
    # Countries of makes (P17 of manufacturers and brands).
    r = [json.loads(l) for l in (CACHE / "refs.jsonl").open()]
    countries = {v for e in r for v in e["claims"].get("P17", []) + e["claims"].get("P495", []) if isinstance(v, str)}
    known = {e["id"] for e in r} | have
    fetch_entities(sorted(countries - known, key=lambda q: int(q[1:])), CACHE / "refs.jsonl", "labels")
    print("fetch complete", flush=True)

# --- build ---------------------------------------------------------------------------------------------------------------
EXCLUDE = re.compile(r"concept|prototype|racing|race car|formula|rally car|dragster|truck|lorry|\bbus\b|coach|motorcycle|"
                     r"scooter|tractor|tank|armou?red|military|quadricycle|go-kart|kit car|replica|land speed", re.I)
ALLOW = re.compile(r"pickup|pick-up", re.I)
BODY = [("pickup", r"pick-?up"), ("suv", r"sport utility|\bsuv\b|off-road vehicle|four-wheel drive"), ("crossover", r"crossover"),
        ("sedan", r"sedan|saloon"), ("hatchback", r"hatchback"), ("wagon", r"station wagon|estate car|shooting brake"),
        ("coupe", r"coup[eé]"), ("convertible", r"convertible|cabriolet|spider|spyder"), ("roadster", r"roadster"),
        ("mpv", r"minivan|multi-purpose|\bmpv\b|people carrier"), ("van", r"\bvan\b|microvan|light commercial"),
        ("sports", r"supercar|hypercar|sports car|grand tourer|muscle car|pony car")]
EXOTIC = re.compile(r"supercar|hypercar|sports car|grand tourer|muscle car|luxury|limousine", re.I)
# Priority markets (owner, 2026-12-14): GCC, India, Japan, Europe, America; Korea and China weighted lower but kept, since
# their cars are common on GCC and Indian roads.
REGION = {**{c: 1.0 for c in ("Japan", "India", "United States", "United States of America", "Germany", "France", "Italy",
          "United Kingdom", "Sweden", "Spain", "Czech Republic", "Romania", "Netherlands", "Austria", "Belgium", "Saudi Arabia",
          "United Arab Emirates", "Qatar", "Kuwait", "Oman", "Bahrain", "Croatia", "Monaco", "Switzerland", "Denmark",
          "Poland", "Portugal", "Finland", "Ireland", "Luxembourg", "Slovakia", "Hungary", "Greece", "Slovenia")},
          **{c: 0.6 for c in ("South Korea", "People's Republic of China", "China", "Australia", "Canada", "Mexico", "Brazil", "Turkey",
          "Malaysia", "Taiwan", "Iran", "Russia", "Argentina", "South Africa", "Thailand", "Indonesia")}}
SPECS = [("P2043", "Length"), ("P2049", "Width"), ("P2048", "Height"), ("P3039", "Wheelbase"), ("P2067", "Mass"),
         ("P2052", "Top speed"), ("P1092", "Units produced")]
UNIT = {"Q174789": "mm", "Q11573": "m", "Q174728": "cm", "Q218593": "in", "Q11570": "kg", "Q11573x": "", "Q180154": "km/h",
        "Q211256": "mph", "Q100995": "lb", "1": ""}

def slug(s):
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")

def norm(s): return re.sub(r"[^a-z0-9]", "", unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower())

def year(vals):
    ys = [int(v["t"][1:5]) for v in vals if isinstance(v, dict) and "t" in v and v.get("p", 0) >= 9 and v["t"][0] == "+"]
    ys = [y for y in ys if 1880 <= y <= 2030]
    return ys

def amount(v):
    a = v["a"].lstrip("+")
    try: x = float(a)
    except ValueError: return None
    u = UNIT.get(v["u"])
    if u is None: return None   # unknown unit: leave the spec out rather than guess
    s = f"{x:,.0f}" if x >= 100 else f"{x:g}"
    return f"{s} {u}".strip()

CORP = re.compile(r"\s*\((?:brand|automobile manufacturer|car brand|company|marque)\)$|"
                  r"\s+(?:Motor Company|Motor Corporation|Motor Co\.?,? Ltd\.?|Motors? Corporation|Automobiles|Automobile|Automotive|"
                  r"Aktiengesellschaft|AG|S\.p\.A\.|SpA|S\.A\.|GmbH|Ltd\.?|Limited|Inc\.?|Corporation|Company|Co\.)$", re.I)


def clean_make(name):
    """Brand-style make from a manufacturer label: "Ford Motor Company" -> "Ford". Applied until nothing changes."""
    prev = None
    while prev != name: prev, name = name, CORP.sub("", name).strip(" ,")
    return name or prev


GEN = re.compile(r"^(?:[IVX]{1,5}|Mk\.?\s?[IVX\d]{1,4}|[A-Z]{1,3}\d{1,4}[A-Z]?|\d{1,3}[A-Z]{1,2})$")


def strip_prefix(text, prefix):
    if prefix and norm(text[:len(prefix)]) == norm(prefix) and len(text) > len(prefix):
        return text[len(prefix):].strip(" -–")
    return text

def build():
    items = {e["id"]: e for e in map(json.loads, (CACHE / "items.jsonl").open())}
    refs = {e["id"]: e for e in map(json.loads, (CACHE / "refs.jsonl").open())}
    allent = {**refs, **items}
    lab = lambda q: (allent.get(q) or {}).get("label")
    stats = {"wikidata_car_models": len(items)}
    skip = lambda why: stats.__setitem__("skipped_" + why, stats.get("skipped_" + why, 0) + 1)

    def kinds(e):
        return [lab(q) or "" for q in e["claims"].get("P279", []) + e["claims"].get("P31", []) if q != CAR_MODEL]

    def excluded(e):
        k = kinds(e) + [e["label"] or ""]
        return any(EXCLUDE.search(x) and not ALLOW.search(x) for x in k)

    ok = {q: e for q, e in items.items() if e["label"]}
    stats["skipped_no_english_label"] = len(items) - len(ok)
    for q in [q for q, e in ok.items() if excluded(e)]: del ok[q]; skip("concept_racing_or_not_a_car")
    # Families that have generation items of their own are replaced by those generations.
    parent = {q: next((p for p in e["claims"].get("P179", []) + e["claims"].get("P361", []) if p in items), None) for q, e in ok.items()}
    families = {p for p in parent.values() if p}
    for q in [q for q in ok if q in families]: del ok[q]; skip("family_with_generation_items")

    pilot = list(csv.DictReader((ROOT / "taxonomy/vehicles.csv").open()))
    pilot_key = {(norm(p["make"]), norm(p["model"]), norm(p["generation"])): p["id"] for p in pilot}
    pilot_ids = {p["id"] for p in pilot}

    def country(q):
        e = allent.get(q) or {}
        c = (e.get("claims") or {})
        for p in ("P495", "P17"):
            for v in c.get(p, []):
                if isinstance(v, str) and lab(v): return lab(v)
        return None

    rows, specs, aliases, related, matched = [], [], [], [], {}
    for q, e in ok.items():
        c = e["claims"]
        mq = next((v for v in c.get("P1716", []) + c.get("P176", []) if isinstance(v, str) and lab(v)), None)
        if not mq: skip("no_make"); continue
        make = clean_make(lab(mq))
        fam = parent.get(q)
        label = e["label"]
        if fam and items[fam]["label"]:
            model = strip_prefix(items[fam]["label"], make)
            gen = strip_prefix(label, items[fam]["label"]).strip("() ")
            if norm(gen) == norm(label): gen = strip_prefix(strip_prefix(label, make), model).strip("() ")
        else:
            rest = strip_prefix(label, make)
            m = re.match(r"^(.*?)\s*\(([^)]+)\)$", rest)
            model, gen = (m.group(1), m.group(2)) if m else (rest, "")
        model = strip_prefix(model.strip(), make) or label
        if norm(model) == norm(make): model = label
        ys_from = year(c.get("P571", []) + c.get("P580", []) + c.get("P2754", []) + c.get("P729", []))
        ys_to = year(c.get("P576", []) + c.get("P582", []) + c.get("P2669", []) + c.get("P730", []))
        y0, y1 = (min(ys_from) if ys_from else None), (max(ys_to) if ys_to else None)
        if y0 and y1 and y1 < y0: y0 = y1 = None; skip("inconsistent_years_dropped")   # keep the car, drop contradictory years
        k = " | ".join(kinds(e))
        body = next((b for b, rx in BODY if re.search(rx, k, re.I)), "")
        origin = country(q) or country(mq) or next((country(v) for v in c.get("P176", []) if country(v)), None) or ""
        key = (norm(make), norm(model), norm(gen))
        if key in pilot_key:
            matched[pilot_key[key]] = (q, origin); skip("already_a_recognised_vehicle"); continue
        score = math.log1p(e["sitelinks"]) + 0.8 * REGION.get(origin, 0.2) + (0.6 if EXOTIC.search(k) else 0) + (0.2 if c.get("P373") else 0)
        rows.append({"q": q, "make": make, "model": model, "generation": gen, "year_from": y0, "year_to": y1, "body": body,
                     "origin": origin, "commons": (c.get("P373") or [""])[0], "score": score, "aliases": e["aliases"],
                     "specs": [(name, [amount(v) for v in c.get(p, []) if isinstance(v, dict) and "a" in v]) for p, name in SPECS]
                              + [("Engine", [lab(v) for v in c.get("P516", []) if isinstance(v, str) and lab(v)]),
                                 ("Assembly", [lab(v) for v in c.get("P1071", []) if isinstance(v, str) and lab(v)])],
                     "based_on": [v for v in c.get("P144", []) if isinstance(v, str)]})
    # "Mustang I", "Mustang III" without a family item: when two or more vehicles of one make share the model and differ only
    # by a trailing generation code (Roman numeral, Mk, letter+digits), the code becomes the generation.
    split = lambda r: (r["model"].rsplit(" ", 1) if not r["generation"] and " " in r["model"] and GEN.match(r["model"].rsplit(" ", 1)[1]) else None)
    groups = {}
    for r in rows:
        if (sp := split(r)): groups.setdefault((r["make"], sp[0]), []).append(r)
    for (mk, base), rs in groups.items():
        if len(rs) >= 2:
            for r in rs: r["model"], r["generation"] = base, r["model"].rsplit(" ", 1)[1]; stats["generation_split_from_model"] = stats.get("generation_split_from_model", 0) + 1
    # Recognised (pilot) cars: match by the full normalised name, or by the generation code alone within the make.
    full = lambda mk, mo, ge: norm(" ".join(dict.fromkeys(x for x in (mk, mo, ge) if x)))
    by_full = {full(p["make"], p["model"], p["generation"]): p["id"] for p in pilot}
    by_code = {(norm(p["make"]), norm(p["generation"])): p["id"] for p in pilot if p["generation"] and p["generation"] != p["model"]}
    kept = []
    for r in rows:
        pid = by_full.get(full(r["make"], r["model"], r["generation"])) or (by_code.get((norm(r["make"]), norm(r["model"]))) if not r["generation"] else None)
        if pid and pid not in matched: matched[pid] = (r["q"], r["origin"]); skip("already_a_recognised_vehicle"); continue
        kept.append(r)
    rows = kept
    # Duplicate (make, model, generation) from two Wikidata items: keep the better-linked one.
    rows.sort(key=lambda r: -r["score"])
    seen, uniq = set(), []
    for r in rows:
        k = (norm(r["make"]), norm(r["model"]), norm(r["generation"]))
        if k in seen: skip("duplicate_name"); continue
        seen.add(k); uniq.append(r)
    stats["eligible"] = len(uniq)
    chosen = uniq[:CAP]
    stats["selected"] = len(chosen)
    ids, by_q = set(pilot_ids), {}
    for r in chosen:
        s = slug(" ".join(x for x in (r["make"], r["model"], r["generation"]) if x))[:80].strip("-") or r["q"].lower()
        if s in ids: s = f"{s}-{r['q'].lower()}"
        ids.add(s); r["id"] = s; by_q[r["q"]] = s
    OUT.mkdir(parents=True, exist_ok=True)
    chosen.sort(key=lambda r: (r["make"].lower(), r["model"].lower(), r["year_from"] or 0, r["id"]))
    with (OUT / "vehicles.csv").open("w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["id", "make", "model", "generation", "year_from", "year_to", "body", "origin", "wikidata", "commons"])
        for r in chosen:
            w.writerow([r["id"], r["make"], r["model"], r["generation"], r["year_from"] or "", r["year_to"] or "", r["body"], r["origin"], r["q"], r["commons"]])
    with (OUT / "specs.csv").open("w", newline="") as f:
        w = csv.writer(f, lineterminator="\n"); w.writerow(["vehicle_id", "key", "value", "source"]); n = 0
        for r in chosen:
            for name, vals in r["specs"]:
                vals = list(dict.fromkeys(v for v in vals if v))
                # Source left empty: it is always the vehicle's own Wikidata page, which the server fills in from
                # vehicles.csv (writing the URL on every row made the file 1.3 MB, over the repository's 1 MB limit).
                if vals: w.writerow([r["id"], name, "; ".join(vals[:4]), ""]); n += 1
        stats["spec_values"] = n
    with (OUT / "aliases.csv").open("w", newline="") as f:
        w = csv.writer(f, lineterminator="\n"); w.writerow(["vehicle_id", "alias"])
        for r in chosen:
            for a in dict.fromkeys(r["aliases"]):
                if 2 <= len(a) <= 60: w.writerow([r["id"], a])
    with (OUT / "related.csv").open("w", newline="") as f:
        w = csv.writer(f, lineterminator="\n"); w.writerow(["vehicle_id", "related_id", "relation"])
        for r in chosen:
            for b in r["based_on"]:
                if b in by_q: w.writerow([r["id"], by_q[b], "based_on"])
    with (OUT / "pilot_wikidata.csv").open("w", newline="") as f:
        w = csv.writer(f, lineterminator="\n"); w.writerow(["vehicle_id", "wikidata", "origin"])
        for p in sorted(matched): w.writerow([p, *matched[p]])
    origins = {}
    for r in chosen: origins[r["origin"] or "(none)"] = origins.get(r["origin"] or "(none)", 0) + 1
    stats.update({"with_years": sum(1 for r in chosen if r["year_from"]), "with_body": sum(1 for r in chosen if r["body"]),
                  "makes": len({r["make"] for r in chosen}), "pilot_matched": len(matched), "pilot_unmatched": sorted(pilot_ids - set(matched)),
                  "origin_top": dict(sorted(origins.items(), key=lambda x: -x[1])[:25]),
                  "cut_lowest_score": round(chosen[-1]["score"], 3) if chosen else None,
                  "source_ids_fetched": json.loads((CACHE / "ids.json").read_text())["fetched"]})
    (OUT / "import-report.json").write_text(json.dumps(stats, indent=1, ensure_ascii=False) + "\n")
    print(json.dumps(stats, indent=1, ensure_ascii=False))

if __name__ == "__main__":
    {"fetch": fetch, "build": build}[sys.argv[1] if len(sys.argv) > 1 else ""]()
