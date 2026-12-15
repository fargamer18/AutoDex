"""Signed release APK against the deployed test backend, on the Android emulator (approved by the owner 2026-12-14).

    AUTODEX_TEST_INVITES=code1,code2 RED_PHOTO=/path/red.jpg APK_RELEASE=... APK_NEXT=... APK_DEV=... \
        python3 android/release_test.py SERIAL https://<test-backend>

Run by android/release-test.sh, which starts a clean emulator. Checks, in order:
  1. the release APK (version code 100, release key) installs on a clean device;
  2. the login screen has no server filled in, refuses http:// and loopback addresses, and HTTPS works;
  3. registration without an invitation is refused, with one it works; the alpha label and the development-model note show;
  4. update compatibility: the release candidate (higher version code, same key) installs over the draft and keeps the
     session; a development build (different key) is refused by Android. Steps 5-7 run on the candidate;
  5. identify answers through the development model, labelled; a claim is recorded with +0 XP and the warning; Me shows 0 XP;
  6. log out returns to the login screen; log in again restores the garage from the server;
  7. delete account (password asked again); the deleted account cannot log in.
Codes, passwords and tokens are never printed. EMULATOR run: no performance figure here is a phone figure."""
import os, random, re, subprocess, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import emu_test as E
from emu_test import check, skip, tap, wait, find, sh, set_field, set_password, nodes, edits, section, out, PKG

out["suite"] = "release"
URL = E.BACKEND
codes = [c for c in os.environ.get("AUTODEX_TEST_INVITES", "").split(",") if c]
user, pw = f"rel{random.randrange(10**6)}", "releasepass1234"


def button(label):
    """A dialog or screen button by its label, case ignored (dialog buttons may be upper-cased by the theme)."""
    for n in reversed(nodes()):
        if (n.get("text") or "").strip().lower() == label.lower() and n.get("clickable") == "true": return dict(n.attrib)
    return None


def install(apk, replace=True):
    r = subprocess.run(["adb", "-s", E.SERIAL, "install"] + (["-r"] if replace else []) + [apk], capture_output=True, text=True, timeout=180)
    return r.returncode == 0, (r.stdout + r.stderr).strip().splitlines()[-1] if (r.stdout + r.stderr).strip() else ""


def version_code(): return (re.search(r"versionCode=(\d+)", sh("shell", "dumpsys", "package", PKG)) or [None, None])[1]


def apk_version(apk):
    bt = os.environ.get("BUILD_TOOLS", "/opt/android-sdk/build-tools/36.1.0")
    out = subprocess.run([f"{bt}/aapt2", "dump", "badging", apk], capture_output=True, text=True).stdout
    return re.search(r"versionCode='(\d+)'", out).group(1)


def try_server(addr):
    set_field(0, addr); set_field(1, user); set_password(pw); tap("Create account"); time.sleep(4)
    return bool(find("Spot a car"))


def main():
    ok, msg = install(os.environ["APK_RELEASE"], replace=False)
    check("release APK installs on a clean device", ok, msg)
    check("version code 100", version_code() == "100", version_code())
    sh("shell", "am", "start", "-n", f"{PKG}/.MainActivity"); time.sleep(3)

    def login_screen():
        wait("Create account", 20)
        check("no server pre-filled in a release build", (edits()[0].get("text") or "").startswith("Server"), edits()[0].get("text"))
        check("alpha label on the login screen", wait("Experimental alpha", 5, True)[0])
        check("http:// server refused", not try_server(URL.replace("https://", "http://")))
        check("loopback http://127.0.0.1 refused", not try_server("http://127.0.0.1:8420"))
        check("registration without an invitation refused", not try_server(URL))
        if not codes: skip("registration with an invitation", "no AUTODEX_TEST_INVITES given"); return
        E.type_into("Invitation code", codes[0])
        tap("Create account")
        check("registration with an invitation (HTTPS)", wait("Spot a car", 30)[0])
        check("development-model note shown", wait("Development fake model", 15, True)[0])
    section("login", login_screen)
    def update(signed_in=True):
        """Install checks need no account; only "session kept" does, so without an invitation the rest still runs."""
        if not os.environ.get("APK_NEXT"): skip("update 100 -> 101", "no APK_NEXT"); return
        ok, msg = install(os.environ["APK_NEXT"])
        want = apk_version(os.environ["APK_NEXT"])  # the candidate's own version code (101 before, 102 for 0.1.2-alpha)
        check(f"release candidate {want} (same key) installs over draft 100", ok and version_code() == want, f"{msg}; installed {version_code()}")
        sh("shell", "am", "start", "-n", f"{PKG}/.MainActivity"); time.sleep(4)
        if signed_in: check("session kept across the update", wait("Spot a car", 20)[0])
        else: skip("session kept across the update", "no account (no AUTODEX_TEST_INVITES given)")
        if not os.environ.get("APK_DEV"): skip("development build over release", "no APK_DEV"); return
        ok, msg = install(os.environ["APK_DEV"])
        check("development build (other key) refused over the release", not ok and "INCOMPATIBLE" in msg.upper(), msg)
    if not find("Spot a car"):
        section("update", lambda: update(signed_in=False)); return
    section("update", update)


    def catch():
        if not os.environ.get("RED_PHOTO"): skip("development claim", "no RED_PHOTO"); return
        check("photo added through the picker", E.capture(os.environ["RED_PHOTO"]))
        t, preds, secs = E.identify(); out["identify_seconds_emulator_to_vercel"] = round(secs, 2)
        check("identify answered through Vercel", t, t)
        check("development warning on the result", find("Development model", True))
        if t != "Is it one of these?" or not preds: check("development model offered a car", False, t); return
        tap(E.scroll_to(preds[0])); tap("Add to garage")
        t, _ = wait(["New catch!", "Caught again"], 30)
        check("claim recorded", t, t)
        check("claim pays no XP (+0 XP shown)", find("+0 XP", True))
        check("no-XP warning shown", find("no XP or achievements", True))
        tap("Spot another"); wait("Spot a car", 10)
        tap("Me"); wait("Log out", 15)
        lvl = find("Level", True)
        check("Me shows 0 XP", lvl and re.search(r"\b0 XP", lvl.get("text") or ""), lvl.get("text") if lvl else "")
        tap("Garage"); check("garage lists the catch", wait(list(preds[0].split("  ")[:1]), 15, True)[0])
    section("catch", catch)

    def logout_login():
        tap("Me"); wait("Log out", 15); tap(E.scroll_to("Log out")); time.sleep(2)
        if b := button("Log out"): tap(b)   # confirmation when photos are on the phone
        check("log out returns to the login screen", wait("Create account", 15)[0])
        set_field(0, URL); set_field(1, user); set_password(pw); tap("Log in")
        check("log in again", wait("Spot a car", 30)[0])
    section("logout and login", logout_login)

    def delete():
        tap("Me"); wait("Log out", 15); tap(E.scroll_to("Delete account")); time.sleep(2)
        pwbox = next((dict(n.attrib) for n in nodes() if n.get("class") == "android.widget.EditText"), None)
        if pwbox: tap(pwbox); time.sleep(0.3); sh("shell", "input", "text", pw)
        if b := button("Delete"): tap(b)
        check("account deleted, back to login", wait("Create account", 20)[0])
        set_field(0, URL); set_field(1, user); set_password(pw); tap("Log in"); time.sleep(5)
        check("deleted account cannot log in", not find("Spot a car"))
    section("delete", delete)


if __name__ == "__main__":
    try: main()
    finally:
        E.out["summary"] = {"passed": sum(v["ok"] for v in out["checks"].values()), "failed": sum(not v["ok"] for v in out["checks"].values()), "skipped": len(out["skipped"])}
        f = E.ROOT / "artifacts/emulator" / f"release-{time.strftime('%Y%m%d-%H%M%S')}.json"; f.parent.mkdir(parents=True, exist_ok=True)
        import json; f.write_text(json.dumps(out, indent=1)); print("saved", f)
        print(f"{out['summary']['passed']} passed, {out['summary']['failed']} failed, {out['summary']['skipped']} skipped")
        sys.exit(1 if out["summary"]["failed"] else 0)
