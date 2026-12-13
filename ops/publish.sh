#!/usr/bin/env bash
# Owner tool: keep the private development repository (this one, never pushed), the sanitized publication clone and
# GitHub in step without ever rewriting GitHub history or overwriting a contributor's work. See docs/DEVELOPMENT.md.
#
#   ops/publish.sh status          what changed on each side since the last sync, and any conflicts
#   ops/publish.sh import          bring contributors' merged work from GitHub main into this repository (left uncommitted)
#   ops/publish.sh export          copy committed changes from here into the publication clone, refusing on conflict
#   ops/publish.sh commit "msg"    commit the exported changes in the publication clone (no-reply identity)
#   ops/publish.sh resolved FILE   after merging by hand a file that import reported as changed on both sides
#   ops/publish.sh push            plain push (never --force) after re-checking that GitHub did not move
#
# Conflict rules, per file:
#  - import copies a contributor's change only if our copy is unchanged since the last sync; otherwise it lists the file as
#    unresolved, and export refuses to run until the owner has merged it by hand and marked it resolved.
#  - export copies our change only if the publication copy is still what it was at the last sync (or already equal to ours).
set -euo pipefail
DEV=$(cd "$(dirname "$0")/.." && pwd)
PUB=${AUTODEX_PUBLISH:-$HOME/autodex-publish}
STATE="$PUB/.git/autodex-sync"          # DEV_BASE=<dev commit> PUB_BASE=<publication commit> at the last completed sync
PENDING="$PUB/.git/autodex-sync-pending"
UNRESOLVED="$PUB/.git/autodex-sync-unresolved"   # files import could not bring over; export waits until each is resolved
die() { echo "publish: $*" >&2; exit 1; }
g() { git -C "$1" "${@:2}"; }

[ -d "$PUB/.git" ] || die "no publication clone at $PUB (set AUTODEX_PUBLISH)"
[ "$(g "$PUB" config user.email)" != "$(g "$DEV" config user.email)" ] || die "the publication clone must use the no-reply identity"
[ -f "$STATE" ] || { [ "${1:-}" = init ] || die "no sync state; run: ops/publish.sh init DEV_COMMIT PUB_COMMIT (the last pair known to match)"; }
[ -f "$STATE" ] && . "$STATE"

# Content hash of a file at a commit of the development repository, or of a file on disk; "none" when absent.
blob() { if g "$1" cat-file -e "$2:$3" 2>/dev/null; then g "$1" show "$2:$3" | sha1sum; else echo none; fi; }
file() { if [ -f "$1" ]; then sha1sum < "$1"; else echo none; fi; }
clean() { [ -z "$(g "$1" status --porcelain --untracked-files=no)" ] || die "$1 has uncommitted changes to tracked files"; }
fetch() { g "$PUB" fetch -q origin; }
upstream_new() { [ "$(g "$PUB" rev-list --count HEAD..origin/main)" = 0 ] || return 1; }

# Content-safe check before anything leaves this machine: repository guard plus the owner's own email and home path,
# read from local configuration at run time so they are never written into a file.
scan() {
  local email; email=$(g "$DEV" config user.email || true)
  (cd "$PUB" && tools/guard.sh all) || die "guard failed in the publication clone"
  if [ -n "$email" ] && g "$PUB" grep -nIF "$email" -- . ; then die "the owner's email address appears above"; fi
  if g "$PUB" grep -nIF "$HOME/" -- . ; then die "a local home path appears above"; fi
  g "$PUB" log --format='%ae %ce' origin/main..HEAD | grep -F "${email:-@@none@@}" && die "a commit carries the owner's email" || true
}

case "${1:-status}" in
  init)
    [ $# = 3 ] || die "usage: ops/publish.sh init DEV_COMMIT PUB_COMMIT"
    printf 'DEV_BASE=%s\nPUB_BASE=%s\n' "$(g "$DEV" rev-parse "$2")" "$(g "$PUB" rev-parse "$3")" > "$STATE"; echo "sync state written" ;;

  status)
    fetch
    echo "last sync: dev ${DEV_BASE:0:7}  publication ${PUB_BASE:0:7}"
    echo "GitHub main: $(g "$PUB" rev-parse --short origin/main)  publication clone: $(g "$PUB" rev-parse --short HEAD)" \
         "(behind $(g "$PUB" rev-list --count HEAD..origin/main), ahead $(g "$PUB" rev-list --count origin/main..HEAD))"
    up=$(g "$PUB" diff --name-only "$PUB_BASE" origin/main); mine=$(g "$DEV" diff --name-only "$DEV_BASE" HEAD)
    echo "changed on GitHub since last sync:"; echo "${up:-  (none)}" | sed 's/^/  /'
    echo "changed here since last sync:"; echo "${mine:-  (none)}" | sed 's/^/  /'
    both=$(comm -12 <(echo "$up" | sort) <(echo "$mine" | sort) | grep . || true)
    echo "changed on both sides (merge by hand if contents differ):"; echo "${both:-  (none)}" | sed 's/^/  /' ;;

  import)
    clean "$PUB"; clean "$DEV"; fetch
    [ "$(g "$PUB" rev-list --count origin/main..HEAD)" = 0 ] || die "the publication clone has unpushed commits; push or resolve them first"
    g "$PUB" merge -q --ff-only origin/main
    conflicts=()
    while IFS=$'\t' read -r st f; do
      [ -z "$f" ] && continue
      base=$(blob "$DEV" "$DEV_BASE" "$f"); cur=$(file "$DEV/$f"); new=$(file "$PUB/$f")
      [ "$cur" = "$new" ] && continue
      [ "$cur" = "$base" ] || { conflicts+=("$f"); continue; }
      if [ "$st" = D ]; then rm -f "$DEV/$f"; else mkdir -p "$DEV/$(dirname "$f")"; cp "$PUB/$f" "$DEV/$f"; fi
      echo "imported $st $f"
    done < <(g "$PUB" diff --no-renames --name-status "$PUB_BASE" HEAD)
    printf 'DEV_BASE=%s\nPUB_BASE=%s\n' "$DEV_BASE" "$(g "$PUB" rev-parse HEAD)" > "$STATE"
    [ ${#conflicts[@]} = 0 ] || printf '%s\n' "${conflicts[@]}" >> "$UNRESOLVED"
    [ ${#conflicts[@]} = 0 ] || { printf 'NOT imported (changed here too). Merge each by hand from %s, commit, then: ops/publish.sh resolved FILE...\n' "$PUB"; printf '  %s\n' "${conflicts[@]}"; }
    echo "review with git diff, then commit here: git commit -am 'Import contributor work from GitHub $(g "$PUB" rev-parse --short HEAD)'" ;;

  export)
    clean "$DEV"; clean "$PUB"; fetch
    [ ! -s "$UNRESOLVED" ] || die "unresolved imports (merge by hand, commit, then ops/publish.sh resolved FILE...): $(sort -u "$UNRESOLVED" | tr '\n' ' ')"
    upstream_new || die "GitHub main has commits the publication clone lacks: run ops/publish.sh import first"
    conflicts=(); copied=0
    while IFS=$'\t' read -r st f; do
      [ -z "$f" ] && continue
      # The publication copy must still be what it was at the last sync (contributors' changes arrive through import).
      base=$(blob "$PUB" "$PUB_BASE" "$f"); pub=$(file "$PUB/$f"); ours=$(file "$DEV/$f")
      [ "$pub" = "$ours" ] && continue
      [ "$pub" = "$base" ] || { conflicts+=("$f"); continue; }
      if [ "$st" = D ]; then g "$PUB" rm -q -- "$f"; else mkdir -p "$PUB/$(dirname "$f")"; cp -p "$DEV/$f" "$PUB/$f"; g "$PUB" add -- "$f"; fi
      copied=$((copied + 1)); echo "exported $st $f"
    done < <(g "$DEV" diff --no-renames --name-status "$DEV_BASE" HEAD)
    if [ ${#conflicts[@]} -gt 0 ]; then
      g "$PUB" reset -q --hard HEAD
      printf 'publish: stopped, nothing exported. Changed on GitHub as well as here since the last sync:\n'; printf '  %s\n' "${conflicts[@]}"
      echo "import first (ops/publish.sh import), merge those files by hand here, commit, and export again."; exit 1
    fi
    printf 'NEXT_DEV=%s\n' "$(g "$DEV" rev-parse HEAD)" > "$PENDING"
    scan
    echo "$copied file(s) staged in $PUB. Review: git -C $PUB diff --cached --stat; then ops/publish.sh commit \"message\"" ;;

  resolved)
    shift; [ $# -gt 0 ] || die "usage: ops/publish.sh resolved FILE..."
    for f in "$@"; do grep -qxF -- "$f" "$UNRESOLVED" 2>/dev/null || die "$f is not in the unresolved list"; done
    for f in "$@"; do grep -vxF -- "$f" "$UNRESOLVED" > "$UNRESOLVED.tmp" || true; mv "$UNRESOLVED.tmp" "$UNRESOLVED"; done
    echo "remaining: $(sort -u "$UNRESOLVED" | tr '\n' ' ')" ;;

  commit)
    [ -n "${2:-}" ] || die "usage: ops/publish.sh commit \"message\""
    [ -f "$PENDING" ] || die "nothing exported"
    g "$PUB" commit -q -m "$2" && g "$PUB" log --oneline -1 ;;

  push)
    fetch
    upstream_new || die "GitHub main moved since the export; run ops/publish.sh import, then export again"
    scan
    g "$PUB" push origin HEAD:main      # plain push: GitHub refuses it if it would overwrite anything
    if [ -f "$PENDING" ]; then
      . "$PENDING"; printf 'DEV_BASE=%s\nPUB_BASE=%s\n' "$NEXT_DEV" "$(g "$PUB" rev-parse HEAD)" > "$STATE"; rm -f "$PENDING"
      echo "pushed $(g "$PUB" rev-parse --short HEAD); sync state updated"
    else echo "pushed $(g "$PUB" rev-parse --short HEAD); nothing was exported, sync state unchanged"; fi ;;

  *) die "usage: ops/publish.sh status | import | export | resolved FILE... | commit MSG | push | init DEV PUB" ;;
esac
