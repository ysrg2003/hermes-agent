#!/usr/bin/env bash
# Periodic safe-save loop for the live Hermes session (every 2 minutes).
# Moved out of .github/workflows/hermes.yml: GitHub rejects a step run
# script above 21,000 characters (AGENTS.md learning log 10).
#
# Batch 5: run 4 lost an outcome because nothing was committed before the
# session died. Owner 53156276: nothing Hermes builds in a run may be lost.
#
# 2026-12-06 (owner via main): this loop had been dead - SAVELOG was never set,
# so the redirect at the bottom failed on every tick and nothing ran at all.
# A loop that dies every tick next to the flush's lock is how the next person
# misreads a hang, so: SAVELOG defaults here, every step is bounded with
# timeout, the lock is taken with a short wait instead of forever, and each
# completed cycle writes a heartbeat that the Cloudflare watchdog reads through
# the vault to tell a live session from a wedged one.
SAVELOG="${SAVELOG:-.hermes-memory/session-logs/save_loop.log}"
mkdir -p .hermes-memory/session-logs
while true; do
  sleep 120
  {
    echo "=== save-loop tick $(date -u +%H:%M:%S) ==="
    flock -w 60 /tmp/git_sync.lock -c '
      timeout 120 python3 config/sanitize.py || true
      timeout 60 rsync -a --ignore-existing .hermes-memory/skills/ custom_skills/ 2>/dev/null || true
      # Owner 53156276: nothing Hermes builds in a run may be lost.
      # Privacy audit 2026-12-03: NARROW ALLOWLIST staging - repo-root
      # project folders (minus runtime home/outbox) + only the
      # non-secret memory subpaths. Runtime state (state.db, caches,
      # locks, session stores) is gitignored and never staged.
      timeout 120 git add -A -- . ":(exclude).hermes-memory" ":(exclude)outbox" 2>&1
      if ! git diff --staged --quiet; then
        git config user.name "Hermes Agent"
        git config user.email "hermes-bot@users.noreply.github.com"
        timeout 60 git commit -m "chore(hermes): periodic memory save" 2>&1
        # Shallow checkout (fetch-depth 1) + mid-run pushes to main break
        # plain `git pull --rebase` (no common ancestor); --update-shallow
        # completes the history first. rc captured before any echo so the
        # log line shows the REAL exit code (echo clobbers $?).
        { timeout 120 git fetch --update-shallow origin main 2>&1 || timeout 180 git fetch --unshallow origin main 2>&1; } && timeout 120 git rebase --autostash -X ours origin/main 2>&1 && timeout 180 git push origin HEAD:main 2>&1 || { rc=$?; echo "PUSH FAILED rc=$rc"; echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) | ERROR | save-loop | push failed rc=$rc" >> .hermes-memory/session-logs/errors.log; }
      else
        echo "no changes"
      fi
      # Private vault repo (hermes-agent-vault): full state mirror -
      # state.db, memories, session logs, credentials registry.
      timeout 240 bash config/sync_vault.sh 2>&1 || echo "vault sync rc=$?"
      # Heartbeat last: it only moves when a full cycle actually finished, so a
      # lock-starved or wedged loop stops heartbeating and the watchdog cancels.
      date -u +%Y-%m-%dT%H:%M:%SZ > .hermes-memory/session-logs/heartbeat.txt
    ' 2>&1 || { echo "flock/iter failed rc=$?"; echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) | ERROR | save-loop | flock/exec failed rc=$? (possible git wedge)" >> .hermes-memory/session-logs/errors.log; }
    # Browser profile save moved outside the lock: a slow chrome profile dump
    # must never hold the lock the flush needs.
    timeout 180 bash config/browser.sh save 2>&1 || echo "profile save rc=$?"
  } >> "$SAVELOG" 2>&1
done
