"""Concurrent /v1/identify load. Usage: load.py URL PHOTO CLIENTS SECONDS. Each client is its own account.
The server's per-user limit (20 per 5 minutes) applies, so accounts are rotated."""
import json, pathlib, sys, threading, time, urllib.error, urllib.request
url, f, n, secs = sys.argv[1], pathlib.Path(sys.argv[2]).read_bytes(), int(sys.argv[3]), float(sys.argv[4])
body = b'--X\r\ncontent-disposition: form-data; name="photo"; filename="a"\r\n\r\n' + f + b"\r\n--X--\r\n"
ms, errs, lock = [], {}, threading.Lock()
def call(path, b, ct, tok="", ip="10.0.0.1"):
    r = urllib.request.Request(url + path, b, {"content-type": ct, "authorization": "Bearer " + tok, "x-forwarded-for": ip})
    return json.load(urllib.request.urlopen(r, timeout=60))
stamp = time.time_ns() // 1000 % 10**9
def reg(i): return call("/v1/auth/register", json.dumps({"username": f"l{stamp}_{i}", "password": "benchmark pw"}).encode(), "application/json", ip=f"10.{stamp % 200}.{i >> 8 & 255}.{i & 255}")["token"]
toks = [reg(i) for i in range(n * 60)]
end = time.time() + secs
def run(k):
    i = 0
    while time.time() < end:
        t = time.perf_counter()
        try: call("/v1/identify", body, "multipart/form-data; boundary=X", toks[k * 60 + i // 19 % 60])
        except urllib.error.HTTPError as e:
            with lock: errs[e.code] = errs.get(e.code, 0) + 1
        else:
            with lock: ms.append((time.perf_counter() - t) * 1e3)
        i += 1
th = [threading.Thread(target=run, args=(k,)) for k in range(n)]
[t.start() for t in th]; [t.join() for t in th]
ms.sort(); print(f"clients={n} ok={len(ms)} rps={len(ms) / secs:.1f} p50={ms[len(ms) // 2]:.0f}ms p95={ms[len(ms) * 95 // 100]:.0f}ms p99={ms[len(ms) * 99 // 100]:.0f}ms errors={errs}")
