#!/usr/bin/env bash
# Handover backstop (owner-approved 2026-12-12).
#
# Why: the end-of-session relay lives inside the gateway step, so a cancelled run
# or a killed runner never reaches it and the bot waits for the chain cron - three
# minutes and twenty-three seconds, measured on 2026-12-12. This queues the
# successor at session start instead. It waits on the concurrency group behind
# the live run and starts the moment that run ends, however it ends.
#
# Rules: never more than one successor waiting (the single-session rule stays
# with the concurrency group); the 06:00 briefing stays one-shot; no PAT means do
# nothing and let the existing relay and the cron carry on.
set +e

if [ "${GITHUB_EVENT_NAME:-}" = "schedule" ]; then
  CRON=$(python3 -c 'import json,os;print(json.load(open(os.environ["GITHUB_EVENT_PATH"])).get("schedule",""))' 2>/dev/null)
  if [ "$CRON" = "0 6 * * *" ]; then
    echo "HANDOVER: the 06:00 briefing is one-shot, no successor queued"
    exit 0
  fi
fi

if [ -z "${MY_GITHUB_PAT:-}" ]; then
  echo "HANDOVER: no PAT here, the end-of-session relay is the only path"
  exit 0
fi

API="https://api.github.com/repos/${GITHUB_REPOSITORY}"
OTHERS=$(curl -s --max-time 20 -H "Authorization: Bearer ${MY_GITHUB_PAT}" \
  -H "Accept: application/vnd.github+json" \
  "${API}/actions/workflows/hermes.yml/runs?per_page=5" \
  | jq --argjson self "${GITHUB_RUN_ID:-0}" \
    '[.workflow_runs[] | select(.id != $self) | select(.status=="in_progress" or .status=="queued" or .status=="pending" or .status=="waiting")] | length' 2>/dev/null)
case "$OTHERS" in ''|*[!0-9]*) OTHERS=0 ;; esac
if [ "$OTHERS" -gt 0 ]; then
  echo "HANDOVER: $OTHERS run(s) already live or queued, not queueing another"
  exit 0
fi

RC=$(curl -s --max-time 25 -o /dev/null -w "%{http_code}" -X POST "${API}/dispatches" \
  -H "Authorization: Bearer ${MY_GITHUB_PAT}" \
  -H "Accept: application/vnd.github+json" \
  -d '{"event_type":"wake_hermes"}')
if [ "$RC" = "204" ]; then touch /tmp/handover_backstop; fi
echo "HANDOVER: successor queued rc=$RC"
exit 0
