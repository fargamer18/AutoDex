#!/bin/sh
# Daily snapshot with 14-day retention. Run as root from a timer or cron. Copy /var/backups/autodex off the machine as well.
set -eu
D=${BACKUP_DIR:-/var/backups/autodex}; DB=${AUTODEX_DB:-/var/lib/private/autodex/autodex.db}; BIN=${AUTODEX_BIN:-/opt/autodex/autodex-server}
umask 077; mkdir -p "$D"; F="$D/autodex-$(date +%Y%m%d-%H%M%S).db"
AUTODEX_DB="$DB" "$BIN" backup "$F"
gzip "$F"
find "$D" -name 'autodex-*.db.gz' -mtime +14 -delete
