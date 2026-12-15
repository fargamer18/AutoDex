# Temperature guard v2 (2026-12-15)

Owner's requirement after the embedding proof of concept, which reached **103.9 C** and passed 95 C eleven times: begin
reducing at 75 C, throttle at 80, suspend at 85, emergency suspension at 90, resume only after 60 s below 70, keep the
12-minute hourly breaks, watch CPU and GPU, cover every child process, fail safe without readings, never disable hardware
protections, and validate under controlled load before expensive training. All measurements here are on the owner's PC
(Ryzen 7 4800H laptop, GTX 1650 Ti), CPU = k10temp Tctl.

## Why the old guard let the CPU reach 95-104 C

From `ops/logs/thermal.log` (2026-12-15 09:04-09:34, 11 freezes) and this session's tests:

1. **Too slow for this CPU.** It polled every 10 s and lowered the CPU quota one step per poll (1200 -> 800 -> 500 -> 300 %).
   Under all-core load **with boost on, Tctl rose about 40 C in under a second** (first validation attempt: 99 C in the
   same second the load started). No polling interval catches that; the heat has to be prevented, not chased.
2. **Thaw too early.** After a freeze it thawed at 78 C, at the same quota, and the job re-heated past 95 C within 30-60 s
   (e.g. 09:26:49 thawed at 73 C, 09:27:19 critical at 101.5 C).
3. **Boost on.** acpi-cpufreq boost (to 4.3 GHz) was on for every job.
4. **Heat outside its units.** My unguarded ARM64 build and QEMU run during that job heated the CPU while the guard could only
   freeze its own units (102 C, recorded separately).

## What changed (ops/thermal_guard.py, ops/thermal_limits.json)

| Mark | CPU | GPU | Action |
|---|---|---|---|
| reduce | 75 C | 70 C | intensive jobs' CPU quota one step down every 6 s (800 -> 500 -> 300 -> 200 -> 100 %) |
| throttle | 80 C | 75 C | at once to 200 %, to 100 % after 10 s |
| suspend | 85 C | 80 C | intensive jobs frozen (cgroup freezer: all processes and children) |
| emergency | 90 C | 85 C | every guarded job frozen, light ones too; 3 episodes in 30 min stop the intensive jobs |
| resume | below 70 C | below 65 C | for 60 s continuously: thaw at 200 %, then one step up per further 60 s |

- **Boost off before work starts.** `ops/ensure-guard.sh` starts the guard and waits until it has switched boost off (through
  the desktop's own NOPASSWD helper `/usr/local/bin/theme-cpu-boost`); boost is restored when the guard ends. Every launcher
  calls it before its heavy stage. New jobs start at 500 %.
- **Ad-hoc heavy work under the guard.** `ops/guarded.sh NAME command...` runs builds, benchmarks, QEMU and the like as a
  guarded unit, starting the guard first and the unit already capped at 500 %. (Its first version started the unit first: a
  cargo build reached 89.6 C in its first second and was suspended; fixed before any further use.)
- **Fail-safe.** Missing or implausible readings twice in a row (4 s) freeze every guarded job; 5 minutes without readings
  stop the intensive ones (they resume from checkpoints when relaunched). A guard that crashes or is stopped while jobs run
  leaves them frozen; systemd restarts it (Restart=on-failure) and the new instance thaws by the resume rule.
- **Coverage.** Units are discovered by name (autodex-*); the cgroup holds every child process; once a minute the guard checks
  for descendants outside the cgroup and logs any. A unit's own CPUQuota is a ceiling the guard never raises (the emulator's
  200 % stays).
- **Emulator** (android/emu-preflight.sh): never beside heavy jobs; starts only below 75 C; watched by the guard.
- Unchanged: hardware protections, the 12-minute break each hour during training.
- The decisions are a side-effect-free `Policy` class with 15 unit tests (`python3 -m unittest discover -s ops/tests`), also
  run in CI.

## Validation under controlled load (ops/thermal_validate.py)

Load: 16 CPU busy-loop workers, each with a child process of its own (33 processes), plus a CUDA fp16 matmul loop, for
15 minutes, under the real guard; a separate sampler read Tctl every second.

| | Before (09:04-09:34, real job) | After (10:09-10:25, validation load) |
|---|---|---|
| Peak CPU | 103.9 C | **81.9 C** |
| Seconds at or above 85 C | (11 critical events) | **0** |
| Seconds at or above 90 C | | **0** |
| Freezes | 11 | 0 (none needed) |
| Peak GPU | 63 C | 62 C |
| CPU while running, median / p95 | | 68 C / 73 C (870 samples) |
| Mean clock while running | boost to 4.3 GHz | 2.61 GHz (boost off) |

The guard held the load between 200 and 800 % (10 quota changes). Boost was off throughout and back on afterwards.

| Check | Result |
|---|---|
| No child process outside the job's cgroup | pass (33 processes, 0 outside) |
| Freezing stops a busy job | pass: 9 processes, 413 CPU ticks in 2 s running, **0** in 3 s frozen, 418 after thaw |
| Readings lost -> every job frozen | pass, after 3.6 s |
| Readings back but 73 C -> stays frozen | pass (70 s) |
| Thaw needs 60 s below 70 C | pass: thawed after 63 s at 66 C |
| 86 C -> suspended; cool -> resumed | pass |
| Guard stopped while a job runs -> job left frozen | pass |
| Guard ends with the jobs; boost restored | pass |

Raw data: `artifacts/thermal/validation.json` and `load-samples.json` (not in git). The validation records the guard's
sha256; `ops/stage500_gate.sh` refuses to start training if the guard has changed since.

## Limits of this validation

- The synthetic load is CPU-heavier and GPU-lighter than training; the training run itself is the next real test, and its
  report records its peak.
- Tctl near idle on this laptop is about 55-76 C depending on the desktop (Firefox video decode alone keeps it in the 70s),
  so with these marks a guarded job will often wait or run at a low quota. That is the owner's chosen trade.
- Heat from programs outside AutoDex units (browser, games) cannot be throttled; the guard logs the busiest processes when
  it suspends.

## Rerun after one guard change (11:03-11:19)

The network-only crawl was removed from the guarded units: guarding it kept the guard alive, and boost off, for the days a
crawl runs. Because the guard changed, the validation was rerun: every behaviour check passed (boost off throughout, mean
2.74 GHz, **peak 67.4 C** CPU / 61 C GPU, 0 s at or above 85 C; all fail-safe checks). It is nevertheless **recorded as
failed**: the validator read boost "before" while the crawl's earlier guard still held it off (that guard restored boost a
second later), so "restored afterwards" compared against the wrong value. The validator is fixed; the result was not
edited. `ops/stage500_prepare.sh` reruns the validation before the #63 gate whenever no pass is recorded for the current
guard, so the training run still cannot start on an unvalidated guard.
