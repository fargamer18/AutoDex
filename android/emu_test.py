"""End-to-end test of AutoDex on the Android emulator (Android 15 x86_64, KVM). Run by android/emu.sh; every wait is bounded.

Covers login, camera input, recognition, collections, XP, rarity, unknown cars, error recovery, offline recognition (skipped
until the app has it) and stability.

Camera input: AutoDex's "Take photo" is driven through the emulator's own camera app (Camera2, virtual-scene back camera):
shutter, accept, photo back in AutoDex, identified. The virtual scene shows a 3D room, not a car. Known car photos (pilot
*test split*, never used for training or thresholds) are injected through the app's own "Choose from gallery" (the system
photo picker), which enters the same clean-up and identify path as a camera shot. (Sharing with a shell-granted URI is
refused on Android 15.) A stub camera app cannot stand in: since Android 11, implicit ACTION_IMAGE_CAPTURE from apps
targeting API 30+ resolves only to preinstalled camera apps; and the virtual scene's poster could not be brought into the
headless camera's view.

Measurements are EMULATOR measurements (x86_64 under KVM on the PC): they say nothing about native ARM64 or Galaxy A55
speed, memory or heat. Writes artifacts/emulator/<time>.json.
Usage: python3 android/emu_test.py SERIAL BACKEND_URL_AS_SEEN_BY_THE_EMULATOR"""
import csv, json, tempfile, math, pathlib, random, re, subprocess, sys, time, urllib.request, uuid, xml.etree.ElementTree as ET

SERIAL, BACKEND = sys.argv[1], sys.argv[2]; HOST = "http://127.0.0.1:8420"; PKG = "app.autodex"; CAMPKG = "com.android.camera2"
ROOT = pathlib.Path(__file__).resolve().parents[1]; DB = "/var/tmp/autodex/emu/autodex.db"
TIERS = ["Common", "Uncommon", "Rare", "Epic", "Legendary"]
out = {"label": "EMULATOR measurements: Android 15 x86_64 under KVM on the PC (2 vCPU, 2 GB). Not native ARM64, not Galaxy A55.",
       "serial": SERIAL, "backend": BACKEND, "when": time.strftime("%F %T"), "checks": {}, "skipped": {}, "temps_c": []}


# --- plumbing ---
def sh(*a, timeout=60, check=True):
    r = subprocess.run(["adb", "-s", SERIAL, *a], capture_output=True, text=True, timeout=timeout)
    if check and r.returncode: raise RuntimeError(f"adb {' '.join(a)}: {r.stderr.strip()}")
    return r.stdout


def cpu_temp():
    for h in pathlib.Path("/sys/class/hwmon").iterdir():
        if (h / "name").read_text().strip() == "k10temp": return int((h / "temp1_input").read_text()) / 1000


def thermal(where):
    """Pauses between steps when hot, with the owner's marks (ops/thermal_limits.json): at the throttle mark or with no reading,
    wait until below the resume mark (10 min max). Freezing is left to ops/thermal_guard.py, which watches autodex-emu."""
    lim = json.loads((ROOT / "ops/thermal_limits.json").read_text())["cpu"]
    t = cpu_temp(); out["temps_c"].append([where, t])
    if t is not None and t < lim["throttle"]: return
    print(f"thermal: {t} C at {where}, waiting"); end = time.time() + 600
    while time.time() < end and (cpu_temp() or 999) >= lim["resume"]: time.sleep(5)
    out.setdefault("thermal_pauses", []).append([where, t, round(cpu_temp() or 0, 1)])


def api(method, path, body=None, token=None, files=None):
    h = {"Authorization": f"Bearer {token}"} if token else {}
    data = None
    if files is not None:
        b = uuid.uuid4().hex; h["Content-Type"] = f"multipart/form-data; boundary={b}"
        data = f"--{b}\r\nContent-Disposition: form-data; name=\"region\"\r\n\r\ngcc\r\n".encode()
        for f in files: data += f"--{b}\r\nContent-Disposition: form-data; name=\"photo\"; filename=\"p.jpg\"\r\nContent-Type: image/jpeg\r\n\r\n".encode() + pathlib.Path(f).read_bytes() + b"\r\n"
        data += f"--{b}--\r\n".encode()
    elif body is not None: data = json.dumps(body).encode(); h["Content-Type"] = "application/json"
    with urllib.request.urlopen(urllib.request.Request(HOST + path, data, h, method=method), timeout=30) as r:
        t = r.read(); return json.loads(t) if t else None


def nodes():
    for _ in range(4):
        x = sh("exec-out", "uiautomator", "dump", "/dev/tty", check=False); i = x.find("<?xml")
        if i >= 0:
            try: return list(ET.fromstring(x[i:x.rfind(">") + 1]).iter("node"))
            except ET.ParseError: pass
        time.sleep(1)
    return []


def find(text, contains=False, ns=None):
    for n in ns if ns is not None else nodes():
        t = n.get("text", "") or n.get("hint", "") or ""
        if t == text or (contains and text in t): return dict(n.attrib)


def wait(texts, secs, contains=False):
    """First of texts to appear within secs, as (text, node), else (None, None)."""
    texts = [texts] if isinstance(texts, str) else texts; end = time.time() + secs
    while True:
        ns = nodes()
        for t in texts:
            if n := find(t, contains, ns): return t, n
        if time.time() >= end: return None, None
        time.sleep(0.7)


def front():
    m = re.search(r"mCurrentFocus=Window\{\S+ \S+ ([\w.]+)", sh("shell", "dumpsys", "window"))
    return m[1] if m else ""


def tap(n):
    if isinstance(n, str): n = wait(n, 10)[1] or scroll_to(n)
    if not n: raise RuntimeError("nothing to tap")
    x0, y0, x1, y1 = map(int, re.findall(r"\d+", n.get("bounds"))); sh("shell", "input", "tap", str((x0 + x1) // 2), str((y0 + y1) // 2))


def scroll_to(text, contains=False):
    for _ in range(8):
        if n := find(text, contains): return n
        sh("shell", "input", "swipe", "540", "1800", "540", "700", "300"); time.sleep(0.8)
    for _ in range(8): sh("shell", "input", "swipe", "540", "700", "540", "1800", "200")


def set_password(value): set_field(2, value)


def type_into(hint, value):
    tap(find(hint, True)); time.sleep(0.4); sh("shell", "input", "text", value); sh("shell", "input", "keyevent", "111"); time.sleep(0.3)


def edits(): return [dict(x.attrib) for x in nodes() if x.get("class") == "android.widget.EditText"]


def set_field(i, value):
    """Login screen fields by position: 0 server, 1 username, 2 password (hints appear as text, so text cannot find them)."""
    tap(edits()[i]); time.sleep(0.3)
    sh("shell", "input", "keyevent", "123"); sh("shell", "input", "keyevent", *["67"] * 30); sh("shell", "input", "text", value); sh("shell", "input", "keyevent", "111"); time.sleep(0.3)


def perf(key, log):
    return [int(v) for v in re.findall(rf"AutoDexPerf.*?{key}=(\d+)", log)]


def check(name, ok, detail=""):
    out["checks"][name] = {"ok": bool(ok)} | ({"detail": detail} if detail != "" else {}); print(("PASS " if ok else "FAIL ") + name, detail, flush=True)


def skip(name, why): out["skipped"][name] = why; print("SKIP", name, why, flush=True)


def launch_ms():
    m = re.search(r"TotalTime: (\d+)", sh("shell", "am", "start", "-W", "-n", f"{PKG}/.MainActivity", timeout=90)); return int(m[1]) if m else None


def pss(): return int(re.search(r"TOTAL PSS:\s+(\d+)", sh("shell", "dumpsys", "meminfo", PKG))[1])


def alive(): return bool(sh("shell", "pidof", PKG, check=False).strip())


def backend(on):
    subprocess.run([str(ROOT / "ops/emu-backend.sh")] + ([] if on else ["stop"]), capture_output=True, timeout=60)


def section(name, f):
    thermal(name)
    try: f()
    except Exception as e: check(f"{name} (ran to the end)", False, repr(e)[:300])


# --- app steps ---
def photos_shown(): return sum(1 for n in nodes() if n.get("content-desc") == "Photo")


st_last = [""]


def capture(photo):
    """Inject a photo through AutoDex's own "Choose from gallery" (system photo picker, which grants the app access exactly as
    for a user). The emulator's image store is emptied first so the photo is the only tile. Emulator only."""
    sh("shell", "content", "delete", "--uri", "content://media/external/images/media", check=False)
    nm = f"emu-{uuid.uuid4().hex[:8]}.jpg"; dst = f"/sdcard/Pictures/{nm}"; before = photos_shown()
    sh("push", str(photo), dst); sh("shell", "am", "broadcast", "-a", "android.intent.action.MEDIA_SCANNER_SCAN_FILE", "-d", f"file://{dst}", check=False)
    for _ in range(15):
        q = sh("shell", "content", "query", "--uri", "content://media/external/images/media", "--projection", "_id", "--where", f"\"_display_name='{nm}'\"", check=False)
        if "_id=" in q: break
        time.sleep(1)
    else: st_last[0] = "not indexed"; return False
    tap("Choose from gallery"); end = time.time() + 15; tile = None
    while time.time() < end and not tile:
        tile = next((dict(n.attrib) for n in nodes() if n.get("resource-id", "").endswith("id/icon_thumbnail")), None); time.sleep(0.5)
    if not tile: st_last[0] = "no tile"; sh("shell", "input", "keyevent", "4"); return False
    st_last[0] = "picked"; tap(tile); end = time.time() + 15
    while time.time() < end:
        time.sleep(0.8)
        if photos_shown() > before: return True
    return False


def start_over():
    if n := find("Start over"): tap(n); time.sleep(1)


def identify():
    tap("Identify"); t0 = time.time()
    t, _ = wait(["Is it one of these?", "Not recognised"], 45)
    preds = [n.get("text") for n in nodes() if "% confident" in (n.get("text") or "")]
    return t, preds, time.time() - t0


def claim(button_text):
    tap(scroll_to(button_text)); tap("Add to garage")
    t, _ = wait(["New catch!", "Caught again"], 20)
    if not t: return None
    ns = nodes(); xp = re.search(r"\+(\d+) XP · level (\d+)", find("XP · level", True, ns)["text"]); tier = find("Game tier:", True, ns)["text"].split(": ")[1]
    r = {"screen": t, "xp": int(xp[1]), "level": int(xp[2]), "tier": tier}; tap("Spot another"); wait("Spot a car", 10); return r


def home():
    if not alive() or PKG not in front(): sh("shell", "am", "start", "-n", f"{PKG}/.MainActivity"); time.sleep(2)
    tap("Spot"); wait("Spot a car", 10)


def main():
    out["device"] = {k: sh("shell", "getprop", p).strip() for k, p in (("model", "ro.product.model"), ("android", "ro.build.version.release"), ("abi", "ro.product.cpu.abi"), ("sdk", "ro.build.version.sdk"))}
    out["host_cpu"] = next((l.split(":", 1)[1].strip() for l in open("/proc/cpuinfo") if l.startswith("model name")), "")
    apk = sh("shell", "pm", "path", PKG).strip().removeprefix("package:"); out["apk_bytes"] = int(sh("shell", "stat", "-c", "%s", apk))
    out["version"] = re.search(r"versionName=(\S+)", sh("shell", "dumpsys", "package", PKG))[1]
    out["camera_handler"] = sh("shell", "cmd", "package", "resolve-activity", "--brief", "-a", "android.media.action.IMAGE_CAPTURE").strip().splitlines()[-1]
    # Camera2 first run: grant its permissions and pass its location prompt (its NEXT button sits partly under the nav bar).
    for perm in ("CAMERA", "RECORD_AUDIO"): sh("shell", "pm", "grant", CAMPKG, f"android.permission.{perm}", check=False)
    sh("shell", "am", "start", "-a", "android.media.action.STILL_IMAGE_CAMERA"); time.sleep(5)
    if wait("NEXT", 5)[0]: sh("shell", "input", "tap", "540", "2190"); time.sleep(3)
    sh("shell", "am", "force-stop", CAMPKG)

    # Photos: pilot TEST split (never used for training or thresholds), one per class, fixed seed. Unknown: unknown TEST split.
    rows = [r for r in csv.DictReader(open(ROOT / "data/pilot/split.csv")) if r["split"] == "test"]
    by = {}; [by.setdefault(r["class"], []).append(ROOT / "data/pilot" / r["path"]) for r in rows]
    rnd = random.Random(0); classes = sorted(by); rnd.shuffle(classes)
    unk = [ROOT / "data/unknown" / r["path"] for r in csv.DictReader(open(ROOT / "data/unknown/split.csv")) if r["split"] == "test"]; rnd.shuffle(unk)

    # Ground truth from the backend directly (host account; it never claims, so it cannot block the app's claims).
    host = api("POST", "/v1/auth/register", {"username": f"host{random.randrange(10**8)}", "password": "hostcheckpass123"})["token"]
    # The recognisable vehicles (the model's classes); the catalogue itself may be thousands long since the Wikidata import.
    dex = api("GET", "/v1/pokedex?recognisable=1&limit=500", token=host); name = {v["id"]: " ".join(dict.fromkeys(x for x in [v["make"], v["model"], v["generation"]] if x)) for v in dex}
    makes = api("GET", "/v1/pokedex/makes", token=host); catalogue_total = sum(m["total"] for m in makes)
    st = {}

    # Start-up and memory.
    def startup():
        cold, warm = [], []
        for _ in range(5):
            sh("shell", "am", "force-stop", PKG); time.sleep(1.5)
            cold.append(launch_ms())
        time.sleep(2)
        for _ in range(5):
            sh("shell", "input", "keyevent", "3"); time.sleep(1.5)
            warm.append(launch_ms()); time.sleep(1.5)
        out["cold_start_ms"], out["warm_start_ms"] = cold, warm; out["pss_kb_login_screen"] = pss()
        check("app starts without crashing", alive() and PKG not in sh("logcat", "-d", "-b", "crash"))
    section("startup", startup)

    # Login: bad inputs are refused in place; register; log out; wrong password; log in.
    user, pw = f"emu{random.randrange(10**6)}", "emulatorpass123"; st["user"] = user
    def login():
        sh("logcat", "-c"); t, _ = wait("Create account", 10); srv = edits()[0] if t else None
        check("development server pre-filled (10.0.2.2:8420)", srv and BACKEND in (srv.get("text") or ""), srv.get("text") if srv else "")
        set_field(1, user); set_password("short"); tap("Create account"); time.sleep(3)
        check("short password refused, stays on login", find("Create account") and not find("Spot a car"))
        set_password(pw); tap("Create account")
        check("register and sign in", wait("Spot a car", 20)[0])
        check("model note shown", wait("Pilot model", 10, True)[0])
        tap("Me"); wait("Log out", 10); tap("Log out"); check("log out", wait("Create account", 10)[0])
        set_field(1, user); set_password("wrongpassword99"); tap("Log in"); time.sleep(3)
        check("wrong password refused, stays on login", find("Log in") and not find("Spot a car"))
        set_password(pw); tap("Log in")
        check("log in with the right password", wait("Spot a car", 20)[0])
        tap("Me"); wait("Log out", 10); tap("Log out"); wait("Create account", 10)
        set_field(1, user); set_password(pw); tap("Create account"); time.sleep(3)
        check("duplicate username refused", not find("Spot a car"))
        tap("Log in"); wait("Spot a car", 20)
    section("login", login)

    # Camera input: cancel, the system camera app, then the test camera on known photos.
    def camera():
        home(); sh("logcat", "-c"); tap("Take photo"); time.sleep(4); f = front()
        check("Take photo opens the system camera", CAMPKG in f, f)
        sh("shell", "input", "keyevent", "4"); time.sleep(2)
        check("camera cancelled with Back: no photo added, still on Spot", wait("Spot a car", 5)[0] and photos_shown() == 0)
        t0 = time.time(); tap("Take photo"); time.sleep(4)
        shown = re.findall(r"Displayed ([\w.]+)/\S+ for \S+: \+(\S+)", sh("logcat", "-d", "-s", "ActivityTaskManager:I"))
        out["system_camera_open"] = [x[1] for x in shown if CAMPKG in x[0]]
        tap(wait("Shutter", 10)[1] or {"bounds": "[488,2130][592,2230]"}); _, ok = wait(["Done", "done"], 10, True)
        ok = ok or next((dict(n.attrib) for n in nodes() if "done_button" in n.get("resource-id", "")), None)
        if ok: tap(ok)
        got = wait("Start over", 15)[0]; out["camera_shot_to_photo_s_emulator"] = round(time.time() - t0, 1)
        out["camera_roundtrip_ms"] = perf("camera_roundtrip_ms", sh("logcat", "-d", "-s", "AutoDexPerf:I"))
        check("system camera shot (virtual scene) returned to AutoDex", got, front())
        if got:
            t, preds, _ = identify(); out["virtual_scene_shot"] = {"screen": t, "predictions": preds}
            check("virtual-scene room photo identified (answer recorded; not a car)", t)
            sh("shell", "input", "keyevent", "4"); wait("Spot a car", 10); start_over()
        else: sh("shell", "input", "keyevent", "4"); time.sleep(2); home()
        bad = pathlib.Path(tempfile.gettempdir()) / f"emu-bad-{uuid.uuid4().hex[:6]}.jpg"; bad.write_bytes(random.randbytes(65536))
        try: added = capture(bad)
        finally: bad.unlink()
        time.sleep(2)
        if st_last[0] == "picked": check("corrupt picked file: no photo added, app alive", alive() and not added and photos_shown() == 0)
        else: skip("corrupt picked file", f"the media store does not offer a non-image file ({st_last[0]}), so the picker never shows it")
        home()
        home(); check("own CAMERA permission not requested", "android.permission.CAMERA" not in sh("shell", "dumpsys", "package", PKG))
    section("camera", camera)

    # Recognition and collection: 8 cars through the camera path; claim the right one when offered.
    st["claims"] = []; st["recog"] = []
    def recognition():
        home(); sh("logcat", "-c")
        for c in classes[:8]:
            thermal(f"recognition {c}"); photo = by[c][0]
            if not capture(photo): check(f"photo added ({c})", False); continue
            t, preds, secs = identify(); truth = name[c]
            top = preds[0].split("  ")[0] if preds else None; hit = next((p for p in preds if p.startswith(truth + "  ")), None)
            st["recog"].append({"class": c, "photo": photo.name, "screen": t, "top1": top, "right_in_list": bool(hit), "list": len(preds), "seconds": round(secs, 2)})
            if t is None: check(f"identify answered ({c})", False); home(); start_over(); continue
            if hit and (r := claim(hit)): st["claims"].append(r | {"class": c, "photo": str(photo)})
            else: sh("shell", "input", "keyevent", "4"); wait("Spot a car", 10); start_over()
        log = sh("logcat", "-d", "-s", "AutoDexPerf:I")
        out["identify_roundtrip_ms"] = perf("identify_ms", log); out["sanitize_ms"] = perf("sanitize_ms", log)
        out["recognition"] = st["recog"]; k = sum(r["screen"] == "Is it one of these?" for r in st["recog"])
        check("every identification answered", all(r["screen"] for r in st["recog"]), f"{len(st['recog'])} photos")
        out["recognition_summary"] = {"photos": len(st["recog"]), "known": k, "top1_right": sum(r["top1"] == name[r["class"]] for r in st["recog"]), "right_in_list": sum(r["right_in_list"] for r in st["recog"]), "note": "8 photos only: a functional check, not an accuracy estimate (see reports/pilot.md)"}
        out["pss_kb_after_identify"] = pss()
    section("recognition", recognition)

    def collection():
        cl = st["claims"]; check("at least one catch", cl, len(cl))
        if not cl: return
        check("first catch of each car says New catch!", all(r["screen"] == "New catch!" for r in cl))
        # Same car, different photo -> Caught again. Same photo again -> refused (duplicate index).
        c = cl[0]["class"]; other = next((p for p in by[c][1:]), None); home()
        if other and capture(other):
            t, preds, _ = identify(); hit = next((p for p in preds if p.startswith(name[c] + "  ")), None)
            if hit and (r := claim(hit)): cl.append(r | {"class": c, "photo": str(other)}); check("second photo of a caught car: Caught again", r["screen"] == "Caught again", r)
            else: skip("caught again", f"second photo of {c} not identified as it"); sh("shell", "input", "keyevent", "4"); home(); start_over()
        home(); capture(pathlib.Path(cl[0]["photo"])); t, preds, _ = identify(); hit = next((p for p in preds if p.startswith(name[cl[0]["class"]] + "  ")), None)
        if hit:
            tap(scroll_to(hit)); tap("Add to garage"); t, _ = wait(["New catch!", "Caught again"], 8); b = find("Add to garage")
            check("same photo claimed twice is refused", t is None and b and b.get("enabled") == "true")
        sh("shell", "input", "keyevent", "4"); home(); start_over()
        # XP and level agree with the server's rule (level = floor(sqrt(xp / 50)) + 1).
        xp = sum(r["xp"] for r in cl); uniq = len({r["class"] for r in cl}); tap("Me"); _, n = wait("XP ·", 10, True)
        m = re.search(r"Level (\d+) · (\d+) XP · (\d+) cars", n["text"]) if n else None
        check("Me: XP equals the sum of awards", m and int(m[2]) == xp, n["text"] if n else ""); out["xp"] = {"awards": [r["xp"] for r in cl], "total": xp}
        check("Me: level follows the XP rule", m and int(m[1]) == math.floor(math.sqrt(xp / 50)) + 1)
        check("Me: unique cars", m and int(m[3]) == uniq)
        check("XP shown after each catch is positive for new catches", all(r["xp"] > 0 for r in cl if r["screen"] == "New catch!"))
        tap("Pokédex"); _, n = wait("caught", 10, True)
        check("Pokédex count", n and n["text"].startswith(f"{uniq} of {catalogue_total} caught"), n["text"] if n else ""); check("recognisable cars stay at 24", len(dex) == 24, len(dex))
        check("Pokédex says how many can be recognised", n and "24 can be recognised from photos" in n["text"], n["text"] if n else "")
        tap("Garage"); time.sleep(3); g = [x for x in nodes() if x.get("text") == "Details"]
        check("Garage lists the catches", len(g) >= 1, f"{len(g)} visible Details buttons, {len(cl)} catches")
        tap("Goals"); wait("Achievements", 10); check("Goals: First catch achievement", wait("First catch", 5, True)[0])
        # Rarity: tier on the catch screen matches the backend's GCC (else worldwide) tier for that car.
        bad = []
        for r in cl:
            v = api("GET", f"/v1/vehicles/{r['class']}", token=host); tiers = {x["region"]: x["tier"] for x in v["rarity"]}
            want = TIERS[(tiers.get("gcc") or tiers.get("global")) - 1] if tiers else None
            if want and r["tier"] != want: bad.append((r["class"], r["tier"], want))
        check("rarity tier on the catch screen matches the backend", not bad, bad or "")
        tap("Pokédex"); wait("caught", 10, True)
        # With 6,000 vehicles (about 630 makes) the list is far too long to scroll to a make: search, as a user would.
        car = name[cl[0]["class"]]
        type_into("Search all cars", car.replace(" ", "%s")); tap("Search")
        hit = wait(car + "  ", 15, True)[1]  # result row "name  years"; the search box holds the name with single spaces
        tap(hit) if hit else None; _, n = wait(TIERS, 10, True)
        check("vehicle page lists rarity by region", n, n["text"] if n else "")
        home()
    section("collection", collection)

    def unknown():
        home(); seen = []
        for p in unk[:12]:  # pick unsupported test photos the backend rejects; the app must say so and take a suggestion
            if not api("POST", "/v1/identify", token=host, files=[p])["known"]: seen.append(p)
            if len(seen) == 2: break
        out["unknown_rejected_by_backend_of_tried"] = f"{len(seen)} found"
        for p in seen:
            capture(p); t, _, _ = identify(); check(f"unsupported car shown as Not recognised ({p.parent.name})", t == "Not recognised")
            if t == "Not recognised":
                tap("Suggest the right car"); wait("What is it?", 10); type_into("Make", "emulatortest"); tap("Send")
                check("correction sent, back to Spot", wait("Spot a car", 15)[0])
            else: sh("shell", "input", "keyevent", "4"); home(); start_over()
    section("unknown", unknown)

    def recovery():
        home(); p = by[classes[8]][0]; capture(p)
        backend(False); tap("Identify"); time.sleep(6); b = find("Identify")
        check("backend down: stays on Spot with Identify usable", alive() and b and b.get("enabled") == "true")
        backend(True); t, _, _ = identify(); check("backend back: identify works again", t)
        sh("shell", "input", "keyevent", "4"); wait("Spot a car", 10)
        sh("shell", "svc", "wifi", "disable"); sh("shell", "svc", "data", "disable"); time.sleep(3)
        tap("Identify"); time.sleep(8); b = find("Identify")
        check("network off: stays on Spot with Identify usable", alive() and b and b.get("enabled") == "true")
        if find("pending", True) or find("offline", True): check("offline recognition answers", True)
        else: skip("offline recognition", "not implemented in this build (JNI runtime waits for on-ARM64 numbers, reports/phase2.md section 5)")
        sh("shell", "svc", "wifi", "enable"); sh("shell", "svc", "data", "enable"); time.sleep(8)
        t, _, _ = identify(); check("network back: identify works again", t); sh("shell", "input", "keyevent", "4"); wait("Spot a car", 10)
        sh("shell", "settings", "put", "system", "accelerometer_rotation", "0"); sh("shell", "settings", "put", "system", "user_rotation", "1"); time.sleep(3)
        check("rotation keeps the photos", alive() and any(n.get("content-desc") == "Photo" for n in nodes()))
        sh("shell", "settings", "put", "system", "user_rotation", "0"); time.sleep(3)
        tap("Identify"); time.sleep(0.3); sh("shell", "am", "force-stop", PKG); time.sleep(1); sh("shell", "am", "start", "-n", f"{PKG}/.MainActivity")
        check("killed during identify: restarts signed in", wait("Spot a car", 15)[0])
        subprocess.run(["sqlite3", DB, f"DELETE FROM sessions WHERE user_id = (SELECT id FROM users WHERE username = '{st['user']}')"], check=True, timeout=30)
        tap("Pokédex"); check("revoked session: back to login", wait("Create account", 15)[0])
        set_field(1, st["user"]); set_password("emulatorpass123"); tap("Log in"); check("log in again after revocation", wait("Spot a car", 20)[0])
    section("recovery", recovery)

    def stability():
        sh("logcat", "-c"); t0 = time.time()
        r = sh("shell", "monkey", "-p", PKG, "-s", "1", "--throttle", "150", "--pct-syskeys", "0", "--pct-appswitch", "0", "-v", "600", timeout=600, check=False)
        crash = sh("logcat", "-d", "-b", "crash"); anr = "ANR in app.autodex" in sh("logcat", "-d", "-s", "ActivityManager:E", check=False)
        out["monkey"] = {"events": 600, "seed": 1, "seconds": round(time.time() - t0), "finished": "Monkey finished" in r, "crash": PKG in crash, "anr": anr}
        check("monkey 600 events: no crash or ANR", "Monkey finished" in r and PKG not in crash and not anr, out["monkey"])
        if alive(): out["pss_kb_end"] = pss()
    section("stability", stability)

    # Host-side parity on the same photos (backend only; after the app's claims so the duplicate index cannot interfere).
    par = []
    for r in st["recog"]:
        h = api("POST", "/v1/identify", token=host, files=[by[r["class"]][0]]); top = name[h["predictions"][0]["vehicle_id"]] if h["predictions"] else None
        par.append(top == r["top1"])
    out["app_vs_backend_top1_agree"] = f"{sum(par)}/{len(par)}"
    t = []
    for _ in range(10):
        t0 = time.perf_counter(); api("POST", "/v1/identify", token=host, files=[by[classes[0]][0]]); t.append(round((time.perf_counter() - t0) * 1000, 1))
    out["backend_identify_ms_from_host"] = t
    out["crash_buffer_mentions_app"] = PKG in sh("logcat", "-d", "-b", "crash")


if __name__ == "__main__":
    try: main()
    finally:
        d = ROOT / "artifacts/emulator"; d.mkdir(parents=True, exist_ok=True); f = d / time.strftime("%Y%m%d-%H%M%S.json")
        f.write_text(json.dumps(out, indent=1)); print("saved", f.relative_to(ROOT))
    fails = [k for k, v in out["checks"].items() if not v["ok"]]
    print(f"{len(out['checks']) - len(fails)} passed, {len(fails)} failed, {len(out['skipped'])} skipped"); sys.exit(bool(fails))
