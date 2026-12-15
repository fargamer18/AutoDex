#!/bin/sh
# Sourced by android/emu.sh and android/release-test.sh before the emulator starts (needs say() and the repository as cwd).
# Thermal protection (owner's marks, ops/thermal_limits.json): never beside heavy training, start only below the reduce mark
# (wait up to 10 minutes), and run under ops/thermal_guard.py like every other job.
# (Read hwmon directly: the guard is not imported.)
busy=$(systemctl --user list-units 'autodex-*.service' --state=active --plain --no-legend | awk '{print $1}' \
    | grep -vE '^autodex-(thermal|usage|emu|emu-backend|phone-backend|crawl|poweroff-after-distill)\.service$' | tr '\n' ' ')
[ -z "$busy" ] || { say "heavy jobs running ($busy): the emulator does not run beside them"; exit 1; }
reduce=$(python3 -c "import json;print(json.load(open('ops/thermal_limits.json'))['cpu']['reduce'])")
ctemp() { for h in /sys/class/hwmon/*; do [ "$(cat $h/name)" = k10temp ] && echo $(( $(cat $h/temp1_input) / 1000 )); done | head -1; }
n=0; while t=$(ctemp); [ "${t:-999}" -ge "$reduce" ]; do
    [ $n -ge 120 ] && { say "CPU still at ${t:-no reading} C after 10 minutes (start mark ${reduce} C): not starting"; exit 1; }
    n=$((n+1)); sleep 5; done

