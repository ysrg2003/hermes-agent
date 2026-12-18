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
# Start every sync at the remote head (owner via main 2026-12-17). A push the remote rejects left
# the rejected commit in the clone, and each later tick stacked another one on top, so every retry
# carried the same refused content and the vault stayed frozen while the loop reported work. From
# here a failed tick costs nothing: the next tick re-copies live state over a clean tree.
if git -C "$VAULT_DIR" fetch -q origin main 2>/dev/null; then
  git -C "$VAULT_DIR" reset --hard -q origin/main 2>/dev/null || true
fi

# A stray copy of the vault clone appears inside the mirrored tree as
# .hermes-memory/hermes-vault and nests one level deeper on every sync. It is
# pure bloat (owner via main 2026-12-06: keep the top-level hermes-vault
# directory out). The first attempt deleted the copy in the source tree and was
# refused on the first live run: the guard could not tell the copy from the
# clone, so nothing was removed (save_loop.log 2026-12-06T19:23:17Z). The fix
# now works on the vault side, where the path can only ever be a nested copy:
# it sits under $VAULT_DIR/.hermes-memory and is never the clone root. The rsync
# exclude keeps new copies out; the rm below clears the one already there. Both
# name the exact directory at that level, never a wildcard on "vault". rm -rf
# does not follow symlinks, so even a link to the clone loses only the link.
FILES_BEFORE=$(find "$VAULT_DIR" -name .git -prune -o -type f -print 2>/dev/null | wc -l)
# Belt-and-braces: even in the private repo, never store session/env secrets, and never
# carry request dumps - they are diagnostics that echo request headers, and the bot does not
# need them restored. The gitignore line keeps them out of the vault even if a copy lands.
# .hermes-memory/tools/ holds whatever `hermes pm install` unpacks - ffmpeg's three binaries are
# 139.10, 140.93 and 138.90 MB, over GitHub's 100 MB per-file limit, so one install made every
# later push fail with GH001 large files (owner via main 2026-12-17). The toolchain is not state:
# it is rebuilt at boot. Never carry it.
printf '%s\n' '.hermes-memory/.env' '.hermes-memory/auth*' '.hermes-memory/sessions/request_dump_*.json' '.hermes-memory/tools/' > "$VAULT_DIR/.gitignore"
# state.db-shm and state.db-wal are SQLite's transient files: they appear and vanish under the
# running gateway. Copying them makes `git add -A` fail with "unable to stat ... state.db-shm"
# when one disappears mid-add, and the whole sync then pushes nothing - which is how the vault
# stayed frozen at 04:29 while later sessions kept ticking (2026-12-14). Only state.db is state.
rsync -a --delete --exclude='.env' --exclude='auth*' --exclude='.git' \
  --exclude='state.db' --exclude='state.db-shm' --exclude='state.db-wal' \
  --exclude='sessions/request_dump_*.json' \
  --exclude='browser-profile/' \
  --exclude='.npm/' \
  --exclude='.cache/' \
 --exclude='/cache/' \
  --exclude='/hermes-vault/' \
  --exclude='/tools/' \
  "$SRC/.hermes-memory/" "$VAULT_DIR/.hermes-memory/"
# Log freshness, stated in the sync itself (owner via main 2026-12-18): the vault copy of
# selftest.log sat at 2026-12-17T04:42 for twenty hours while every suite run reported "log pushed
# to the vault", so a stale file read as current state and was only caught by accident at 2am.
# This compares the two copies right after the copy, by size and sha1, and names both. A mismatch
# here means the copy is not covering the file the session writes, which is a different fault from
# a failed push and now says so instead of leaving an old file looking current.
for _lf in selftest.log boot.log boot-markers.log; do
  _a="$SRC/.hermes-memory/logs/$_lf"
  _b="$VAULT_DIR/.hermes-memory/logs/$_lf"
  if [ -f "$_a" ]; then _as=$(sha1sum "$_a" 2>/dev/null | cut -c1-12); _asz=$(wc -c < "$_a" 2>/dev/null || echo 0); _am=$(date -u -d "@$(stat -c %Y "$_a" 2>/dev/null || echo 0)" +%Y-%m-%dT%H:%M:%SZ 2>/dev/null); else _as=missing; _asz=0; _am=never; fi
  if [ -f "$_b" ]; then _bs=$(sha1sum "$_b" 2>/dev/null | cut -c1-12); _bm=$(date -u -d "@$(stat -c %Y "$_b" 2>/dev/null || echo 0)" +%Y-%m-%dT%H:%M:%SZ 2>/dev/null); else _bs=missing; _bm=never; fi
  if [ "$_as" = "$_bs" ]; then
    echo "vault sync: log $_lf runner=$_as bytes=$_asz mtime=$_am vault=$_bs match=yes"
  else
    echo "vault sync: LOG STALE $_lf runner=$_as bytes=$_asz mtime=$_am vault=$_bs mtime=$_bm - the vault copy is not the file this session wrote"
  fi
done

# Redact stray key patterns in narrative .md files; the credentials registry
# is NOT in sanitize.py's globs - it is the designated credential store.
# Clear the nested copy earlier syncs left behind in the vault. Guarded: skip
# when the path does not resolve, or when it resolves to the vault root itself.
NEST_VAULT="$VAULT_DIR/.hermes-memory/hermes-vault"
if [ -e "$NEST_VAULT" ]; then
  NEST_REAL="$(cd "$NEST_VAULT" 2>/dev/null && pwd -P)"
  VAULT_REAL="$(cd "$VAULT_DIR" 2>/dev/null && pwd -P)"
  if [ -z "$NEST_REAL" ] || [ "$NEST_REAL" = "$VAULT_REAL" ]; then
    echo "vault sync: WARNING nested path resolves to the vault root or not at all, not deleting"
  else
    NEST_LEVELS=$(find "$NEST_VAULT" -type d -name hermes-vault 2>/dev/null | awk -F/hermes-vault '{print NF-1}' | sort -n | tail -1)
    rm -rf "$NEST_VAULT"
    echo "vault sync: pruned nested vault copy from the vault tree (nest levels ${NEST_LEVELS:-1})"
  fi
fi
# Clear request dumps an earlier sync already carried in, and say how many went.
DUMPS=$(find "$VAULT_DIR/.hermes-memory/sessions" -maxdepth 1 -name 'request_dump_*.json' 2>/dev/null | wc -l)
if [ "${DUMPS:-0}" -gt 0 ]; then
  find "$VAULT_DIR/.hermes-memory/sessions" -maxdepth 1 -name 'request_dump_*.json' -delete 2>/dev/null || true
  echo "vault sync: removed $DUMPS request dump(s) from the vault (diagnostics, not state)"
fi
# Clear any transient SQLite files an earlier sync already carried in, so git add cannot trip
# over one that vanished between the copy and the add.
rm -f "$VAULT_DIR/.hermes-memory/state.db-shm" "$VAULT_DIR/.hermes-memory/state.db-wal" 2>/dev/null || true
# state.db is NOT copied as a file: in WAL mode a committed transaction can still live in the
# -wal sidecar, so a plain copy can lose the most recent turns - exactly the ones the snapshot
# writer is about to read. The online backup API reads through the WAL and writes one consistent
# file, safe against the live writer and needing no checkpoint.
timeout 120 python3 "$SRC/config/db_snapshot.py" \
  --source "$SRC/.hermes-memory/state.db" \
  --dest "$VAULT_DIR/.hermes-memory/state.db" 2>&1 || echo "vault sync: state.db snapshot FAILED (vault copy left as it was)"
(cd "$VAULT_DIR" && python3 "$SRC/config/sanitize.py") || true
cd "$VAULT_DIR"
git add -A
if ! git diff --staged --quiet; then
  git commit -q -m "vault(hermes): state sync $(date -u +%Y-%m-%dT%H:%M:%SZ)"
  LOCAL=$(git rev-parse HEAD)
  git pull --rebase -X ours -q 2>/dev/null || true
  # A push that fails and is only echoed is how this script reported "pushed" for hours while the
  # vault stayed frozen at 2026-12-17T00:44:55Z (owner via main 2026-12-17). Two changes: the push
  # output is captured, and success is decided by reading the commit back from the remote - a
  # non-zero exit and a line that names the failure, never a reassuring "pushed".
  PUSH_OUT=$(git push origin main 2>&1)
  PUSH_RC=$?
  REMOTE=$(git ls-remote origin main 2>/dev/null | awk 'NR==1{print $1}')
  if [ "$PUSH_RC" -ne 0 ] || [ "$REMOTE" != "$LOCAL" ]; then
    echo "vault sync: PUSH FAILED rc=$PUSH_RC local=$LOCAL remote=${REMOTE:-none} $(printf '%s' "$PUSH_OUT" | tail -2 | tr '\n' ' ' | cut -c1-200)"
    exit 1
  fi
  echo "vault sync: pushed $LOCAL (remote confirms)"
else
  echo "vault sync: no changes"
fi
FILES_AFTER=$(find "$VAULT_DIR" -name .git -prune -o -type f -print 2>/dev/null | wc -l)
MEM_FILES=$(find "$VAULT_DIR/.hermes-memory/memories" -type f 2>/dev/null | wc -l)
LOG_FILES=$(find "$VAULT_DIR/.hermes-memory/session-logs" -type f 2>/dev/null | wc -l)
STATEDB=$([ -f "$VAULT_DIR/.hermes-memory/state.db" ] && echo present || echo MISSING)
NEST_NOW=$([ -e "$VAULT_DIR/.hermes-memory/hermes-vault" ] && echo present || echo absent)
echo "vault sync: files before=${FILES_BEFORE:-?} after=$FILES_AFTER memories=$MEM_FILES session-logs=$LOG_FILES state.db=$STATEDB nested=$NEST_NOW"
