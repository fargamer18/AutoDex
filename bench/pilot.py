"""Server benchmark of the packaged FP16 model with the plate detector: stage timings on large photos, latency, memory and
concurrent load inside 512 MB / 1 CPU and 1 GB / 2 CPU limits. Writes artifacts/pilot/bench.json. Starts and stops its own servers.

Photos are pilot test photos enlarged to phone sizes with sensor-like noise, because the dataset holds 500 px thumbnails."""
import json, os, pathlib, re, subprocess, sys, tempfile, time, urllib.request
import numpy as np
from PIL import Image
sys.path.insert(0, "ml")
from data import load_split

T = os.environ.get("CARGO_TARGET_DIR", "/var/tmp/autodex/target"); SERVE = str(pathlib.Path(os.environ.get("SERVE", "artifacts/pilot/serve_f16")).resolve()); out = {"model": SERVE}; tmp = tempfile.TemporaryDirectory(); D = pathlib.Path(tmp.name)
rng = np.random.default_rng(0); rows = load_split("data/pilot", "test")[:12]; photos = {"1600px": [], "4000px": []}
for i, r in enumerate(rows):
    for k, side in (("1600px", 1600), ("4000px", 4000)):
        im = Image.open(pathlib.Path("data/pilot", r["path"])).convert("RGB"); im = im.resize((side, round(im.height * side / im.width)), Image.BICUBIC); a = np.asarray(im, np.int16)
        f = D / f"{k}_{i}.jpg"; Image.fromarray((a + rng.normal(0, 6, a.shape)).clip(0, 255).astype(np.uint8)).save(f, quality=85); photos[k].append(f)
for k, fs in photos.items():
    r = subprocess.run([f"{T}/release/examples/classify", SERVE], input="".join(f"{f}\tx\n" for _ in range(120 // len(fs)) for f in fs), capture_output=True, text=True, check=True, env=os.environ | {"AUTODEX_THREADS": "1"})
    out[f"stages_{k}"] = {"mean_mb": round(sum(f.stat().st_size for f in fs) / len(fs) / 1e6, 2), "threads": 1} | {m[1]: {"p50": float(m[2]), "p95": float(m[3]), "p99": float(m[4])} for m in re.finditer(r"^(\w+)\s+p50=([\d.]+) p95=([\d.]+) p99=([\d.]+)", r.stderr, re.M)}


def mem(unit):
    pid = subprocess.run(["systemctl", "--user", "show", "-p", "MainPID", "--value", unit], capture_output=True, text=True).stdout.strip(); t = open(f"/proc/{pid}/status").read()
    return {k: round(int(re.search(rf"{f}:\s+(\d+)", t)[1]) / 1024, 1) for k, f in (("rss_mb", "VmRSS"), ("peak_mb", "VmHWM"))}


for label, mb, cpu in (("512MB_1cpu", 512, 100), ("1GB_2cpu", 1024, 200)):
    unit, port = f"autodex-bench-{label.lower().replace('_', '-')}", 8431; res = out[label] = {"errors": {}}
    env = {"AUTODEX_DB": str(D / f"{label}.db"), "AUTODEX_CATALOG": str(pathlib.Path("taxonomy").resolve()), "AUTODEX_MODEL_DIR": SERVE, "AUTODEX_ADDR": f"127.0.0.1:{port}", "AUTODEX_TRUST_PROXY": "1", "AUTODEX_THREADS": str(cpu // 100)}
    subprocess.run(["systemctl", "--user", "stop", unit], capture_output=True)
    subprocess.run(["systemd-run", "--user", "--collect", f"--unit={unit}", "-p", f"MemoryMax={mb}M", "-p", "MemorySwapMax=0", "-p", f"CPUQuota={cpu}%", *[f"--setenv={k}={v}" for k, v in env.items()], f"{T}/release/autodex-server"], check=True, capture_output=True)
    try:
        for _ in range(100):
            try: urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=2); break
            except OSError: time.sleep(.1)
        time.sleep(1); res["idle"] = mem(unit)
        for k in photos:
            for n in (1, 4, 8):
                r = subprocess.run([sys.executable, "bench/load.py", f"http://127.0.0.1:{port}", str(photos[k][0]), str(n), "20"], capture_output=True, text=True, timeout=600)
                m = re.search(r"ok=(\d+) rps=([\d.]+) p50=(\d+)ms p95=(\d+)ms p99=(\d+)ms errors=(.*)", r.stdout)
                if not m: sys.exit(r.stdout + r.stderr)
                res[f"{k}_{n}_clients"] = {"ok": int(m[1]), "rps": float(m[2]), "p50": int(m[3]), "p95": int(m[4]), "p99": int(m[5]), "errors": m[6]} | mem(unit)
            if k == "1600px": res["after_1600px"] = mem(unit)
    finally: subprocess.run(["systemctl", "--user", "stop", unit], capture_output=True)
pathlib.Path("artifacts/pilot/bench.json").write_text(json.dumps(out, indent=1)); print(json.dumps(out, indent=1))
