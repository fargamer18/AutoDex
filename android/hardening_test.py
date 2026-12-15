"""Regression tests for the 2026-12-13 audit fixes (reports/audit-2026-12-13.md, 1 to 16) and the hardening that followed
(reports/security-hardening.md), on the Android emulator. PREPARED, NOT YET RUN: the emulator was off limits during training.

Run after autodex-distill has finished, with a server built from this commit (the emulator backend uses the release binary):
    cargo build --release --manifest-path server/Cargo.toml
    TEST=android/hardening_test.py android/emu.sh
Uses the plumbing of android/emu_test.py. Every wait is bounded. Fixes that cannot be observed from the device are covered by
host tests, named in SKIP lines (server/tests/api.rs, server/src/*.rs, android/test/PolicyTest.kt, native/test-jvm.sh).
Measurements are EMULATOR measurements, never ARM64 or Galaxy A55 figures."""
import csv, json, pathlib, re, sqlite3, subprocess, sys, time, urllib.error, uuid
import emu_test as E
from emu_test import api, check, skip, tap, wait, find, sh, set_field, set_password, type_into, scroll_to, section, out, nodes, PKG, DB, ROOT

out["suite"] = "hardening"
PW = "correct horse battery"


def status(method, path, body=None, token=None):
    try: api(method, path, body, token); return 200
    except urllib.error.HTTPError as e: return e.code


def app_sh(cmd, timeout=60):
    """A shell command inside the app's data directory. The app is not debuggable (hardening), so `run-as` is refused;
    the AOSP emulator image allows su. Files created are handed back to the app's user and SELinux context."""
    d = f"/data/data/{PKG}"
    return sh("shell", f"su 0 sh -c 'cd {d} && {cmd}; u=$(stat -c %u {d}); chown -R $u:$u {d}/files 2>/dev/null; restorecon -R {d}/files 2>/dev/null; true'", timeout=timeout, check=False)


def db(sql, *p):
    with sqlite3.connect(DB, timeout=10) as c: return c.execute(sql, p).fetchall()


def identify(token, photos, region="gcc"):
    """Multipart with an explicit region (or none), unlike emu_test.api, which always names gcc."""
    b = uuid.uuid4().hex; data = b""
    if region: data += f"--{b}\r\nContent-Disposition: form-data; name=\"region\"\r\n\r\n{region}\r\n".encode()
    for f in photos: data += f"--{b}\r\nContent-Disposition: form-data; name=\"photo\"; filename=\"p.jpg\"\r\n\r\n".encode() + pathlib.Path(f).read_bytes() + b"\r\n"
    data += f"--{b}--\r\n".encode()
    req = E.urllib.request.Request(E.HOST + "/v1/identify", data, {"Authorization": f"Bearer {token}", "Content-Type": f"multipart/form-data; boundary={b}"}, method="POST")
    try:
        with E.urllib.request.urlopen(req, timeout=60) as r: return 200, json.loads(r.read())
    except urllib.error.HTTPError as e: return e.code, None


def test_photos():
    """Pilot test split only (never training or thresholds), grouped by class. Sealed sets are never read."""
    rows = [r for r in csv.DictReader(open(ROOT / "data/pilot/split.csv")) if r["split"] == "test"]
    by = {}
    for r in rows: by.setdefault(r["class"], []).append(ROOT / "data/pilot" / r["path"])
    return by


def register(name):
    return api("POST", "/v1/auth/register", {"username": name, "password": PW})["token"]


def main():
    new_server = status("POST", "/v1/auth/logout-all") == 401  # 404 on a binary older than this commit
    if not new_server: print("the backend is an old build: API checks are skipped; rebuild the release server first")
    by = test_photos()
    u = "h" + uuid.uuid4().hex[:10]

    def api_fixes():
        if not new_server: return skip("server fixes 1-10, 15", "backend binary predates the fixes")
        t = register(u)
        # Fix 1: region per account.
        cls = next((c for c, v in by.items() if len(v) >= 6), None)
        if not cls: return skip("server fixes with real photos", "no class with 6 test photos")
        s, a = identify(t, by[cls][:1], "gcc")
        check("fix 1: first identification sets the region", s == 200 and api("GET", "/v1/me", token=t)["region"] == "gcc", s)
        check("fix 1: another region in an upload is refused", identify(t, by[cls][1:2], "europe")[0] == 409)
        check("fix 1: region change is weekly", status("PUT", "/v1/me/region", {"region": "europe"}, t) == 409)
        # Fixes 2 and 3 through the real model: claim the first choice of several photos of one class.
        paid = []
        for p in by[cls][1:6]:
            s, a = identify(t, [p], None)
            if s == 200 and a["known"]:
                try: paid.append(api("POST", f"/v1/sightings/{a['sighting_id']}/claim", {"vehicle_id": a["predictions"][0]["vehicle_id"]}, t)["xp_awarded"])
                except urllib.error.HTTPError as e: paid.append(f"http {e.code}")
        nums = [x for x in paid if isinstance(x, int)]
        check("fix 3: at most 3 paid catches of one car a day", sum(1 for x in nums[1:] if x > 0) <= 2, paid) if len(nums) >= 4 else skip("fix 3", f"only {len(nums)} claims of one car recognised: {paid}")
        # Photos not claimed above: claiming the same photo twice is (rightly) refused as a duplicate.
        fresh = [p for p in sum(by.values(), []) if p not in by[cls][:6]][:40]
        alt = next((a for p in fresh for s, a in [identify(t, [p], None)] if s == 200 and a["known"] and len(a["predictions"]) > 1), None)
        skip("fix 2", "no test photo with an alternative") if not alt else None
        if alt:
            v = api("POST", f"/v1/sightings/{alt['sighting_id']}/claim", {"vehicle_id": alt["predictions"][1]["vehicle_id"]}, t)
            top = alt["predictions"][0]["vehicle_id"]
            tiers = {x["region"]: x["tier"] for x in api("GET", f"/v1/vehicles/{top}", token=t)["rarity"]}
            check("fix 2: an alternative pays no more than the first choice's tier", v["xp_awarded"] - 20 * ("first_catch" in v["new_achievements"]) <= [10, 25, 50, 100, 250][tiers.get("gcc", tiers.get("global", 1)) - 1], v)
        # Fixes 5 and 6: sessions.
        t2 = api("POST", "/v1/auth/login", {"username": u, "password": PW})["token"]
        check("fix 6: deleting the account needs the password", status("DELETE", "/v1/me", {"password": "wrong password"}, t) == 400)
        t3 = api("POST", "/v1/auth/password", {"password": PW, "new_password": PW + "!"}, t)["token"]
        check("fix 5: password change ends other sessions", status("GET", "/v1/me", token=t2) == 401 and status("GET", "/v1/me", token=t3) == 200)
        check("logout-all ends every session", status("POST", "/v1/auth/logout-all", {}, t3) == 200 and status("GET", "/v1/me", token=t3) == 401)
        # Fix 10: day-old unclaimed sightings expire on anyone's identification.
        db("UPDATE sightings SET created_at = created_at - 90000 WHERE claimed_at IS NULL")
        t4 = register(u + "b"); identify(t4, by[cls][:1], "gcc")
        left = db("SELECT COUNT(*) FROM sightings WHERE claimed_at IS NULL AND created_at < strftime('%s') - 86400")[0][0]
        check("fix 10: abandoned identifications expire for everyone", left == 0, left)
        # Fix 15: the database was migrated.
        check("fix 15: database at migration 1", db("PRAGMA user_version")[0][0] >= 1)
        for f, where in [("4 (achievements after the cap)", "api.rs achievements_are_paid_even_after_the_daily_cap"), ("7 (limiter)", "limit.rs tests"),
                         ("8 (duplicate index)", "game.rs band_lookup_equals_full_scan, indexed_check_matches_the_original"), ("9 (sets per claim)", "api.rs completing_a_set_pays_once"),
                         ("concurrent claims", "api.rs concurrent_claims_cannot_bypass_limits")]:
            skip(f"fix {f}", f"host test: {where}")
    section("server fixes through the emulator backend", api_fixes)

    def app_fixes():
        # Sign up in the app (the region picker shows on Spot until the account has one).
        sh("shell", "pm", "clear", PKG); sh("shell", "am", "start", "-W", "-n", f"{PKG}/.MainActivity")
        wait("Create account", 20); set_field(1, u + "a"); set_password(PW.replace(" ", "%s")); tap("Create account")  # adb input text: %s is a space
        ok = wait("Spot a car", 20)[0]
        check("app: sign up", ok, "" if ok else " | ".join(n.get("text") for n in nodes() if n.get("text"))[:300])
        if not ok: sh("shell", "screencap", "-p", "/sdcard/signup.png", check=False); sh("pull", "/sdcard/signup.png", str(ROOT / "artifacts/emulator/hardening-signup-failure.png"), check=False)
        # Token at rest: no 64-hex token in the preferences file, only the encrypted blob.
        prefs = app_sh("cat shared_prefs/autodex.xml")
        check("token is encrypted at rest", "token.enc" in prefs and not re.search(r">[0-9a-f]{64}<", prefs), prefs[:200])
        flags = sh("shell", "dumpsys", "package", PKG)
        check("backup disabled (no ALLOW_BACKUP flag)", "ALLOW_BACKUP" not in re.search(r"flags=\[([^\]]*)\]", flags)[1], "")
        # Fix 12: share intents with a file:// path or our own provider add no photo.
        for uri in ["file:///data/data/app.autodex/shared_prefs/autodex.xml", "content://app.autodex.files/capture.jpg"]:
            sh("shell", "am", "start", "-a", "android.intent.action.SEND", "-t", "image/jpeg", "--eu", "android.intent.extra.STREAM", uri, "-n", f"{PKG}/.MainActivity", check=False)
            time.sleep(3)
            check(f"fix 12: share of {uri.split(':')[0]}:// own data refused", not find("Start over"))
        skip("fix 13 (server address parsing)", "host test: android/test/PolicyTest.kt")
        skip("fix 14 (4 MB response limit)", "needs a hostile server; code review only (Net.bounded)")
        # Pokédex grouped by make, and the correction search.
        # A make heading reads "Make  caught/total" (about 630 makes since the catalogue import, so no scrolling to one make).
        tap("Pokédex"); wait("caught", 10, True)
        heads = [t for x in nodes() if (t := x.get("text") or "") and re.match(r"^\S.*  \d+/\d+", t)]
        check("Pokédex grouped by make", len(heads) >= 2, heads[:3])
        # Fix 11: a large garage. 300 claimed entries for this user, each with the same local photo; scroll; memory bounded.
        uid = db("SELECT id FROM users WHERE username = ?", u + "a")[0][0]
        first = db("SELECT MAX(id) FROM sightings")[0][0] or 0
        for i in range(300):
            db("INSERT INTO sightings (id, user_id, region, created_at, predictions, known, vehicle_id, claimed_at) VALUES (?, ?, 'gcc', strftime('%s'), '[]', 1, 'toyota-land-cruiser-j70', strftime('%s') - ?)", first + 1 + i, uid, i)
        photo = next(iter(by.values()))[0]
        sh("push", str(photo), "/data/local/tmp/g.jpg")
        app_sh(f"mkdir -p files/photos; for i in $(seq {first + 1} {first + 300}); do cp /data/local/tmp/g.jpg files/photos/$i.jpg; done", timeout=300)
        tap("Garage"); wait("Details", 20)
        for _ in range(25): sh("shell", "input", "swipe", "540", "1800", "540", "400", "120")
        kb = E.pss()
        check("fix 11: 300-entry garage scrolls without a crash", E.alive(), "")
        check("fix 11: memory stays bounded (PSS under 150 MB)", kb < 150_000, f"{kb} kB")
        out["garage_300_pss_kb"] = kb
        # Logout: warning, then local photos gone.
        tap("Me"); tap(scroll_to("Log out"))
        check("logout warns about photos kept on this phone", wait("Logging out deletes", 10, True)[0])
        # The dialog's confirm button (android:id/button1); its label may be upper-cased by the theme.
        n = [x for x in E.nodes() if x.get("resource-id", "") == "android:id/button1" or ((x.get("text") or "").lower() == "log out" and x.get("resource-id", "").startswith("android:id/button"))]
        tap(dict(n[0].attrib)) if n else None
        check("logout reaches the login screen", wait("Create account", 15)[0])
        left = app_sh("ls files/photos 2>/dev/null").split()
        check("logout deletes the account's local photos", left == [], left[:5])
        check("logout revoked the server session", db("SELECT COUNT(*) FROM sessions s JOIN users u ON u.id = s.user_id WHERE u.username = ?", u + "a")[0][0] == 0)
    section("app fixes", app_fixes)


if __name__ == "__main__":
    try: main()
    finally:
        d = ROOT / "artifacts/emulator"; d.mkdir(parents=True, exist_ok=True); f = d / time.strftime("hardening-%Y%m%d-%H%M%S.json")
        f.write_text(json.dumps(out, indent=1)); print("saved", f.relative_to(ROOT))
    fails = [k for k, v in out["checks"].items() if not v["ok"]]
    print(f"{len(out['checks']) - len(fails)} passed, {len(fails)} failed, {len(out['skipped'])} skipped"); sys.exit(bool(fails))
