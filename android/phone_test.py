"""Bounded end-to-end test on a real phone over adb. Every wait has a limit; nothing keeps running afterwards.
Registers a throwaway account on the development backend, opens the camera, shares a dataset photo into the app, identifies
it three times, and records size, memory, start-up time and latencies. Writes artifacts/phone/<time>.json.
Usage: python3 android/phone_test.py PHONE BACKEND_URL"""
import json, pathlib, random, re, subprocess, sys, time, xml.etree.ElementTree as ET

PHONE, BACKEND = sys.argv[1], sys.argv[2]; PKG = "app.autodex"; out = {"phone": PHONE, "backend": BACKEND, "when": time.strftime("%F %T"), "checks": {}}


def sh(*a, timeout=60, check=True):
    r = subprocess.run(["adb", "-s", PHONE, *a], capture_output=True, text=True, timeout=timeout)
    if check and r.returncode: raise SystemExit(f"adb {' '.join(a)}: {r.stderr.strip()}")
    return r.stdout


def nodes():
    for _ in range(3):
        x = sh("exec-out", "uiautomator", "dump", "/dev/tty", check=False); i = x.find("<?xml")
        if i >= 0: return list(ET.fromstring(x[i:x.rfind(">") + 1]).iter("node"))
        time.sleep(1)
    return []


def find(text, contains=False):
    for n in nodes():
        t = n.get("text", "") or n.get("hint", "") or ""
        if t == text or (contains and text in t): return dict(n.attrib)


def wait(text, secs, contains=True):
    end = time.time() + secs
    while time.time() < end:
        if n := find(text, contains): return n
        time.sleep(1)


def front():
    m = re.search(r"mCurrentFocus=Window\{\S+ \S+ ([\w.]+)", sh("shell", "dumpsys", "window"))
    return m[1] if m else ""


def guard(camera=False):
    """Never tap or type into anything but AutoDex (or the camera it opened): the phone may be in someone's hand."""
    f = front()
    if f != PKG and not (camera and "camera" in f): raise SystemExit(f"stopped: {f or 'nothing'} is in front, not AutoDex. Leave the phone unlocked and untouched, then rerun.")


def tap(n):
    guard()
    x0, y0, x1, y1 = map(int, re.findall(r"\d+", n.get("bounds"))); sh("shell", "input", "tap", str((x0 + x1) // 2), str((y0 + y1) // 2))


def perf(key):
    return [int(v) for v in re.findall(rf"AutoDexPerf.*{key}=(\d+)", sh("logcat", "-d", "-s", "AutoDexPerf:I"))]


def check(name, ok, detail=""):
    out["checks"][name] = {"ok": bool(ok)} | ({"detail": detail} if detail else {}); print(("PASS " if ok else "FAIL ") + name, detail)


apk = sh("shell", "pm", "path", PKG).strip().removeprefix("package:"); out["apk_bytes"] = int(sh("shell", "stat", "-c", "%s", apk))
out["device"] = {k: sh("shell", "getprop", p).strip() for k, p in (("model", "ro.product.model"), ("android", "ro.build.version.release"), ("soc", "ro.soc.model"))}
starts = []
for _ in range(3):
    sh("shell", "am", "force-stop", PKG); time.sleep(1)
    starts.append(int(re.search(r"TotalTime: (\d+)", sh("shell", "am", "start", "-W", "-n", f"{PKG}/.MainActivity"))[1]))
out["cold_start_ms"] = starts; time.sleep(2); guard()
warm = []
for _ in range(3):  # warm: AutoDex sent to the background with Home (only while AutoDex is in front), then brought back
    guard(); sh("shell", "input", "keyevent", "3"); time.sleep(2)
    warm.append(int(re.search(r"TotalTime: (\d+)", sh("shell", "am", "start", "-W", "-n", f"{PKG}/.MainActivity"))[1])); time.sleep(2)
out["warm_start_ms"] = warm; guard()

sh("logcat", "-c")

if wait("Create account", 8, False):
    if (u := find("Server", True)) and BACKEND not in (u.get("text") or ""): check("server pre-filled", False, u.get("text"))
    name = f"phone{random.randrange(10**6)}"
    for hint, value in (("Username", name), ("Password", "phone test pw 123")):
        n = find(hint, True); tap(n); time.sleep(.5); guard(); sh("shell", "input", "text", value)
    guard(); sh("shell", "input", "keyevent", "111"); time.sleep(.5); tap(find("Create account"))
check("backend reachable and signed in", wait("Spot a car", 20))
check("placeholder model labelled", wait("Placeholder model", 10))
out["memory_pss_kb_after_start"] = int(re.search(r"TOTAL PSS:\s+(\d+)", sh("shell", "dumpsys", "meminfo", PKG))[1])

# Camera: AutoDex asks the phone's camera app for a photo, so it needs no camera permission itself. A real shot needs a person.
sh("logcat", "-c")
if b := find("Take photo"):
    tap(b); time.sleep(4); top = sh("shell", "dumpsys", "activity", "activities"); m = re.search(r"topResumedActivity=.*? ([\w.]+)/", top)
    shown = re.findall(r"Displayed ([\w.]+)/\S+ for \S+: \+(\S+)", sh("logcat", "-d", "-s", "ActivityTaskManager:I"))
    check("camera app opens", m and m[1] != PKG, m[1] if m else "")
    out["camera_open_ms"] = shown[-1][1] if shown else None
    guard(camera=True); sh("shell", "input", "keyevent", "4"); time.sleep(2)
check("own camera permission not needed", "android.permission.CAMERA" not in sh("shell", "dumpsys", "package", PKG))

# Share a dataset photo of a class the placeholder knows (a Land Cruiser J200) into the app, then identify it.
photo = next(pathlib.Path("data/pilot/img/toyota-land-cruiser-j200").glob("*.jpg")); dst = "/sdcard/Download/autodex-phone-test.jpg"
sh("push", str(photo), dst); time.sleep(2); uri = None
for _ in range(10):
    q = sh("shell", "content", "query", "--uri", "content://media/external/images/media", "--projection", "_id", "--where", "\"_display_name='autodex-phone-test.jpg'\"", check=False)
    if m := re.search(r"_id=(\d+)", q): uri = f"content://media/external/images/media/{m[1]}"; break
    time.sleep(1)
try:
    check("photo indexed on phone", uri)
    sh("logcat", "-c")
    sh("shell", "am", "start", "-a", "android.intent.action.SEND", "-t", "image/jpeg", "--eu", "android.intent.extra.STREAM", uri, "--grant-read-uri-permission", "-n", f"{PKG}/.MainActivity")
    check("shared photo accepted", wait("Identify", 15, False)); out["sanitize_ms"] = perf("sanitize_ms")
    for i in range(3):
        tap(wait("Identify", 10, False)); r = wait("Is it one of these?", 30, False) or wait("Not recognised", 1, False)
        check(f"identify {i + 1}", r, r.get("text") if r else ""); time.sleep(1); guard(); sh("shell", "input", "keyevent", "4"); time.sleep(2)
    out["identify_roundtrip_ms"] = perf("identify_ms")
    out["memory_pss_kb_after_identify"] = int(re.search(r"TOTAL PSS:\s+(\d+)", sh("shell", "dumpsys", "meminfo", PKG))[1])
finally:
    sh("shell", "rm", "-f", dst, check=False); sh("shell", "content", "delete", "--uri", "content://media/external/images/media", "--where", "\"_display_name='autodex-phone-test.jpg'\"", check=False)
crash = sh("logcat", "-d", "-b", "crash"); check("no crash", PKG not in crash)
d = pathlib.Path("artifacts/phone"); d.mkdir(parents=True, exist_ok=True); f = d / time.strftime("%Y%m%d-%H%M%S.json"); f.write_text(json.dumps(out, indent=1)); print(json.dumps(out, indent=1))
sys.exit(not all(c["ok"] for c in out["checks"].values()))
