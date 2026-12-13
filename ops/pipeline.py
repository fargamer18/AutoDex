#!/usr/bin/env python3
"""Runs the 24-car pilot unattended: collect -> clean -> train -> evaluate -> benchmark -> report. Standard library only.

  ops/start.sh                 start or resume under systemd (survives the terminal; finished tasks are skipped)
  ops/pipeline.py redo TASK    forget TASK and everything after it, then start again
  ops/pipeline.py plan         list tasks

Each task has a timeout and a bounded number of attempts. A failed task stops everything that depends on it and nothing
else. STATUS.json is rewritten by this program every 30 s; full output is in ops/logs/<task>.log.
"""
import datetime, fcntl, json, os, pathlib, shutil, signal, sqlite3, subprocess, sys, threading, time

ROOT = pathlib.Path(__file__).resolve().parents[1]; LOGS = ROOT / "ops/logs"; STATUS = ROOT / "STATUS.json"; W = "/var/tmp/autodex"; PY = f"{W}/venv/bin/python"
CONFIGS = {"small": ["--arch", "mobilenet_v3_small"], "small_other": ["--arch", "mobilenet_v3_small", "--other", "other"], "large_other": ["--arch", "mobilenet_v3_large", "--other", "other", "--bs", "48"]}
SEEDS = (0, 1, 2); H = 3600
ENV = os.environ | {"TORCH_HOME": f"{W}/torch", "CARGO_TARGET_DIR": f"{W}/target", "PYTHONUNBUFFERED": "1", "NO_COLOR": "1"}
MIN_FREE = {str(ROOT): 600 << 20, W: 1500 << 20}  # bytes that must stay free before a task may start


def collect(name, *extra): return ["python3", "-u", "ml/collect_commons.py", "run", "--set", name, *extra]


# name: (lane, depends on, timeout in s, attempts, seconds between attempts, command). One task per lane at a time.
T = {
    "collect_pilot": ("wikimedia", [], 4 * H, 6, 900, collect("pilot")),
    "collect_unknown": ("wikimedia", ["collect_pilot"], 4 * H, 6, 900, collect("unknown", "--classes", "taxonomy/pilot_unknown.csv", "--depth", "1", "--per-class", "60")),
    "collect_other": ("wikimedia", ["collect_unknown"], 6 * H, 6, 900, collect("other", "--classes", "taxonomy/pilot_other.csv", "--depth", "1", "--per-class", "20", "--candidates", "60")),
    "fetch_plates": ("openimages", [], 3 * H, 3, 300, [PY, "ml/fetch_plates.py"]),
    "licence_audit": ("cpu", ["collect_pilot", "collect_unknown", "collect_other", "fetch_plates"], 600, 1, 0, [PY, "ml/licence_audit.py", "pilot", "unknown", "other", "--plates", f"{W}/oi"]),
    "security_tests": ("cpu", [], H, 2, 30, ["sh", "-c", f"cd server && cargo test && cd .. && {PY} -m pytest -q ml/tests"]),
    "build": ("cpu", ["security_tests"], H, 2, 30, ["cargo", "build", "--release", "--bins", "--examples", "--manifest-path", "server/Cargo.toml"]),
    "plates_train": ("gpu", ["fetch_plates"], 5 * H, 3, 60, [PY, "ml/plates.py", "train", "--epochs", "24"]),
    "plates_eval": ("gpu", ["plates_train"], H, 2, 60, [PY, "ml/plates.py", "eval"]),
    "plates_export": ("gpu", ["plates_eval"], 1800, 2, 60, [PY, "ml/plates.py", "export"]),
    **{f"prepare_{s}": ("gpu", [f"collect_{s}"], H, 2, 60, [PY, "ml/prepare.py", "--set", s]) for s in ("pilot", "unknown", "other")},
}
for _c, _a in CONFIGS.items():
    for _s in SEEDS:
        n = f"{_c}_s{_s}"
        T[f"train_{n}"] = ("gpu", ["prepare_pilot", "prepare_unknown", "licence_audit"] + (["prepare_other"] if "--other" in _a else []), 3 * H, 3, 60, [PY, "ml/train.py", "--name", n, "--seed", str(_s), "--epochs", "40", *_a])
        T[f"eval_{n}"] = ("gpu", [f"train_{n}"], 1800, 2, 60, [PY, "ml/evaluate.py", "--name", n])
T |= {
    "select": ("cpu", [f"eval_{c}_s{s}" for c in CONFIGS for s in SEEDS], 300, 1, 0, [PY, "ml/select_model.py", *CONFIGS]),
    "export": ("gpu", ["select", "plates_export"], H, 2, 60, [PY, "ml/package_model.py"]),
    "formats": ("gpu", ["export", "build"], H, 2, 60, [PY, "ml/formats.py"]),
    "bench": ("gpu", ["formats"], H, 2, 60, [PY, "bench/pilot.py"]),
    "apk": ("gpu", ["build"], H, 2, 60, ["sh", "android/verify.sh"]),
    "report": ("cpu", ["bench", "security_tests", "licence_audit"], 300, 1, 0, [PY, "ml/report.py"]),
}

lock = threading.RLock(); stop = threading.Event(); now = lambda: datetime.datetime.now().isoformat(timespec="seconds")


def load():
    s = json.loads(STATUS.read_text()) if STATUS.exists() else {}
    return {"completed": s.get("completed", {}), "errors": {}}


S = {"completed": {}, "errors": {}}; running = {}


def progress():
    out = {"dataset": {}, "training": {}, "latest_checkpoint": None}
    for s in ("pilot", "unknown", "other"):
        try:
            with sqlite3.connect(f"file:{ROOT}/data/{s}/collect.db?mode=ro", uri=True, timeout=2) as c: out["dataset"][s] = {"photos": c.execute("SELECT COUNT(*) FROM files WHERE status='ok'").fetchone()[0], "classes_listed": c.execute("SELECT COUNT(*) FROM classes WHERE done").fetchone()[0]}
        except sqlite3.Error: pass
    out["dataset"]["plates"] = {"photos": sum(1 for _ in pathlib.Path(W, "oi/img").glob("*/*.jpg"))}
    for d in [ROOT / "artifacts/plates"] + [ROOT / f"artifacts/{c}_s{s}" for c in CONFIGS for s in SEEDS]:
        try: out["training"][d.name] = {k: v for k, v in json.loads((d / "log.jsonl").read_text().splitlines()[-1]).items() if k in ("epoch", "loss", "val_top1", "hidden_legible")}
        except (OSError, IndexError, ValueError): pass
    ck = [p for p in (ROOT / "artifacts").glob("*/*.pt")]
    if ck: out["latest_checkpoint"] = str(max(ck, key=lambda p: p.stat().st_mtime).relative_to(ROOT))
    return out


def state():
    done, bad = set(S["completed"]), set(S["errors"]); blocked = set()
    for n, t in T.items():  # T is in dependency order
        if n not in done and any(d in bad or d in blocked for d in t[1]): blocked.add(n)
    return done, bad, blocked


def write(phase=None):
    with lock:
        done, bad, blocked = state(); waiting = [n for n in T if n not in done | bad | blocked and n not in running]
        if phase is None: phase = "running: " + ", ".join(running) if running else "starting"
        if bad: nxt = f"Read ops/logs/{sorted(bad)[0]}.log, fix the cause, then run ops/start.sh (finished tasks are skipped)."
        elif len(done) == len(T): nxt = "Review reports/pilot.md with the owner. Do not go beyond 24 classes before that."
        else: nxt = "None. The pipeline continues by itself; run ops/start.sh if it is not running."
        tmp = STATUS.with_suffix(".tmp")
        tmp.write_text(json.dumps({"updated": now(), "phase": phase, "pipeline_pid": os.getpid(), "unit": "autodex-pilot.service", "running": {k: v for k, v in running.items()},
            "completed": S["completed"], "waiting": waiting, **progress(), "errors": S["errors"], "blocked_by_errors": sorted(blocked), "logs": "ops/logs/", "next_action": nxt,
            "owner_blockers": ["public project URL for the Wikimedia User-Agent", "own street photos, 10 per car", "decision on ImageNet-pretrained weights", "disk space before any larger stage"]}, indent=1)); tmp.rename(STATUS)


def run(name):
    _, _, timeout, attempts, delay, cmd = T[name]; err = ""
    for k in range(1, attempts + 1):
        for p, need in MIN_FREE.items():
            if shutil.disk_usage(p).free < need: err = f"less than {need >> 20} MB free on {p}"; return finish(name, err)
        with (LOGS / f"{name}.log").open("a") as log:
            log.write(f"\n=== {now()} attempt {k}/{attempts}: {' '.join(cmd)}\n"); log.flush(); t = time.monotonic()
            p = subprocess.Popen(cmd, cwd=ROOT, env=ENV, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True)
            with lock: running[name] = {"pid": p.pid, "attempt": k, "started": now(), "log": f"ops/logs/{name}.log"}
            while p.poll() is None and not stop.is_set() and time.monotonic() - t < timeout: stop.wait(2)
            late = p.poll() is None and not stop.is_set()
            if p.poll() is None:
                os.killpg(p.pid, signal.SIGTERM)
                try: p.wait(20)
                except subprocess.TimeoutExpired: os.killpg(p.pid, signal.SIGKILL); p.wait()
            if stop.is_set(): return
            log.write(f"=== {now()} exit {p.returncode}\n")
        if p.returncode == 0: return finish(name, None, round(time.monotonic() - t))
        err = f"timed out after {timeout}s" if late else f"exit code {p.returncode}"
        if k < attempts and stop.wait(delay): return
    finish(name, err)


def finish(name, err, secs=0):
    with lock:
        running.pop(name, None)
        if err is None: S["completed"][name] = {"at": now(), "seconds": secs}
        else:
            f = LOGS / f"{name}.log"; tail = f.read_text(errors="replace").splitlines()[-25:] if f.exists() else []
            S["errors"][name] = {"at": now(), "error": err, "tail": [l[-300:] for l in tail]}
    write()


def main():
    LOGS.mkdir(parents=True, exist_ok=True); hold = (ROOT / "ops/logs/pipeline.lock").open("w")
    try: fcntl.flock(hold, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError: sys.exit("the pipeline is already running")
    S.update(load()); lanes = {}; signal.signal(signal.SIGTERM, lambda *_: stop.set()); signal.signal(signal.SIGINT, lambda *_: stop.set()); last = 0
    while not stop.is_set():
        with lock:
            done, bad, blocked = state()
            for n, t in T.items():
                if n in done | bad | blocked or n in running or not all(d in done for d in t[1]): continue
                if (h := lanes.get(t[0])) and h.is_alive(): continue
                running[n] = {"starting": now()}; lanes[t[0]] = threading.Thread(target=run, args=(n,)); lanes[t[0]].start()
            if not running and not any(h.is_alive() for h in lanes.values()): break
        if time.monotonic() - last > 30: write(); last = time.monotonic()
        stop.wait(2)
    for h in lanes.values(): h.join()
    if stop.is_set(): write("stopped; rerun ops/start.sh to resume"); return 0
    write("finished" if len(S["completed"]) == len(T) else "stopped on errors"); return 0 if len(S["completed"]) == len(T) else 1


if __name__ == "__main__":
    if sys.argv[1:] == ["plan"]:
        for n, t in T.items(): print(f"{n:22s} {t[0]:10s} after {', '.join(t[1]) or '-'}")
    elif sys.argv[1:2] == ["redo"]:
        s = json.loads(STATUS.read_text()); gone = {sys.argv[2]}; assert sys.argv[2] in T
        for n, t in T.items():
            if gone & set(t[1]): gone.add(n)
        s["completed"] = {k: v for k, v in s["completed"].items() if k not in gone}; STATUS.write_text(json.dumps(s, indent=1)); print("will rerun:", ", ".join(sorted(gone)))
    else: sys.exit(main())
