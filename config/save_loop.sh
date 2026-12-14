#!/usr/bin/env bash
# Periodic safe-save loop for the live Hermes session.
# Moved out of .github/workflows/hermes.yml: GitHub rejects a step run
# script above 21,000 characters (AGENTS.md learning log 10).
#
# Batch 5: run 4 lost an outcome because nothing was committed before the
# session died. Owner 53156276: nothing Hermes builds in a run may be lost.
#
# 2026-12-06 (owner via main), three changes:
#   1. started BEFORE `docker run`, so it actually runs during the session. It used to be
#      launched after the gateway exited, so it only ever ran during shutdown;
#   2. interval 10 minutes, and change-driven: a tick that finds nothing new in
#      .hermes-memory commits nothing and syncs nothing, it only refreshes the local
#      heartbeat file. Ten minutes of lost work is the accepted worst case;
#   3. the lock is non-blocking and every step keeps its hard timeout, so a slow vault can
#      never queue ticks behind it or hold up the session.
SAVELOG="${SAVELOG:-.hermes-memory/session-logs/save_loop.log}"
MARKER=.hermes-memory/session-logs/.last-save-tick
HEARTBEAT=.hermes-memory/session-logs/heartbeat.txt
mkdir -p .hermes-memory/session-logs
touch "$MARKER"
# Detector rule (owner via main 2026-12-06): a tick saves only when something outside the
# volatile runtime files changed. Volatile (ignored): cron/ticker_*, state/*, cache/*, logs/*,
# session-logs/*, gateway_state.json, channel_directory.json, spawn-ledger.json, *.heartbeat,
# *.log, *.lock, .npm/*, kanban.db-wal/-shm (idle-board WAL churn, never in a vault commit), browser-profile. Everything else under .hermes-memory (memories, skills, state.db,
# config, plugins) counts, so an unknown new file fails SAFE (it is saved). The first paths
# detected are logged so the rule can be audited. Every 6th tick (hourly) the logs are synced
# even with no change so session-logs reach the vault; that is labelled in the log.
TICKN=0
while true; do
  sleep 600
  TICKN=$((TICKN+1))
  {
    echo "=== save-loop tick $(date -u +%Y-%m-%dT%H:%M:%SZ) ==="
    # Local liveness marker, never a reason to commit.
    date -u +%Y-%m-%dT%H:%M:%SZ > "$HEARTBEAT"
    # Boot report: the boot path's own evidence in a file anyone can read, because the run log
    # viewer does not hand it out. First tick writes it, later ticks refresh it in place so the
    # served-model line fills in once a turn lands. Best effort: it must never cost a save.
    if [ -f /tmp/boot-report.stamp ]; then
      timeout 60 python3 config/boot_report.py write --refresh 2>&1 || echo "boot report rc=$?"
    else
      timeout 60 python3 config/boot_report.py write 2>&1 || echo "boot report rc=$?"
      touch /tmp/boot-report.stamp
    fi
    CHANGED="$(git status --porcelain -- . ':(exclude).hermes-memory' ':(exclude)outbox' 2>/dev/null
      find .hermes-memory -type f -newer "$MARKER" \
        ! -path "$HEARTBEAT" ! -path "$MARKER" ! -path '*browser-profile*' ! -name '*.log' \
        ! -path '.hermes-memory/cron/ticker_*' ! -path '.hermes-memory/state/*' \
        ! -path '.hermes-memory/cache/*' ! -path '.hermes-memory/.cache/*' \
        ! -path '.hermes-memory/logs/*' \
        ! -path '.hermes-memory/session-logs/*' ! -name 'gateway_state.json' \
        ! -name 'channel_directory.json' ! -name 'spawn-ledger.json' \
        ! -name '*.heartbeat' ! -name '*.lock' ! -path '.hermes-memory/.npm/*' \
        ! -name 'kanban.db-wal' ! -name 'kanban.db-shm' 2>/dev/null | head -5)"
    if [ -z "$CHANGED" ]; then
      if [ $((TICKN % 6)) -eq 0 ]; then
        echo "tick: no change, hourly log-only vault sync"
        flock -n /tmp/git_sync.lock -c 'timeout 240 bash config/sync_vault.sh 2>&1 || echo "vault sync rc=$?"' 2>&1 || echo "tick: lock busy"
      else
        echo "tick: no change, nothing committed or synced"
      fi
      touch "$MARKER"
    else
      echo "tick: change detected, saving: $(printf '%s' "$CHANGED" | head -3 | tr '\n' ' ' | cut -c1-200)"
      flock -n /tmp/git_sync.lock -c '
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
          echo "tick: committed and pushed"
        else
          echo "tick: no repo-root changes to commit (.hermes-memory goes to the vault sync below)"
        fi
        # Private vault repo (hermes-agent-vault): full state mirror -
        # state.db, memories, session logs, credentials registry.
        timeout 240 bash config/sync_vault.sh 2>&1 || echo "vault sync rc=$?"
        # Edge snapshot: the session writes what the fast path reads. The watermark is the
        # last outgoing message id recorded for this chat in the sent index. Telegram ids are
        # per-chat and monotonic in both directions, so an incoming message one higher is
        # provably the next turn. Best effort: a failure here must never break a save.
        # Watch checks every half hour. The goals store lives inside this container, so this is
        # the only place a check can run - a separate workflow would have no store to read.
        # Rebuild the memory index alongside the checks: it is a few hundred small files, so
        # the rebuild is milliseconds, and a stale index answers with the vocabulary of a
        # previous day.
        MROOT="${HERMES_MEMORY_ROOT:-$(pwd)/.hermes-memory}"
        timeout 60 python3 config/memory_index.py build --root "$MROOT" 2>&1 || echo "memory index rc=$?"
        GSTAMP=/tmp/goals-check.stamp
        if [ ! -f "$GSTAMP" ] || [ $(( $(date +%s) - $(date -r "$GSTAMP" +%s 2>/dev/null || echo 0) )) -ge 1800 ]; then
          timeout 120 python3 config/goals.py check 2>&1 || echo "goals check rc=$?"
          touch "$GSTAMP"
        fi
        if [ "${EDGE_SNAPSHOT_WRITE:-0}" = "1" ]; then
          timeout 60 python3 config/kv_snapshot.py --enable-write --from-sent-index --from-dumps \
            --sessions-dir .hermes-memory/sessions \
            --sent-index .hermes-memory/state/rich_sent_index.json \
            --sessions-index .hermes-memory/sessions/sessions.json 2>&1 || echo "edge snapshot rc=$?"
        else
          echo "edge snapshot: off (EDGE_SNAPSHOT_WRITE is not 1)"
        fi
      ' 2>&1 || echo "tick: git_sync lock busy, save skipped this tick"
      touch "$MARKER"
    fi
    # Browser profile save outside the lock: a slow chrome profile dump must never hold the
    # lock the flush needs.
    timeout 180 bash config/browser.sh save 2>&1 || echo "profile save rc=$?"
  } >> "$SAVELOG" 2>&1
done
