#!/usr/bin/env python3
"""Fill a development server with demo accounts and catches. Standard library only; needs dev/run-server.sh running.

    python3 dev/seed.py [http://127.0.0.1:8420]

Creates alice, bob and carol (password "development only 1"), makes them friends, and has each catch a few cars by sending
synthetic single-colour photos to the fake model (colour picks the car). Never point this at a real server: it refuses
unless the server reports the fake model.
"""
import json, struct, sys, urllib.error, urllib.request, zlib

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8420").rstrip("/")
PW = "development only 1"


def call(method, path, token=None, body=None, ctype="application/json"):
    data = None if body is None else (body if isinstance(body, bytes) else json.dumps(body).encode())
    r = urllib.request.Request(BASE + path, data=data, method=method)
    if data is not None:
        r.add_header("content-type", ctype)
    if token:
        r.add_header("authorization", "Bearer " + token)
    try:
        with urllib.request.urlopen(r) as resp:
            raw = resp.read()
            return resp.status, (json.loads(raw) if raw else None)
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"null")


def png(rgb, w=320, h=240, seed=1):
    """A PNG of one colour in a pattern of light and dark 40 px cells. Scaling keeps the hue, so the fake model's answer
    stays the colour's car; the pattern differs per seed, so each photo has its own perceptual hash and is not a duplicate."""
    def cell(x, y):
        k = ((x // 40) * 31 + (y // 40) * 17 + 1) * (seed * 2654435761 | 1)
        return 1.0 if (k >> 13) & 1 else 0.55
    rows = b"".join(b"\0" + bytes(int(c * cell(x, y)) for x in range(w) for c in rgb) for y in range(h))
    chunk = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b"")


def identify(token, rgb, seed):
    b = b"--X\r\ncontent-disposition: form-data; name=\"photo\"; filename=\"a.png\"\r\n\r\n" + png(rgb, seed=seed) + b"\r\n--X--\r\n"
    return call("POST", "/v1/identify", token, b, "multipart/form-data; boundary=X")


def main():
    s, about = call("GET", "/v1/about")
    if s != 200 or about.get("model_version") != "fake-dev":
        sys.exit(f"refusing: {BASE} is not a development server with the fake model ({s} {about})")
    tokens = {}
    for name in ("alice", "bob", "carol"):
        s, v = call("POST", "/v1/auth/register", body={"username": name, "password": PW})
        if s == 409:
            s, v = call("POST", "/v1/auth/login", body={"username": name, "password": PW})
        tokens[name] = v["token"]
        call("PUT", "/v1/me/region", tokens[name], {"region": "gcc"})
    call("POST", "/v1/friends", tokens["alice"], {"username": "bob"})
    call("POST", "/v1/friends", tokens["bob"], {"username": "alice"})
    call("POST", "/v1/friends", tokens["alice"], {"username": "carol"})
    colours = [(230, 30, 30), (30, 200, 40), (30, 40, 230), (230, 200, 30), (200, 30, 200), (30, 200, 200)]
    for i, (name, t) in enumerate(tokens.items()):
        for k, rgb in enumerate(colours[i: i + 3 + i]):
            s, v = identify(t, rgb, seed=1 + 10 * i + k)
            if s == 200 and v["known"]:
                s, c = call("POST", f"/v1/sightings/{v['sighting_id']}/claim", t, {"vehicle_id": v["predictions"][0]["vehicle_id"]})
                print(f"{name}: {v['predictions'][0]['vehicle_id']} -> {s} {c}")
    print(f"done. Log in as alice, bob or carol with password {PW!r}")


if __name__ == "__main__":
    main()
