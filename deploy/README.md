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
tables run once at start from the numbered list in `server/src/lib.rs` (`PRAGMA user_version` records how far a database is).
A migration runs in one transaction: it either completes or leaves the database as it was.

## Settings

| Variable | Default | Meaning |
|---|---|---|
| `AUTODEX_ADDR` | `127.0.0.1:8420` | Listen address. Keep it on loopback behind a TLS proxy or tunnel; never expose the port directly |
| `AUTODEX_DB` | `autodex.db` | SQLite file |
| `AUTODEX_CATALOG` | `taxonomy` | Taxonomy directory |
| `AUTODEX_MODEL_DIR` | unset | `model.onnx` + `labels.json` (+ `plates.onnx`). Without it `/v1/identify` returns 503 |
| `AUTODEX_THREADS` | `2` | Inference threads |
| `AUTODEX_TRUST_PROXY` | `0` | `1` = client address from the last `X-Forwarded-For` entry (only behind your own proxy) |
| `AUTODEX_REQUIRE_INVITE` | `0` | `1` = registration needs an invitation code. **Set it on every server reachable from outside** |
| `AUTODEX_DONATION_URL` | unset | Shown in the app when set |

Commands: `autodex-server make-moderator USERNAME`, `autodex-server backup FILE` (consistent online copy), and
`autodex-server add-invite USES [NOTE]`, which prints a new invitation code once. Only its hash is stored, so give it straight
to the tester.
