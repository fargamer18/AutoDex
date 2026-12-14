#!/bin/sh
# Installs (or removes) a daily systemd user timer for ops/usage_monitor.py. Log: ~/.local/state/autodex/usage.log
set -eu
D=$HOME/.config/systemd/user; R=$(cd "$(dirname "$0")/.." && pwd)
case ${1:-} in
install)
    mkdir -p "$D"
    printf '[Unit]\nDescription=AutoDex free-tier usage check\n[Service]\nType=oneshot\nNice=10\nExecStart=/usr/bin/python3 %s/ops/usage_monitor.py\n' "$R" > "$D/autodex-usage.service"
    printf '[Unit]\nDescription=Daily AutoDex free-tier usage check\n[Timer]\nOnCalendar=daily\nPersistent=true\nRandomizedDelaySec=1h\n[Install]\nWantedBy=timers.target\n' > "$D/autodex-usage.timer"
    systemctl --user daemon-reload; systemctl --user enable --now autodex-usage.timer ;;
remove) systemctl --user disable --now autodex-usage.timer || true; rm -f "$D/autodex-usage.service" "$D/autodex-usage.timer"; systemctl --user daemon-reload ;;
*) echo "usage: $0 install|remove" >&2; exit 2 ;;
esac
