# Deployment

Nothing has been deployed and no cloud resource has been created.

1. `deploy/build-arm64.sh` produces a static binary that needs nothing installed on the server.
2. Copy to the host: the binary to `/opt/autodex/`, `taxonomy/` to `/opt/autodex/taxonomy/`, and `model.onnx` with `labels.json`
   to `/opt/autodex/model/`.
3. Install `autodex.service`, then `systemctl enable --now autodex`. The service has a 400 MB memory limit and no root rights.
4. Put Caddy in front using `Caddyfile`. Open ports 80 and 443 only, never 8420.
5. `AUTODEX_DB=/var/lib/private/autodex/autodex.db /opt/autodex/autodex-server make-moderator NAME`.

**Backup:** run `backup.sh` daily. It snapshots the live database safely.
**Restore:** stop the service, `gunzip` a snapshot over `autodex.db`, delete `autodex.db-wal` and `autodex.db-shm`, start it again.
**Upgrade:** back up, replace the binary, restart. New tables and indexes are created if missing, and changes to existing
tables run once at start from the numbered list in `server/src/lib.rs` (the `meta` table and `PRAGMA user_version` record how far a database is; `autodex-server migrate` does the same by hand).
A migration runs in one transaction: it either completes or leaves the database as it was.

## Settings

Environment variables and commands: [docs/DEPLOYMENT.md](../docs/DEPLOYMENT.md#settings). Hosting options and the Vercel +
Turso investigation are there as well.
