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
# One loop per host. A tick log from 2026-12-14 shows two loops running at once - one from
# inside the container ("indexed 10 file(s) under /opt/data/workspace/...") and one from the
# runner ("... under /home/runner/work/...") - both appending to the same save log. Whichever
# starts second exits instead of duplicating every save.
exec 9>/tmp/save_loop.instance.lock
if ! flock -n 9; then
  echo "save loop already running on this host; this one exits"
  exit 0
fi
# Do NOT stand down just because the shared log shows a recent tick: a session that boots two
# minutes after the previous one exits would see a fresh tick and quit, which is exactly how the
# first tick after every restart went missing on 2026-12-14. The host lock above covers the
# duplicate that matters (two loops on one host); a second loop on the other side of the
# container boundary is harmless because every tick is idempotent.
TICKN=0
# First tick early (owner via main 2026-12-15): the loop slept first, so the earliest a boot's
# evidence reached the vault was ten minutes in, and the first tick is the one that pushes boot
# evidence (see the boot_report/sync_vault block below). A session that died inside those ten
# minutes lost exactly the diagnostics that matter. 90 seconds is after the gateway has written
# its boot lines and before anything a person would notice.
FIRST_TICK=1
while true; do
  if [ "${FIRST_TICK}" = "1" ]; then FIRST_TICK=0; sleep 90; else sleep 600; fi
  TICKN=$((TICKN+1))
  {
    echo "=== save-loop tick $(date -u +%Y-%m-%dT%H:%M:%SZ) ==="
    # Local liveness marker, never a reason to commit.
    date -u +%Y-%m-%dT%H:%M:%SZ > "$HEARTBEAT"
    # Periodic work that must run on quiet ticks too. The vault sync below only fires when
    # something changed, so anything on a schedule lives here instead of inside that branch:
    # rebuild the recall index, run the goal watches, gate the edge writer, and only then write
    # the boot report - so the report shows the results of those steps, not their absence.
    MROOT="${HERMES_MEMORY_ROOT:-$(pwd)/.hermes-memory}"
    timeout 60 python3 config/memory_index.py build --root "$MROOT" 2>&1 || echo "memory index rc=$?"
    # The honest wait for a message: the gap between a user turn and the assistant turn that
    # followed it, read from the gateway's own store. With a session live this is the whole
    # wait - no boot, no dispatch. Measured, never a target.
    timeout 60 python3 config/turn_timing.py 2>&1 || echo "turn timing rc=$?"
    GSTAMP=/tmp/goals-check.stamp
    if [ ! -f "$GSTAMP" ] || [ $(( $(date +%s) - $(date -r "$GSTAMP" +%s 2>/dev/null || echo 0) )) -ge 1800 ]; then
      timeout 120 python3 config/goals.py check 2>&1 || echo "goals check rc=$?"
      touch "$GSTAMP"
    fi
    # The agent writes its request dumps under its own HOME, which is not always
    # .hermes-memory/sessions. Pick the first candidate that actually holds a dump, and say
    # which one was used, so "no dump found" can never again be a path mistake.
    SESS_DIR=""
    for cand in .hermes-memory/sessions .hermes-memory/.hermes/sessions "${HOME:-/opt/data}/.hermes/sessions" "${HOME:-/opt/data}/sessions"; do
      if ls "$cand"/request_dump_*.json >/dev/null 2>&1; then SESS_DIR="$cand"; break; fi
    done
    # Publish the facts a state question is answered from (model that served the last turn,
    # today's ledger tally). Deliberately NOT gated by EDGE_SNAPSHOT_WRITE: it carries no
    # conversation content, only the session's own numbers, and without it the edge can only
    # say it is checking. A failure here is one log line, never a broken tick.
    timeout 30 python3 config/edge_state.py 2>&1 || echo "edge state rc=$?"
    if [ "${EDGE_SNAPSHOT_WRITE:-0}" = "1" ]; then
      echo "edge snapshot: sessions dir=${SESS_DIR:-none found}"
      if [ -n "$SESS_DIR" ]; then
        timeout 60 python3 config/kv_snapshot.py --enable-write --from-sent-index --from-dumps \
          --sessions-dir "$SESS_DIR" \
          --sent-index .hermes-memory/state/rich_sent_index.json \
          --sessions-index .hermes-memory/sessions/sessions.json 2>&1 || echo "edge snapshot rc=$?"
      else
        # The agent writes no request dumps in production (2026-12-14: none in any candidate
        # directory), so the turns come from the gateway's own store instead. Same fail-closed
        # rules: the session must belong to this chat and carry a turn newer than the watermark.
        echo "edge snapshot: no dump found; reading turns from state.db"
        timeout 60 python3 config/kv_snapshot.py --enable-write --from-sent-index --from-state-db \
          --state-db auto \
          --sent-index .hermes-memory/state/rich_sent_index.json \
          --sessions-index .hermes-memory/sessions/sessions.json 2>&1 || echo "edge snapshot rc=$?"
      fi
    else
      echo "edge snapshot: off (EDGE_SNAPSHOT_WRITE is not 1)"
    fi
    if [ -f /tmp/boot-report.stamp ]; then
      timeout 60 python3 config/boot_report.py write --refresh 2>&1 || echo "boot report rc=$?"
    else
      timeout 60 python3 config/boot_report.py write 2>&1 || echo "boot report rc=$?"
      touch /tmp/boot-report.stamp
      # First tick: push the boot evidence straight away instead of waiting for the next
      # change-driven sync. Boot evidence that reaches the vault an hour late is not evidence
      # anyone can act on - and the save log rides along with it.
      timeout 240 bash config/sync_vault.sh 2>&1 || echo "boot sync rc=$?"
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
        # A self-improve gate in flight owns one file (owner via main 2026-12-17): a save that
        # commits it turns half-finished work into "chore(hermes): periodic memory save", which is
        # how a comment patch to config/build_router_next.py entered history unnamed. If the lock
        # names a live pid, skip the repo commit. If it names a dead one, restore the backup the
        # lock carries and say so, rather than commit whatever is on disk.
        _gate_lock="${HOME}/self-improve/gate.lock"
        _gate_busy=0
        _gate_pid=""
        if [ -f "$_gate_lock" ]; then
          _gate_pid=$(python3 -c "import json,sys;print(json.load(open(sys.argv[1])).get('pid',''))" "$_gate_lock" 2>/dev/null)
          if [ -n "$_gate_pid" ] && kill -0 "$_gate_pid" 2>/dev/null; then
            _gate_busy=1
            echo "tick: self-improve gate in flight pid=$_gate_pid, repo commit skipped"
          else
            python3 - "$_gate_lock" <<'PYRESTORE'
import json, os, shutil, sys
lock = sys.argv[1]
try:
    d = json.load(open(lock))
    target = d.get("target") or ""
    bdir = d.get("backup_dir") or ""
    src = os.path.join(bdir, os.path.basename(target)) if bdir and target else ""
    if src and os.path.exists(src):
        shutil.copy2(src, target)
        print("save-loop: stale gate lock pid=%s restored %s from %s" % (d.get("pid"), target, bdir))
    else:
        print("save-loop: stale gate lock, backup missing for %s" % (target,))
except Exception as exc:
    print("save-loop: stale gate lock unreadable: %r" % (exc,))
PYRESTORE
            rm -f "$_gate_lock"
          fi
        fi
        if [ "$_gate_busy" = "0" ]; then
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
          echo "tick: committed and pushed $(git rev-parse --short HEAD 2>/dev/null)"
        else
          echo "tick: no repo-root changes to commit (.hermes-memory goes to the vault sync below)"
        fi
        fi
        # Private vault repo (hermes-agent-vault): full state mirror -
        # state.db, memories, session logs, credentials registry.
        if timeout 240 bash config/sync_vault.sh 2>&1; then
          echo "tick: vault sync ok"
        else
          echo "tick: vault sync FAILED rc=$?"
        fi
      ' 2>&1 || echo "tick: git_sync lock busy, save skipped this tick"
      touch "$MARKER"
    fi
    # Browser profile save outside the lock: a slow chrome profile dump must never hold the
    # lock the flush needs. The default profile path (/opt/data/browser-profile) only exists
    # inside the container; on the runner the same profile is .hermes-memory/browser-profile.
    # Without this the runner-side loop failed every tick with "no profile dir".
    if [ ! -d "${BROWSER_PROFILE_DIR:-/opt/data/browser-profile}" ] && [ -d .hermes-memory/browser-profile ]; then
      export BROWSER_PROFILE_DIR="$(pwd)/.hermes-memory/browser-profile"
    fi
    timeout 180 bash config/browser.sh save 2>&1 || echo "profile save rc=$?"
  # Console first, log second (owner via main 2026-12-17): this log lives under session-logs,
  # which the vault excludes and the run console never saw, so a dead loop and a healthy quiet
  # loop looked identical from outside. tee puts every tick in the run console too.
  } 2>&1 | tee -a "$SAVELOG"
done
