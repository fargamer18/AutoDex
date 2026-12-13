#!/bin/sh
# Give the Wikimedia collector a contact (a dedicated email address or https URL), then restart only the running collector so
# it picks the contact up. Downloads and checkpoints are kept, and nothing else in the pipeline is touched.
# The pipeline treats the restart as a failed attempt and retries after its 15-minute pause.
set -eu
cd "$(dirname "$0")/.."
[ $# -eq 1 ] || { echo "usage: ops/set-contact.sh ADDRESS"; exit 1; }
COLLECTOR_CONTACT="$1" python3 -c "import sys; sys.path.insert(0, 'ml'); import collect_commons" || exit 1
umask 077; printf '%s\n' "$1" > ops/collector-contact
P=$(python3 -c "import json; r = json.load(open('STATUS.json'))['running']; print(next((v['pid'] for k, v in r.items() if k.startswith('collect_') and 'pid' in v), ''))")
[ -n "$P" ] && kill -TERM "$P" && echo "restarting collector $P; it resumes within about 15 minutes at the faster pace" || echo "no collector running; the next one will use the contact"
