"""Collect openly licensed, generation-labelled car photos from Wikimedia Commons (stdlib only).

  run         everything below in order; safe to kill and rerun at any point
  meta        walk each class category, storing licence-filtered candidates
  licences    fetch licence URL, credit line and attribution requirement for the selected photos
  download    fetch 500 px thumbnails -> data/<set>/img/<class>/<pageid>.jpg
  status      is a collector running, stalled or stopped, and how far has it got (exit 0 running/complete, 3 stalled, 4 incomplete)
  attribution write data/<set>/ATTRIBUTION.csv

State lives in data/<set>/collect.db: every API page and every file is committed as it finishes, so a restart
repeats at most one request. A kernel file lock (not a process-name search) proves whether a collector is alive.
heartbeat.json is rewritten at least every 5 s while alive, also while waiting; `progress` in it only moves on real work.

Every wait is bounded: 30 s socket timeout, 120 s per request, MAX_TRIES per URL and run, MAX_ATTEMPTS per file over
all runs, and BREAKER consecutive failures end the run with exit code 75 (try again later).
A Retry-After longer than MAX_WAIT also ends the run; it is never shortened.

GPS coordinates returned by the API are deliberately never stored.
"""
import argparse, collections, csv, datetime, email.utils, fcntl, gzip, hashlib, html, json, os, pathlib, random, re, sqlite3, sys, time
import urllib.error, urllib.parse, urllib.request

API = "https://commons.wikimedia.org/w/api.php"
# Wikimedia's User-Agent policy asks bots for a contact: an email address or URL (Access policy). It comes from COLLECTOR_CONTACT
# or the git-ignored file ops/collector-contact, written by ops/set-contact.sh; use a dedicated address, never a personal one.
# Without it we keep to the limit for unidentified clients, 10 API requests a minute. With it, a compliant client may make 200;
# we start at 60 and speed up to at most 120 while the server never throttles. Media: one connection, standard thumbnail
# sizes, about one file a second, far below 25 Mbps. Checked 2026-12-12:
#   https://foundation.wikimedia.org/wiki/Policy:Wikimedia_Foundation_User-Agent_Policy  https://www.mediawiki.org/wiki/Wikimedia_APIs/Access_policy
#   https://www.mediawiki.org/wiki/Wikimedia_APIs/Rate_limits   https://wikitech.wikimedia.org/wiki/Robot_policy


def contact():
    v = os.environ.get("COLLECTOR_CONTACT")
    f = pathlib.Path(__file__).resolve().parents[1] / "ops/collector-contact"
    if v is None and f.exists(): v = f.read_text().strip()
    if v and not re.fullmatch(r"[^@\s()<>;]+@[^@\s()<>;]+\.[a-z]{2,}|https://[^\s()<>;]+", v, re.I): raise SystemExit("collector contact must be an email address or an https URL")
    return v or None


_contact = contact()
UA = "CarPhotoDatasetBot/0.3" + (f" ({_contact})" if _contact else " (open-licence car photo dataset; slow single-connection crawl)")
API_INTERVAL = 1.0 if _contact else 6.5  # seconds between API requests: 60 or about 9 a minute
API_FASTEST = 0.5 if _contact else 6.5  # 120 a minute, the most we ever try
SPEEDUP_AFTER = 300  # API successes in a row, without throttling, before the pace may rise by 10%
MEDIA_INTERVAL = 1.0
SOCKET_TIMEOUT, REQUEST_DEADLINE, MAX_BODY = 30, 120, 32 << 20
MAX_TRIES, MAX_ATTEMPTS, BREAKER, MAX_WAIT, MAX_INTERVAL = 5, 3, 8, 900, 10.0
STALL = 1200  # seconds without progress before `status` calls a live collector stalled; must exceed MAX_WAIT
TEMPFAIL = 75
# Licences permitting commercial use and derivatives. NC/ND/GFDL-only are rejected.
LICENCE_OK = re.compile(r"^(cc0|pd|public domain|cc[- ]by([- ]sa)?[- ]\d|cc[- ]by([- ]sa)?$|no restrictions|attribution$)", re.I)
# Things that are in a car category but are not an exterior photo of that car.
# Word-bounded: an unbounded "toy" once rejected every Toyota (see tests/test_collect.py).
EXCLUDE = re.compile(
    r"\b(interiors?|dashboards?|engines?|engine bay|logos?|badges?|emblems?|(scale )?model cars?|"
    r"scale models?|toys?|rims?|(alloy )?wheels|steering wheels?|car seats?|instrument(s| panels?| clusters?)|"
    r"gearbox(es)?|chassis|cutaways?|drawings?|diagrams?|brochures?|advert\w*|in competition|racing|"
    r"race cars?|rally\w*|motorsports?|24 hours|pace cars?|safety cars?|crash\w*|wreck\w*|burn(t|ed|ing)|"
    r"clones?|replicas?|concepts?|details?|head ?l(ights?|amps?)|tail ?l(ights?|amps?)|grilles?|videos?|"
    r"trunks?|cockpits?|innenraum|motorraum|unidentified|limousines?|ambulances?|fire engines|hearses?|"
    r"military service|armou?red|kit cars?|lego)\b", re.I)


class GiveUp(Exception): """This URL failed; others may work."""
class Stop(Exception): """The server wants us gone for now, or nothing works. End the run; state is saved."""


def retry_after(v, now=None):
    """Seconds from a Retry-After header: either delta-seconds or an HTTP date."""
    if not v: return 0
    v = v.strip()
    if v.isdigit(): return int(v)
    try: return max(0, int(email.utils.parsedate_to_datetime(v).timestamp() - (now or time.time())) + 1)
    except (ValueError, TypeError): return 0


class Run:
    """The lock, the heartbeat, the pacing and the HTTP client of one collector process."""
    def __init__(s, root, floor):
        s.root, s.floor, s.interval, s.last, s.fails, s.streak, s.fastest = root, floor, floor, 0.0, 0, 0, floor
        s.state = {"pid": os.getpid(), "started": time.time(), "progress": time.time(), "doing": "starting", "requests": 0, "throttled": 0}
        s.log = (root / "collect.log").open("a", buffering=1); s.beat_at = s.line_at = 0.0

    def say(s, msg):
        line = f"{datetime.datetime.now():%F %T} {msg}"; s.log.write(line + "\n"); print(line, flush=True)

    def beat(s, force=False, **kv):
        s.state |= kv; t = time.time()
        if force or t - s.beat_at >= 5:
            s.beat_at = t; s.state["beat"] = t
            tmp = s.root / "heartbeat.tmp"; tmp.write_text(json.dumps(s.state)); tmp.rename(s.root / "heartbeat.json")
        if t - s.line_at >= 60:
            s.line_at = t
            s.say(f"heartbeat: {s.state['doing']}; {s.state['requests']} requests, {s.state['throttled']} throttled, last progress {t - s.state['progress']:.0f}s ago")

    def progress(s, doing): s.beat(doing=doing, progress=time.time())

    def wait(s, secs):
        end = time.monotonic() + secs
        while (left := end - time.monotonic()) > 0:
            s.beat(); time.sleep(min(left, 5))

    def once(s, url):
        end = time.monotonic() + REQUEST_DEADLINE; parts, n = [], 0
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Encoding": "gzip"}), timeout=SOCKET_TIMEOUT) as r:
            while b := r.read1(1 << 16):  # a drip-feeding server cannot hold us past the deadline
                parts.append(b); n += len(b); s.beat()
                if time.monotonic() > end: raise TimeoutError("request deadline")
                if n > MAX_BODY: raise GiveUp("body too large")
            if (want := r.headers.get("Content-Length")) and int(want) != n: raise ConnectionError("truncated body")
        b = b"".join(parts)
        return gzip.decompress(b) if b[:2] == b"\x1f\x8b" else b

    def get(s, url):
        why = ""
        for i in range(MAX_TRIES):
            s.wait(max(0, s.last + s.interval - time.monotonic())); s.last = time.monotonic(); s.state["requests"] += 1
            try:
                b = s.once(url); s.interval = max(s.floor, s.interval * 0.98); s.fails = 0; s.streak += 1
                if s.streak >= SPEEDUP_AFTER and s.floor > s.fastest: s.floor = max(s.fastest, s.floor * 0.9); s.streak = 0
                return b
            except urllib.error.HTTPError as e:
                why = f"HTTP {e.code}"
                if e.code in (400, 401, 403, 404, 410): raise GiveUp(why) from None
                asked = retry_after(e.headers.get("Retry-After"))
                if e.code in (429, 503):  # back off, and do not speed up again on this run
                    s.state["throttled"] += 1; s.streak = 0; s.fastest = s.floor = min(s.floor * 1.5, 6.5); s.interval = min(max(s.interval * 1.25, s.floor), MAX_INTERVAL)
                if asked > MAX_WAIT: raise Stop(f"server asked for a {asked}s pause") from None
                delay = max(asked, min(2 * 2 ** i, 120))
            except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as e:
                why = f"{type(e).__name__}: {e}"; delay = 5 * 2 ** i
            s.fails += 1; s.say(f"{why}: waiting {delay}s, interval {s.interval:.1f}s, try {i + 1}/{MAX_TRIES}")
            if s.fails >= BREAKER: raise Stop(f"{s.fails} failures in a row, last {why}")
            s.wait(delay)
        raise GiveUp(why)

    def api(s, cont=None, **p):
        """Yield (page, next continuation) of a query, so the caller can checkpoint between pages."""
        p |= {"action": "query", "format": "json", "formatversion": "2", "maxlag": "5"}; cont, lag = cont or {}, 0
        while True:
            d = json.loads(s.get(API + "?" + urllib.parse.urlencode(p | cont)))
            if d.get("error", {}).get("code") == "maxlag":
                lag += 1
                if lag > 20: raise Stop("replication lag does not clear")
                s.wait(5 * lag); continue
            if "error" in d: raise GiveUp(str(d["error"])[:200])
            cont = d.get("continue"); yield d, cont
            if not cont: return


def lock(root):
    """Exclusive for the life of the process; the kernel drops it however we die."""
    f = (root / "collect.lock").open("a+")
    try: fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        f.close(); return None
    f.seek(0); f.truncate(); f.write(str(os.getpid())); f.flush()
    return f


SCHEMA = """
CREATE TABLE IF NOT EXISTS classes (class TEXT PRIMARY KEY, done INTEGER NOT NULL DEFAULT 0, rejected TEXT NOT NULL DEFAULT '{}');
CREATE TABLE IF NOT EXISTS queue (id INTEGER PRIMARY KEY, class TEXT NOT NULL, category TEXT NOT NULL, level INTEGER NOT NULL,
  cont TEXT, done INTEGER NOT NULL DEFAULT 0, UNIQUE (class, category));
CREATE TABLE IF NOT EXISTS photos (id INTEGER PRIMARY KEY, pageid INTEGER NOT NULL, class TEXT NOT NULL, title TEXT NOT NULL, source_cat TEXT,
  uploader TEXT, author TEXT, day TEXT, licence TEXT NOT NULL, licence_url TEXT, credit TEXT, attribution TEXT, attribution_required TEXT,
  sha1 TEXT NOT NULL, thumb TEXT NOT NULL, page TEXT NOT NULL, UNIQUE (class, pageid));
CREATE TABLE IF NOT EXISTS files (pageid INTEGER NOT NULL, class TEXT NOT NULL, status TEXT NOT NULL, attempts INTEGER NOT NULL,
  error TEXT, sha256 TEXT, bytes INTEGER, fetched_at INTEGER, PRIMARY KEY (class, pageid));
"""
COLS = "pageid class title source_cat uploader author day licence licence_url credit attribution attribution_required sha1 thumb page".split()


def opendb(root):
    c = sqlite3.connect(root / "collect.db", isolation_level=None, timeout=30); c.row_factory = sqlite3.Row
    c.executescript("PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL;" + SCHEMA)
    old = root / "meta.jsonl"  # written by the first collector, which checkpointed whole classes only
    if old.exists() and not c.execute("SELECT 1 FROM photos").fetchone():
        c.execute("BEGIN")
        for r in map(json.loads, old.open()):
            add(c, r); c.execute("INSERT OR IGNORE INTO classes (class, done) VALUES (?, 1)", [r["class"]])
        c.execute("COMMIT")
    return c


def add(c, r):
    c.execute(f"INSERT OR IGNORE INTO photos ({','.join(COLS)}) VALUES ({','.join('?' * len(COLS))})", [r.get(k) for k in COLS])


def strip(s): return html.unescape(re.sub(r"<[^>]+>", "", s or "")).strip()[:300]
def ext(ii): return {k: str(v.get("value", "")) for k, v in ii.get("extmetadata", {}).items()}


RIGHTS = "LicenseShortName|LicenseUrl|Artist|Credit|Attribution|AttributionRequired"


def rights(em):
    return {"licence_url": em.get("LicenseUrl", ""), "credit": strip(em.get("Credit")), "attribution": strip(em.get("Attribution")),
            "attribution_required": em.get("AttributionRequired", "")}


def candidate(p, cls, cat):
    """(row, None) or (None, reason) for one file page."""
    ii = (p.get("imageinfo") or [None])[0]
    if not ii: return None, "noinfo"
    em = ext(ii); lic = strip(em.get("LicenseShortName"))
    if ii["mime"] != "image/jpeg": return None, "mime"
    if min(ii["width"], ii["height"]) < 300: return None, "size"
    if not LICENCE_OK.match(lic): return None, "licence"
    if EXCLUDE.search(p["title"]) or EXCLUDE.search(em.get("Categories", "")): return None, "content"
    day = re.search(r"\d{4}-\d{2}-\d{2}", em.get("DateTimeOriginal") or em.get("DateTime") or "")
    return {"pageid": p["pageid"], "class": cls, "title": p["title"], "source_cat": cat, "uploader": ii.get("user", ""),
            "author": strip(em.get("Artist")), "day": day.group() if day else "", "licence": lic, "sha1": ii["sha1"],
            "thumb": ii["thumburl"], "page": ii["descriptionurl"]} | rights(em), None


def cmd_meta(a, run, c):
    for cls in csv.DictReader(open(a.classes)):
        k = cls["id"]
        c.execute("INSERT OR IGNORE INTO classes (class) VALUES (?)", [k])
        st = c.execute("SELECT * FROM classes WHERE class = ?", [k]).fetchone()
        if st["done"]: continue
        c.execute("INSERT OR IGNORE INTO queue (class, category, level) VALUES (?, ?, 0)", [k, cls["category"]])
        rej = collections.Counter(json.loads(st["rejected"])); kept = lambda: c.execute("SELECT COUNT(*) FROM photos WHERE class = ?", [k]).fetchone()[0]
        while kept() < a.candidates and (q := c.execute("SELECT * FROM queue WHERE class = ? AND NOT done ORDER BY id LIMIT 1", [k]).fetchone()):
            for d, cont in run.api(json.loads(q["cont"] or "null"), generator="categorymembers", gcmtitle="Category:" + q["category"],
                                   gcmtype="file|subcat", gcmlimit="50", prop="imageinfo", iiprop="url|size|mime|extmetadata|user|sha1",
                                   iiurlwidth="500", iiextmetadatafilter=RIGHTS + "|DateTimeOriginal|DateTime|Categories"):
                c.execute("BEGIN")
                for p in d.get("query", {}).get("pages", []):
                    if p["ns"] == 14:
                        t = p["title"].split(":", 1)[1]
                        if q["level"] < a.depth and not EXCLUDE.search(t):
                            c.execute("INSERT OR IGNORE INTO queue (class, category, level) VALUES (?, ?, ?)", [k, t, q["level"] + 1])
                        continue
                    r, why = candidate(p, k, q["category"])
                    if r: add(c, r)
                    else: rej[why] += 1
                c.execute("UPDATE queue SET cont = ?, done = ? WHERE id = ?", [json.dumps(cont) if cont else None, cont is None, q["id"]])
                c.execute("UPDATE classes SET rejected = ? WHERE class = ?", [json.dumps(rej), k]); c.execute("COMMIT")
                run.progress(f"meta {k}: {kept()} kept")
                if kept() >= a.candidates: break
        c.execute("UPDATE classes SET done = 1 WHERE class = ?", [k])
        run.say(f"{k}: kept {kept()} rejected {dict(rej)}" + ("" if kept() else "  <-- NOTHING FOUND, check the category name"))


def selection(c, per_class):
    """The photos to download: {class: [row]}, deterministic for a given table."""
    by, count = collections.defaultdict(list), collections.Counter()
    rows = c.execute("SELECT * FROM photos ORDER BY id").fetchall()
    for r in rows: count[r["pageid"]] += 1
    for r in rows:
        if count[r["pageid"]] == 1: by[r["class"]].append(r)  # filed under two classes = two cars: ambiguous label
    out = {}
    for cls, rs in by.items():
        # Round-robin over uploaders so one prolific photographer cannot dominate a class.
        random.Random(cls).shuffle(rs)
        users = collections.defaultdict(list)
        for r in rs: users[r["uploader"]].append(r)
        order = []
        while any(users.values()) and len(order) < per_class:
            for u in list(users):
                if users[u]: order.append(users[u].pop())
        out[cls] = order[:per_class]
    return out


def cmd_licences(a, run, c):
    ids = [r["pageid"] for rs in selection(c, a.per_class).values() for r in rs if r["licence_url"] is None]
    for i in range(0, len(ids), 50):
        for d, _ in run.api(pageids="|".join(map(str, ids[i:i + 50])), prop="imageinfo", iiprop="extmetadata", iiextmetadatafilter=RIGHTS):
            c.execute("BEGIN")
            for p in d["query"]["pages"]:
                if not p.get("imageinfo"):  # deleted from Commons since: its licence can no longer be verified
                    c.execute("DELETE FROM photos WHERE pageid = ?", [p["pageid"]]); continue
                em = ext(p["imageinfo"][0]); r = rights(em); lic = strip(em.get("LicenseShortName"))
                if not LICENCE_OK.match(lic): c.execute("DELETE FROM photos WHERE pageid = ?", [p["pageid"]]); continue
                c.execute("UPDATE photos SET licence = ?, licence_url = ?, credit = ?, attribution = ?, attribution_required = ? WHERE pageid = ?", [lic, *r.values(), p["pageid"]])
            c.execute("COMMIT")
        run.progress(f"licences {min(i + 50, len(ids))}/{len(ids)}")
    if ids: run.say(f"licence details fetched for {len(ids)} photos")


def is_jpeg(b): return b[:3] == b"\xff\xd8\xff" and b[-64:].find(b"\xff\xd9") >= 0


def cmd_download(a, run, c):
    def done(r, b): c.execute("REPLACE INTO files VALUES (?, ?, 'ok', 1, NULL, ?, ?, ?)", [r["pageid"], r["class"], hashlib.sha256(b).hexdigest(), len(b), int(time.time())])
    for cls, rows in selection(c, a.per_class).items():
        d = a.root / "img" / cls; d.mkdir(parents=True, exist_ok=True); n = collections.Counter()
        for part in d.glob("*.part"): part.unlink()
        for i, r in enumerate(rows):
            f = d / f"{r['pageid']}.jpg"; s = c.execute("SELECT * FROM files WHERE class = ? AND pageid = ?", [cls, r["pageid"]]).fetchone()
            if s and s["status"] == "ok" and f.exists() and f.stat().st_size == s["bytes"]: n["ok"] += 1; continue
            if f.exists() and is_jpeg(b := f.read_bytes()) and not s: done(r, b); n["ok"] += 1; continue  # fetched by the first collector
            tries = s["attempts"] if s and s["status"] != "ok" else 0
            if tries >= MAX_ATTEMPTS: n["failed"] += 1; continue
            try:
                b = run.get(r["thumb"])
                if not is_jpeg(b): raise GiveUp("not a complete JPEG")
            except GiveUp as e:
                c.execute("REPLACE INTO files VALUES (?, ?, 'failed', ?, ?, NULL, NULL, ?)", [r["pageid"], cls, tries + 1, str(e)[:200], int(time.time())])
                n["failed"] += 1; run.say(f"FAIL {cls}/{r['pageid']}: {e}"); continue
            t = f.with_suffix(".part"); t.write_bytes(b); t.rename(f); done(r, b); n["ok"] += 1
            run.progress(f"download {cls}: {i + 1}/{len(rows)}")
        run.say(f"{cls}: {n['ok']} images, {n['failed']} failed, {len({r['uploader'] for r in rows})} uploaders")


def cmd_attribution(a, c):
    with (a.root / "ATTRIBUTION.csv").open("w", newline="") as fh:
        w = csv.writer(fh); w.writerow(["file", "title", "author", "uploader", "licence", "licence_url", "credit", "attribution", "source_page", "commons_sha1", "file_sha256"]); n = 0
        for r in c.execute("SELECT p.*, f.sha256 FROM photos p JOIN files f USING (class, pageid) WHERE f.status = 'ok' ORDER BY class, pageid"):
            w.writerow([f"{r['class']}/{r['pageid']}.jpg", r["title"], r["author"], r["uploader"], r["licence"], r["licence_url"], r["credit"], r["attribution"], r["page"], r["sha1"], r["sha256"]]); n += 1
    print(f"{n} files attributed in {a.root / 'ATTRIBUTION.csv'}")


def cmd_status(a, c):
    held = lock(a.root); hb = a.root / "heartbeat.json"; h = json.loads(hb.read_text()) if hb.exists() else {}; t = time.time()
    want = {k: len(v) for k, v in selection(c, a.per_class).items()}; classes = [r["id"] for r in csv.DictReader(open(a.classes))]
    have = collections.Counter(); bad = collections.Counter()
    for r in c.execute("SELECT class, status, attempts FROM files"):
        if r["status"] == "ok": have[r["class"]] += 1
        elif r["attempts"] >= MAX_ATTEMPTS: bad[r["class"]] += 1
    meta = {r["class"] for r in c.execute("SELECT class FROM classes WHERE done")}
    complete = all(k in meta and have[k] + bad[k] >= want.get(k, 0) for k in classes)
    if held: held.close(); state, code = ("complete", 0) if complete else ("stopped, incomplete", 4)
    elif t - h.get("progress", 0) > STALL or t - h.get("beat", 0) > 180: state, code = "STALLED", 3
    else: state, code = "running", 0
    print(f"{a.set}: {state}; {sum(have.values())}/{sum(want.values())} images, {sum(bad.values())} given up, metadata {len(meta & set(classes))}/{len(classes)} classes")
    if h: print(f"  pid {h['pid']}, {h['doing']}, last progress {t - h['progress']:.0f}s ago, {h['requests']} requests, {h['throttled']} throttled")
    for k in classes: print(f"  {k:30s} {have[k]:4d}/{want.get(k, 0)}" + (f"  {bad[k]} given up" if bad[k] else ""))
    return code


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["run", "meta", "licences", "download", "status", "attribution"])
    ap.add_argument("--classes", default="taxonomy/vehicles.csv"); ap.add_argument("--set", default="pilot")
    ap.add_argument("--depth", type=int, default=2); ap.add_argument("--per-class", type=int, default=220)
    ap.add_argument("--candidates", type=int, default=320, help="stop listing a class after this many; enough uploader variety without walking huge trees")
    a = ap.parse_args(argv); a.root = pathlib.Path("data") / a.set; a.root.mkdir(parents=True, exist_ok=True)
    c = opendb(a.root)
    if a.cmd == "status": return cmd_status(a, c)
    if a.cmd == "attribution": return cmd_attribution(a, c)
    held = lock(a.root)
    if not held: print("another collector holds the lock for this set; see `status`", file=sys.stderr); return 1
    run = Run(a.root, API_INTERVAL); run.fastest = API_FASTEST; run.beat(force=True)
    run.say(f"User-Agent: {UA if not _contact else UA.replace(_contact, '<contact>')}; API every {API_INTERVAL}s")
    try:
        if a.cmd in ("run", "meta"): cmd_meta(a, run, c)
        if a.cmd in ("run", "licences"): cmd_licences(a, run, c)
        run.floor = run.interval = run.fastest = MEDIA_INTERVAL  # static thumbnails from here on, not API queries
        if a.cmd in ("run", "download"): cmd_download(a, run, c)
        if a.cmd == "run": cmd_attribution(a, c)
        run.beat(force=True, doing="finished"); return 0
    except Stop as e:
        run.say(f"STOPPED: {e}. Progress is saved; rerun the same command later."); run.beat(force=True, doing=f"stopped: {e}"); return TEMPFAIL
    except GiveUp as e:
        run.say(f"STOPPED: {e}"); run.beat(force=True, doing=f"stopped: {e}"); return 1


if __name__ == "__main__": sys.exit(main())
