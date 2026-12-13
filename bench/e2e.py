"""End-to-end /v1/identify latency and server memory, one client. Starts its own server on a scratch DB.
Usage: python bench/e2e.py MODEL_DIR PHOTO..."""
import json, os, pathlib, subprocess, sys, tempfile, time, urllib.request
BIN = os.environ.get("CARGO_TARGET_DIR", "/var/tmp/autodex/target") + "/release/autodex-server"
URL = "http://127.0.0.1:8429"
def call(path, body, ct="application/json", tok="", ip="10.0.0.1"):
    r = urllib.request.Request(URL + path, body, {"content-type": ct, "authorization": "Bearer " + tok, "x-forwarded-for": ip})
    return json.load(urllib.request.urlopen(r, timeout=30))
def rss(pid, k): return next(int(l.split()[1]) / 1024 for l in open(f"/proc/{pid}/status") if l.startswith(k))
with tempfile.TemporaryDirectory() as d:
    p = subprocess.Popen([BIN], env={"AUTODEX_DB": d + "/a.db", "AUTODEX_MODEL_DIR": sys.argv[1], "AUTODEX_ADDR": "127.0.0.1:8429", "AUTODEX_TRUST_PROXY": "1", "AUTODEX_THREADS": os.environ.get("AUTODEX_THREADS", "2")}, stderr=subprocess.DEVNULL)
    try:
        for _ in range(100):
            try: urllib.request.urlopen(URL + "/health"); break
            except OSError: time.sleep(0.05)
        print(f"idle RSS {rss(p.pid, 'VmRSS'):.1f} MB")
        for f in sys.argv[2:]:
            img = pathlib.Path(f).read_bytes(); ms = []
            body = b'--X\r\ncontent-disposition: form-data; name="photo"; filename="a"\r\n\r\n' + img + b"\r\n--X--\r\n"
            stamp = time.time_ns() % 10**9  # rotating accounts: 20 identifications per user per 5 minutes; 5 registrations per address, so addresses differ too
            for i in range(200):
                if i % 19 == 0: tok = call("/v1/auth/register", json.dumps({"username": f"u{stamp}_{i}", "password": "benchmark pw"}).encode(), ip=f"10.{stamp % 250}.{stamp // 250 % 250}.{i}")["token"]
                t = time.perf_counter(); r = call("/v1/identify", body, "multipart/form-data; boundary=X", tok); ms.append((time.perf_counter() - t) * 1e3)
            ms.sort(); q = lambda p: ms[int(len(ms) * p)]
            print(f"{pathlib.Path(f).name}: {len(img) / 1e6:.2f} MB, p50 {q(.5):.1f} p95 {q(.95):.1f} p99 {q(.99):.1f} ms, RSS {rss(p.pid, 'VmRSS'):.0f} MB, peak {rss(p.pid, 'VmHWM'):.0f} MB")
    finally: p.terminate(); p.wait()
