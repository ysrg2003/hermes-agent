#!/usr/bin/env bash
# Hermes project dispatcher - the chat run's front door for project work.
#
# Called from inside the live chat session when the owner asks for a project
# task. It is the ONLY thing that starts a project run, and it exists so the
# owner is never left in silence: it always prints the line he should hear,
# including "queued, N ahead" when a slot is taken.
#
# Design (owner via main 2026-12-04 12:03, condition 2):
#   - cap of 2 concurrent projects (HERMES_PROJECT_CAP overrides);
#   - at the cap, the task is written to projects/queue/<slug>/task.txt and the
#     answer is "queued, N ahead" - never silence, never a dropped request;
#   - below the cap, it fires repository_dispatch (type project_task) and the
#     answer says the project started;
#   - it never polls Telegram, never touches the vault and never writes main.
#
# Output: one JSON object on stdout. `message` is the line to relay to the
# owner in his language; everything else is for logs.
#
# Usage:
#   config/project_dispatch.sh --slug centum-landing --task "…" [--tier heavy] \
#                              [--repo owner/name] [--dry-run]
set -uo pipefail

SLUG=""; TASK=""; TIER="heavy"; REPO=""; DRY=0
while [ $# -gt 0 ]; do
  case "$1" in
    --slug) SLUG="${2:-}"; shift 2 ;;
    --task) TASK="${2:-}"; shift 2 ;;
    --tier) TIER="${2:-}"; shift 2 ;;
    --repo) REPO="${2:-}"; shift 2 ;;
    --dry-run) DRY=1; shift ;;
    *) echo "unknown argument: $1" >&2; exit 2 ;;
  esac
done

REPO_FULL="${GITHUB_REPO:-ysrg2003/hermes-agent}"
CAP="${HERMES_PROJECT_CAP:-2}"
API="https://api.github.com/repos/${REPO_FULL}"
TOKEN="${GH_TOKEN:-${GITHUB_TOKEN:-}}"
say() { echo "$(date -u +%FT%TZ) | $*" >&2; }

out() {  # out <action> <ahead> <message> [run_id]
  python3 - "$1" "$2" "$3" "${4:-}" "$SLUG" "$CAP" <<'PY'
import json, sys
action, ahead, message, run_id, slug, cap = sys.argv[1:7]
print(json.dumps({
    "action": action,          # dispatched | queued | refused | error
    "slug": slug,
    "ahead": int(ahead or 0),  # how many project runs were already in flight
    "cap": int(cap),
    "run_id": run_id or None,
    "message": message,
}, ensure_ascii=False))
PY
}

if [ -z "$SLUG" ] || [ -z "$TASK" ]; then
  out error 0 "المشروع ناقص بيانات: لازم اسم المشروع ونص المهمة." && exit 2
fi

# ---------------------------------------------------------------- live slots
# A run counts as a slot while it is in_progress or still queued behind its
# own concurrency group. The count comes from GitHub, never from a local file:
# a local counter drifts the moment a run is cancelled from the UI.
if [ -n "$TOKEN" ]; then
  RUNS_JSON="$(curl -s -H "Authorization: Bearer ${TOKEN}" \
      -H "Accept: application/vnd.github+json" \
      "${API}/actions/workflows/hermes-project.yml/runs?per_page=50")"
  ACTIVE="$(printf '%s' "$RUNS_JSON" | python3 -c '
import json,sys
try:
    d=json.load(sys.stdin)
except Exception:
    print(""); raise SystemExit
runs=[r for r in d.get("workflow_runs",[])
      if r.get("status") in ("in_progress","queued","waiting","pending")]
print(" ".join(str(r["id"]) for r in runs))
')"
else
  say "no token: cannot read live slots, assuming none in flight"
  ACTIVE=""
fi
AHEAD=0
for _ in $ACTIVE; do AHEAD=$((AHEAD + 1)); done
say "live project runs in flight: ${AHEAD} (cap ${CAP}) ids: ${ACTIVE:-none}"

# ---------------------------------------------------------------- at the cap
if [ "$AHEAD" -ge "$CAP" ]; then
  if [ "$DRY" = "1" ]; then
    say "dry-run: would queue $SLUG behind ${AHEAD}"
  else
    mkdir -p "projects/queue/${SLUG}"
    printf '%s\n' "$TASK" > "projects/queue/${SLUG}/task.txt"
    mkdir -p projects/status
    python3 - "$SLUG" "$AHEAD" <<'PY'
import json, os, sys, datetime
slug, ahead = sys.argv[1], sys.argv[2]
path = os.path.join("projects", "status", f"{slug}.json")
cur = {}
if os.path.exists(path):
    try:
        cur = json.load(open(path))
    except Exception:
        cur = {}
cur.update({
    "slug": slug,
    "state": "queued",
    "note": f"queued behind {ahead} running project(s)",
    "updated_at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
})
json.dump(cur, open(path, "w"), ensure_ascii=False, indent=2)
PY
    say "queued $SLUG -> projects/queue/${SLUG}/task.txt"
  fi
  if [ "$AHEAD" = "0" ]; then
    MSG="تم استلام طلبك. الطابور ممتلئ الآن، وسأبدأ مشروعك فور انتهاء مشروع يعمل."
  else
    MSG="تم استلام طلبك. في الطابور ${AHEAD} مشروعًا قبله، وسأخبرك لحظة بدء مشروعك."
  fi
  out queued "$AHEAD" "$MSG"
  exit 0
fi

# ---------------------------------------------------------------- dispatch
PAYLOAD="$(python3 - "$SLUG" "$TASK" "$TIER" "$REPO" <<'PY'
import json, sys
slug, task, tier, repo = sys.argv[1:5]
print(json.dumps({"event_type": "project_task",
                  "client_payload": {"project": slug, "task": task,
                                     "model_tier": tier, "project_repo": repo}},
                 ensure_ascii=False))
PY
)"

if [ "$DRY" = "1" ]; then
  say "dry-run: would dispatch $SLUG tier=$TIER repo=${REPO:-none} token=${TOKEN:+present}"
  echo "$PAYLOAD" >&2
  out dispatched "$AHEAD" "بدأت مشروعك الآن، وسأخبرك بالنتيجة لما يخلص."
  exit 0
fi

if [ -z "$TOKEN" ]; then
  out error 0 "ما قدرتش أبدأ المشروع: مفتاح GitHub غير متاح في هذه الجلسة. أبلغ المشرف." && exit 3
fi

CODE="$(printf '%s' "$PAYLOAD" | curl -s -o /dev/null -w '%{http_code}' \
  -X POST -H "Authorization: Bearer ${TOKEN}" \
  -H "Accept: application/vnd.github+json" \
  -H "Content-Type: application/json" \
  --data-binary @- "${API}/dispatches")"
if [ "$CODE" = "204" ]; then
  say "dispatched $SLUG (repository_dispatch project_task)"
  if [ "$AHEAD" = "0" ]; then
    out dispatched "$AHEAD" "بدأت مشروعك الآن، وسأخبرك بالنتيجة لما يخلص."
  else
    out dispatched "$AHEAD" "بدأت مشروعك الآن. في الطابور ${AHEAD} مشروعًا يعمل معه، وسأخبرك بالنتيجة لما يخلص."
  fi
  exit 0
fi

say "dispatch failed http ${CODE}"
out error "$AHEAD" "ما قدرتش أبدأ المشروع (خطأ ${CODE} من GitHub). هحاول تاني وأبلغك."
exit 4
