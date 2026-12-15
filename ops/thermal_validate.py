#!/usr/bin/env python3
"""Validates ops/thermal_guard.py under controlled load before expensive training (owner's requirement, 2026-12-15).
Run as its own unit, never from a chat session:
    systemd-run --user --unit=autodex-thermal-validate --collect /usr/bin/python3 -u ops/thermal_validate.py [load seconds]
Phase 1 (load): unit autodex-thermaltest = 16 CPU workers, each with a child process (coverage test), plus a CUDA matmul
loop, under the real guard. A sampler here reads Tctl every second (finer than the guard's 2 s) to find true peaks.
Phase 2 (coverage): every worker and child must be inside the unit's cgroup; while frozen their CPU time must not move.
Phase 3 (fail-safe): a guard reading a fake sensor file; readings removed -> jobs frozen; restored but warm -> stay frozen;
cool for 60 s -> thawed; guard stopped while a job runs -> job left frozen.
Writes artifacts/thermal/validation.json and prints a summary. Standard library only (the GPU loop uses the ML venv)."""
import json, os, pathlib, subprocess, sys, time

ROOT = pathlib.Path(__file__).resolve().parents[1]; ART = ROOT / "artifacts/thermal"; ART.mkdir(parents=True, exist_ok=True)
LOG = ROOT / "ops/logs/thermal.log"; VENV = "/var/tmp/autodex/venv/bin/python"; LOAD_S = int(sys.argv[1]) if len(sys.argv) > 1 else 900
sys.path.insert(0, str(ROOT / "ops")); import thermal_guard as g  # importing runs nothing


def sh(*a, **k): return subprocess.run(a, capture_output=True, text=True, **k)
def ctl(*a): return sh("systemctl", "--user", *a)
def active(u): return ctl("is-active", "--quiet", u).returncode == 0
def wait_gone(u, s=120):
    end = time.time() + s
    while active(u) and time.time() < end: time.sleep(1)


WORKER = r'''
import os
for i in range(16):               # 16 workers, each with a child of its own (grandchildren must be covered too)
    if os.fork() == 0:
        os.fork()
        while True: pass
os.wait()
'''
GPU = r'''
import torch, time
a = torch.randn(4096, 4096, device="cuda", dtype=torch.float16)
while True:
    for _ in range(50): b = a @ a
    torch.cuda.synchronize()
'''


def proc_cpu(pids):
    t = 0
    for p in pids:
        try: f = pathlib.Path(f"/proc/{p}/stat").read_text().rsplit(")", 1)[1].split(); t += int(f[11]) + int(f[12])
        except (OSError, IndexError): pass
    return t


def freq_mhz():
    fs = [int(p.read_text()) for p in pathlib.Path("/sys/devices/system/cpu").glob("cpu[0-9]*/cpufreq/scaling_cur_freq")]
    return round(sum(fs) / len(fs) / 1000) if fs else None


def guard_lines(since):
    return [l.rstrip() for l in LOG.read_text().splitlines() if l[:19] >= since] if LOG.exists() else []


def phase_load():
    res = {"seconds": LOAD_S}; since = time.strftime("%F %T")
    for u in ("autodex-thermaltest", "autodex-thermaltest-gpu"): ctl("stop", u); ctl("reset-failed", u)
    ctl("stop", "autodex-thermal"); wait_gone("autodex-thermal", 30); time.sleep(2)
    # Read boost only after any earlier guard has gone: it restores boost on exit (2026-12-15 rerun read it while still off).
    boost0 = g.BOOST.read_text().strip() if g.BOOST.exists() else None
    r = sh(str(ROOT / "ops/ensure-guard.sh")); res["guard_ready"] = r.returncode == 0   # as every launcher does: guard first
    sh("systemd-run", "--user", "--unit=autodex-thermaltest", "--description=AutoDex guard validation CPU load", "/usr/bin/python3", "-c", WORKER)
    if pathlib.Path(VENV).exists():
        sh("systemd-run", "--user", "--unit=autodex-thermaltest-gpu", "--description=AutoDex guard validation GPU load", VENV, "-c", GPU)
    samples, frozen_checks, escaped, end, boost_seen = [], [], set(), time.time() + LOAD_S, set()
    while time.time() < end:
        c, gp = g.cpu(), g.gpu(); fr = g.frozen("autodex-thermaltest")
        samples.append({"t": round(time.time()), "cpu": c, "gpu": gp, "frozen": fr, "mhz": freq_mhz()})
        if g.BOOST.exists(): boost_seen.add(g.BOOST.read_text().strip())
        if len(samples) % 30 == 0: escaped |= set(g.descendants_outside("autodex-thermaltest"))
        if fr and len(frozen_checks) < 5:  # while frozen, the workers' CPU time must stand still
            pids = g.cgroup_pids("autodex-thermaltest"); a = proc_cpu(pids); time.sleep(3)
            if g.frozen("autodex-thermaltest"): frozen_checks.append({"pids": len(pids), "cpu_ticks_in_3s": proc_cpu(pids) - a})
        time.sleep(1)
    pids = g.cgroup_pids("autodex-thermaltest")
    for u in ("autodex-thermaltest", "autodex-thermaltest-gpu"): ctl("stop", u)
    wait_gone("autodex-thermal", 30); time.sleep(2)
    cs = [s["cpu"] for s in samples if s["cpu"] is not None]; gs = [s["gpu"] for s in samples if s["gpu"] is not None]
    run = [s for s in samples if not s["frozen"]]
    res.update({
        "cpu_peak": max(cs), "gpu_peak": max(gs) if gs else None, "seconds_cpu_ge_85": sum(c >= 85 for c in cs),
        "seconds_cpu_ge_90": sum(c >= 90 for c in cs), "seconds_frozen": sum(s["frozen"] for s in samples),
        "cpu_mean_running": round(sum(s["cpu"] for s in run if s["cpu"]) / max(1, len(run)), 1),
        "mhz_mean_running": round(sum(s["mhz"] or 0 for s in run) / max(1, len(run))),
        "processes_in_cgroup_at_end": len(pids), "escaped_children": sorted(escaped), "frozen_cpu_checks": frozen_checks,
        "boost_before": boost0, "boost_values_seen": sorted(boost_seen),
        "boost_after": g.BOOST.read_text().strip() if g.BOOST.exists() else None,
        "guard_still_running_after": active("autodex-thermal"), "guard_log": guard_lines(since)})
    (ART / "load-samples.json").write_text(json.dumps(samples))
    return res


def phase_failsafe():
    res = {}; fake = ART / "fake-sensor.txt"; fake.write_text("60 40"); since = time.strftime("%F %T")
    ctl("stop", "autodex-thermal"); wait_gone("autodex-thermal", 30); ctl("reset-failed", "autodex-thermal")
    sh("systemd-run", "--user", "--unit=autodex-thermaltest", "--description=AutoDex guard validation idle job",
       "/bin/sh", "-c", "sleep 3600 & sleep 3600 & wait")
    sh("systemd-run", "--user", "--unit=autodex-thermal", "-p", "Restart=on-failure", "-p", "RestartSec=5",
       f"--setenv=AUTODEX_THERMAL_FAKE={fake}", "/usr/bin/python3", "-u", str(ROOT / "ops/thermal_guard.py"))
    time.sleep(6); res["frozen_while_readings_ok"] = g.frozen("autodex-thermaltest")
    fake.write_text("none none"); t0 = time.time()
    while not g.frozen("autodex-thermaltest") and time.time() - t0 < 30: time.sleep(0.5)
    res["seconds_to_freeze_after_sensor_loss"] = round(time.time() - t0, 1); res["frozen_after_sensor_loss"] = g.frozen("autodex-thermaltest")
    fake.write_text("73 40"); time.sleep(70); res["frozen_70s_after_readings_back_at_73C"] = g.frozen("autodex-thermaltest")
    fake.write_text("66 40"); t0 = time.time()
    while g.frozen("autodex-thermaltest") and time.time() - t0 < 120: time.sleep(1)
    res["seconds_cool_until_thaw"] = round(time.time() - t0, 1)
    fake.write_text("86 40"); time.sleep(6); res["frozen_at_86C"] = g.frozen("autodex-thermaltest")
    fake.write_text("66 40"); time.sleep(70); res["thawed_after_cool"] = not g.frozen("autodex-thermaltest")
    ctl("stop", "autodex-thermal"); time.sleep(3)
    res["job_frozen_after_guard_stopped"] = g.frozen("autodex-thermaltest")
    ctl("thaw", "autodex-thermaltest"); ctl("stop", "autodex-thermaltest"); fake.unlink()
    # Stopping the guard mid-job froze every intensive unit on purpose (e.g. a waiting autodex-stage500-prep): thaw them
    # and hand them back to a fresh guard.
    left = g.intensive(g.units())
    for u in left: ctl("thaw", u)
    if left: sh(str(ROOT / "ops/ensure-guard.sh")); res["handed_back_to_guard"] = left
    res["guard_log"] = guard_lines(since)
    return res


def main():
    import hashlib
    out = {"guard_sha256": hashlib.sha256((ROOT / "ops/thermal_guard.py").read_bytes()).hexdigest(), "when": time.strftime("%F %T"), "where": "PC (Ryzen 7 4800H laptop, RTX GPU), owner's desktop session idle-ish",
           "limits": g.LIMITS}
    for name, f in (("load", phase_load), ("failsafe", phase_failsafe)):
        try: out[name] = f()
        except Exception as e: out[name] = {"error": repr(e)}
        (ART / "validation.json").write_text(json.dumps(out, indent=1))
    L, F = out["load"], out["failsafe"]
    checks = {
        "CPU never reached the emergency mark (90 C)": L.get("seconds_cpu_ge_90") == 0,
        "no child process outside the job's cgroup": L.get("escaped_children") == [],
        "frozen workers used no CPU": bool(L.get("frozen_cpu_checks")) and all(c["cpu_ticks_in_3s"] == 0 for c in L["frozen_cpu_checks"]) if L.get("seconds_frozen") else True,
        "boost off during the load": L.get("boost_values_seen") in (["0"], ["0", "1"]) and L.get("boost_after") == L.get("boost_before"),
        "guard ended with the jobs": L.get("guard_still_running_after") is False,
        "sensor loss freezes": F.get("frozen_after_sensor_loss") is True and not F.get("frozen_while_readings_ok"),
        "warm readings keep it frozen": F.get("frozen_70s_after_readings_back_at_73C") is True,
        "thaw needs 60 s below 70 C": 58 <= (F.get("seconds_cool_until_thaw") or 0) <= 75,
        "suspend at 86 C and resume after cooling": F.get("frozen_at_86C") is True and F.get("thawed_after_cool") is True,
        "guard stopped mid-job leaves the job frozen": F.get("job_frozen_after_guard_stopped") is True}
    out["checks"] = checks; out["passed"] = all(checks.values())
    (ART / "validation.json").write_text(json.dumps(out, indent=1))
    for k, v in checks.items(): print("PASS" if v else "FAIL", k)
    print("peak CPU", L.get("cpu_peak"), "GPU", L.get("gpu_peak"), "s>=85:", L.get("seconds_cpu_ge_85"), "frozen s:", L.get("seconds_frozen"))


if __name__ == "__main__": main()
