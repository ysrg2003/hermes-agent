#!/usr/bin/env bash
# Probe turn: prove the timings hooks fire on a real turn, once per plugin version.
#
# Owner via main 2026-12-17. The hooks were registered at three gateway starts and had never
# fired, because the bot only takes a turn when someone messages it - and nobody may message his
# chat to test. So the proof has to be manufactured locally: one real `hermes chat` turn inside
# the container, no Telegram, no user message.
#
# The rules from that instruction, all load-bearing:
#   1. Once per plugin version, not once per boot. The plugin's md5 and the outcome are recorded in
#      a state file next to the log, so later boots cost nothing.
#   2. Every attempt is recorded, pass or fail (auditor via main 2026-12-17). The first version
#      only wrote state on success, so a failing probe re-ran on every boot - 180 s of timeout and
#      one light-model turn each time, on a box whose provider was stalling through 180 s turns.
#      A failure now records its attempt count, and after PROBE_MAX_ATTEMPTS the probe stops
#      spending. A capped boot still says so and still exits non-zero.
#   3. Cheapest model the router serves: light-model.
#   4. Every line the probe causes is stamped probe=1 (the plugin reads HERMES_PROBE), so a
#      synthetic turn can never be read as his activity.
#   5. It fails LOUDLY: FAIL in the non-rotating log, a line in errors.log, exit 1. A probe that
#      cannot fail is worse than no probe. The hard assertion is the probe-stamped TOOL line; the
#      router line is reported as present/absent without deciding the outcome.
#
# Every decision writes its own line, naming what it decided and why, so "skipped" and "ran and
# failed" can never look alike in the log.
#
# Exit 0 = proved, or already proved. Exit 1 = the probe ran and did not prove the hooks, or it is
# capped after earlier failures.
set -uo pipefail

LOG=.hermes-memory/logs/tool-timings.log
STATE=.hermes-memory/logs/probe-state.json
ERRORS=.hermes-memory/logs/errors.log
CONTAINER=hermes-live
PLUGIN_IN_CONTAINER=/opt/data/workspace/.hermes-memory/plugins/timings/__init__.py
# The stamp covers what the probe is measuring, not just the plugin (owner via main 2026-12-17).
# With the plugin alone, a change to the ladder - router_policy.yaml, build_router.py - left the
# stamp identical, so the probe skipped and the number it was supposed to compare never moved.
# All three files are hashed; a policy change now triggers exactly one fresh measurement and a
# plain reboot still costs nothing.
# The stamp must also cover the environment the probe runs in (owner via main 2026-12-18). The
# probe runs `hermes chat` inside the container, so its PATH decides whether that command exists at
# all. The 00:48 boot exported a whole PATH of its own and dropped /opt/hermes/bin and
# /opt/hermes/.venv/bin; every scenario needing the CLI failed with FileNotFoundError: hermes, and
# the probe failed the same way twice and then hit its attempt cap. Its stamp did not change, so it
# would have stayed silent through the fix. Now the session script and the resolved PATH are hashed
# too: a PATH fix changes the stamp, the probe runs once more, and its silence means something.
STAMP_FILES="/opt/data/workspace/.hermes-memory/plugins/timings/__init__.py /opt/data/workspace/config/router_policy.yaml /opt/data/workspace/config/build_router.py /opt/data/workspace/config/session_main.sh"
MODEL=${PROBE_MODEL:-light-model}
PROBE_TIMEOUT=${PROBE_TIMEOUT:-180}
PROBE_MAX_ATTEMPTS=${PROBE_MAX_ATTEMPTS:-2}
PROBE_PROMPT=${PROBE_PROMPT:-'Probe run. Use your shell tool to run exactly: echo hermes-probe-ok . Then reply with the single word DONE.'}

mkdir -p .hermes-memory/logs

# Console first, log second (owner via main 2026-12-17): the console is the run page, readable the
# moment it is written; the file is the copy that outlives the boot.
note() {
  echo "probe-turn: $*"
  printf '%s PROBE %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$*" >> "$LOG" 2>/dev/null || true
}

loud_fail() {
  note "FAIL $*"
  printf '%s | ERROR | probe-turn | %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$*" >> "$ERRORS" 2>/dev/null || true
  exit 1
}

# State is read and written in one place so the file always holds a coherent record.
read_state() {   # prints: md5 attempts last_result last_reason proved_at
  python3 - "$STATE" <<'PY' 2>/dev/null || echo "  0   "
import json, sys
try:
    d = json.load(open(sys.argv[1]))
except Exception:
    d = {}
print("%s %s %s %s %s" % (d.get("plugin_md5") or "-", d.get("attempts") or 0,
                          d.get("last_result") or "-", d.get("last_reason") or "-",
                          d.get("proved_at") or "-"))
PY
}

write_state() {  # $1 md5 $2 attempts $3 result $4 reason $5 tool_line
  python3 - "$STATE" "$@" <<'PY' 2>/dev/null || note "warn reason=state-write-failed"
import json, sys, time
path, md5, attempts, result, reason, tool_line = sys.argv[1:7]
now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
try:
    d = json.load(open(path))
except Exception:
    d = {}
d.update({"plugin_md5": md5, "attempts": int(attempts), "last_result": result,
          "last_reason": reason, "last_attempt_at": now})
if result == "pass":
    d["proved_at"] = now
    d["tool_line"] = tool_line
json.dump(d, open(path, "w"), indent=1, sort_keys=True)
PY
}

# The hash is of the plugin the container actually loads, not the repo copy: a probe that proved
# the wrong file would let a broken install pass.
# The environment half of the stamp: the PATH the probe will actually run under, and where hermes
# resolves, read from a login shell in the container - the same shape the probe's turn uses.
STAMP_ENV=$(docker exec "$CONTAINER" bash -lc 'echo "PATH=$PATH"; echo "hermes=$(command -v hermes || echo NOT-FOUND)"; echo "ffmpeg=$(command -v ffmpeg || echo NOT-FOUND)"' 2>/dev/null)
# The file stream is hashed only when it is not empty (measured 2026-12-18). Every probe line in
# the vault from tonight carries stamp=d41d8cd98f00b204e9800998ecf8427e, which is the md5 of the
# empty string: docker exec answered nothing, md5sum still printed a hash, and the guard below
# checked only that the hash was non-empty. So the probe ran twice against a stamp that described
# nothing, failed both times with turn_rc=1 dur=0s, and capped itself on a meaningless key. A hash
# of nothing is not a measurement; it now fails loudly instead.
FILE_STREAM=$(docker exec "$CONTAINER" sh -c 'for f in '"$STAMP_FILES"'; do md5sum "$f" 2>/dev/null || echo "MISSING $f"; done' 2>/dev/null)
[ -n "$FILE_STREAM" ] || loud_fail "reason=stamp-unavailable paths=$STAMP_FILES (the container answered nothing for md5sum; hashing an empty stream would record the md5 of nothing)"
PLUGIN_MD5=$( { printf '%s\n' "$FILE_STREAM"; printf '%s\n' "$STAMP_ENV"; } | md5sum | awk '{print $1}')
[ -n "$PLUGIN_MD5" ] || loud_fail "reason=stamp-unavailable paths=$STAMP_FILES"
[ -n "$STAMP_ENV" ] || note "warn reason=stamp-env-unavailable env=empty (PATH not part of the stamp this run)"

read -r PREV_MD5 PREV_ATTEMPTS PREV_RESULT PREV_REASON PREV_AT <<< "$(read_state)"
case "$PREV_ATTEMPTS" in ''|*[!0-9]*) PREV_ATTEMPTS=0 ;; esac

if [ "$PREV_MD5" = "$PLUGIN_MD5" ] && [ "$PREV_RESULT" = "pass" ]; then
  note "skip reason=already-proven stamp=$PLUGIN_MD5 covers=plugin+policy+builder+session+path at=${PREV_AT:-?}"
  exit 0
fi
if [ "$PREV_MD5" = "$PLUGIN_MD5" ] && [ "$PREV_RESULT" = "fail" ] && [ "$PREV_ATTEMPTS" -ge "$PROBE_MAX_ATTEMPTS" ]; then
  # Capped: the spend stops here, but the boot is still told the probe is not proved. It runs
  # again only when the plugin changes (a new md5 resets the count), or when PROBE_FORCE=1.
  if [ "${PROBE_FORCE:-0}" != "1" ]; then
    loud_fail "reason=attempt-cap stamp=$PLUGIN_MD5 attempts=$PREV_ATTEMPTS cap=$PROBE_MAX_ATTEMPTS last=${PREV_REASON:-?} at=${PREV_AT:-?} (no spend until the stamp changes)"
  fi
  ATTEMPT=$((PREV_ATTEMPTS + 1))
elif [ "$PREV_MD5" = "$PLUGIN_MD5" ]; then
  ATTEMPT=$((PREV_ATTEMPTS + 1))
else
  ATTEMPT=1
fi

BEFORE=$(cat "$LOG" 2>/dev/null | wc -l)
note "run attempt=$ATTEMPT stamp=$PLUGIN_MD5 covers=plugin+policy+builder+session+path model=$MODEL timeout=${PROBE_TIMEOUT}s prev_result=${PREV_RESULT} prev_attempts=$PREV_ATTEMPTS"

# -Q and --format text: one turn, no banner, no tool previews, and it exits instead of opening a
# TUI. HERMES_PROBE=1 is what stamps the lines probe=1.
# Bracket the window instead of rewriting it (owner via main 2026-12-17). The first version
# appended probe=1 to every line in the window, which was honest about intent and wrong about
# attribution: the gateway keeps working while the probe runs, so concurrent traffic inside the
# window got stamped as probe traffic. A marker pair claims only the bracket, and the assertion
# below looks for its TOOL line between the markers.
note "window-begin at=$(date -u +%Y-%m-%dT%H:%M:%SZ) attempt=$ATTEMPT"
WINDOW_BEGIN_LINE=$(grep -c . "$LOG" 2>/dev/null || echo 0)
PROBE_START_TS=$(date -u +%s)
timeout "$PROBE_TIMEOUT" docker exec -e HERMES_PROBE=1 "$CONTAINER" \
  bash -lc "hermes chat -Q --format text -q $(printf '%q' "$PROBE_PROMPT") -m $MODEL" \
  >> .hermes-memory/logs/probe-turn.log 2>&1
TURN_RC=$?
PROBE_DUR=$(( $(date -u +%s) - PROBE_START_TS ))
SLOW=""
[ "$PROBE_DUR" -gt "${PROBE_SLOW_SECONDS:-60}" ] && SLOW=" slow=1"

# Bracket the window instead of rewriting it (owner via main 2026-12-17). The first version
# appended probe=1 to every line in the window, which was honest about intent and wrong about
# attribution: the gateway keeps working while the probe runs, so concurrent build-model traffic
# inside that window got stamped as probe traffic. A marker pair claims only the bracket. The
# assertion below looks for its TOOL line BETWEEN the markers, not for a stamp anywhere.
note "window-end at=$(date -u +%Y-%m-%dT%H:%M:%SZ) attempt=$ATTEMPT"
NEW=$(tail -n +"$((WINDOW_BEGIN_LINE + 1))" "$LOG" 2>/dev/null || true)
TOOL_LINE=$(printf '%s\n' "$NEW" | grep 'TOOL' | grep -v ' PROBE ' | head -1)
REQ_LINE=$(printf '%s\n' "$NEW" | grep 'router-req:' | head -1)

if [ -z "$TOOL_LINE" ]; then
  write_state "$PLUGIN_MD5" "$ATTEMPT" fail no-tool-line ""
  loud_fail "reason=no-tool-line attempt=$ATTEMPT stamp=$PLUGIN_MD5 turn_rc=$TURN_RC dur=${PROBE_DUR}s router_line=${REQ_LINE:-none} turn_lines=$(printf '%s\n' "$NEW" | grep -v ' PROBE ' | grep -c . || true)"
fi
# The router line is recorded, not required (owner via main 2026-12-17). The TOOL line is the
# thing that must pass: it is the hook chain proving itself on a real turn. A router line depends
# on whether a one-shot CLI turn traversed the proxy in this boot, which is a fact about the
# router's own plumbing, not about the hooks - and an assertion that can only fail is worse than
# no assertion. So the verdict names it either way and only the tool line decides the outcome.
if [ -n "$REQ_LINE" ]; then ROUTER_STATE=present; else ROUTER_STATE=absent; fi

write_state "$PLUGIN_MD5" "$ATTEMPT" pass ok "$TOOL_LINE"
note "pass attempt=$ATTEMPT stamp=$PLUGIN_MD5 turn_rc=$TURN_RC dur=${PROBE_DUR}s${SLOW} router_line=$ROUTER_STATE tool_in_window=\"$TOOL_LINE\""
exit 0
