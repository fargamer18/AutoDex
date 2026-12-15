#!/bin/bash
# APPROVED 2026-12-15 (owner): stage-500 reference-photo crawl (#62) and the larger unknown-car set (#64), from the lists
# written by ml/stage500_select.py (taxonomy/stage500.csv, stage500_unknown.csv). Network only: runs as the LIGHT unit
#   systemd-run --user --unit=autodex-crawl -p Restart=on-failure -p RestartSec=900 ops/stage500_crawl.sh
# Log ops/logs/stage500.log. Resumable: the collector keeps every page and file in data/<set>/collect.db.
# Wikimedia: no contact sent, so the collector keeps to 10 API requests a minute; one media connection, ~1 file/s.
# Licence filter, attribution, uploader round-robin: ml/collect_commons.py. Photographer grouping, dedup, leak checks:
# ml/prepare.py, run afterwards in the guarded intensive unit autodex-stage500-prep (ops/stage500_prepare.sh).
# Disk budget: the photos live in /var/tmp/autodex/data (data/stage500* are links). The crawl pauses (collector stopped,
# progress kept) when /var/tmp would fall below FLOOR_GB free or the sets would exceed BUDGET_GB, and waits for the owner.
set -uo pipefail; cd "$(dirname "$0")/.."; exec >>ops/logs/stage500.log 2>&1
FLOOR_GB=3; BUDGET_GB=1.5; HOME_FLOOR_MB=700; STORE=/var/tmp/autodex/data
say() { echo "$(date -Is) $*"; }
free_gb() { df --output=avail -BM "$1" | tail -1 | tr -dc 0-9 | awk '{printf "%.2f", $1/1024}'; }
used_gb() { du -smL data/stage500 data/stage500u 2>/dev/null | awk '{s+=$1} END {printf "%.2f", s/1024}'; }
mkdir -p "$STORE/stage500" "$STORE/stage500u"
for s in stage500 stage500u; do [ -L data/$s ] || { [ -e data/$s ] && { say "data/$s exists and is not a link"; exit 1; }; ln -s "$STORE/$s" data/$s; }; done
over() {
    awk -v f="$(free_gb /var/tmp)" -v u="$(used_gb)" -v F=$FLOOR_GB -v B=$BUDGET_GB 'BEGIN{exit !(f < F || u > B)}' && return 0
    [ "$(df --output=avail -BM /home | tail -1 | tr -dc 0-9)" -lt $HOME_FLOOR_MB ]
}
collect() {  # set classes per-class candidates
    python3 -u ml/collect_commons.py run --set "$1" --classes "$2" --depth 2 --per-class "$3" --candidates "$4" & pid=$!
    while kill -0 $pid 2>/dev/null; do
        if over; then kill $pid; wait $pid; say "PAUSED for disk: /var/tmp $(free_gb /var/tmp) GB free (floor $FLOOR_GB), sets $(used_gb) GB (budget $BUDGET_GB). Progress kept; free space or raise the budget, then restart the unit."; exit 0; fi
        sleep 30
    done
    wait $pid
}
say "start; /var/tmp $(free_gb /var/tmp) GB free, sets $(used_gb) GB"
for args in "stage500 taxonomy/stage500.csv 30 200" "stage500u taxonomy/stage500_unknown.csv 8 60"; do
    set -- $args
    for i in $(seq 12); do collect "$@"; rc=$?; [ $rc -eq 0 ] && break; say "$1: collector exit $rc, retry in 15 min"; sleep 900; done
    [ $rc -eq 0 ] || { say "$1: collection incomplete after 12 tries"; exit 1; }
    python3 ml/collect_commons.py status --set "$1" --classes "$2" --per-class "$3"
done
say "collection done ($(used_gb) GB); handing over to the guarded preparation unit"
systemctl --user is-active --quiet autodex-stage500-prep || systemd-run --user --unit=autodex-stage500-prep --description="AutoDex stage-500 preparation" -p CPUQuota=500% \
    "$PWD/ops/stage500_prepare.sh" >/dev/null
