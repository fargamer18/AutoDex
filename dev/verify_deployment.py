#!/usr/bin/env python3
"""End-to-end checks of a deployed AutoDex test backend (one with AUTODEX_TEST_DEPLOYMENT=1: development model, no XP).
Standard library only.

    AUTODEX_TEST_INVITES=code1,code2 python3 dev/verify_deployment.py https://autodex-beta.vercel.app

Needs two single-use invitation codes (the owner makes them: autodex-server add-invite 1). Creates two accounts with
random names and passwords, exercises registration, login, sessions, identify/claim, XP, duplicates, friends, the
leaderboard, shared rate limits and concurrency, then deletes both accounts. Codes, passwords and tokens are never printed.
Uses 4 of the 5 sign-ups an address gets per hour, so run it at most once an hour from one address.
"""
import concurrent.futures as cf, json, os, secrets, statistics, sys, time, urllib.error, urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from seed import png  # noqa: E402

BASE = sys.argv[1].rstrip("/") if len(sys.argv) > 1 else sys.exit(__doc__)
TIMES, FAILS = {}, []


def call(method, path, token=None, body=None, ctype="application/json", label=None):
    data = None if body is None else (body if isinstance(body, bytes) else json.dumps(body).encode())
    r = urllib.request.Request(BASE + path, data=data, method=method)
    if data is not None:
        r.add_header("content-type", ctype)
    if token:
        r.add_header("authorization", "Bearer " + token)
    t = time.perf_counter()
    try:
        with urllib.request.urlopen(r, timeout=60) as resp:
            s, raw = resp.status, resp.read()
    except urllib.error.HTTPError as e:
        s, raw = e.code, e.read()
    TIMES.setdefault(label or f"{method} {path.split('/')[2] if path.count('/') > 1 else path}", []).append(time.perf_counter() - t)
    try:
        return s, json.loads(raw) if raw else None
    except ValueError:
        return s, None


def check(name, ok, detail=""):
    print(f"{'ok  ' if ok else 'FAIL'} {name}" + (f"  ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(name)


def identify(token, rgb, seed):
    b = b"--X\r\ncontent-disposition: form-data; name=\"photo\"; filename=\"a.png\"\r\n\r\n" + png(rgb, seed=seed) + b"\r\n--X--\r\n"
    return call("POST", "/v1/identify", token, b, "multipart/form-data; boundary=X", label="POST identify")


def main():
    invites = [c for c in os.environ.get("AUTODEX_TEST_INVITES", "").split(",") if c.strip()]
    if len(invites) < 2:
        sys.exit("set AUTODEX_TEST_INVITES to two single-use invitation codes")
    check("https", BASE.startswith("https://"))
    s, about = call("GET", "/v1/about")
    check("about: invitation-only, no donation link, development model labelled",
          s == 200 and about["registration"] == "invite" and about["donation_url"] is None and about["model_version"] == "fake-dev" and about.get("development") is True, about)
    check("health", call("GET", "/health")[0] == 200)

    users = [(f"verify_{secrets.token_hex(4)}", secrets.token_urlsafe(18)) for _ in range(2)]
    check("register without a code is refused", call("POST", "/v1/auth/register", body={"username": users[0][0], "password": users[0][1]})[0] == 400)
    check("register with a wrong code is refused", call("POST", "/v1/auth/register", body={"username": users[0][0], "password": users[0][1], "invite": "aaaa-bbbb-cccc"})[0] == 400)
    tok = []
    for (u, p), code in zip(users, invites):
        s, v = call("POST", "/v1/auth/register", body={"username": u, "password": p, "invite": code})
        check(f"register with a code ({u})", s == 201, s)
        tok.append(v["token"] if s == 201 else "")
    s, v = call("POST", "/v1/auth/login", body={"username": users[0][0], "password": users[0][1]})
    check("login", s == 200, s)
    a, b = v["token"], tok[1]
    check("me with the new session", call("GET", "/v1/me", a)[0] == 200)
    for t in (a, b):
        call("PUT", "/v1/me/region", t, {"region": "gcc"})

    s, v = identify(a, (230, 30, 30), seed=101)
    check("identify (development model, labelled)", s == 200 and v["known"] and v.get("development") is True, (s, v))
    sid, car = v["sighting_id"], v["predictions"][0]["vehicle_id"]
    s, c = call("POST", f"/v1/sightings/{sid}/claim", a, {"vehicle_id": car})
    check("development claim is recorded but pays no XP or achievements", s == 200 and c["first_catch"] and c["development"] and c["xp_awarded"] == 0 and c["new_achievements"] == [], (s, c))
    xp_after_claim = c["total_xp"] if s == 200 else None
    check("claiming twice is refused", call("POST", f"/v1/sightings/{sid}/claim", a, {"vehicle_id": car})[0] == 409)
    s, v = identify(b, (230, 30, 30), seed=101)
    s2 = call("POST", f"/v1/sightings/{v['sighting_id']}/claim", b, {"vehicle_id": v["predictions"][0]["vehicle_id"]})[0] if s == 200 else None
    check("someone else's photo is a duplicate", s == 200 and s2 == 409, (s, v if s != 200 else s2))
    s, me = call("GET", "/v1/me", a)
    check("XP is the server's ledger total (zero under the development model)", s == 200 and me["xp"] == xp_after_claim == 0, (me, xp_after_claim))

    # Six claims of one sighting at once: exactly one may succeed.
    s, v = identify(b, (30, 40, 230), seed=202)
    with cf.ThreadPoolExecutor(6) as ex:
        codes = list(ex.map(lambda _: call("POST", f"/v1/sightings/{v['sighting_id']}/claim", b, {"vehicle_id": v["predictions"][0]["vehicle_id"]})[0], range(6)))
    check("concurrent claims: exactly one succeeds", codes.count(200) == 1 and codes.count(409) == 5, codes)
    s, me_b = call("GET", "/v1/me", b)
    check("concurrent claims paid once", s == 200 and me_b["unique_vehicles"] == 1, me_b)

    call("POST", "/v1/friends", a, {"username": users[1][0]})
    check("friend request accepted", call("POST", f"/v1/friends/{users[0][0]}/accept", b)[0] == 204)
    s, lb = call("GET", "/v1/leaderboard", a)
    check("leaderboard holds both friends", s == 200 and {r["username"] for r in lb} == {users[0][0], users[1][0]}, lb)

    s, v = call("POST", "/v1/auth/login", body={"username": users[0][0], "password": users[0][1]})
    s, g = call("GET", "/v1/garage", v["token"])
    check("garage persists across sessions and instances", s == 200 and len(g) == 1 and g[0]["vehicle_id"] == car, g)
    check("sign out everywhere", call("POST", "/v1/auth/logout-all", a)[0] == 204)
    check("old sessions are revoked", call("GET", "/v1/me", a)[0] == 401 and call("GET", "/v1/me", v["token"])[0] == 401)

    codes = [call("POST", "/v1/auth/login", body={"username": users[1][0], "password": "wrong password!"}, label="POST login (wrong)")[0] for _ in range(7)]
    check("login limit: 6 tries per address and account, shared by all instances", codes[:6] == [401] * 6 and codes[6] == 429, codes)

    s, v = call("POST", "/v1/auth/login", body={"username": users[0][0], "password": users[0][1]})
    for (u, p), t in zip(users, (v.get("token") if v else "", b)):
        check(f"delete account {u}", call("DELETE", "/v1/me", t, {"password": p})[0] == 204)
    check("deleted accounts cannot log in", call("POST", "/v1/auth/login", body={"username": users[0][0], "password": users[0][1]})[0] == 401)

    print("\nlatency from this machine (s): route  n  first  median  max")
    for k, v in sorted(TIMES.items()):
        print(f"  {k:24s} {len(v):3d}  {v[0]:.3f}  {statistics.median(v):.3f}  {max(v):.3f}")
    print(f"\n{'all checks passed' if not FAILS else f'{len(FAILS)} failed: ' + ', '.join(FAILS)}")
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
