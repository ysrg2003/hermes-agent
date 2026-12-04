#!/usr/bin/env bash
# Periodic safe-save loop for the live Hermes session (every 2 minutes).
# Moved out of .github/workflows/hermes.yml: GitHub rejects a step run
# script above 21,000 characters (AGENTS.md learning log 10).
#
# Batch 5: run 4 lost an outcome because nothing was committed before the
# session died. Owner 53156276: nothing Hermes builds in a run may be lost.
while true; do
  sleep 120
  {
    echo "=== save-loop tick $(date -u +%H:%M:%S) ==="
    flock -n /tmp/git_sync.lock -c '
      python3 config/sanitize.py || true
      rsync -a --ignore-existing .hermes-memory/skills/ custom_skills/ 2>/dev/null || true
      # Owner 53156276: nothing Hermes builds in a run may be lost.
      # Privacy audit 2026-12-03: NARROW ALLOWLIST staging - repo-root
      # project folders (minus runtime home/outbox) + only the
      # non-secret memory subpaths. Runtime state (state.db, caches,
      # locks, session stores) is gitignored and never staged.
      git add -A -- . ":(exclude).hermes-memory" ":(exclude)outbox" 2>&1
      git add -- .hermes-memory/memories .hermes-memory/skills .hermes-memory/session-logs .hermes-memory/SOUL.md .hermes-memory/config.yaml 2>&1 || true
      if ! git diff --staged --quiet; then
        git config user.name "Hermes Agent"
        git config user.email "hermes-bot@users.noreply.github.com"
        git commit -m "chore(hermes): periodic memory save" 2>&1
        # Shallow checkout (fetch-depth 1) + mid-run pushes to main break
        # plain `git pull --rebase` (no common ancestor); --update-shallow
        # completes the history first. rc captured before any echo so the
        # log line shows the REAL exit code (echo clobbers $?).
        { git fetch --update-shallow origin main 2>&1 || git fetch --unshallow origin main 2>&1; } && git rebase --autostash -X ours origin/main 2>&1 && git push origin HEAD:main 2>&1 || { rc=$?; echo "PUSH FAILED rc=$rc"; echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) | ERROR | save-loop | push failed rc=$rc" >> .hermes-memory/session-logs/errors.log; }
      else
        echo "no changes"
      fi
      # Private vault repo (hermes-agent-vault): full state mirror -
      # state.db, memories, session logs, credentials registry.
      bash config/sync_vault.sh 2>&1 || echo "vault sync rc=$?"
      # Owner via main 2026-12-04: the browser profile must survive the run.
      bash config/browser.sh save 2>&1 || echo "profile save rc=$?"
    ' 2>&1 || { echo "flock/iter failed rc=$?"; echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) | ERROR | save-loop | flock/exec failed rc=$? (possible git wedge)" >> .hermes-memory/session-logs/errors.log; }
  } >> "$SAVELOG" 2>&1
done
