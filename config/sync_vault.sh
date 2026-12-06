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
