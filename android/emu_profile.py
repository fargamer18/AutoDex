"""Profile of AutoDex's photo preparation (Images.sanitize) on the emulator: where the time goes, and how much of it is the
test harness. Run by `TEST=android/emu_profile.py android/emu.sh`. EMULATOR measurements, not ARM64 / Galaxy A55.

The same 8 pilot test-split photos are picked twice through the system photo picker:
  quiet   - after tapping the photo the script only sleeps (no UI dumps), then reads the timings from logcat;
  polled  - as in emu_test.py, which dumps the UI (uiautomator) about once a second while the photo is prepared.
Logged by the app: sanitize_wait_ms (queued behind other work on its single worker thread), sanitize_decode_ms, sanitize_encode_ms,
and sanitize_ms (tap-to-ready, includes redrawing the screen). Writes artifacts/emulator/profile-<time>.json."""
import csv, json, random, re, statistics, time, uuid
import emu_test as E

SER = E.SERIAL; sh = E.sh


def pick(photo, quiet):
    sh("shell", "content", "delete", "--uri", "content://media/external/images/media", check=False)
    nm = f"emu-{uuid.uuid4().hex[:8]}.jpg"; dst = f"/sdcard/Pictures/{nm}"
    sh("push", str(photo), dst); sh("shell", "am", "broadcast", "-a", "android.intent.action.MEDIA_SCANNER_SCAN_FILE", "-d", f"file://{dst}", check=False)
    for _ in range(15):
        if "_id=" in sh("shell", "content", "query", "--uri", "content://media/external/images/media", "--projection", "_id", "--where", f"\"_display_name='{nm}'\"", check=False): break
        time.sleep(1)
    E.tap("Choose from gallery"); tile = None; end = time.time() + 15
    while time.time() < end and not tile:
        tile = next((dict(n.attrib) for n in E.nodes() if n.get("resource-id", "").endswith("id/icon_thumbnail")), None); time.sleep(0.5)
    sh("logcat", "-c"); E.tap(tile)
    if quiet: time.sleep(6)
    else:
        end = time.time() + 15
        while time.time() < end and not E.find("Start over"): time.sleep(0.8)
        time.sleep(1)
    log = sh("logcat", "-d", "-s", "AutoDexPerf:I")
    r = {k: (int(m[1]) if (m := re.search(rf"{k}=(\d+)", log)) else None) for k in ("sanitize_wait_ms", "sanitize_decode_ms", "sanitize_encode_ms", "sanitize_ms")}
    r["px"] = (m[1] if (m := re.search(r"sanitize_px=(\S+)", log)) else None); E.start_over(); return r


def main():
    rows = [r for r in csv.DictReader(open(E.ROOT / "data/pilot/split.csv")) if r["split"] == "test"]
    by = {}; [by.setdefault(r["class"], []).append(E.ROOT / "data/pilot" / r["path"]) for r in rows]
    rnd = random.Random(0); classes = sorted(by); rnd.shuffle(classes); photos = [by[c][0] for c in classes[:8]]
    sh("shell", "am", "start", "-W", "-n", f"{E.PKG}/.MainActivity"); E.wait("Create account", 30); E.set_field(1, f"prof{random.randrange(10**6)}"); E.set_password("emulatorpass123"); E.tap("Create account"); E.wait("Spot a car", 20)
    out = {"label": E.out["label"], "when": time.strftime("%F %T"), "photos": [p.name for p in photos], "bytes": [p.stat().st_size for p in photos]}
    for mode in ("quiet", "polled", "quiet_again"):
        out[mode] = [pick(p, mode != "polled") for p in photos]
    med = lambda k, m: statistics.median([r[k] for r in out[m] if r[k] is not None]) if any(r[k] is not None for r in out[m]) else None
    out["median_ms"] = {m: {k: med(k, m) for k in ("sanitize_wait_ms", "sanitize_decode_ms", "sanitize_encode_ms", "sanitize_ms")} for m in ("quiet", "polled", "quiet_again")}
    f = E.ROOT / "artifacts/emulator" / time.strftime("profile-%Y%m%d-%H%M%S.json"); f.parent.mkdir(parents=True, exist_ok=True); f.write_text(json.dumps(out, indent=1))
    print(json.dumps(out["median_ms"], indent=1)); print("saved", f.relative_to(E.ROOT))


if __name__ == "__main__": main()
