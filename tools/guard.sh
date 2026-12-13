#!/usr/bin/env bash
# Repository guard: keeps secrets, weights, datasets, photos and frozen evaluation files out of commits.
# GitHub Free has no branch protection on a private personal repository, so this script is the safety net.
#
#   tools/guard.sh staged          # pre-commit hook (install once: git config core.hooksPath .githooks)
#   tools/guard.sh range BASE      # every file changed since BASE (CI on pull requests, or before a push)
#   tools/guard.sh all             # the whole tree
#
# Protected files (frozen baselines, sealed/unsupported split definitions) need the owner's approval:
# locally AUTODEX_OWNER_APPROVED=1, on a pull request the label "owner-approved" (CI passes it in the same variable).
set -uo pipefail
cd "$(git rev-parse --show-toplevel)"

case "${1:-staged}" in
  staged) files=$(git diff --cached --name-only --diff-filter=ACMR); show() { git show ":$1"; } ;;
  range)  [ -n "${2:-}" ] || { echo "usage: tools/guard.sh range BASE"; exit 2; }
          files=$(git diff --name-only --diff-filter=ACMR "$2"...HEAD); show() { git show "HEAD:$1"; }
          protected_changes=$(git diff --name-only "$2"...HEAD) ;;
  all)    files=$(git ls-files); show() { cat "$1"; } ;;
  *) echo "usage: tools/guard.sh staged | range BASE | all"; exit 2 ;;
esac
[ "${1:-staged}" = staged ] && protected_changes=$(git diff --cached --name-only)
[ "${1:-staged}" = all ] && protected_changes=""

fail=0
bad() { echo "guard: $*" >&2; fail=1; }

# 1. File types that must never be committed: weights, checkpoints, databases, packages, keys, environment files, photos.
forbidden='\.(onnx|rten|pt|pth|ckpt|safetensors|npz|npy|h5|tflite|bin|param|db|db-wal|db-shm|sqlite3?|apk|aab|jks|keystore|p12|pfx|pem|key|der|jpe?g|heic|heif|dng|raw|mp4|mov|zip|tar|gz|7z)$'
while IFS= read -r f; do
  [ -z "$f" ] && continue
  if echo "$f" | grep -qiE "$forbidden"; then bad "$f: this file type is never committed (weights, data, keys, photos, archives)"; fi
  case "$f" in
    data/*|artifacts/*|third_party/*) bad "$f: datasets and training outputs stay out of git" ;;
    *.env|.env|.env.*|*/.env|*/.env.*) bad "$f: environment files hold secrets" ;;
    *.png|*.webp|*.gif) case "$f" in android/res/*|docs/img/*) ;; *) bad "$f: images only under android/res/ or docs/img/ (no photos of people or plates)" ;; esac ;;
  esac
  case "$(basename "$f")" in
    password|passwords|password.txt|passwords.txt|*.password|*secret*|*credentials*|*.netrc|id_rsa*|id_ed25519*) bad "$f: looks like a secrets file" ;;
  esac
  [ -f "$f" ] && [ "$(wc -c < "$f")" -gt 1048576 ] && bad "$f: over 1 MB; large files do not belong in this repository"
done <<< "$files"

# 2. Secrets in the content of changed text files.
secret='(ghp_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}|gho_[A-Za-z0-9]{30,}|BEGIN [A-Z ]*PRIVATE KEY|AKIA[0-9A-Z]{16}|eyJ[A-Za-z0-9_-]{15,}\.eyJ[A-Za-z0-9_-]{15,}|(TURSO|LIBSQL)_AUTH_TOKEN *= *[^ $]|VERCEL_TOKEN *= *[^ $]|storepass +[^ $"]{8,}|/home/[a-z][a-z0-9_-]*/)'
while IFS= read -r f; do
  [ -z "$f" ] || [ "$f" = tools/guard.sh ] && continue
  hit=$(show "$f" 2>/dev/null | grep -nIE "$secret" | head -3)
  [ -n "$hit" ] && bad "$f: possible secret or personal path:"$'\n'"$hit"
done <<< "$files"

# 3. Frozen and sealed files: changing them silently would invalidate every comparison made so far.
protected='^(baselines/|taxonomy/(pilot_unknown|fresh_unknown|pilot_other|pilot_hardneg)\.csv$)'
if [ "${AUTODEX_OWNER_APPROVED:-0}" != 1 ]; then
  while IFS= read -r f; do
    [ -n "$f" ] && echo "$f" | grep -qE "$protected" && bad "$f: protected (frozen baseline or evaluation split). Needs the owner's approval: see docs/ML-PIPELINE.md"
  done <<< "$protected_changes"
fi

[ $fail = 0 ] && echo "guard: ok" >&2
exit $fail
