#!/usr/bin/env python3
"""Temperature guard for the owner's AutoDex jobs. Runs as the systemd user unit autodex-thermal (start it with
ops/ensure-guard.sh) and exits when no guarded job is left. Standard library only. Safe to import: nothing runs on import.

Limits are the owner's (2026-12-15, ops/thermal_limits.json). CPU = k10temp Tctl, GPU = nvidia-smi; every 2 s.
  >= reduce    (CPU 75)  CPU quota of the intensive jobs drops one step every 6 s   (800 -> 500 -> 300 -> 200 -> 100 %)
  >= throttle  (CPU 80)  at once to 200 %, and to 100 % if still there after 10 s
  >= suspend   (CPU 85)  intensive jobs frozen (cgroup freezer: every child process included)
  >= emergency (CPU 90)  every guarded job frozen, light ones too; three emergencies in 30 min stop the intensive jobs
  Resume: only after every sensor has stayed below resume (CPU 70) for 60 s; jobs thaw at 200 % and gain one step per
  further 60 s below resume. Between resume and reduce nothing changes (hysteresis).
Fail-safe: a missing or implausible reading twice in a row freezes every guarded job until readings are back and cool;
after 5 minutes without readings the intensive jobs are stopped (they resume from their checkpoints when relaunched). If
the guard itself crashes or is stopped while jobs run, it leaves them frozen; systemd restarts it (Restart=on-failure) and
the new instance thaws them by the resume rule. While intensive jobs run, CPU boost is switched off through the desktop's
own helper (/usr/local/bin/theme-cpu-boost, sudoers NOPASSWD) and restored afterwards. Hardware protections are untouched.
Scheduled breaks: after each hour of work the intensive jobs are frozen for 12 minutes, but only while every running task
is a training run (short-time-limit tasks are never paused this way).

Which units: every active autodex-*.service except EXCLUDE. LIGHT units (network, servers) are frozen only in an
emergency or on sensor failure; all others are intensive. Log: ops/logs/thermal.log; state: ops/thermal.json.
"""
import collections, fcntl, json, os, pathlib, signal, subprocess, sys, time

ROOT = pathlib.Path(__file__).resolve().parents[1]; LOG = ROOT / "ops/logs/thermal.log"; OUT = ROOT / "ops/thermal.json"
LIMITS = json.loads((ROOT / "ops/thermal_limits.json").read_text())
STEPS = [None, 800, 500, 300, 200, 100]  # CPU quota in percent of one core; None = no limit
RESUME_STEP = 4                           # thaw at 200 %
START_STEP = 2                            # new jobs start at 500 % and earn more only by staying below the resume mark
GRACE_S = 120                             # wait this long for a job after start, and 30 s after the last one ends
# Not guarded at all. autodex-crawl is network-only (no measurable heat); guarding it would keep the guard, and boost off,
# for the days a crawl runs. Its follow-up preparation unit starts the guard itself.
EXCLUDE = {"autodex-thermal", "autodex-thermal-validate", "autodex-usage", "autodex-poweroff-after-distill", "autodex-crawl"}
LIGHT = {"autodex-emu-backend", "autodex-phone-backend"}
BREAKABLE = ("ml/train.py", "ml/teacher_probe.py", "ml/plates.py train", "ml/embed_poc.py extract", "ml/embed_poc.py heads",
             "ml/embed_poc.py eval", "ml/embed_train.py train")
NOT_BREAKABLE = ("evaluate.py", "select_model", "package_model", "formats.py", "report.py", "bench/", "parity.py", "export.py",
                 "collect_commons", "fetch_plates", "embed_poc.py cost", "prepare.py", "plates.py", "phase2_analysis", "eval")
SANE = (5.0, 125.0)
BOOST = pathlib.Path("/sys/devices/system/cpu/cpufreq/boost"); BOOST_HELPER = "/usr/local/bin/theme-cpu-boost"


def band(t, lim=LIMITS):
    """0 ok, 1 reduce, 2 throttle, 3 suspend, 4 emergency: the worst over the sensors that have a reading."""
    b = 0
    for k, v in t.items():
        if v is None: continue
        for i, name in enumerate(("reduce", "throttle", "suspend", "emergency"), 1):
            if v >= lim[k][name]: b = max(b, i)
    return b


def cool(t, lim=LIMITS): return all(v is None or v < lim[k]["resume"] for k, v in t.items())


class Policy:
    """Decides what to do from the readings; no side effects, so it can be tested with made-up temperatures.
    decide() returns actions: ("quota", step) ("freeze", "intensive"|"all") ("thaw", None) ("stop", "intensive") ("log", msg)."""

    def __init__(self, lim=LIMITS, gpu_expected=False, start_step=START_STEP):
        self.lim, self.gpu_expected, self.in_emergency = lim, gpu_expected, False
        self.step, self.frozen, self.below_since, self.last_change, self.throttle_since = start_step, None, None, -1e9, None
        self.fail_since, self.fails, self.emergencies, self.hold_until, self.stopped = None, 0, collections.deque(), 0, False

    def valid(self, v): return v is not None and SANE[0] <= v <= SANE[1]

    def decide(self, t, now):
        a = []; hold = self.lim["resume_hold_s"]
        missing = [k for k, v in t.items() if not self.valid(v) and (k == "cpu" or self.gpu_expected)]
        if missing:
            self.fails += 1; self.fail_since = now if self.fail_since is None else self.fail_since; self.below_since = None
            if self.fails >= 2 and self.frozen != "all":
                self.frozen = "all"; a += [("freeze", "all"), ("log", f"SENSOR UNAVAILABLE {missing} {t}: every guarded job frozen")]
            if now - self.fail_since >= 300 and not self.stopped:
                self.stopped = True; a += [("stop", "intensive"), ("log", "no readings for 5 min: intensive jobs stopped")]
            return a
        if self.fail_since is not None: a.append(("log", f"readings back {t}"))
        self.fails, self.fail_since = 0, None
        t = {k: (v if self.valid(v) else None) for k, v in t.items()}
        b = band(t, self.lim)
        self.below_since = (now if self.below_since is None else self.below_since) if cool(t, self.lim) else None
        if b >= 4:
            if not self.in_emergency: self.emergencies.append(now)  # count episodes, not polls
            self.in_emergency = True
            while self.emergencies and now - self.emergencies[0] > 1800: self.emergencies.popleft()
            if self.frozen != "all": a += [("freeze", "all"), ("log", f"EMERGENCY {t}: every guarded job frozen")]
            self.frozen, self.step = "all", len(STEPS) - 1
            if len(self.emergencies) >= 3 and not self.stopped:
                self.stopped = True; a += [("stop", "intensive"), ("log", "3 emergencies in 30 min: intensive jobs stopped")]
            return a
        self.in_emergency = False
        if b == 3:
            if not self.frozen: self.frozen = "intensive"; a += [("freeze", "intensive"), ("log", f"SUSPEND {t}: intensive jobs frozen")]
            self.step = max(self.step, RESUME_STEP); return a
        if self.frozen:
            if self.below_since is not None and now - self.below_since >= hold and now >= self.hold_until:
                self.step = max(self.step, RESUME_STEP); self.frozen = None; self.below_since = now
                a += [("quota", self.step), ("thaw", None), ("log", f"resumed at {STEPS[self.step]}% after {hold}s below resume {t}")]
            return a
        if b == 2:
            self.throttle_since = now if self.throttle_since is None else self.throttle_since
            want = RESUME_STEP if now - self.throttle_since < 10 else len(STEPS) - 1
            if self.step < want: self.step = want; self.last_change = now; a += [("quota", want), ("log", f"THROTTLE {t}")]
            return a
        self.throttle_since = None
        if b == 1:
            if self.step < len(STEPS) - 1 and now - self.last_change >= 6:
                self.step += 1; self.last_change = now; a += [("quota", self.step), ("log", f"reduce {t}")]
            return a
        if self.step and self.below_since is not None and now - self.below_since >= hold:
            self.step -= 1; self.below_since = now; self.last_change = now; a += [("quota", self.step), ("log", f"step up {t}")]
        return a


# ---- system side ---------------------------------------------------------------------------------------------------
def ctl(*a): return subprocess.run(["systemctl", "--user", *a], capture_output=True, text=True, timeout=30)
def say(msg): LOG.parent.mkdir(parents=True, exist_ok=True); LOG.open("a").write(time.strftime("%F %T ") + msg + "\n")


def units():
    out = ctl("list-units", "autodex-*.service", "--state=active", "--plain", "--no-legend").stdout.split("\n")
    names = [l.split()[0].removesuffix(".service") for l in out if l.strip()]
    return [n for n in names if n not in EXCLUDE]


def intensive(us): return [u for u in us if u not in LIGHT]


ORIG = {}  # each unit's own CPUQuota (percent or None) when first seen: the guard never raises a unit above it


def own_quota(u):
    if u not in ORIG:
        v = ctl("show", "-p", "CPUQuotaPerSecUSec", "--value", u).stdout.strip()
        try: ORIG[u] = None if v in ("", "infinity") else round(float(v.removesuffix("ms")) / 10 if v.endswith("ms") else float(v.removesuffix("s")) * 100)
        except ValueError: ORIG[u] = None
    return ORIG[u]


def set_quota(u, q):
    o = own_quota(u); q = o if q is None else (q if o is None else min(q, o))
    ctl("set-property", "--runtime", u, f"CPUQuota={q}%" if q else "CPUQuota=")


def cgroup_pids(u):
    cg = ctl("show", "-p", "ControlGroup", "--value", u).stdout.strip(); pids = []
    for f in pathlib.Path(f"/sys/fs/cgroup{cg}").rglob("cgroup.procs") if cg else []:
        try: pids += f.read_text().split()
        except OSError: pass
    return pids


def frozen(u):
    cg = ctl("show", "-p", "ControlGroup", "--value", u).stdout.strip()
    try: return "frozen 1" in pathlib.Path(f"/sys/fs/cgroup{cg}/cgroup.events").read_text()
    except OSError: return False


def descendants_outside(u):
    """Processes descended from the unit's processes that are NOT in its cgroup (would escape freeze and quota)."""
    inside = set(cgroup_pids(u)); parent = {}
    for p in pathlib.Path("/proc").iterdir():
        if p.name.isdigit():
            try: parent[p.name] = (p / "stat").read_text().rsplit(")", 1)[1].split()[1]
            except (OSError, IndexError): pass
    out = []
    for pid in parent:
        q, seen = pid, 0
        while q in parent and q not in inside and seen < 64: q, seen = parent[q], seen + 1
        if q in inside and pid not in inside: out.append(pid)
    return out


def commands(us):
    out = []
    for u in us:
        for p in cgroup_pids(u):
            try: out.append(pathlib.Path(f"/proc/{p}/cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace"))
            except OSError: pass
    return out


def breakable(us):
    c = commands(us); brk = lambda x: any(b in x for b in BREAKABLE)
    return any(brk(x) for x in c) and not any(m in x for x in c if not brk(x) for m in NOT_BREAKABLE)


def cpu():
    try:
        for h in pathlib.Path("/sys/class/hwmon").iterdir():
            if (h / "name").read_text().strip() == "k10temp": return int((h / "temp1_input").read_text()) / 1000
    except (OSError, ValueError): pass
    return None


def gpu():
    try: return float(subprocess.run(["nvidia-smi", "--query-gpu=temperature.gpu", "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=5).stdout.split()[0])
    except (OSError, ValueError, IndexError, subprocess.TimeoutExpired): return None


def read():
    t = {"cpu": cpu(), "gpu": gpu()}
    fake = os.environ.get("AUTODEX_THERMAL_FAKE")  # validation only: a file with "cpu gpu" ("none" = unavailable)
    if fake:
        try: c, g = pathlib.Path(fake).read_text().split()[:2]; t = {"cpu": None if c == "none" else float(c), "gpu": None if g == "none" else float(g)}
        except (OSError, ValueError): t = {"cpu": None, "gpu": None}
    return t


def boost(v):
    r = subprocess.run(["sudo", "-n", BOOST_HELPER, str(v)], capture_output=True, text=True)
    return r.returncode == 0


def top_others():
    """The busiest processes outside the guarded units: heat the guard cannot control (logged at suspend and above)."""
    r = subprocess.run(["top", "-b", "-n2", "-d0.5", "-o", "%CPU", "-w", "200"], capture_output=True, text=True).stdout.split("\n")
    r = r[max(i for i, l in enumerate(r) if l.lstrip().startswith("PID")) + 1:][:5]  # second sample: current, not since boot
    return "; ".join(" ".join(l.split()[i] for i in (0, 8, 11)) for l in r if len(l.split()) > 11)


LOCK = pathlib.Path(os.environ.get("XDG_RUNTIME_DIR", "/tmp")) / "autodex-thermal.lock"


def main():
    # Exclusive lock: a second guard would fight the first over quotas and, on exit, remove the first one's limits.
    fd = os.open(LOCK, os.O_RDWR | os.O_CREAT, 0o600)
    try: fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError: print("another thermal guard holds", LOCK, "- exiting without touching any limit"); return
    os.ftruncate(fd, 0); os.write(fd, str(os.getpid()).encode())
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    poll = LIMITS["poll_s"]; pol = Policy(gpu_expected=gpu() is not None)
    hottest, events, breaks, last_break, quota_now, boost_changed = {"cpu": 0, "gpu": 0}, 0, 0, time.monotonic(), None, False
    # Boost off before anything else: Tctl rises ~40 C in under a second under all-core boost (validation, 2026-12-15),
    # faster than any poll. Launchers call ops/ensure-guard.sh, which waits for this, before their heavy stage.
    if BOOST.exists() and BOOST.read_text().strip() == "1" and boost(0): boost_changed = True; say("CPU boost off")
    (LOCK.with_suffix(".ready")).write_text(str(os.getpid()))
    first = units(); [own_quota(u) for u in first]; started, empty_since = time.monotonic(), None
    if any(frozen(u) for u in first): pol.frozen = "all"; say("started: found frozen jobs, they thaw by the resume rule")
    else: say("started")
    clean = False
    try:
        while True:
            us = units(); heavy = intensive(us)
            if not us:
                empty_since = empty_since or time.monotonic()
                if time.monotonic() - started >= GRACE_S and time.monotonic() - empty_since >= 30: clean = True; break
                time.sleep(poll); continue
            empty_since = None
            # Boost off while intensive work runs; restored when it ends (only if this guard turned it off).
            on = BOOST.exists() and BOOST.read_text().strip() == "1"
            if heavy and on and boost(0): boost_changed = True; say("CPU boost off while intensive jobs run")
            now = time.monotonic(); t = read()
            for k, v in t.items():
                if v is not None: hottest[k] = max(hottest[k], v)
            if now - last_break >= LIMITS["break_every_s"] and not pol.frozen and breakable(heavy):
                say(f"scheduled break of {LIMITS['break_s']}s during training at {t}"); breaks += 1
                pol.frozen, pol.hold_until, last_break = "intensive", now + LIMITS["break_s"], now
                for u in heavy: ctl("freeze", u)
            for act, arg in pol.decide(t, now):
                if act == "log": say(arg); continue
                events += 1
                if act == "freeze":
                    for u in (us if arg == "all" else heavy): ctl("freeze", u)
                    if band(t) >= 3: say("busiest processes: " + top_others())
                elif act == "thaw":
                    for u in us: ctl("thaw", u)
                    if pol.hold_until and now >= pol.hold_until: last_break = time.monotonic(); pol.hold_until = 0
                elif act == "stop":
                    for u in heavy: ctl("thaw", u); ctl("stop", u)
                elif act == "quota": quota_now = None  # applied below
            q = STEPS[pol.step]
            if q != quota_now or heavy != getattr(main, "_last_heavy", None):
                for u in heavy: set_quota(u, q)
                if q != quota_now: say(f"CPU quota now {q or 'unlimited'}%")
                quota_now, main._last_heavy = q, heavy
            escaped = {u: descendants_outside(u) for u in heavy} if int(now) % 60 < poll else {}
            for u, pids in escaped.items():
                if pids: say(f"WARNING {u}: child processes outside its cgroup (not covered): {pids[:10]}")
            tmp = OUT.with_suffix(".tmp"); tmp.write_text(json.dumps({"updated": time.strftime("%F %T"), "now": t, "hottest": hottest,
                "cpu_quota": q, "frozen": pol.frozen, "units": us, "intensive": heavy, "actions": events, "scheduled_breaks": breaks,
                "limits": {k: LIMITS[k] for k in ("cpu", "gpu")}})); tmp.rename(OUT)
            time.sleep(poll)
    finally:
        left = intensive(units())
        if clean or not left:
            for u in units(): ctl("thaw", u); set_quota(u, None)
            say("stopped; limits removed")
        else:
            for u in left: ctl("freeze", u)
            say(f"guard stopping while jobs run: {left} left FROZEN (restart the guard to resume them, or stop them)")
        if boost_changed and boost(1): say("CPU boost restored")
        LOCK.with_suffix(".ready").unlink(missing_ok=True)


if __name__ == "__main__": main()
