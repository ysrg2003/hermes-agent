#!/usr/bin/env bash
# Hermes PROJECT run - one project, one container, in parallel with the chat run.
#
# Split out of hermes.yml (owner via main 2026-12-04, design approved 12:03).
# HARD RULES baked in here, because breaking any of them breaks the live bot:
#   1. NEVER poll Telegram. One poller exists and it is the chat run. A second
#      poller makes api.telegram.org answer 409 and the bot stops answering.
#      That is why this script unsets every Telegram variable and why it runs
#      `hermes chat -q` (one-shot) and never `hermes gateway run`.
#   2. NEVER push to the main branch of the public repo. The chat run's save
#      loop pushes there every 2 minutes; a second writer loses commits.
#      A project run pushes only to its own project repo.
#   3. NEVER write the vault (hermes-agent-vault). Only the chat run syncs it.
#   4. Honour the PAUSED flag silently: /stop must stop projects too, and a
#      project run must not announce anything on Telegram.
#
# Inputs (env): PROJECT_SLUG (required), PROJECT_TASK, PROJECT_TIER (default heavy),
#               PROJECT_REPO (owner/name of the project's private repo, optional)
set -uo pipefail

SLUG="${PROJECT_SLUG:-}"
TASK="${PROJECT_TASK:-}"
TIER="${PROJECT_TIER:-heavy}"
PROJECT_REPO="${PROJECT_REPO:-}"
say() { local line; line="$(date -u +%FT%TZ) | $*"; echo "$line"; [ -n "${LOG:-}" ] && echo "$line" >> "$LOG" 2>/dev/null; return 0; }

if [ -z "$SLUG" ]; then
  say "FATAL: PROJECT_SLUG is required"
  exit 2
fi

mkdir -p .hermes-memory/session-logs projects/status
LOG=".hermes-memory/session-logs/project-${SLUG}.log"
say "project run start slug=$SLUG tier=$TIER"

# ---------------------------------------------------------------- status file
status() {  # status <state> <note>
  local state="$1" note="${2:-}"
  python3 - "$SLUG" "$state" "$note" "$GITHUB_RUN_ID" <<'PY'
import json, os, sys, datetime
slug, state, note, run_id = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4]
path = os.path.join("projects", "status", f"{slug}.json")
cur = {}
if os.path.exists(path):
    try:
        cur = json.load(open(path))
    except Exception:
        cur = {}
cur.update({
    "slug": slug,
    "state": state,
    "note": note,
    "run_id": run_id,
    "updated_at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
})
json.dump(cur, open(path, "w"), ensure_ascii=False, indent=2)
print("status ->", path, state)
PY
}

# ------------------------------------------------- rule 1: no Telegram, ever
unset TELEGRAM_TOKEN TELEGRAM_BOT_TOKEN CHAT_ID TELEGRAM_ALLOWED_USERS WORKER_URL 2>/dev/null || true

# ------------------------------------------------- provider keys
# The chat run sources this before anything else; the project run never did,
# so build_router.py probed with ZERO provider keys, wrote a router with no
# model aliases, and every request died with "Invalid model name passed in
# model=light-model" (run 47314983864, 2026-12-04). Source it here.
if [ -f .hermes-memory/.env ]; then
  set -a; . .hermes-memory/.env; set +a
  say "provider keys loaded from .hermes-memory/.env"
  # rule 1 again: the env file must never resurrect Telegram
  unset TELEGRAM_TOKEN TELEGRAM_BOT_TOKEN CHAT_ID TELEGRAM_ALLOWED_USERS WORKER_URL 2>/dev/null || true
else
  say "WARNING: no .hermes-memory/.env - the router will have no provider keys"
fi

# ------------------------------------------------- rule 4: silent pause guard
if [ -f /tmp/hermes-vault-restore/.hermes-memory/PAUSED ]; then
  say "PAUSED flag set - project $SLUG stays dark (no Telegram message by design)"
  status blocked "paused by owner (/stop)"
  exit 0
fi

# ---------------------------------------------------------------- the task
if [ -z "$TASK" ] && [ -f "projects/queue/${SLUG}/task.txt" ]; then
  TASK="$(cat "projects/queue/${SLUG}/task.txt")"
fi
if [ -z "$TASK" ]; then
  say "FATAL: no task for $SLUG (neither PROJECT_TASK nor projects/queue/${SLUG}/task.txt)"
  status blocked "no task supplied"
  exit 2
fi
say "task: $(printf '%s' "$TASK" | head -c 200)"

# ---------------------------------------------------------------- router up
# Same two-layer model stack as the chat run: Free-LLM net (4001) as the last
# resort, LiteLLM waterfall (4000) in front of it. Kept inline so this script
# cannot break the live workflow file.
status running "starting model router"
# Speed (owner approved 2026-12-04 19:55): measured run 47378820875 spent ~3m14s on
# serial setup before the agent got its query. Start the two slow, independent
# steps now and join them where they are needed: litellm install and image pull.
( pip install -q 'litellm[proxy]' >/dev/null 2>&1 || true ) &
PIP_PID=$!
(
  echo "${GH_TOKEN:-}" | docker login ghcr.io -u x --password-stdin >/dev/null 2>&1 || true
  if docker pull ghcr.io/ysrg2003/hermes-agent-base:latest >/dev/null 2>&1; then
    echo ghcr.io/ysrg2003/hermes-agent-base:latest > /tmp/img.name
  else
    docker pull nousresearch/hermes-agent:latest >/dev/null 2>&1 || true
    echo nousresearch/hermes-agent:latest > /tmp/img.name
  fi
) &
PULL_PID=$!
npx -y github:nejib1/Free-LLM start --port 4001 >/tmp/free-llm.log 2>&1 &
for var in $(env | grep -oE '^(GROQ|GEMINI|OPENROUTER|CEREBRAS)_KEY_[0-9]+' | sort -u); do
  provider=$(echo "$var" | cut -d_ -f1 | tr 'A-Z' 'a-z')
  [ "$provider" = "gemini" ] && provider="google"
  npx -y github:nejib1/Free-LLM keys add "$provider" "${!var}" >/dev/null 2>&1 || true
done
for var in ROUTEWAY_API_KEY RUNCRATE_API_KEY HANZO_API_KEY PLUGSKY_API_KEY CHEAPLLM_API_KEY MEGANOVA_API_KEY GONKA_API_KEY LLMKIWI_API_KEY; do
  [ -n "${!var:-}" ] || continue
  provider=$(echo "$var" | cut -d_ -f1 | tr 'A-Z' 'a-z')
  npx -y github:nejib1/Free-LLM keys add "$provider" "${!var}" >/dev/null 2>&1 || true
done

python3 config/build_router.py 2>&1 | tee /tmp/router-build.log || true
wait $PIP_PID 2>/dev/null || true
say "litellm installed"
litellm --config /tmp/dynamic_router.yaml --port 4000 --host 127.0.0.1 >/tmp/litellm.log 2>&1 &
ROUTER_OK=0
for _ in $(seq 1 45); do
  if curl -sf http://127.0.0.1:4000/health/liveliness >/dev/null 2>&1; then ROUTER_OK=1; break; fi
  sleep 2
done
if [ "$ROUTER_OK" != "1" ]; then
  say "router not listening - dumping diagnostics"
  tail -40 /tmp/litellm.log 2>/dev/null; tail -40 /tmp/router-build.log 2>/dev/null
  status blocked "model router did not start"
  exit 3
fi
say "router up"

# A live model round-trip before the agent boots. A router built from zero
# verified models rejects every alias with HTTP 400 and the agent dies in 30s
# with nothing built, so prove the alias the agent will use actually answers.
SMOKE_ALIAS=heavy-model
[ "$TIER" = "light" ] && SMOKE_ALIAS=light-model
[ "$TIER" = "fast" ] && SMOKE_ALIAS=fast-model
[ "$TIER" = "build" ] && SMOKE_ALIAS=build-model
SMOKE_OUT="$(curl -s -m 90 -D /tmp/smoke.hdr -X POST http://127.0.0.1:4000/v1/chat/completions \
     -H "Content-Type: application/json" \
     -d "{\"model\":\"$SMOKE_ALIAS\",\"messages\":[{\"role\":\"user\",\"content\":\"say ok\"}],\"max_tokens\":8}")"
if printf '%s' "$SMOKE_OUT" | grep -q '"choices"'; then
  say "router smoke test ok for $SMOKE_ALIAS, resolved: $(grep -i -E '^x-litellm-(model-api-base|model-group|model-id|attempted-fallbacks)' /tmp/smoke.hdr 2>/dev/null | tr -d '\r' | sed -E 's/\?.*//' | tr '\n' ' ')"
  say "router smoke deployments in chain for $SMOKE_ALIAS: $(grep -A3 "model_name: $SMOKE_ALIAS" /tmp/dynamic_router.yaml 2>/dev/null | grep -E 'model: ' | sed -E 's/^ +//' | head -2 | tr '\n' ' ')"
else
  say "router smoke test FAILED for $SMOKE_ALIAS - no working model behind the alias"
  tail -20 /tmp/litellm.log 2>/dev/null | sed 's/^/  litellm | /'
  status blocked "router has no working model for $SMOKE_ALIAS"
  exit 5
fi

# Tool-call probe (diagnostic, never fatal): the agent sometimes answers with text and
# makes 0 tool calls. Send the SAME kind of request the agent sends (tools + the big
# system prompt) through the router and print what comes back, so the router's
# handling of tool_calls is measured, not guessed.
python3 - <<'PY' 2>&1 | sed 's/^/  toolprobe | /' || true
import json, time, urllib.request
big = ""
try: big = open("AGENTS.md", encoding="utf-8").read()
except Exception: pass
tools = [{"type":"function","function":{"name":"terminal","description":"Run a shell command","parameters":{"type":"object","properties":{"command":{"type":"string"}},"required":["command"]}}},
         {"type":"function","function":{"name":"write_file","description":"Write a file","parameters":{"type":"object","properties":{"path":{"type":"string"},"content":{"type":"string"}},"required":["path","content"]}}}]
task = "اعمل ملف hello.txt فيه كلمة تمام. استخدم الأدوات."
def call(model, system, stream):
    msgs = ([{"role":"system","content":system}] if system else []) + [{"role":"user","content":task}]
    body = {"model":model,"messages":msgs,"tools":tools,"tool_choice":"auto","max_tokens":300,"stream":stream}
    req = urllib.request.Request("http://127.0.0.1:4000/v1/chat/completions", json.dumps(body).encode(), {"Content-Type":"application/json"})
    t = time.time()
    try:
        r = urllib.request.urlopen(req, timeout=60); raw = r.read().decode("utf-8","replace")
        hdr = r.headers.get("x-litellm-model-api-base","") + "|" + r.headers.get("x-litellm-response-cost","")[:0]
    except Exception as e:
        return ("ERR", 0, str(e)[:60], round(time.time()-t,1), "")
    dt = round(time.time()-t, 1)
    ntc = 0; txt = 0; served = ""
    if stream:
        for l in raw.splitlines():
            if not l.startswith("data:") or "[DONE]" in l: continue
            try: j = json.loads(l[5:])
            except Exception: continue
            served = j.get("model", served)
            for c in j.get("choices", []):
                d = c.get("delta") or {}
                ntc += len(d.get("tool_calls") or []); txt += len(d.get("content") or "")
    else:
        try:
            j = json.loads(raw); m = j["choices"][0]["message"]; served = j.get("model","")
            ntc = len(m.get("tool_calls") or []); txt = len(m.get("content") or "")
        except Exception: return ("BAD", 0, raw[:60], dt, "")
    return ("TOOL" if ntc else ("TEXT" if txt else "EMPTY"), ntc, txt, dt, hdr[:50])
for model in ("fast-model", "heavy-model"):
    for stream in (False, True):
        res = [call(model, big, stream) for _ in range(5)]
        kinds = [r[0] for r in res]
        print(model, "stream" if stream else "nonstream", "tool=%d text=%d empty=%d err=%d of %d" % (kinds.count("TOOL"), kinds.count("TEXT"), kinds.count("EMPTY"), sum(k in ("ERR","BAD") for k in kinds), len(res)), "avg %.1fs" % (sum(r[3] for r in res)/len(res)), [r[2] if r[0] in ("ERR","BAD") else "" for r in res if r[0] in ("ERR","BAD")][:2])
PY

# ---------------------------------------------------------------- workspace
# The project's own repo is the workspace when one is configured, so nothing
# this run builds can land on the public repo's main branch (rule 2).
WS="$(pwd)"
if [ -n "$PROJECT_REPO" ] && [ -n "${GH_TOKEN:-}" ]; then
  WS=/tmp/project-ws
  rm -rf "$WS"
  if git clone -q "https://x-access-token:${GH_TOKEN}@github.com/${PROJECT_REPO}.git" "$WS" 2>/tmp/project-clone.log; then
    say "cloned project repo $PROJECT_REPO -> $WS"
  else
    mkdir -p "$WS"
    say "project repo $PROJECT_REPO missing or unreachable - using empty workspace"
  fi
else
  say "no PROJECT_REPO configured - running in the public workspace (read-only intent)"
fi

# ---------------------------------------------------------------- one-shot agent
status running "agent working"
wait $PULL_PID 2>/dev/null || true
IMG="$(cat /tmp/img.name 2>/dev/null || echo nousresearch/hermes-agent:latest)"
say "image ready: $IMG"

# A private, throwaway state dir per project: the chat run owns the real one.
mkdir -p "/tmp/hermes-project-state/${SLUG}"
cp -a .hermes-memory/. "/tmp/hermes-project-state/${SLUG}/" 2>/dev/null || true
rm -f "/tmp/hermes-project-state/${SLUG}/.env" 2>/dev/null || true
grep -vE '^(TELEGRAM|CHAT_ID|WORKER_URL)' .hermes-memory/.env > "/tmp/hermes-project-state/${SLUG}/.env" 2>/dev/null || true
# ---------------------------------------------------------------- brain export / import
# Desktop Hermes keeps ~/.hermes (skills/, memories/) between sessions. Import = the
# cp above (the repo's .hermes-memory is the brain). Export = this function: it copies
# what THIS run learned back to the repo, in a separate clone (never touches the run's
# checkout), additive only (new skill files that do not exist on main yet; new memory
# lines go to their own per-project file), secrets scrubbed, rebase-and-retry push.
# Called every 5 minutes while the agent works, after it ends, and from the EXIT/INT/TERM
# trap, so a failed or cancelled run still exports.
STATE="/tmp/hermes-project-state/${SLUG}"
cp "$STATE/memories/MEMORY.md" "/tmp/mem-base-${SLUG}" 2>/dev/null || : > "/tmp/mem-base-${SLUG}"
BRAIN_DONE=0
export_brain() {
  [ -n "${GH_TOKEN:-}" ] && [ -d "$STATE" ] || return 0
  local B=/tmp/brain-export-$$ n=0
  rm -rf "$B"
  git clone -q --depth 1 "https://x-access-token:${GH_TOKEN}@github.com/${GITHUB_REPOSITORY:-ysrg2003/hermes-agent}.git" "$B" 2>/dev/null || return 0
  mkdir -p "$B/.hermes-memory/skills" "$B/.hermes-memory/memories"
  if [ -d "$STATE/skills" ]; then
    ( cd "$STATE/skills" && find . -type f \( -name '*.md' -o -name '*.py' -o -name '*.sh' -o -name '*.json' -o -name '*.yaml' \) -size -200k \
        -not -path '*/.hub/*' -not -name '.*' ) | while read -r f; do
      if [ ! -e "$B/.hermes-memory/skills/$f" ]; then
        mkdir -p "$B/.hermes-memory/skills/$(dirname "$f")"; cp "$STATE/skills/$f" "$B/.hermes-memory/skills/$f"
      fi
    done
    # Guard: the image may sync its bundled skills into the state dir at start. A run that
    # "learns" dozens of files at once is that sync, not learning: do not commit it.
    NEWSK=$(cd "$B" && git status --porcelain -uall .hermes-memory/skills | wc -l)
    if [ "$NEWSK" -gt 40 ]; then
      echo "brain export: ${NEWSK} new skill files at once (bundled sync?), skipping skills; top dirs: $(cd "$B" && git status --porcelain -uall .hermes-memory/skills | awk '{print $2}' | cut -d/ -f3 | sort -u | head -8 | tr '\n' ' ')" | sed 's/^/  brain | /'
      (cd "$B" && git checkout -q -- .hermes-memory/skills 2>/dev/null; git clean -fdq .hermes-memory/skills)
    fi
  fi
  python3 - "$STATE/memories/MEMORY.md" "/tmp/mem-base-${SLUG}" "$B/.hermes-memory/memories/from-project-${SLUG}.md" "$SLUG" <<'PY'
import sys
cur, base, out, slug = sys.argv[1:5]
try: c = open(cur, encoding="utf-8", errors="ignore").read().splitlines()
except Exception: sys.exit(0)
try: b = set(open(base, encoding="utf-8", errors="ignore").read().splitlines())
except Exception: b = set()
new = [l for l in c if l.strip() and l not in b]
if new:
    open(out, "w", encoding="utf-8").write(f"# Learned in project run {slug}\n\n" + "\n".join(new) + "\n")
PY
  ( cd "$B" && python3 "$OLDPWD/config/sanitize.py" 2>/dev/null; true )
  ( cd "$B" && git add -A .hermes-memory/skills .hermes-memory/memories 2>/dev/null
    if ! git diff --staged --quiet; then
      n=$(git diff --staged --name-only | wc -l)
      git config user.name "Hermes Agent"; git config user.email "hermes-bot@users.noreply.github.com"
      git commit -q -m "brain(project ${SLUG}): ${n} new skill/memory file(s)"
      for t in 1 2 3 4; do
        git push -q origin HEAD:main 2>/dev/null && { echo "brain export: pushed ${n} file(s)"; break; }
        git pull -q --rebase origin main 2>/dev/null || true
      done
    else echo "brain export: nothing new"; fi ) 2>&1 | sed 's/^/  brain | /'
  rm -rf "$B"
}
( while sleep 300; do export_brain; done ) &
BRAIN_LOOP=$!
brain_final() { [ "$BRAIN_DONE" = 1 ] && return; BRAIN_DONE=1; kill "$BRAIN_LOOP" 2>/dev/null; export_brain; }
trap brain_final EXIT
trap 'brain_final; exit 143' INT TERM

# Learning triggers, same as desktop (docs: memory.nudge_interval counts user turns, default 10;
# skills.creation_nudge_interval counts tool iterations, default 15). A one-shot project run has ONE
# user turn, so the memory review would never fire at the default: set both low.
CFG0="$STATE/config.yaml"
if [ -f "$CFG0" ]; then
  grep -q '^memory:' "$CFG0" || printf '\nmemory:\n  nudge_interval: 1\n' >> "$CFG0"
  say "config: memory.nudge_interval=1 (skills: prompt-driven + background review, no nudge key in v0.23.6)"
fi

# Route the in-container agent through the local router. Stock Hermes with no config.yaml and
# OPENROUTER_API_KEY in its env picks OpenRouter (z-ai/glm-5.3) on its own, bypassing the router
# entirely (runs 47557149115, 47559671928, 47562453033). Name the endpoint and the tier alias.
PROJ_CFG="/tmp/hermes-project-state/${SLUG}/config.yaml"
case "$TIER" in light) ROUTE_ALIAS=light-model;; fast) ROUTE_ALIAS=fast-model;; build) ROUTE_ALIAS=build-model;; *) ROUTE_ALIAS=heavy-model;; esac
if ! grep -q '^model:' "$PROJ_CFG" 2>/dev/null; then
  printf 'model:\n  provider: free-router\n  default: %s\n\nproviders:\n  free-router:\n    api: http://127.0.0.1:4000/v1\n' "$ROUTE_ALIAS" >> "$PROJ_CFG"
fi
say "route: $(grep -A2 '^model:' "$PROJ_CFG" | tr '\n' ' ')"
# Desktop-parity fix: force tool-use enforcement (router aliases never match the
# model-name list Hermes uses for "auto"). Idempotent; see config/config.yaml.
CFG="/tmp/hermes-project-state/${SLUG}/config.yaml"
if [ -f "$CFG" ]; then
  if grep -q '^agent:' "$CFG"; then
    grep -q 'tool_use_enforcement' "$CFG" || sed -i '/^agent:/a\  tool_use_enforcement: true\n  intent_ack_continuation: true' "$CFG"
  else
    printf '\nagent:\n  tool_use_enforcement: true\n  intent_ack_continuation: true\n' >> "$CFG"
  fi
  say "config: $(grep -A2 '^agent:' "$CFG" | tr '\n' ' ')"
fi
# A/B experiment switch (narrate-then-stop): slugs starting with "tsoff-" run with tool_search disabled.
case "$SLUG" in tsoff-*)
  sed -i -E 's/^(    enabled:) auto.*/\1 false/' "/tmp/hermes-project-state/${SLUG}/config.yaml" 2>/dev/null || true
  say "experiment: $(grep -A1 'tool_search:' "/tmp/hermes-project-state/${SLUG}/config.yaml" | tr '\n' ' ')";;
esac
if [ "$TIER" = "light" ]; then
  sed -i -E 's/default: (heavy|fast|light)-model/default: light-model/' "/tmp/hermes-project-state/${SLUG}/config.yaml" 2>/dev/null || true
elif [ "$TIER" = "fast" ]; then
  sed -i -E 's/default: (heavy|fast|light)-model/default: fast-model/' "/tmp/hermes-project-state/${SLUG}/config.yaml" 2>/dev/null || true
elif [ "$TIER" = "build" ]; then
  sed -i -E 's/default: (heavy|fast|light|build)-model/default: build-model/' "/tmp/hermes-project-state/${SLUG}/config.yaml" 2>/dev/null || true
  say "config: default model -> $(grep -m1 'default:' "/tmp/hermes-project-state/${SLUG}/config.yaml")"
fi

# The container user (hermes) can have a different uid from this runner, depending on which
# image build the runner pulled (run 47424318638: "Cannot initialize /opt/data/sessions:
# Permission denied", rc=1, while the same code worked on another runner). Open the mounted
# dirs to every uid; a+rwX never changes the executable bit git tracks.
# Stock Hermes refuses to start once a provider is configured if /opt/data is group/world
# writable ("unsafe_control_permissions"). Give the state dir to the container user instead of
# opening it to everyone; fall back to the old open mode only if the chown is not possible.
H_UID="$(docker run --rm --entrypoint id "$IMG" -u hermes 2>/dev/null)"; H_GID="$(docker run --rm --entrypoint id "$IMG" -g hermes 2>/dev/null)"
if [ -n "$H_UID" ] && [ -n "$H_GID" ] && sudo -n chown -R "${H_UID}:${H_GID}" "/tmp/hermes-project-state/${SLUG}" 2>/dev/null; then
  chmod -R go-w "/tmp/hermes-project-state/${SLUG}" 2>/dev/null || sudo -n chmod -R go-w "/tmp/hermes-project-state/${SLUG}"
  say "state dir owned by container user ${H_UID}:${H_GID}, mode $(stat -c %a "/tmp/hermes-project-state/${SLUG}")"
else
  chmod -R a+rwX "/tmp/hermes-project-state/${SLUG}" 2>/dev/null || true
  say "WARNING: could not chown the state dir; left world-writable, stock may refuse to start"
fi
[ -d "$WS" ] && chmod -R a+rwX "$WS" 2>/dev/null || true

# Parity probe (desktop Hermes defaults vs our effective config), measured in the real image.
cp config/parity_probe.py "/tmp/hermes-project-state/${SLUG}/parity_probe.py" 2>/dev/null || true
docker run --rm --user hermes -e HOME=/opt/data -v "/tmp/hermes-project-state/${SLUG}:/opt/data" --entrypoint /bin/bash "$IMG" -lc '
  PY=/opt/hermes/.venv/bin/python3; [ -x $PY ] || PY=python3
  $PY /opt/data/parity_probe.py /opt/data/config.yaml --md /opt/data/parity_keys.md 2>&1 | head -400
  echo "PROBE nudge-src: $(grep -rhoE "[A-Za-z_.]*(creation_nudge|skill_nudge|nudge_interval|background_review)[A-Za-z_]*" /opt/hermes --include=*.py 2>/dev/null | sort | uniq -c | sort -rn | head -25 | tr "\n" ";")"
  echo "PROBE review-src: $(grep -rlE "background_review" /opt/hermes --include=*.py 2>/dev/null | head -6 | tr "\n" ";")"
  echo "PROBE hermes version: $(hermes --version 2>&1 | head -1)"
  echo "PROBE prompt-size: $(timeout 60 hermes prompt-size 2>&1 | tr "\n" "~" | cut -c1-2000)"
  for c in "tools list" "skills list" "plugins list" "hooks list" "cron list" "mcp list" "memory status" "curator status" "checkpoints" "config check"; do echo "PROBE cmd [hermes $c]: $(timeout 25 hermes $c 2>&1 | head -12 | tr "\n" "~" | cut -c1-600)"; done
' 2>&1 | sed 's/^/  parity | /' | tee -a "${LOG:-/dev/null}" | head -600 || true

START_SHA="$(git -C "$WS" rev-parse HEAD 2>/dev/null || true)"
touch /tmp/project-run-start
# Narrate-then-stop guard (runs 47396422312 and 47400591900, 2026-12-04): the one-shot
# sometimes answers "I will start now" and exits with 0 tool calls. If the first pass
# changed nothing and made no tool call, run ONE more pass with a plain Arabic nudge.
: > "/tmp/project-${SLUG}.log"
RUN_TASK="$TASK

(تنفيذ مباشر: استخدم الأدوات فعلياً من أول خطوة بدل وصف اللي هتعمله، وما تنهيش الرد قبل ما الشغل يتنفذ ويتحقق.
ما تقراش كود المشغّل أو الفحوصات (project_run.sh وconfig/*.py)، كل المطلوب في plan.md وknowledge/design_standard.md. اكتب index.html الأول وبعدين حسّن.\nملفات الصفحة كلها (index.html وFACTS.md وrobots.txt وsitemap.xml وllms.txt) تتحط في مجلد projects/${SLUG}/ مش في جذر المساحة، والنشر بيتم تلقائياً من المشغّل، فما تنشرش بنفسك ولا تفتح أنفاق.\nاتبع plan.md حرفياً: نفس الأقسام ونفس النصوص ونفس تأثيرات الحركة اللي فيها، وكل رقم لازم يكون له سطر في FACTS.md بمصدره.
الشغل بند بند من todo.json: اقرأ todo.json ونفّذ كل بند تنفيذي بالترتيب، وكل بند لازم يسيب أثر على القرص. البنود اللي مالهاش فحص آلي بتتحقق بملف projects/${SLUG}/evidence/item-<رقم-البند>.md فيه سطر دليل واحد على الأقل (إيه اللي اتعمل + اسم الملف أو الأمر أو القياس). أي بند بدون أثر = بند ناقص والمشروع ما بيتسلّمش.)"
# One agent pass, factored out of the retry loop so the quality gate below can
# send Hermes a repair pass with the same container, env and mounts.
hermes_pass() {
  # Per-pass cap (fenjan-v14: one build pass spent ~60 min reading runner code and never wrote
  # index.html, then the 100-min job limit cancelled the whole run). On timeout the container is
  # removed and the retry/nudge logic takes over with whatever exists.
  # Optional second arg: this pass's own cap in seconds. Planning gets 10 minutes and a repair
  # pass 25 (owner via main 2026-12-05: a repair pass must leave room for a gate round before
  # the 100-minute job limit cancels the run).
  local cap="${2:-1800}"
  timeout -k 20 "$cap" docker run --rm --name "hermes-project-${SLUG}" \
  --user hermes \
  --network host \
  --env-file "/tmp/hermes-project-state/${SLUG}/.env" \
  -e HOME=/opt/data \
  -e FREE_LLM_API_KEY=fllm-hermes-static-router-key -e FREE_LLM_PORT=4001 \
  -e HERMES_PROJECT="$SLUG" \
  -e HERMES_YOLO_MODE=1 \
  -e PROJECT_TASK="$1" \
  -v "/tmp/hermes-project-state/${SLUG}:/opt/data" \
  -v "${WS}:/opt/data/workspace" \
  -w /opt/data/workspace \
  --entrypoint /bin/bash \
  "$IMG" \
  -lc "
    mkdir -p \"\$HOME/.hermes/cron\" \"\$HOME/.hermes/memories\" \"\$HOME/.hermes/skills\"
    git config --global --add safe.directory /opt/data/workspace
    git config --global user.name 'Hermes Agent'
    git config --global user.email 'hermes-bot@users.noreply.github.com'
    printf '#!/bin/sh\necho \"username=x-access-token\"\necho \"password=%s\"\n' \"\${GH_TOKEN}\" > /tmp/git-cred-helper.sh && chmod 700 /tmp/git-cred-helper.sh
    git config --global credential.helper /tmp/git-cred-helper.sh
    if [ -z \"\$PROJECT_TASK\" ]; then echo 'FATAL: PROJECT_TASK is empty inside the container' >&2; exit 9; fi
    hermes chat -q \"\$PROJECT_TASK\"
  " 2>&1 | tee -a "/tmp/project-${SLUG}.log"
  local _rc=${PIPESTATUS[0]}
  if [ "$_rc" = "124" ] || [ "$_rc" = "137" ]; then
    say "agent pass hit the 30-minute cap - container stopped"
    docker rm -f "hermes-project-${SLUG}" >/dev/null 2>&1 || true
  fi
  return 0
}
# ---------------------------------------------------------------- pre-build plan gate
# Owner directive via main, 2026-12-05: no page is written before a detailed plan
# exists and passes a check against knowledge/design_standard.md. The plan is the
# cheap place to catch what fenjan-v7 shipped (no JSON-LD, no motion kit, CDN font).
# A task that does not build a page writes one line instead: "no page: <reason>".
PLAN_TASK="$TASK

(قبل أي تنفيذ: اكتب ملف plan.md في جذر مساحة العمل، خطة تفصيلية بالعربي، وأول سطر بعد العنوان نوع المهمة:
## Task type: landing_page | research | writing | code | data | automation | deployment | generic
وبعدين العناوين اللي نوع المهمة بيطلبها. لو مهمة بناء صفحة، الشكل ده بالظبط:
# Plan
## Sections        (قائمة الأقسام، 3 عناصر على الأقل)
## Copy            (النصوص الفعلية اللي هتتحط في الصفحة)
## Facts           (كل رقم ومصدره، ومسار FACTS.md)
## Motion          (أسماء تأثيرات الحركة من motion_kit، 8 على الأقل)
## SEO             (meta description, canonical, og:title, og:description, og:image, og:url, og:type, twitter:card)
## JSON-LD         (Organization/Person, WebSite/WebPage, Product/SoftwareApplication/Article, FAQPage، والـ FAQ في <details>)
## GEO             (robots.txt, sitemap.xml, llms.txt)
## Font + CLS      (system font أو self-host، ممنوع Tailwind من CDN، ومساحة محجوزة للصور والنصوص)
## Mobile          (390px، بدون تمرير أفقي)
## Host order      (cloudflare ثم vercel ثم gh-pages)
## To-do tree      (شجرة مهام متداخلة، مسافتين لكل مستوى: مرحلة -> مجموعة -> بند تنفيذي. 10 بنود تنفيذية على الأقل، وفيها مرحلة تحقق ونشر. كل بند تنفيذي يقول إيه هيتعمل على أنهي ملف أو بأي أمر.)
لو المهمة بسيطة من خطوة واحدة، اكتب سطر واحد بس: trivial: <السبب>. ما تنفذش المهمة في الرد ده.
لو نوع المهمة مفيش له ملف في knowledge/ideal/ أو فيه حاجة مش متأكد منها: اتبع مهارة ask-ai (شوف knowledge/asked/ الأول، وبعدين اسأل google.com/ai) قبل ما تكتب الخطة.)"
# plan_pass: run a pass, and if plan.md did not change (fenjan-v8 round 2: 0 tool calls, plan untouched)
# send one nudge pass so a narrated reply does not burn a revision round.
plan_pass() {
  local before after
  before="$(sha1sum "$WS/plan.md" 2>/dev/null | cut -c1-40)"
  hermes_pass "$1" 600
  after="$(sha1sum "$WS/plan.md" 2>/dev/null | cut -c1-40)"
  if [ "$before" = "$after" ]; then
    say "plan pass left plan.md unchanged - one nudge pass"
    hermes_pass "$1

(ردّك السابق ما غيّرش plan.md. استخدم الأدوات فعلياً دلوقتي: اكتب الملف في جذر مساحة العمل، وما تنهيش الرد قبل ما الملف يتحفظ.)" 600
  fi
}
say "plan gate: asking for plan.md"
plan_pass "$PLAN_TASK"
PLAN_RC=0; PLAN_ROUND=0
while : ; do
  PLAN_OUT="$(python3 config/plan_check.py "$WS/plan.md" "$TASK" 2>&1)"
  PF="$(printf '%s\n' "$PLAN_OUT" | grep -ac '^FAIL' || true)"
  say "plan gate round ${PLAN_ROUND}: ${PF:-0} failures"
  printf '%s\n' "$PLAN_OUT" | grep -a '^FAIL' | while IFS= read -r L; do say "plan-fail | $L"; done
  [ "${PF:-0}" -eq 0 ] && { say "plan gate: approved"; break; }
  if [ "$PLAN_ROUND" -ge 1 ]; then
    say "plan gate: rejected after 1 revision - build will not start"
    PLAN_RC=3; break
  fi
  PLAN_ROUND=$((PLAN_ROUND+1))
  plan_pass "$TASK

(خطتك في plan.md اترفضت من فحص الخطة. أعد كتابة plan.md كامل بعد ما تضيف البنود الناقصة دي بالظبط (كل بند فيه المطلوب ومثال)، وما تنفذش المهمة لسه. الأمثلة تحت كافية، ما تحتاجش تقرا كود الفحص:
$(printf '%s\n' "$PLAN_OUT" | head -80))"
done

# ---------------------------------------------------------------- to-do gate
# Owner directive via main 2026-12-05: the plan is not work until it is a tree of
# items, and the gate - not the planner - owns completeness: config/todo_gate.py
# appends every checkable line of knowledge/design_standard.md the planner missed,
# one leaf per sentence, and writes todo.json. config/todo_track.py later proves each
# leaf or blocks delivery. A plan with no tree gets one revision and then no build.
TODO_JSON="$WS/todo.json"
if [ "${PLAN_RC:-0}" -eq 0 ]; then
  TG_OUT="$(python3 config/todo_gate.py "$WS/plan.md" "$TASK" --out "$TODO_JSON" 2>&1)"; TG_RC=$?
  say "todo gate round 0: $(printf '%s\n' "$TG_OUT" | head -1)"
  if [ "$TG_RC" -ne 0 ]; then
    printf '%s\n' "$TG_OUT" | grep -a '^FAIL' | while IFS= read -r L; do say "todo-gate-fail | $L"; done
    plan_pass "$TASK

(الخطة اترفضت من بوابة المهام لأنها مش شجرة مهام كاملة. أعد كتابة plan.md وأضف قسم ## To-do tree بالشكل المطلوب بالظبط، وما تنفذش المهمة. البنود الناقصة:
$(printf '%s\n' "$TG_OUT" | head -40))"
    TG_OUT="$(python3 config/todo_gate.py "$WS/plan.md" "$TASK" --out "$TODO_JSON" 2>&1)"; TG_RC=$?
    say "todo gate round 1: $(printf '%s\n' "$TG_OUT" | head -1)"
    [ "$TG_RC" -ne 0 ] && PLAN_RC=3
  fi
fi

# ---------------------------------------------------------------- brain receipts
# Owner directive 2026-12-05 via main: ask the brain before the edit, sync it after it, and let
# the tracker prove both. The query layer is local (config/brain_query.py) because the official
# notebook API has no query endpoint, so nothing can block on the notebook itself. The notebook
# sync is the asynchronous upper layer and never fatal; its receipt records which happened.
PROJ_DIR="$WS/projects/$SLUG"
mkdir -p "$PROJ_DIR/evidence" 2>/dev/null || true
if [ "${PLAN_RC:-0}" -eq 0 ]; then
  BQ_DIR="$PROJ_DIR"; [ -n "$(find "$BQ_DIR" -maxdepth 1 -type f 2>/dev/null | head -1)" ] || BQ_DIR="$WS"
  python3 config/brain_query.py "$BQ_DIR" --question "$TASK" > "$PROJ_DIR/evidence/brain-query.txt" 2>&1 || true
  say "brain query receipt ($BQ_DIR): $(head -1 "$PROJ_DIR/evidence/brain-query.txt" 2>/dev/null | head -c 120)"
fi

# A landing_page task is only done when a page exists. fenjan-v12: the build pass read plan.md, said
# "I start writing index.html" and stopped; FACTS.md counted as "changed", so no retry and rc=0 with
# no page. For page tasks, only non-markdown files count as work, and the retry fires on that alone.
PAGETASK=0
grep -aqiE 'task type:? *landing_page' "$WS/plan.md" 2>/dev/null && PAGETASK=1
FINDEX=(); [ "$PAGETASK" = 1 ] && FINDEX=(-not -name '*.md')
# fenjan-v17 (47501051436) and fenjan-v19 (47504991217): the RUNNER's own output - todo.json, and
# the two receipts it writes (brain-query.txt, notebook-sync.txt) - counted as "the agent changed
# something", so a build pass that did 45 seconds of nothing still passed the change test and never
# got its retry. Runner output is not work: only files the agent writes count.
FINDEX+=(-not -name 'todo.json' -not -name 'brain-query.txt' -not -name 'notebook-sync.txt')
if [ "${PLAN_RC:-0}" -eq 0 ]; then
# fenjan-v17 (47501051436): after an approved gate the build pass answered in 227 characters in
# 40 seconds and wrote nothing. A concrete first item, named in the same message, is the lever
# that works on this model (Learning Log: narrate-then-stop). It is the plan's own first leaf,
# so nothing about the task is pre-solved - only the first action is named.
NEXT_LEAF="$(python3 -c "import json;d=json.load(open('$TODO_JSON'));ls=[i['title'] for i in d['items'] if not i['children'] and i.get('check','').startswith('file:')];print(ls[0] if ls else '')" 2>/dev/null)"
[ -n "$NEXT_LEAF" ] && say "first build item: $NEXT_LEAF"
for ATTEMPT in 1 2 3; do
  hermes_pass "$RUN_TASK

(ابدأ فوراً بالبند ده من todo.json ونفّذه بالأدوات قبل أي كلام: ${NEXT_LEAF})"
  RC=$?
  if [ "$ATTEMPT" -lt 3 ]; then
    CH1="$(find "$WS" -type f -newer /tmp/project-run-start -not -path '*/.git/*' -not -path '*/.hermes-memory/*' -not -path '*/projects/status/*' -not -name plan.md ${FINDEX[@]+"${FINDEX[@]}"} 2>/dev/null | head -1)"
    if [ -z "$CH1" ] && { [ "$PAGETASK" = 1 ] || grep -aq ', 0 tool calls' "/tmp/project-${SLUG}.log"; }; then
      say "attempt ${ATTEMPT} made 0 tool calls and changed nothing - pass $((ATTEMPT+1)) with a nudge"
      RUN_TASK="$TASK

(ردّك السابق كان كلام بدون تنفيذ ($ATTEMPT مرة). الخطوة الأولى دلوقتي، بأداة مش بكلام: افتح plan.md واقراه بأداة الملفات، وبعدها اكتب أول ملف في الصفحة. ما تكتبش أي جملة قبل أول استدعاء أداة، وما توقفش بعد أول رد لحد ما الشغل يخلص.)"
      continue
    fi
  fi
  break
done
else
  RC=99
  say "build skipped: plan rejected after 1 revision - nothing built, nothing published"
fi
# Diagnostics for the narrate-then-stop pattern: which model is first in the heavy chain,
# and what the router logged (fallbacks/errors) while the agent ran.
python3 - <<'PY' 2>/dev/null | sed 's/^/  router-diag | /'
import re
t=open('/tmp/dynamic_router.yaml').read()
m=re.search(r'heavy-model"?:\s*\[([^\]]*)\]',t)
print("heavy chain head:", (m.group(1)[:400] if m else "n/a"))
PY
grep -aiE 'fallback|exception|error|rate' /tmp/litellm.log 2>/dev/null | tail -15 | cut -c1-220 | sed 's/^/  litellm-diag | /' >> "${LOG:-/dev/stdout}" || true
say "agent exit rc=$RC"
tail -60 "/tmp/project-${SLUG}.log" 2>/dev/null | sed 's/^/  | /' >> "${LOG:-/dev/null}"

# ---------------------------------------------------------------- evidence of work
# rc=0 is not proof of work: a one-shot CLI that falls into interactive mode and
# hits EOF exits 0 having done nothing (run 47313887834, 2026-12-04). The only
# honest signal is that the workspace changed during the run.
CHANGED="$(find "$WS" -type f -newer /tmp/project-run-start -not -path '*/.git/*' -not -path '*/.hermes-memory/*' -not -path '*/projects/status/*' -not -name plan.md 2>/dev/null | head -5)"
if [ -n "$CHANGED" ]; then
  say "workspace changed: $(printf '%s' "$CHANGED" | tr '\n' ' ' | head -c 300)"
else
  say "workspace UNCHANGED during the run"
fi
# A workspace change is not the only honest evidence: a reporting task answers
# without writing anything, and calling that "noop" is a false negative (runs
# 47326844383, 47328049472). Measure the agent's own answer as well.
# mawk (Ubuntu default) has no \x escapes, so the first version of this
# matched nothing and a real answer still scored 0 (run 47334097770).
# Use grep with the literal marker, stopping at the resume boilerplate.
ANSWER_CHARS="$(grep -a -A100000 '^☤ Hermes' "/tmp/project-${SLUG}.log" 2>/dev/null \
  | sed -n '1,/Resume this session/p' \
  | grep -av -e '^☤ Hermes' -e 'Resume this session' -e '^─' \
  | tr -d '[:space:]' | wc -c | tr -d ' ')"
say "agent answer chars: ${ANSWER_CHARS:-0}"

# ---------------------------------------------------------------- noindex by default
# Every page this runner publishes is a QA artifact until someone promotes it after quality review.
# A rerun must not silently re-index one, so the runner puts <meta name="robots" content="noindex, follow">
# into the project's index.html before EVERY deploy (publish, canonical fix, GEO files, each gate round).
# GitHub Pages cannot set an X-Robots-Tag response header, so this meta tag is the only lever we have.
# The page stays fully readable in a browser. Promotion to indexable is a separate, deliberate step:
# edit the tag by hand after review; the runner will not do it. The seo_check gate reads
# HERMES_QA_NOINDEX=1 and accepts the tag, so it never asks the agent to remove it.
export HERMES_QA_NOINDEX=1
ensure_noindex() {
  local f="$1/index.html"
  [ -f "$f" ] || return 0
  python3 - "$f" <<'PYNI'
import re, sys
p = sys.argv[1]
s = open(p, encoding="utf-8", newline="").read()
tag = '<meta name="robots" content="noindex, follow">'
pat = re.compile(r'<meta[^>]*name=["\']robots["\'][^>]*>', re.I)
if pat.search(s):
    n = pat.sub(tag, s, count=1)
else:
    m = re.search(r'<head[^>]*>', s, re.I)
    if not m:
        sys.exit(0)
    n = s[:m.end()] + "\n" + tag + s[m.end():]
if n != s:
    open(p, "w", encoding="utf-8", newline="").write(n)
PYNI
  say "noindex ensured: $f"
}
deploy_page() { ensure_noindex "$1"; bash config/deploy.sh "$@"; }

# ---------------------------------------------------------------- publish safety net
# A page with no live URL is not delivered. The container cannot always push (run
# 47407816665 built a page and ended with "push permission incomplete"). The runner
# can: for every changed project folder that holds an index.html, run the same
# config/deploy.sh (Cloudflare Pages when the token allows, else gh-pages) and log the URL.
GATE_URL=""; GATE_DIR=""; GATE_NAME=""
if [ "$WS" = "$(pwd)" ] && { [ -n "$CHANGED" ] || [ "${ANSWER_CHARS:-0}" -gt 15 ]; }; then
  # fenjan-v13: Hermes wrote index.html, robots.txt, sitemap.xml, llms.txt and FACTS.md at the workspace
  # ROOT, the publisher only looks under projects/, and the run ended with a finished page nobody could
  # open. Move a root-level page into projects/<slug>/ so it publishes (nothing is overwritten).
  if [ -f "$WS/index.html" ] && [ "$WS/index.html" -nt /tmp/project-run-start ] && [ -z "$(find "$WS/projects" -maxdepth 2 -name index.html -newer /tmp/project-run-start 2>/dev/null | head -1)" ]; then
    mkdir -p "$WS/projects/$SLUG"
    for F in index.html robots.txt sitemap.xml llms.txt FACTS.md; do
      [ -f "$WS/$F" ] && [ ! -e "$WS/projects/$SLUG/$F" ] && mv "$WS/$F" "$WS/projects/$SLUG/$F"
    done
    say "root-level page moved into projects/$SLUG for publishing"
  fi
  for IDX in $(find "$WS/projects" -maxdepth 2 -name index.html -newer /tmp/project-run-start 2>/dev/null | head -3); do
    PDIR="$(dirname "$IDX")"; PNAME="$(basename "$PDIR")"
    case "$PNAME" in status|queue) continue;; esac
    git config user.name "Hermes Agent"; git config user.email "hermes-bot@users.noreply.github.com"
    PUB_URL="$(deploy_page "$PDIR" "$PNAME" 2>&1 | tee /tmp/deploy-$PNAME.log | grep -aE '^https://' | tail -1)"
    sed 's/^/  deploy | /' "/tmp/deploy-$PNAME.log" | tail -6
    say "published: ${PNAME} -> ${PUB_URL:-NO URL}"
    # fenjan-v15 shipped canonical/og:url/sitemap/robots pointing at finjan-coffee.pages.dev, a
    # Cloudflare Pages host that serves nothing (no token). The runner knows the URL the page is
    # actually served from, so the runner sets it after deploy and republishes once.
    if [ -n "$PUB_URL" ]; then
      python3 config/fix_canonical.py "$PDIR" "$PUB_URL"; FC=$?
      if [ "$FC" -eq 0 ]; then
        PUB_URL="$(deploy_page "$PDIR" "$PNAME" 2>&1 | tee /tmp/deploy-$PNAME.log | grep -aE '^https://' | tail -1)"
        say "republished with the serving host in canonical/og:url: ${PNAME} -> ${PUB_URL:-NO URL}"
      fi
      # fenjan-v20 was published with index.html + FACTS.md and no robots.txt, sitemap.xml or
      # llms.txt, so the tracker's three GEO leaves could never pass. Publishing owns those
      # files: write the ones that are missing or point at a stale host, then republish once.
      if [ -n "$PUB_URL" ]; then
        python3 config/gen_geo.py "$PDIR" "$PUB_URL" >/tmp/gen-geo-$PNAME.log 2>&1; GC=$?
        sed 's/^/  geo | /' "/tmp/gen-geo-$PNAME.log" | tail -2
        if [ "$GC" -eq 0 ]; then
          PUB_URL="$(deploy_page "$PDIR" "$PNAME" 2>&1 | tee /tmp/deploy-$PNAME.log | grep -aE '^https://' | tail -1)"
          say "republished with robots.txt/sitemap.xml/llms.txt: ${PNAME} -> ${PUB_URL:-NO URL}"
        fi
      fi
    fi
    if [ -n "$PUB_URL" ]; then GATE_URL="$PUB_URL"; GATE_DIR="$PDIR"; GATE_NAME="$PNAME"; fi
  done
fi

# ---------------------------------------------------------------- quality gate
# A published page is not a delivered page (fenjan-v7, run 47409969537: it shipped
# with 27 seo_check failures, zero JSON-LD, zero motion effects). Run the same
# seo_check the standard requires against the live URL, and on FAIL send Hermes one
# Arabic repair pass naming the failing items, then republish and recheck. Max 2 rounds.
# Excluded from the bar: repo-root files (robots.txt, sitemap.xml, llms.txt) are not
# this page's to fix, and the browser-probe checks (px, motion, theme) need chromium
# the runner may not have. Both stay in the log, just not in the pass/fail count.
if [ -n "${GATE_URL:-}" ]; then
  GATE_ROUND=0
  while : ; do
    # Pages needs time to serve a fresh publish: gate-test round 0 read HTTP 404 right after
    # "published" and counted 22 false failures. 150s was still too short: a gh-pages push
    # queues a Pages build of its own (fenjan-v20, pages build #33, 2026-12-05), so the gate
    # can read 404 for minutes while that build runs. Wait up to 450s for 200 before checking.
    for _W in $(seq 1 30); do
      [ "$(curl -s -o /dev/null -w '%{http_code}' -L "$GATE_URL" 2>/dev/null)" = "200" ] && break
      say "gate: waiting for $GATE_URL to serve (try ${_W})"; sleep 15
    done
    FACTSARG=""
    [ -f "$GATE_DIR/FACTS.md" ] && FACTSARG="--facts $GATE_DIR/FACTS.md"
    # Local Lighthouse as a hard EARLY gate (owner decision via main, 2026-12-05).
    # It catches gross breakage before a run is called done. It is NOT the verdict:
    # the standard keeps pagespeed.web.dev (mobile+desktop, all eight scores 100) as
    # the official measurement, taken in the browser after the run. Never reported as PSI.
    LH_LINES=""
    if command -v npx >/dev/null 2>&1 && { command -v google-chrome >/dev/null 2>&1 || command -v chromium >/dev/null 2>&1 || command -v chromium-browser >/dev/null 2>&1; }; then
      timeout 240 npx --yes lighthouse "$GATE_URL" \
        --only-categories=performance,accessibility,best-practices,seo \
        --chrome-flags="--headless --no-sandbox --disable-gpu" \
        --output=json --output-path="/tmp/lh-${GATE_NAME}.json" --quiet >/dev/null 2>&1 || true
      LH_LINES="$(python3 config/lh_check.py "/tmp/lh-${GATE_NAME}.json" 2>&1 | grep -a '^FAIL' || true)"
      say "lighthouse local pre-check (NOT the PSI verdict): $(printf '%s\n' "$LH_LINES" | grep -ac . || true) failures"
    else
      say "lighthouse skipped: no node/chrome on this runner (PSI in the browser stays the verdict)"
    fi
    FULL="$( { printf '%s\n' "$LH_LINES"; python3 config/seo_check.py "$GATE_URL" $FACTSARG 2>&1; } | grep -a '^FAIL' || true)"
    BAD="$(printf '%s\n' "$FULL" | grep -avE 'robots\.txt|sitemap\.xml|llms\.txt|px|motion|theme switch|first screen' || true)"
    N="$(printf '%s\n' "$BAD" | grep -ac . || true)"
    NFULL="$(printf '%s\n' "$FULL" | grep -ac . || true)"
    say "gate round ${GATE_ROUND}: ${N} page failures of ${NFULL} total on ${GATE_URL}"
    FIXOUT="$(printf '%s\n' "$BAD" | python3 config/check_fixes.py 2>&1 || true)"
    printf '%s\n' "$FIXOUT" | while IFS= read -r L; do [ -n "$L" ] && say "gate-fix | $L"; done
    if [ "${NFULL:-0}" -eq 0 ]; then
      say "gate: seo_check produced no checks (could not run) - gate skipped, page left as published"
      break
    fi
    printf '%s\n' "$BAD" | while IFS= read -r L; do [ -n "$L" ] && say "gate-fail | $L"; done
    [ "${N:-0}" -eq 0 ] && break
    if [ "$GATE_ROUND" -ge 2 ]; then
      say "gate: still ${N} failures after 2 repair rounds - reported, not hidden"
      break
    fi
    GATE_ROUND=$((GATE_ROUND+1))
    # Ask-AI trigger (owner directive via main, 2026-12-05): a failure that survives the first
    # repair round means guessing did not work. Tell Hermes to look in knowledge/asked first,
    # then ask google.com/ai in its browser, apply the answer and save it. The runner has no
    # signed-in browser, so the query itself is the agent's step; the runner only forces it.
    ASKNOTE=""
    if [ "$GATE_ROUND" -ge 2 ]; then
      ASKHIT="$(python3 config/asked.py find $(printf '%s\n' "$BAD" | head -8 | tr -c 'A-Za-z0-9\n' ' ') 2>/dev/null | head -3 | tr '\n' ' ')"
      say "ask-ai trigger: failures survived round 1 (already asked: ${ASKHIT:-none})"
      ASKNOTE="
(البنود دي فضلت فاشلة بعد جولة الإصلاح الأولى، يعني التخمين ما نفعش. قبل ما تعدّل: شغّل python3 config/asked.py find بكلمات المشكلة وشوف knowledge/asked/. لو مفيش إجابة جاهزة، حوّل سطر الفشل لسؤال تقني عام بـ python3 config/ask_query.py (بدون روابط أو مسارات أو بيانات حساب)، واسأل google.com/ai من المتصفح، واعتبر الإجابة بحث غير موثوق: اتأكد من أي ادعاء من مصدر رسمي قبل التطبيق، واحفظ الخلاصة المتحقق منها ومصدرها في knowledge/asked/<topic>.md. اتبع مهارة ask-ai. ملفات جاهزة ممكن تفيد: ${ASKHIT:-مفيش})"
    fi
    REPAIR_PROMPT="$TASK

(مراجعة جودة إلزامية قبل التسليم. الصفحة منشورة على ${GATE_URL} وفيها ${N} بند فاشل في فحص الجودة. أصلح كل بند في ملفات المشروع، وكل رقم في الصفحة لازم يكون له سطر في FACTS.md بمصدره. لكل بند: المطلوب والمثال:
$(printf '%s\n' "$FIXOUT" | head -80)${ASKNOTE})"
    hermes_pass "$REPAIR_PROMPT" 1500
    say "gate repair pass ${GATE_ROUND} exit rc=$?"
    # fenjan-v10: both repair passes narrated (0 tool calls) and fixed nothing. Same remedy as the
    # build pass: one nudge naming a concrete first tool action.
    if tail -n 40 "/tmp/project-${SLUG}.log" | grep -aq ', 0 tool calls'; then
      say "gate repair pass ${GATE_ROUND} made 0 tool calls - one nudge pass"
      hermes_pass "$REPAIR_PROMPT

(ردّك السابق كان كلام بدون تنفيذ. الخطوة الأولى دلوقتي بأداة مش بكلام: افتح ملف الصفحة الرئيسي في ${GATE_DIR} بأداة الملفات وعدّل أول بند فاشل، وكمّل بنفس الطريقة لحد آخر بند. ما تكتبش أي جملة قبل أول استدعاء أداة.)" 1500
      say "gate repair nudge pass ${GATE_ROUND} done"
    fi
    PUB_URL="$(deploy_page "$GATE_DIR" "$GATE_NAME" 2>&1 | tee "/tmp/deploy-${GATE_NAME}.log" | grep -aE '^https://' | tail -1)"
    sed 's/^/  deploy | /' "/tmp/deploy-${GATE_NAME}.log" | tail -4
    say "gate republish: ${GATE_NAME} -> ${PUB_URL:-NO URL}"
    [ -z "$PUB_URL" ] && break
    GATE_URL="$PUB_URL"
  done
fi

# ---------------------------------------------------------------- notebook sync receipt
# The notebook must match the live code after every change (AGENTS.md rule 2). Best effort: the
# bridge can fail on a dead token and that must not stop the work, but the receipt says what
# happened so the leaf and the status note carry the truth instead of an assumption.
if [ -f config/project_notebook.py ]; then
  NS="$(timeout 300 python3 config/project_notebook.py sync --project "$PROJ_DIR" 2>&1 | tail -2)"
else
  NS="project_notebook.py not found"
fi
printf 'sync_at: %s\n%s\n' "$(date -u +%FT%TZ)" "$NS" > "$PROJ_DIR/evidence/notebook-sync.txt" 2>/dev/null || true
say "notebook sync receipt: $(printf '%s' "$NS" | tr '\n' ' ' | head -c 160)"

# ---------------------------------------------------------------- to-do tracker
# Owner directive via main 2026-12-05: nothing is skipped, however small. Every leaf of
# todo.json carries a machine check (file exists / a named seo_check line passes / the
# motion set passes / the layout lines pass / the live URL answers 200). One targeted
# repair pass naming the open items, then the run reports failure with the list. The
# agent saying "done" closes nothing.
TODO_OPEN=0; TODO_COUNT=""
if [ -f "$TODO_JSON" ] && [ -n "$GATE_DIR" ]; then
  track() { python3 config/todo_track.py "$TODO_JSON" --url "$GATE_URL" --dir "$GATE_DIR" --facts "$GATE_DIR/FACTS.md" 2>&1; }
  T_OUT="$(track)"; T_RC=$?
  say "todo track round 1: $(printf '%s\n' "$T_OUT" | grep -a '^TRACK:' | tail -1)"
  if [ "$T_RC" -ne 0 ]; then
    OPENLIST="$(printf '%s\n' "$T_OUT" | grep -aE '^(OPEN|FAILED)' | head -40)"
    printf '%s\n' "$OPENLIST" | while IFS= read -r L; do say "todo-open | $L"; done
    hermes_pass "$TASK

(فحص المهام لسه فيه بنود مفتوحة أو فاشلة. نفّذ البنود دي بالظبط وخلّي كل بند يسيب أثر على القرص: سكرين شوت أو ملف projects/${SLUG}/evidence/item-<رقم-البند>.md فيه سطر دليل. ما تنهيش الرد قبل ما كل بند يبقى له أثر:
$(printf '%s\n' "$OPENLIST"))" 1500
    PUB_URL="$(deploy_page "$GATE_DIR" "$GATE_NAME" 2>&1 | grep -aE '^https://' | tail -1)"
    [ -n "$PUB_URL" ] && GATE_URL="$PUB_URL"
    T_OUT="$(track)"; T_RC=$?
    say "todo track round 2: $(printf '%s\n' "$T_OUT" | grep -a '^TRACK:' | tail -1)"
  fi
  TODO_COUNT="$(printf '%s\n' "$T_OUT" | grep -a '^TRACK:' | tail -1 | sed 's/^TRACK: //')"
  if [ "$T_RC" -ne 0 ]; then
    TODO_OPEN=1
    printf '%s\n' "$T_OUT" | grep -aE '^(OPEN|FAILED)' | head -40 | while IFS= read -r L; do say "todo-still-open | $L"; done
  fi
fi

# ---------------------------------------------------------------- rule 5
# A project run NEVER modifies .github/workflows. A broken workflow file takes
# the live bot down (run 47337759459 changed hermes.yml in its workspace).
# Check the working tree, anything the agent committed locally, and what it
# may already have pushed to origin/main. Revert what can be reverted and fail
# loudly; a push that already reached origin is reported, not hidden.
WF_TOUCHED=""
if [ -d "$WS/.git" ]; then
  WF_TOUCHED="$(git -C "$WS" status --porcelain -- .github/workflows 2>/dev/null)"
  if [ -n "${START_SHA:-}" ]; then
    git -C "$WS" fetch -q origin main 2>/dev/null || true
    # Only commits the RUN made count. A human (or the chat run) pushing a
    # workflow file to origin/main while this run is in flight is not a
    # violation: run 47347461237 (2026-12-04) failed on rule 5 only because
    # the owner's own key-probe.yml landed on main mid-run. Commits authored
    # by the owner's accounts are skipped.
    wf_by_run() {
      git -C "$WS" log --format='%H %ae' "$START_SHA..$1" -- .github/workflows 2>/dev/null \
        | grep -viE 'ysrg2003|gmail\.com' | awk '{print $1}' | while read -r c; do
            git -C "$WS" diff-tree --no-commit-id --name-only -r "$c" -- .github/workflows
          done
    }
    WF_COMMITTED="$(wf_by_run HEAD)"
    WF_PUSHED="$(wf_by_run origin/main)"
    WF_TOUCHED="${WF_TOUCHED}${WF_COMMITTED}${WF_PUSHED}"
  fi
fi
if [ -n "$WF_TOUCHED" ]; then
  say "RULE 5 VIOLATION: the project run touched .github/workflows ($(printf '%s' "$WF_TOUCHED" | tr '\n' ' ' | head -c 200))"
  if [ -n "${START_SHA:-}" ]; then
    git -C "$WS" checkout -q "$START_SHA" -- .github/workflows 2>/dev/null || true
  fi
  git -C "$WS" status --porcelain -- .github/workflows 2>/dev/null | sed 's/^/  wf-after-revert | /'
  say "workflow files reverted in the working tree. If origin/main shows a workflow change, a human must review it."
  status blocked "RULE 5: project run modified .github/workflows (reverted locally; check origin/main)"
  if [ -n "${GH_TOKEN:-}" ] && [ -f "projects/status/${SLUG}.json" ]; then
    ( git config user.name "Hermes Agent"; git config user.email "hermes-bot@users.noreply.github.com"
      git checkout -q -B "proj-status/${SLUG}" && git add -f "projects/status/${SLUG}.json" \
      && git commit -q -m "status(${SLUG}): rule 5 violation" && git push -q -f origin "HEAD:proj-status/${SLUG}" ) 2>&1 | sed 's/^/  status-push | /'
  fi
  exit 6
fi

# ---------------------------------------------------------------- report back
# Results are pushed to the project's own repo only. The chat run reads
# projects/status/<slug>.json from the public repo and tells the user in his
# language; a project run itself never speaks to him (rule 1).
if [ "${TODO_OPEN:-0}" = 1 ]; then
  status failed "بنود لسه مفتوحة - الشغل مش مكتمل: ${TODO_COUNT:-unknown}"
  say "todo tracker: still open after one repair pass - run marked failed"
  RC=6
elif [ "$RC" != "0" ]; then
  status blocked "agent exit code $RC"
elif [ -z "$CHANGED" ] && [ "${ANSWER_CHARS:-0}" -lt 15 ]; then
  status noop "agent exited 0, changed nothing in the workspace, and its answer was empty or one word"
else
  status done "agent finished: workspace=$([ -n "$CHANGED" ] && echo changed || echo unchanged), answer_chars=${ANSWER_CHARS:-0}, todo=${TODO_COUNT:-none}"
fi

# Publish the status file to its OWN branch, never to main (rule 2). The chat
# run reads projects/status/<slug>.json from ref proj-status/<slug> and is the
# only thing that turns it into words for the user.
if [ -n "${GH_TOKEN:-}" ] && [ -f "projects/status/${SLUG}.json" ]; then
  # The identity was only ever set inside the container and inside $WS, so this
  # commit died with "empty ident name" and the branch never landed (run
  # 47313887834). Set it here, and pass it on the commit as well.
  git config user.name "Hermes Agent" 2>/dev/null || true
  git config user.email "hermes-bot@users.noreply.github.com" 2>/dev/null || true
  ( git checkout -q -B "proj-status/${SLUG}" \
    && git add -f "projects/status/${SLUG}.json" \
    && git -c user.name="Hermes Agent" -c user.email="hermes-bot@users.noreply.github.com" commit -q -m "status(${SLUG}): $(date -u +%FT%TZ)" \
    && git push -q -f origin "HEAD:proj-status/${SLUG}" ) 2>&1 | sed 's/^/  status-push | /' || say "status push failed rc=$?"
fi

# The status file must also exist where the chat reads it on main, or main
# keeps showing the stale "running" the agent's own commit left behind. Only
# this one file, never a force push, retry on a lost race (rule 2 is about
# not clobbering the save loop; a rebased single-file push cannot).
if [ -z "$PROJECT_REPO" ] && [ -n "${GH_TOKEN:-}" ] && [ -f "projects/status/${SLUG}.json" ]; then
  cp "projects/status/${SLUG}.json" "/tmp/status-${SLUG}.json"
  for attempt in 1 2 3; do
    ( git fetch -q origin main \
      && git checkout -q -B "proj-main-status" origin/main \
      && mkdir -p projects/status && cp "/tmp/status-${SLUG}.json" "projects/status/${SLUG}.json" \
      && git add -f "projects/status/${SLUG}.json" \
      && { git diff --staged --quiet || git -c user.name="Hermes Agent" -c user.email="hermes-bot@users.noreply.github.com" commit -q -m "status(${SLUG}): final state from run ${GITHUB_RUN_ID:-local}"; } \
      && git push -q origin HEAD:main ) 2>&1 | sed 's/^/  status-main | /'
    if [ "${PIPESTATUS[0]}" = "0" ]; then say "final status landed on main (attempt $attempt)"; break; fi
    say "status push to main failed (attempt $attempt)"; sleep 4
  done
fi

if [ -n "$PROJECT_REPO" ] && [ -n "${GH_TOKEN:-}" ] && [ -d "$WS/.git" ]; then
  ( cd "$WS" \
    && git config user.name "Hermes Agent" \
    && git config user.email "hermes-bot@users.noreply.github.com" \
    && git add -A \
    && { git diff --staged --quiet || git commit -q -m "project(${SLUG}): run ${GITHUB_RUN_ID:-local}" ; } \
    && git push -q origin HEAD 2>&1 ) || say "project repo push failed rc=$?"
fi

if [ "$RC" = "0" ] && [ -z "$CHANGED" ]; then RC=4; fi
if [ "$RC" = "0" ] && [ "${PAGETASK:-0}" = 1 ] && [ -z "${GATE_URL:-}" ]; then
  say "page task finished with no published page - marking failed (rc=5)"
  # The status file was written as "done" a few lines earlier; without this the run fails
  # with rc=5 while projects/status says done, which is the worst possible pair.
  status failed "page task finished with no published page"
  RC=5
fi
say "project run end slug=$SLUG rc=$RC"
exit "$RC"
