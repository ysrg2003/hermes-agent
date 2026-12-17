#!/usr/bin/env bash
# Probe turn: prove the timings hooks fire on a real turn, once per plugin version.
#
# Owner via main 2026-12-17. The hooks were registered at three gateway starts and had never
# fired, because the bot only takes a turn when someone messages it - and nobody may message his
# chat to test. So the proof has to be manufactured locally: one real `hermes chat` turn inside
# the container, no Telegram, no user message.
#
# Three rules from that instruction, all of them load-bearing:
#   1. Once per plugin version, not once per boot. The plugin's md5 is recorded in a state file
#      next to the log; a matching hash skips the probe and costs nothing on later boots.
#   2. Cheapest model the router serves: light-model, which is the light chain.
#   3. Every line the probe causes is stamped probe=1 (the plugin reads HERMES_PROBE), so a
#      synthetic turn can never be read as his activity. And it fails LOUDLY when the turn
#      produces no TOOL line: a probe that cannot fail is worse than no probe.
#
# Exit 0 = proved or already proved. Exit 1 = the probe ran and did not prove the hooks.
set -uo pipefail

LOG=.hermes-memory/logs/tool-timings.log
STATE=.hermes-memory/logs/probe-state.json
ERRORS=.hermes-memory/logs/errors.log
CONTAINER=hermes-live
PLUGIN_IN_CONTAINER=/opt/data/workspace/.hermes-memory/plugins/timings/__init__.py
MODEL=${PROBE_MODEL:-light-model}
PROBE_TIMEOUT=${PROBE_TIMEOUT:-180}
PROBE_PROMPT=${PROBE_PROMPT:-'Probe run. Use your shell tool to run exactly: echo hermes-probe-ok . Then reply with the single word DONE.'}

mkdir -p .hermes-memory/logs

# Console first, log second (owner via main 2026-12-17): the console is the run page, which is
# readable the moment it is written; the file is the copy that outlives the boot.
note() {
  echo "probe-turn: $*"
  printf '%s PROBE %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$*" >> "$LOG" 2>/dev/null || true
}

loud_fail() {
  note "FAIL $*"
  printf '%s | ERROR | probe-turn | %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$*" >> "$ERRORS" 2>/dev/null || true
  exit 1
}

# The hash is of the plugin the container actually loads, not the repo copy: a probe that proved
# the wrong file would let a broken install pass.
PLUGIN_MD5=$(docker exec "$CONTAINER" md5sum "$PLUGIN_IN_CONTAINER" 2>/dev/null | awk '{print $1}')
[ -n "$PLUGIN_MD5" ] || loud_fail "reason=plugin-not-found path=$PLUGIN_IN_CONTAINER"

PREV_MD5=""
PREV_AT=""
if [ -f "$STATE" ]; then
  PREV_MD5=$(jq -r '.plugin_md5 // empty' "$STATE" 2>/dev/null || true)
  PREV_AT=$(jq -r '.proved_at // empty' "$STATE" 2>/dev/null || true)
fi
if [ -n "$PREV_MD5" ] && [ "$PREV_MD5" = "$PLUGIN_MD5" ]; then
  note "skip plugin=$PLUGIN_MD5 reason=already-proven at=${PREV_AT:-?}"
  exit 0
fi

BEFORE=$(cat "$LOG" 2>/dev/null | wc -l)
note "start plugin=$PLUGIN_MD5 model=$MODEL timeout=${PROBE_TIMEOUT}s"

# -Q and --format text: one turn, no banner, no tool previews, and it exits instead of opening a
# TUI. HERMES_PROBE=1 is what stamps the lines probe=1.
timeout "$PROBE_TIMEOUT" docker exec -e HERMES_PROBE=1 "$CONTAINER" \
  bash -lc "hermes chat -Q --format text -q $(printf '%q' "$PROBE_PROMPT") -m $MODEL" \
  >> .hermes-memory/logs/probe-turn.log 2>&1
TURN_RC=$?

NEW=$(tail -n +"$((BEFORE + 1))" "$LOG" 2>/dev/null || true)
TOOL_LINE=$(printf '%s\n' "$NEW" | grep 'TOOL' | grep 'probe=1' | head -1)
REQ_LINE=$(printf '%s\n' "$NEW" | grep 'router-req:' | head -1)

if [ -z "$TOOL_LINE" ]; then
  loud_fail "reason=no-tool-line plugin=$PLUGIN_MD5 turn_rc=$TURN_RC router_line=${REQ_LINE:-none} turn_lines=$(printf '%s\n' "$NEW" | grep -v ' PROBE ' | grep -c . || true)"
fi

# The router-side line is the other half: a turn whose request left but never landed is the
# stall shape, and it should not be possible on a probe turn that produced a tool call.
if [ -z "$REQ_LINE" ]; then
  loud_fail "reason=no-router-line plugin=$PLUGIN_MD5 turn_rc=$TURN_RC tool=${TOOL_LINE}"
fi

printf '{"plugin_md5":"%s","proved_at":"%s","tool_line":"%s"}\n' \
  "$PLUGIN_MD5" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$(printf '%s' "$TOOL_LINE" | sed 's/"/\\"/g')" \
  > "$STATE" 2>/dev/null || note "warn reason=state-write-failed"
note "pass plugin=$PLUGIN_MD5 turn_rc=$TURN_RC tool=\"$TOOL_LINE\""
exit 0
