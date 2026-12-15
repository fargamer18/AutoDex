#!/usr/bin/env python3
"""Keeps the pilot pipeline cool. Runs beside it as autodex-thermal and exits when the pipeline stops. Standard library only.

Every 10 s it reads the CPU (k10temp Tctl) and the NVIDIA GPU. Hot: the pipeline's CPU share is cut a step (1200% -> 800%
-> 500% -> 300%), which also slows how fast the GPU is fed. Cool for a minute: one step back. Critical: the whole pipeline is
frozen until both temperatures fall below the "cool" mark, at most 10 minutes at a time. Every change is logged in
ops/logs/thermal.log; the latest readings and the hottest seen are in ops/thermal.json.

Scheduled breaks: after each hour of work the pipeline is frozen for BREAK seconds, but only while every running task is a
training run (3-hour limit, about 40 minutes of work), so no short task can time out and no benchmark is disturbed. If a
break falls due during another task, it waits until training is running again.
"""
import fcntl, json, os, pathlib, subprocess, sys, time

UNITS = ("autodex-pilot", "autodex-phase2", "autodex-hardneg", "autodex-teacher", "autodex-fresh", "autodex-distill", "autodex-plates-scratch", "autodex-embed"); ROOT = pathlib.Path(__file__).resolve().parents[1]; LOG = ROOT / "ops/logs/thermal.log"; OUT = ROOT / "ops/thermal.json"
STEPS = [None, 1200, 800, 500, 300]  # CPU quota in percent of one core; None = no limit
HOT = {"cpu": 88, "gpu": 80}; CRITICAL = {"cpu": 95, "gpu": 87}; COOL = {"cpu": 78, "gpu": 70}
MAX_FREEZE = 600
EVERY, BREAK = 3600, 720
BREAKABLE = ("ml/train.py", "ml/teacher_probe.py", "ml/plates.py train", "ml/embed_poc.py extract", "ml/embed_poc.py heads", "ml/embed_poc.py eval")  # a break needs a training run (3- to 4-hour limits) and nothing with a short time limit
NOT_BREAKABLE = ("evaluate.py", "select_model", "package_model", "formats.py", "report.py", "bench/", "parity.py", "export.py",
                 "collect_commons", "fetch_plates", "embed_poc.py cost", "prepare.py", "plates.py", "phase2_analysis")


def active(): return [u for u in UNITS if ctl("is-active", "--quiet", u).returncode == 0]


def commands():
    out = []
    for u in active():
        cg = ctl("show", "-p", "ControlGroup", "--value", u).stdout.strip()
        try: pids = pathlib.Path(f"/sys/fs/cgroup{cg}/cgroup.procs").read_text().split()
        except OSError: continue
        for p in pids:
            try: out.append(pathlib.Path(f"/proc/{p}/cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace"))
            except OSError: pass
    return out


def breakable():
    c = commands()
    brk = lambda x: any(b in x for b in BREAKABLE)
    return any(brk(x) for x in c) and not any(m in x for x in c if not brk(x) for m in NOT_BREAKABLE)


def each(*a):
    for u in active(): ctl(*a[:-1], u, *a[-1:]) if a[0] == "set-property" else ctl(*a, u)


def cpu():
    for h in pathlib.Path("/sys/class/hwmon").iterdir():
        if (h / "name").read_text().strip() == "k10temp": return int((h / "temp1_input").read_text()) / 1000


def gpu():
    try: return float(subprocess.run(["nvidia-smi", "--query-gpu=temperature.gpu", "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=10).stdout.split()[0])
    except (OSError, ValueError, IndexError, subprocess.TimeoutExpired): return None


def ctl(*a): return subprocess.run(["systemctl", "--user", *a], capture_output=True, text=True, timeout=30)
def say(msg): LOG.parent.mkdir(parents=True, exist_ok=True); LOG.open("a").write(time.strftime("%F %T ") + msg + "\n")
def quota(i): each("set-property", "--runtime", f"CPUQuota={STEPS[i] or ''}" + ("%" if STEPS[i] else "")); say(f"CPU quota now {STEPS[i] or 'unlimited'}%")


LOCK = pathlib.Path(os.environ.get("XDG_RUNTIME_DIR", "/tmp")) / "autodex-thermal.lock"


def main():
    # Exclusive lock: a second guard would fight the first over quotas and, on exit, remove the first one's limits.
    fd = os.open(LOCK, os.O_RDWR | os.O_CREAT, 0o600)
    try: fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError: print("another thermal guard holds", LOCK, "- exiting without touching any limit"); return
    os.ftruncate(fd, 0); os.write(fd, str(os.getpid()).encode())
    step, cool_since, hottest, events, breaks, last_break = 0, None, {"cpu": 0, "gpu": 0}, 0, 0, time.monotonic()
    say("started")
    try:
        while active():
            t = {"cpu": cpu(), "gpu": gpu()}; now = time.monotonic()
            for k, v in t.items():
                if v is not None: hottest[k] = max(hottest[k], v)
            over = lambda lim: any(v is not None and v >= lim[k] for k, v in t.items())
            if now - last_break >= EVERY and breakable():
                say(f"scheduled break of {BREAK}s during training at {t}"); each("freeze"); breaks += 1
                try:
                    end = now + BREAK
                    while time.monotonic() < end: time.sleep(10)
                finally: each("thaw")
                last_break = time.monotonic(); say(f"break over at {{'cpu': {cpu()}, 'gpu': {gpu()}}}"); continue
            if over(CRITICAL):
                say(f"CRITICAL {t}: freezing the pipeline"); each("freeze"); events += 1; end = now + MAX_FREEZE
                while time.monotonic() < end:
                    time.sleep(10); t = {"cpu": cpu(), "gpu": gpu()}
                    if not over(COOL): break
                each("thaw"); say(f"thawed at {t}")
                if step < len(STEPS) - 1: step += 1; quota(step)
                cool_since = None
            elif over(HOT):
                if step < len(STEPS) - 1: step += 1; quota(step); events += 1
                cool_since = None
            elif step and not over(COOL):
                cool_since = cool_since or now
                if now - cool_since >= 60: step -= 1; quota(step); cool_since = None
            else: cool_since = None
            tmp = OUT.with_suffix(".tmp"); tmp.write_text(json.dumps({"updated": time.strftime("%F %T"), "now": t, "hottest": hottest, "cpu_quota": STEPS[step], "throttle_events": events, "scheduled_breaks": breaks, "limits": {"hot": HOT, "critical": CRITICAL, "cool": COOL}})); tmp.rename(OUT)
            time.sleep(10)
    finally:
        for u in UNITS: ctl("thaw", u); ctl("set-property", "--runtime", u, "CPUQuota=")
        say("stopped; limits removed")


if __name__ == "__main__": main()
