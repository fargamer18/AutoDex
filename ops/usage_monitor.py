#!/usr/bin/env python3
"""Free-tier usage check for the Vercel + Turso test backend. Run once a day by a systemd timer (ops/usage-monitor.sh
install); no LLM, no polling loop. Appends one line per resource to ~/.local/state/autodex/usage.log and raises a desktop
notification when anything passes WARN percent. Reads usage only: it never changes a plan, a budget or billing."""
import json, os, re, subprocess, sys, time, pathlib

WARN = float(os.environ.get("AUTODEX_USAGE_WARN", "50"))
STATE = pathlib.Path.home() / ".local/state/autodex"
VERCEL_DIR = pathlib.Path.home() / ".cache/autodex-vercel"   # linked project directory (deploy/vercel/deploy.sh)

# The CLIs live in ~/.local/bin, which the systemd user manager's PATH does not include (the timer failed daily until 2026-12-15).
ENV = {**os.environ, "PATH": f"{pathlib.Path.home() / '.local/bin'}:{os.environ.get('PATH', '/usr/bin:/bin')}"}

def run(cmd, cwd=None):
    r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=120, env=ENV)
    if r.returncode: raise RuntimeError(f"{cmd[0]} failed: {r.stderr.strip()[:200]}")
    return r.stdout

def vercel():
    d = json.loads(run(["vercel", "billing", "usage", "--json"], cwd=VERCEL_DIR if VERCEL_DIR.exists() else None))
    if d.get("plan") != "hobby": yield ("vercel", "plan", 100.0, f"plan is {d.get('plan')}, expected hobby")
    for a in d.get("allowances", []):
        yield ("vercel", a["name"], float(a.get("percentUsed") or 0), f"{a['used']:.4g}/{a['included']:.4g} {a['unit']}, overage {a.get('overage')}")

def turso():
    out = run(["turso", "plan", "show"])
    if "Overages disabled" not in out: yield ("turso", "overages", 100.0, "overages are not disabled")
    for line in out.splitlines():
        m = re.match(r"(\S[\w ]*?)\s{2,}(\S.*?)\s{2,}(\S.*?)\s{2,}(\d+)%", line)
        if m: yield ("turso", m[1].strip(), float(m[4]), f"{m[2]}/{m[3]}")

def main():
    STATE.mkdir(parents=True, exist_ok=True)
    now, rows, errors = time.strftime("%Y-%m-%dT%H:%M:%S"), [], []
    for f in (vercel, turso):
        try: rows += list(f())
        except Exception as e: errors.append(f"{f.__name__}: {e}")
    with open(STATE / "usage.log", "a") as log:
        for s, name, pct, detail in rows: log.write(f"{now}\t{s}\t{name}\t{pct:.2f}%\t{detail}\n")
        for e in errors: log.write(f"{now}\terror\t{e}\n")
    # Turso counts the location limit (2 of 3 used) as a percentage; it is a count, not consumption.
    hot = [r for r in rows if r[2] >= WARN and r[1] != "locations"]
    msg = "; ".join(f"{s} {n} {p:.0f}%" for s, n, p, _ in hot) + ("; " if hot and errors else "") + "; ".join(errors)
    if msg:
        subprocess.run(["notify-send", "-u", "critical", "AutoDex free-tier usage", msg], check=False)
        print(msg, file=sys.stderr)
    print(f"{len(rows)} readings, {len(hot)} above {WARN:.0f}%, {len(errors)} errors")
    return 1 if (hot or errors) else 0

if __name__ == "__main__": sys.exit(main())
