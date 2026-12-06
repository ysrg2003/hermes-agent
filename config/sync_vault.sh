#!/bin/bash
# Sync Hermes runtime state + credentials registry to the PRIVATE vault repo
# (ysrg2003/hermes-agent-vault). Runs inside the save loop / shutdown flush
# under the git_sync flock. The public repo carries code + non-secret work
# outputs only; the private repo carries state.db (conversations), memory,
# session logs, runtime state and the credentials registry (owner direction
# 2026-12-03: the private repo IS the vault; plaintext accepted there).
# Attachments Hermes caches (cache/documents, images, audio, ...) and the docmd .md files live under
# /cache/ and are never mirrored (owner via main 2026-12-06: his documents are not backed up to GitHub).
# Session/env secrets (.env, auth*) are excluded even here; GitHub Secrets
# remains the runtime store for workflows.
set -u
SRC="$(pwd)"
VAULT_DIR="${HERMES_VAULT_DIR:-$HOME/hermes-vault}"
if [ -z "${HERMES_VAULT_PAT:-}" ]; then
  echo "vault sync: HERMES_VAULT_PAT missing, skipping"
  exit 0
fi
if [ ! -d "$VAULT_DIR/.git" ]; then
  rm -rf "$VAULT_DIR"
  git clone -q "https://x-access-token:${HERMES_VAULT_PAT}@github.com/ysrg2003/hermes-agent-vault.git" "$VAULT_DIR" 2>/dev/null || {
    mkdir -p "$VAULT_DIR"
    git -C "$VAULT_DIR" init -q
    git -C "$VAULT_DIR" remote add origin "https://x-access-token:${HERMES_VAULT_PAT}@github.com/ysrg2003/hermes-agent-vault.git"
  }
fi
git -C "$VAULT_DIR" config user.name "Hermes Agent"
git -C "$VAULT_DIR" config user.email "hermes-bot@users.noreply.github.com"
git -C "$VAULT_DIR" checkout -q -B main 2>/dev/null || true

# A stray copy of the vault clone can appear inside the mirrored tree as
# .hermes-memory/hermes-vault, and it nests itself one level deeper on every
# sync. It is pure bloat (owner via main 2026-12-06: exclude the top-level
# hermes-vault directory). It is deleted here, before rsync, rather than added
# to the rsync exclude list: an exclude also protects the path from --delete,
# so the already-nested copy in the vault would never be removed. With the
# source copy gone, --delete prunes it from the vault. The exact path is
# matched, never a wildcard on "vault"; if the live vault clone itself sat
# there, the delete is skipped.
NEST_SRC="$SRC/.hermes-memory/hermes-vault"
FILES_BEFORE=$(find "$VAULT_DIR" -name .git -prune -o -type f -print 2>/dev/null | wc -l)
if [ -e "$NEST_SRC" ]; then
  NEST_REAL="$(cd "$NEST_SRC" 2>/dev/null && pwd -P)"
  VAULT_REAL="$(cd "$VAULT_DIR" 2>/dev/null && pwd -P)"
  case "$VAULT_REAL/" in
    "$NEST_REAL"/*) SAFE=no ;;
    *) SAFE=yes ;;
  esac
  if [ -z "$NEST_REAL" ] || [ -z "$VAULT_REAL" ] || [ "$SAFE" = no ] || [ -d "$NEST_SRC/.git" ]; then
    echo "vault sync: WARNING .hermes-memory/hermes-vault is, contains or may be the vault clone (or has its own .git), not deleting"
  else
    NEST_LEVELS=$(find "$NEST_SRC" -type d -name hermes-vault 2>/dev/null | awk -F/hermes-vault '{print NF-1}' | sort -n | tail -1)
    echo "vault sync: dropping nested vault copy at .hermes-memory/hermes-vault (nest levels ${NEST_LEVELS:-1})"
    rm -rf "$NEST_SRC"
  fi
fi
# Belt-and-braces: even in the private repo, never store session/env secrets.
printf '%s\n' '.hermes-memory/.env' '.hermes-memory/auth*' > "$VAULT_DIR/.gitignore"
rsync -a --delete --exclude='.env' --exclude='auth*' --exclude='.git' \
  --exclude='browser-profile/' \
  --exclude='.npm/' \
  --exclude='.cache/' \
 --exclude='/cache/' \
  "$SRC/.hermes-memory/" "$VAULT_DIR/.hermes-memory/"
# Redact stray key patterns in narrative .md files; the credentials registry
# is NOT in sanitize.py's globs - it is the designated credential store.
(cd "$VAULT_DIR" && python3 "$SRC/config/sanitize.py") || true
cd "$VAULT_DIR"
git add -A
if ! git diff --staged --quiet; then
  git commit -q -m "vault(hermes): state sync $(date -u +%Y-%m-%dT%H:%M:%SZ)"
  git pull --rebase -X ours -q 2>/dev/null || true
  git push -q origin main 2>&1 || echo "VAULT PUSH FAILED rc=$?"
  echo "vault sync: pushed"
else
  echo "vault sync: no changes"
fi
FILES_AFTER=$(find "$VAULT_DIR" -name .git -prune -o -type f -print 2>/dev/null | wc -l)
MEM_FILES=$(find "$VAULT_DIR/.hermes-memory/memories" -type f 2>/dev/null | wc -l)
LOG_FILES=$(find "$VAULT_DIR/.hermes-memory/session-logs" -type f 2>/dev/null | wc -l)
STATEDB=$([ -f "$VAULT_DIR/.hermes-memory/state.db" ] && echo present || echo MISSING)
echo "vault sync: files before=${FILES_BEFORE:-?} after=$FILES_AFTER memories=$MEM_FILES session-logs=$LOG_FILES state.db=$STATEDB"
