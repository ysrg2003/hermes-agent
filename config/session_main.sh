# The env file the container gets holds only what the bot itself uses. The provider
# keys live in a runner-only file outside the checkout, so the agent can neither read
# them as env nor find them in the mounted tree; the LiteLLM proxy on the runner is
# the only reader of that file.
set -a
source .hermes-memory/.env
[ -f "${RUNNER_TEMP:-/tmp}/hermes-provider.env" ] && source "${RUNNER_TEMP:-/tmp}/hermes-provider.env" || true
set +a
# Non-rotating sink for markers, assigned before the first line that writes to it (owner via main
# 2026-12-18). Observed at boot 497 (13:22Z, head 81ed4d6): this variable was assigned further down
# the script, so the two writers above that point - the context-file pin and the ctx-probe block -
# ran with it empty and their lines reached only boot.log, which keeps 400 lines. The ctx-probe
# lines are in boot.log at 13:24:31Z and absent from boot-markers.log.
BOOT_MARKERS=.hermes-memory/logs/boot-markers.log
mkdir -p .hermes-memory/logs 2>/dev/null || true
# A message the worker could not dispatch while a session was live is parked in the vault
# (owner via main 2026-12-18): the edge answers "starting" and returns OK, and until now nothing
# ever read the message back, so it was acknowledged and never answered. Take the oldest parked
# entry as this boot's prompt, then move it aside so it cannot be answered twice.
if [ -d .hermes-memory/pending ]; then
  _pend=$(ls -1tr .hermes-memory/pending/*.json 2>/dev/null | head -1)
  if [ -n "$_pend" ]; then
    _ptext=$(python3 -c 'import json,sys;d=json.load(open(sys.argv[1]));print(d.get("text",""))' "$_pend" 2>/dev/null)
    if [ -n "$_ptext" ] && [ -z "${INITIAL_PROMPT:-}" ]; then
      INITIAL_PROMPT="$_ptext"; export INITIAL_PROMPT
      echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) pending: using $_pend as this boot's prompt chars=${#_ptext}" | tee -a "$BOOT_MARKERS"
    fi
    mkdir -p .hermes-memory/pending/consumed 2>/dev/null
    mv "$_pend" .hermes-memory/pending/consumed/ 2>/dev/null || true
  fi
fi
TG_API="https://api.telegram.org/bot${TELEGRAM_TOKEN}"
# Morning briefing (06:00 UTC cron) runs one-shot chat; every other event
# (dispatch, wake chain, 6-hourly backup) runs the gateway session.
BRIEFING_MODE=0
EVENT_CRON=$(python3 -c 'import json,os;print(json.load(open(os.environ["GITHUB_EVENT_PATH"])).get("schedule",""))' 2>/dev/null || true)
if [ "$GITHUB_EVENT_NAME" = "schedule" ] && [ "$EVENT_CRON" = "0 6 * * *" ]; then
  if ! grep -qx "$(TZ=Africa/Cairo date +%F)" .hermes-memory/session-logs/last-briefing.txt 2>/dev/null; then BRIEFING_MODE=1; fi
fi
# Cold-start restore (owner 54819101 "disk+RAM" model) + pause guard
# (owner 54844382). The private vault repo carries .hermes-memory
# (state.db, cron jobs, gateway state, memories, session logs); boot
# remounts it so the session RESUMES instead of restarting empty.
# A deliberate /stop records .hermes-memory/PAUSED in the vault; any
# wake (backup cron or chain) without a user message stays dark.
if [ -n "${HERMES_VAULT_PAT:-}" ]; then
  rm -rf /tmp/hermes-vault-restore
  git clone -q --depth 1 "https://x-access-token:${HERMES_VAULT_PAT}@github.com/ysrg2003/hermes-agent-vault.git" /tmp/hermes-vault-restore 2>/dev/null || true
fi
# user_message comes from the worker; older worker versions only send
# initial_prompt, and the chain dispatch sends neither - so a payload
# carrying initial_prompt also means the user woke us.
WAKE_REASON="${WAKE_REASON_EXPR}"
if [ -z "$WAKE_REASON" ] && [ -n "${CLIENT_INITIAL_PROMPT}" ]; then WAKE_REASON="user_message"; fi
if [ -f /tmp/hermes-vault-restore/.hermes-memory/PAUSED ]; then
  if [ "$WAKE_REASON" = "user_message" ]; then
    ( cd /tmp/hermes-vault-restore && rm -f .hermes-memory/PAUSED \
      && git config user.name "Hermes Agent" && git config user.email "hermes-bot@users.noreply.github.com" \
      && git add -A && git commit -q -m "unpause: user message" && git push -q origin main ) \
      && echo "PAUSED cleared (user message)" || echo "pause clear failed - proceeding anyway (user message wins)"
  else
    echo "PAUSED flag set (deliberate /stop), wake reason '$WAKE_REASON' is not a user message - staying dark"
    tg_send "⏸️ Hermes متوقف بطلبك (/stop). أرسل أي رسالة للبوت لإيقاظه فورًا."
    curl -s --max-time 30 "${TG_API}/setWebhook?url=${WORKER_URL}" >/dev/null || true
    exit 0
  fi
fi
if [ -d /tmp/hermes-vault-restore/.git ]; then
  rsync -a /tmp/hermes-vault-restore/.hermes-memory/ .hermes-memory/ && echo "vault restore: state remounted" || echo "vault restore: rsync failed"
  # Config and prompt are CODE, not state: the restore carries last
  # run's copies, so repo changes (fallback_providers, auxiliary
  # routing, rules) would silently never reach the gateway. Re-apply
  # the repo versions AFTER the restore (bug found Dec 3: the cp at
  # boot was being overwritten by this rsync).
  # Safety layer (owner via main 2026-12-16): snapshot config and state BEFORE anything here
  # changes them, so the boot's own edits are undoable. One line in the boot log; the snapshot
  # keeps 12 and the restore path is config/vault_backup.sh restore last, exercised on a fixture
  # (bytes identical after a deliberate overwrite, dropped table and deleted session file).
  bash config/vault_backup.sh backup boot >> .hermes-memory/logs/boot.log 2>&1 \
    || echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) backup: boot snapshot FAILED rc=$?" >> .hermes-memory/logs/boot.log
  bash config/vault_backup.sh prune 12 >> .hermes-memory/logs/boot.log 2>&1 || true
  # Gateway config is CODE, not state: re-apply it after the restore (2026-12-06).
  bash config/gateway_config.sh
else
  echo "vault restore: no prior state (first boot)"
fi
# Repo skills are the source of truth. The vault rsync above restores
# last run's .hermes-memory/skills, which would otherwise silently
# replace a newer repo copy (verifier 2026-12-13). Re-apply the repo
# versions AFTER the restore and log any file that differed.
bash config/skills_sync.sh || true
bash config/state_inspect.sh || true
# The Cloudflare worker holds the Telegram webhook whenever the bot
# is dark (re-armed at every session end + its 5-min watchdog). Drop
# it BEFORE the gateway starts or polling 409-conflicts until the
# next user message.
curl -s "${TG_API}/deleteWebhook" >/dev/null || true
# CHAT_ID may hold several comma-separated Telegram chat ids; every
# announcement must loop over them (a raw comma string is rejected).
tg_send() {
  local text="$1"
  local IFS=','; local cid
  for cid in $CHAT_ID; do
    curl -s --max-time 15 -X POST "${TG_API}/sendMessage" -d "chat_id=${cid}" -d "text=${text}" >/dev/null
  done
}
# Wait for the gateway to answer its own CLI instead of sleeping a guessed number of
# seconds. Polls the real condition, has a ceiling, and continues (never blocks) when the
# ceiling is reached, so a slow boot costs a log line and not the session.
# Rule and checklist: docs/dynamic-values.md
wait_for_gateway() {
  local limit="${1:-120}" i=0
  while [ "$i" -lt "$limit" ]; do
    if docker exec hermes-live hermes cron list >/dev/null 2>&1; then
      echo "wait_for_gateway: answered after ${i}s at $(date -u +%T)"
      return 0
    fi
    sleep 2; i=$((i + 2))
  done
  echo "wait_for_gateway: no answer after ${limit}s, continuing anyway"
  return 1
}
# Owner 54835925: every failure path logs error + location + timestamp
# to session-logs/errors.log (pushed by saves/flush); critical ones
# also alert on Telegram so postmortems never guess again.
ERRLOG=.hermes-memory/session-logs/errors.log
log_err() { mkdir -p .hermes-memory/session-logs; echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) | ERROR | $1 | $2" >> "$ERRLOG"; }
log_crit() { log_err "$1" "$2"; tg_send "🛑 خطأ ($1): $2"; }
# Owner 54835925 experiment: pin the LIGHT chain to isolate the
# wedged-stream pattern (light quiet-free => heavy streams at fault).
MODEL_TIER="${MODEL_TIER_INPUT}"
# Diagnostic, not an error: this used to be appended to errors.log, which the
# shutdown alert then forwarded to his chat as a raw line.
echo "MODEL_TIER=$MODEL_TIER"
# Pin the RUNTIME copy only (.hermes-memory/config.yaml). Never touch
# repo config/config.yaml here: the save loop commits it, so a pin
# would leak into the standing default (happened in run 47176146222).
# Value-agnostic match so any current default can be re-pinned.
if [ "$MODEL_TIER" = "light" ]; then
  sed -i -E 's/default: (heavy|fast|light)-model/default: light-model/' .hermes-memory/config.yaml 2>/dev/null || true
  log_err model-pin "default model pinned to light-model (light chain) for this run"
elif [ "$MODEL_TIER" = "fast" ]; then
  sed -i -E 's/default: (heavy|fast|light)-model/default: fast-model/' .hermes-memory/config.yaml 2>/dev/null || true
  log_err model-pin "default model pinned to fast-model (fast chain) for this run"
fi

# Context-file cap for the bot's own rules (owner via main 2026-12-18). Upstream's null default
# scales the cap to 24% of the context window, which is 31457 chars at context_length 131072, and
# AGENTS.md is 38182 - so the bot's own rules were head+tail truncated out of every turn. We pin
# 60000 to keep the file whole rather than trim it. Runtime copy only, like the model pin above;
# idempotent, so a boot that finds the key leaves it alone. The readback in the ctx-probe block says
# whether the config system accepts it.
if ! grep -qE '^context_file_max_chars:' .hermes-memory/config.yaml 2>/dev/null; then
  printf '\n# Cap for AGENTS.md (owner via main 2026-12-18): the upstream null default scales to 24%% of\n# the context window (31457 chars at 131072); AGENTS.md is 38182, so the cap is pinned to 60000.\ncontext_file_max_chars: 60000\n' >> .hermes-memory/config.yaml 2>/dev/null || true
  echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) context-file: pinned context_file_max_chars=60000 in the runtime config" | tee -a "$BOOT_MARKERS" 2>/dev/null || true
fi

# Routers: Free-LLM (port 4001) + LiteLLM waterfall (port 4000), with
# a readiness gate and a live smoke test. Extracted to
# config/start_routers.sh to keep this run block under the 20,000-char
# guard in config/check_workflow.py.
# Image pull, started CONCURRENTLY with the routers (owner via main 2026-12-16). Measured on
# run 49691737017: the pull was 78 s of a 364 s boot and sat in front of a 141 s router phase,
# while the two are independent. Started here in the background so it costs nothing, joined
# just before `docker run`. The upstream fallback still applies, a failed pull can never fail
# the boot (the image name lands in /tmp/hermes-image.txt and `docker run` reports the real
# error), and the phase is timed either way so the next measurement has both numbers.
echo "${GH_TOKEN}" | docker login ghcr.io -u x --password-stdin || true
(
  IMG=ghcr.io/ysrg2003/hermes-agent-base:latest
  echo "TIMING pull-start $(date -u +%T)"
  if ! docker pull "$IMG" >/tmp/hermes-pull.log 2>&1; then
    echo "image: ghcr pull failed, falling back to upstream"
    tail -3 /tmp/hermes-pull.log 2>/dev/null || true
    IMG=nousresearch/hermes-agent:latest
    docker pull "$IMG" >>/tmp/hermes-pull.log 2>&1 || { echo "image: upstream pull failed too"; tail -3 /tmp/hermes-pull.log 2>/dev/null || true; }
  fi
  echo "$IMG" > /tmp/hermes-image.txt
  echo "TIMING pull-end $(date -u +%T)"
) &
PULL_PID=$!
bash config/start_routers.sh || {
  # A router that could not be brought up must not be followed by a gateway (owner via main
  # 2026-12-18): on 2026-12-17T23:15Z the proxy never listened, the session served anyway, and
  # every turn failed with APIConnectionError while the boot looked healthy. The run ends here,
  # red, instead of leaving a bot that answers nothing.
  _msg="router: BOOT ABORT start_routers failed - no models behind the gateway, refusing to serve"
  echo "$_msg" | tee -a .hermes-memory/logs/boot.log -a .hermes-memory/logs/boot-markers.log
  exit 1
}
FREE_ROUTER_PID=$(cat /tmp/hermes-free-llm.pid 2>/dev/null || true)
LITELLM_PID=$(cat /tmp/hermes-litellm.pid 2>/dev/null || true)

# 3. Hermes gateway in its official Docker image.
#    Data dir inside the image is /opt/data (NOT /root/.hermes).
#    Pre-pull so the monitor never sees a missing container as dead.
# Prebuilt base image (weekly GHCR build bakes OS tools,
# patchright+chromium, cloudflared). The pull was started before the routers; this is where
# the session joins it, so the image is ready without the router phase ever waiting on it.
wait "$PULL_PID" 2>/dev/null || true
IMG=$(cat /tmp/hermes-image.txt 2>/dev/null || true)
[ -n "$IMG" ] || IMG=ghcr.io/ysrg2003/hermes-agent-base:latest
echo "image: $IMG (pull joined at $(date -u +%T))"
# 3b. Periodic safe-save loop, started BEFORE the gateway blocks (owner via main
# 2026-12-06). It used to be launched after `docker run` returned, so it only ever
# ran during shutdown and never saved anything mid-session. Interval 10 minutes,
# change-driven: a tick with no change in .hermes-memory commits and syncs nothing.
# One deliberate session with the edge writer armed, then back off by default:
# the flag comes from the dispatch input, never from the repo state.
export EDGE_SNAPSHOT_WRITE="${SNAPSHOT_WRITE:-0}"
echo "edge snapshot writer: EDGE_SNAPSHOT_WRITE=$EDGE_SNAPSHOT_WRITE (input=${SNAPSHOT_WRITE:-unset})"
SAVELOG=.hermes-memory/session-logs/save_loop.log bash config/save_loop.sh &
BACKUP_PID=$!
# Session-scoped error baseline (owner via main 2026-12-15): the shutdown
# alert counted every '| ERROR |' line in errors.log, so a stale line from
# 2026-12-03 kept announcing "29 error line(s) this session" forever.
wc -l < .hermes-memory/session-logs/errors.log 2>/dev/null > /tmp/hermes_err_base || echo 0 > /tmp/hermes_err_base
# The image still ships a sudoers rule for apt-get/apt/dpkg (removed from Dockerfile.base
# on 2026-12-15, but that lands at the next image build). Masking the file here takes
# the same narrowing now: sudo finds an empty include and the rule is gone.
: > /tmp/empty-sudoers
# One path variable for the container's data dir (the image's HOME) and the workspace inside
# it (owner via main 2026-12-16). Every mount and env below derives from these two, with the
# image's own layout as the literal fallback, and the resolved pair is printed once so a boot
# log says which paths the session actually ran with.
DATA_DIR=${HERMES_DATA_DIR:-/opt/data}
WS_DIR=${HERMES_WORKSPACE_DIR:-$DATA_DIR/workspace}
echo "paths: DATA_DIR=$DATA_DIR WS_DIR=$WS_DIR"

# A cancelled gate leaves its half-finished edit in the tree (owner via main 2026-12-17): the
# lock names the file and the backup, so restore before anything reads this checkout. This is the
# boot-side half of the invariant that the tree is clean after every gate exit path.
_gate_lock="${DATA_DIR}/self-improve/gate.lock"
if [ -f "$_gate_lock" ]; then
  _gate_restore=$(python3 - "$_gate_lock" <<'PYGATE'
import json, os, shutil, sys
lock = sys.argv[1]
try:
    d = json.load(open(lock))
    target = d.get("target") or ""
    bdir = d.get("backup_dir") or ""
    src = os.path.join(bdir, os.path.basename(target)) if bdir and target else ""
    if src and os.path.exists(src):
        shutil.copy2(src, target)
        print("restored %s from %s (gate pid %s)" % (target, bdir, d.get("pid")))
    else:
        print("lock present but backup missing for %r" % (target,))
except Exception as exc:
    print("lock unreadable: %r" % (exc,))
PYGATE
)
  echo "boot: gate lock found - $_gate_restore" | tee -a .hermes-memory/logs/boot.log
  rm -f "$_gate_lock"
fi
# Profile plugin refresh, host side, BEFORE the container starts (owner via main 2026-12-17).
# The speaking copy of a plugin is the one in the profile a turn runs under: the suite's one-shot
# runs as the "selftest" profile, and profiles/selftest/plugins/docmd/__init__.py was 11701 bytes
# with no stderr fix while the global copy was 12035 bytes with it. A profile is cloned once and
# never re-cloned, so nothing else ever updates it. This runs on the vault tree before `docker run`
# so no file is ever overwritten underneath a serving gateway, and it prints one line per file so a
# stale copy is a printed fact. rc is captured from its own command; it cannot end the boot.
for _pprof in .hermes-memory/profiles/*/plugins; do
  [ -d "$_pprof" ] || continue
  for _psrc in config/plugins/*/; do
    _pn=$(basename "$_psrc")
    [ -f "$_psrc/__init__.py" ] || continue
    mkdir -p "$_pprof/$_pn" 2>/dev/null || { echo "profile-plugins: cannot write $_pprof/$_pn" | tee -a .hermes-memory/logs/boot.log; continue; }
    cp -f "$_psrc/__init__.py" "$_pprof/$_pn/__init__.py" 2>/dev/null
    [ -f "$_psrc/plugin.yaml" ] && cp -f "$_psrc/plugin.yaml" "$_pprof/$_pn/plugin.yaml" 2>/dev/null
    _lm=$(md5sum "$_pprof/$_pn/__init__.py" 2>/dev/null | awk '{print $1}')
    _rm=$(md5sum "$_psrc/__init__.py" 2>/dev/null | awk '{print $1}')
    if [ -n "$_lm" ] && [ "$_lm" = "$_rm" ]; then _pm="match=yes"; else _pm="match=no"; fi
    echo "profile-plugins: dir=$_pprof name=$_pn loaded_md5=$_lm repo_md5=$_rm $_pm" | tee -a .hermes-memory/logs/boot.log
  done
done

# STT model cache, host side, before the gateway starts (owner via main 2026-12-17). The image
# bakes whisper "small" under /root/.cache, which the runtime user (hermes, HOME=/opt/data) cannot
# read - so every voice note re-downloaded it and one hit a Hugging Face 429, leaving voice dead.
# Copy it once into the mounted runtime home as root, chmod the destination (a copy, not a symlink,
# so it survives and is readable), and never fetch it again: the gateway runs with HF_HOME pointed
# there and HF_HUB_OFFLINE=1. Guarded: a failure prints a line and the boot continues.
# Observed at boot 500 (14:52:53Z, head 4868ef7): the copy returned rc=1 and /tmp/stt-cache.out held
# s6-overlay's own preinit lines, not our script - the base image carries an ENTRYPOINT, so `-c` and
# the script were handed to s6 as arguments and the shell never ran. --entrypoint /bin/bash is the
# fix; the result is now checked against the hub directory and a failure is written to
# boot-markers.log, because voice being dead for a whole boot is not something to find in boot.log.
# With the entrypoint fixed the script ran and printed its own inventory at 15:08:50Z on run 502:
# /root/.cache holds only "pip", and the model is at /opt/whisper-cache/hub/models--Systran--
# faster-whisper-small/snapshots/536b0662.../model.bin. So the copy read the wrong directory and
# "rc=0" came from the trailing echo, not from a copy. Source is now /opt/whisper-cache with the
# old path as fallback, and the hub check is what decides success.
STT_CACHE="$(pwd)/.hermes-memory/.cache/huggingface"
if [ ! -d "$STT_CACHE/hub" ]; then
  set +e
  docker run --rm --user root --entrypoint /bin/bash -v "$(pwd)/.hermes-memory:$DATA_DIR" "$IMG" -c '
    echo "stt-cache: image /root/.cache: $(ls /root/.cache 2>&1 | tr "\n" " ")"
    echo "stt-cache: model files: $(find /root /opt -path "*faster-whisper*" -name "model.bin" 2>/dev/null | head -3 | tr "\n" " ")"
    SRC=/opt/whisper-cache
    [ -d "$SRC/hub" ] || SRC=/root/.cache
    echo "stt-cache: source=$SRC/hub"
    mkdir -p /opt/data/.cache/huggingface 2>/dev/null
    cp -a "$SRC/hub" /opt/data/.cache/huggingface/ 2>&1 | tail -2
    chmod -R a+rX /opt/data/.cache/huggingface 2>/dev/null
    echo "stt-cache: after copy $(du -sh /opt/data/.cache/huggingface 2>/dev/null)"' > /tmp/stt-cache.out 2>&1
  stt_rc=$?
  set -e
  if [ "$stt_rc" -eq 0 ] && [ -d "$STT_CACHE/hub" ]; then
    echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) stt-cache: copy done rc=0 hub=present $(du -sh "$STT_CACHE" 2>/dev/null | cut -f1)" | tee -a .hermes-memory/logs/boot.log -a "$BOOT_MARKERS"
  else
    echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) stt-cache: FAILED rc=$stt_rc hub=$([ -d "$STT_CACHE/hub" ] && echo present || echo missing) - voice re-downloads from HF this boot" | tee -a .hermes-memory/logs/boot.log -a "$BOOT_MARKERS"
  fi
  sed -n '1,8p' /tmp/stt-cache.out 2>/dev/null | tee -a .hermes-memory/logs/boot.log || true
fi
# Offline only when the cache is actually there (owner via main 2026-12-17): the first version set
# HF_HUB_OFFLINE=1 unconditionally and, with an empty cache, turned a slow download into a hard
# LocalEntryNotFoundError - voice failed instead of merely being rate-limited.
if [ -d "$STT_CACHE/hub" ]; then STT_OFFLINE=1; else STT_OFFLINE=0; fi
echo "stt-cache: host=$(du -sh "$STT_CACHE" 2>/dev/null | cut -f1) offline=$STT_OFFLINE" | tee -a .hermes-memory/logs/boot.log

# PATH, explicitly, with /usr/local/bin first (owner via main 2026-12-18): the image already
# carries the PM's pinned ffmpeg at /usr/local/bin/ffmpeg (n9.0.1), and the container still
# resolved /usr/bin/ffmpeg 7.1.6, so the pm check called the install outdated on every boot. The
# image was right and the run threw its answer away. Ordering belongs to the run, not to a shell
# profile that may or may not be sourced, so it is set in the run's environment below - and the
# boot prints which -a ffmpeg so the whole order is visible, not just the winner.
# Which image is actually running (owner via main 2026-12-18): a symlink that resolves at build
# time and dangles at run time is what a stale image looks like, and it would explain the distro
# ffmpeg surviving every fix. Print the reference the container will be created from, its local
# image id, and its repo digest, before the run - so a comparison against the digest a build
# pushed is a line, not an inference. IMG comes from /tmp/hermes-image.txt, which records whether
# the GHCR pull or the upstream fallback won.
echo "image: run ref=$IMG id=$(docker image inspect --format '{{.Id}}' "$IMG" 2>/dev/null | cut -c1-30) digest=$(docker image inspect --format '{{index .RepoDigests 0}}' "$IMG" 2>/dev/null)" \
  | tee -a .hermes-memory/logs/boot.log
docker run --rm --name hermes-live \
  --user hermes \
  --network host \
  --env-file "$(pwd)/.hermes-memory/.env" \
  -e HOME=$DATA_DIR \
  -e FREE_LLM_API_KEY -e FREE_LLM_PORT -e GITHUB_EVENT_NAME -e BRIEFING_MODE \
  -e EDGE_SNAPSHOT_WRITE \
  -e PYTHONPATH=$WS_DIR/config/guard \
  -e REPO_DIR=$WS_DIR \
  -e GUARD_STDOUT=1 \
  -e BROWSER_CDP_URL=http://127.0.0.1:9222 \
  -e TZ=Africa/Cairo \
  -e PATH=/usr/local/bin:/opt/hermes/bin:/opt/hermes/.venv/bin:/opt/data/.local/bin:/opt/data/.npm-global/bin:/usr/sbin:/usr/bin:/sbin:/bin \
  -e HF_HOME=$DATA_DIR/.cache/huggingface \
  -e HF_HUB_OFFLINE=$STT_OFFLINE \
  -v "$(pwd)/.hermes-memory:$DATA_DIR" \
  -v "$(pwd)/outbox:$DATA_DIR/outbox" \
  -v /tmp/empty-sudoers:/etc/sudoers.d/hermes:ro \
  -v "$(pwd):$WS_DIR" \
  -w "$WS_DIR" \
  --entrypoint /bin/bash \
  "$IMG" \
  -lc '
    # Owner 54342350: standard desktop layout - hermes user, HOME,
    # workspace and ~/.hermes exactly like a PC install. /opt/data IS the
    # upstream-standard home of the baked hermes user.
    # Phase clock inside the container (owner via main 2026-12-16): the 130 s between the
    # image being ready and the gateway answering had no attribution either. Every step below
    # stamps a UTC line, so the next boot says where those seconds go.
    echo "TIMING container-start $(date -u +%T)"
    # PATH, re-asserted inside the login shell (owner via main 2026-12-18). Setting it in the
    # docker environment was not enough: -lc re-reads /etc/profile, which can replace PATH
    # wholesale, and the observed order was /usr/bin then /bin - a minimal default, not the one
    # the run passed. The image carries the pinned ffmpeg at /usr/local/bin (n9.0.1) while
    # /usr/bin holds the distro 7.1.6, so the order decides which one the pm check sees. Set
    # here, in the process that starts the gateway, nothing later can undo it. The first two
    # lines record what the profile left and what the export made it, for one boot; the third is
    # the line that stays: the ffmpeg that actually answers, by path and version.
    echo "path: login-shell PATH=$PATH"
    # Prepend, never replace (owner via main 2026-12-18, second time tonight that a fix in the
    # right spirit broke the thing beside it). The previous line wrote a whole PATH of its own,
    # which dropped /opt/hermes/bin and /opt/hermes/.venv/bin - the venv that holds faster_whisper
    # and the directory that holds the hermes entrypoint. The 00:48 run then failed eleven
    # scenarios with FileNotFoundError: hermes and stt with No module named faster_whisper, while
    # everything that did not need the hermes CLI stayed green. The pin only needs to come first;
    # it does not need the rest gone.
    export PATH="/usr/local/bin:$PATH"
    echo "path: after export PATH=$PATH"
    # The line has to survive the console (owner via main 2026-12-18): this entrypoint prints to the
    # docker run stdout, which nothing tees into boot.log, so the one line that would have caught the
    # PATH break at 00:43 was reachable only by scrolling a job log. It is written to the vault tree
    # as well, so the evidence is in the log the checks read.
    PATH_KEEP="path: keep bin=$( [ -d /opt/hermes/bin ] && echo present || echo MISSING ) venv=$( [ -d /opt/hermes/.venv/bin ] && echo present || echo MISSING ) hermes=$(command -v hermes || echo NOT-FOUND ) ffmpeg=$(command -v ffmpeg) $(ffmpeg -version 2>/dev/null | head -1 | cut -c1-60)"
    echo "$PATH_KEEP"
    printf "%s %s\n" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$PATH_KEEP" >> "$DATA_DIR/logs/boot.log" 2>/dev/null || echo "path: keep line could not be written to $DATA_DIR/logs/boot.log"
    mkdir -p "$HOME/.hermes/cron" "$HOME/.hermes/memories" "$HOME/.hermes/skills"
    # Owner 54330172: the agent itself commits+pushes from inside the
    # container (uid 1001 matches the runner, so mounts are writable).
    git config --global --add safe.directory /opt/data/workspace
    git config --global user.name "Hermes Agent"
    git config --global user.email "hermes-bot@users.noreply.github.com"
    git config --global pull.rebase true
    # Owner 55475645: raw git push/pull from the bot must just work -
    # never ask the user for a token or a manual push. Bake the PAT
    # (GH_TOKEN is in the container env via .env) into a credential
    # helper so every https github remote authenticates by itself.
    printf "#!/bin/sh\necho \"username=x-access-token\"\necho \"password=%s\"\n" "${GH_TOKEN}" > /tmp/git-cred-helper.sh && chmod 700 /tmp/git-cred-helper.sh
    git config --global credential.helper /tmp/git-cred-helper.sh
    # Owner via main 2026-12-04: real Chrome, headed on Xvfb, on the
    # restored profile. CDP is opened only for the toolset to attach.
    # Chrome starts in the background (owner via main 2026-12-16): it cost 59 s of a 224 s
    # boot, in front of the gateway, for a browser the first message almost never needs. The
    # gateway no longer waits for it. Everything that does need the browser polls CDP with a
    # ceiling - the proof, fingerprint and canary probes below already poll 60 times at 2 s -
    # so a slow Chrome costs a log line and never the boot.
    ( bash config/browser.sh launch >>/tmp/chrome.log 2>&1 || echo "browser launch rc=$?" >>/tmp/chrome.log ) &
    echo "TIMING browser-dispatched $(date -u +%T)"
    # All tools/plugins/config are baked into the GHCR image (owner
    # 54320162) - zero runtime installs. On the upstream fallback
    # image, extra tools are simply unavailable (degraded, not fatal).
    set -o pipefail
    # Tee the console into session-logs so a failed boot leaves its reason.
    GWLOG="$HOME/workspace/.hermes-memory/session-logs/gateway-console.log"
    # Language guard: place it before the first outbound message; its
    # GUARD_PLACED / guard-boot lines go to this log as live proof.
    REPO_DIR=/opt/data/workspace bash config/guard/install_guard.sh 2>&1 | tee -a "$GWLOG" || true
    echo "TIMING container-guard $(date -u +%T)"
    if [ "$BRIEFING_MODE" = "1" ]; then
      hermes chat -q "نفّذ المهام الصباحية في /opt/data/workspace/knowledge/daily_tasks.md وأرسل الملخص للمستخدم، ثم أنشئ /opt/data/outbox/.stop_signal" 2>&1 | tee "$GWLOG"
      TZ=Africa/Cairo date +%F >> "$HOME/workspace/.hermes-memory/session-logs/last-briefing.txt" 2>/dev/null || true
    else
      # A remembered /model value can name a withdrawn id: rewrite it before boot.
      MODELREWRITE=$(python3 config/rewrite_chat_models.py 2>&1 || true)
      echo "$MODELREWRITE" | tee -a "$GWLOG"
      echo "chat-model: $MODELREWRITE"
      echo "TIMING gateway-launch $(date -u +%T)"
      hermes gateway run 2>&1 | tee -a "$GWLOG"
      _gw_rc=$?
      # The refusal is correct and the bot is still dark (owner via main 2026-12-18): on every
      # boot tonight the CLI found a gateway that "already owns this host" and had not published
      # its served set, so it started nothing, exited 1, and the cron create that carries the
      # dispatch prompt then refused with "no gateway serves it". The prompt was never delivered
      # and every dispatch died in that gap. The shape of that lock is not known from inside here, so
      # the fallback is the force flag the CLI offers: it starts anyway and says so.
      # rc=0 does not mean serving: a boot at 18:35 printed "The host gateway already serves
      # profile default - nothing to start" and exited 0, so an rc test alone misses it. Ask the
      # scheduler whether anything actually serves this profile, and force when nothing does.
      _gw_serving=no
      if hermes cron status 2>&1 | grep -qi 'scheduler is not ready\|no gateway serves'; then _gw_serving=no; else _gw_serving=yes; fi
      echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) gateway: first start rc=$_gw_rc serving=$_gw_serving" | tee -a "$GWLOG" -a /opt/data/workspace/.hermes-memory/logs/boot-markers.log
      if [ "$_gw_serving" = "no" ] && [ "$_gw_rc" -lt 128 ] 2>/dev/null; then
        echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) gateway: refused rc=$_gw_rc, retrying with --force" | tee -a "$GWLOG" -a /opt/data/workspace/.hermes-memory/logs/boot-markers.log
        hermes gateway run --force 2>&1 | tee -a "$GWLOG"
        _gw_rc=$?
        echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) gateway: forced start rc=$_gw_rc" | tee -a "$GWLOG" -a /opt/data/workspace/.hermes-memory/logs/boot-markers.log
      fi
      # The path that needs no gateway at all (owner via main 2026-12-18): a dispatch carries one
      # prompt, and `hermes chat -q` answers exactly one turn without a control socket, a lock, or
      # a gateway that has to publish its served set. The briefing mode already runs this way.
      if [ -n "${INITIAL_PROMPT:-}" ] && [ "$_gw_serving" = "no" ]; then
        echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) prompt: oneshot chars=${#INITIAL_PROMPT}" | tee -a "$GWLOG" -a /opt/data/workspace/.hermes-memory/logs/boot-markers.log
        _os_out=$(hermes chat -q "$INITIAL_PROMPT" 2>/dev/null)
        _os_rc=$?
        _os_reply=$(printf '%s' "$_os_out" | tail -c 3500)
        echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) prompt: oneshot rc=$_os_rc reply_chars=${#_os_reply}" | tee -a "$GWLOG" -a /opt/data/workspace/.hermes-memory/logs/boot-markers.log
        if [ "$_os_rc" = "0" ] && [ -n "$_os_reply" ]; then
          for cid in ${CHAT_ID//,/ }; do
            curl -s --max-time 25 -X POST "https://api.telegram.org/bot${TELEGRAM_TOKEN}/sendMessage" --data-urlencode "chat_id=$cid" --data-urlencode "text=$_os_reply" >/dev/null || echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) prompt: oneshot send FAILED chat=$cid" | tee -a "$GWLOG" -a /opt/data/workspace/.hermes-memory/logs/boot-markers.log
          done
        fi
      fi
      ( exit "$_gw_rc" )
    fi
    rc=$?
    echo "GATEWAY_EXIT_CODE=$rc" | tee -a "$GWLOG"
    if [ "$rc" != "0" ]; then
      # A cancelled run stops the container, so the gateway is killed by a signal and exits
      # 128+n (143 for SIGTERM, 137 for SIGKILL). That is the run being stopped, not a fault:
      # it is recorded as INTERRUPTED and nobody is messaged. Only an exit that is not a
      # signal is a gateway failure, and that one says in a sentence what happened.
      if [ "$rc" -ge 128 ] 2>/dev/null; then
        echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) | INTERRUPTED | gateway | stopped by signal rc=$rc (the run was cancelled; not a fault)" >> "$HOME/workspace/.hermes-memory/session-logs/errors.log"
      else
        echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) | ERROR | gateway | exited rc=$rc" >> "$HOME/workspace/.hermes-memory/session-logs/errors.log"
        for cid in ${CHAT_ID//,/ }; do curl -s -X POST "https://api.telegram.org/bot${TELEGRAM_TOKEN}/sendMessage" -d "chat_id=$cid" -d "text=🛑 توقف محرك Hermes بكود $rc — التفاصيل في session-logs/gateway-console.log" >/dev/null; done
      fi
    fi
    mkdir -p "$HOME/workspace/.hermes-memory/session-logs/hermes-runtime"
    cp -r "$HOME/logs/"* "$HOME/workspace/.hermes-memory/session-logs/hermes-runtime/" 2>/dev/null || true
    exit $rc
  ' &
DOCKER_WRAPPER_PID=$!

# Confirm the container is actually up before announcing.
# The test is an if/then, not `[ ... ] && break` (owner via main 2026-12-18, the outage from 03:29Z):
# as the last command of the loop body a false test returns 1 and `set -e` ends the whole script on
# the first poll where the container is not yet up - so the poll never polled, and it only ever
# worked because the container happened to be ready on the first inspect.
CONTAINER_UP=no
for i in $(seq 1 60); do
  st=$(docker inspect -f '{{.State.Running}}' hermes-live 2>/dev/null || echo missing)
  if [ "$st" = "true" ]; then CONTAINER_UP=yes; break; fi
  sleep 2
done
echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) container: up=$CONTAINER_UP after ${i} poll(s) state=${st:-unknown}" | tee -a .hermes-memory/logs/boot.log
# What the container can actually see, names only and never values: written into the
# vault so it survives the runner, and printed so the job log carries the same list.
for i in $(seq 1 30); do
  if docker exec hermes-live sh -c 'env' > /tmp/container-env.raw 2>/dev/null; then break; fi
  sleep 2
done
if [ -s /tmp/container-env.raw ]; then
  cut -d= -f1 /tmp/container-env.raw | sort -u > .hermes-memory/logs/container-env.txt
  echo "container env: $(wc -l < .hermes-memory/logs/container-env.txt) name(s) visible"
else
  echo "container env: dump failed"
fi


# Which worker build is actually serving traffic (owner via main 2026-12-16): ask the worker
# itself on the route that needs no secret and write the answer into the vault, so a deploy is
# verifiable by reading a file instead of trusting a run's conclusion. One line per boot.
( if [ -n "${WORKER_URL:-}" ]; then
    B=""
    for i in $(seq 1 20); do
      B=$(curl -s -m 5 "${WORKER_URL%/}/build" 2>/dev/null || true)
      [ -n "$B" ] && break
      sleep 3
    done
    printf '%s | %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "${B:-no answer}" >> .hermes-memory/logs/edge-build.log 2>/dev/null || true
  fi
) &
# Proof the browser works inside the live session, not just that the binary exists:
# open a real public page over the same CDP endpoint the agent's tools attach to and
# record the title, one line of text and the elapsed time. Backgrounded so a slow
# browser can never hold the session open.
# One stuck suite admission (owner via main 2026-12-18). Session
# local-281a8351ad44d72b0bba88f72735ac2b6ae57f851bd04850cb5b74b924bc161d, admission
# 60c52c3dedb6498b90a97ab0b614b17a, has been unknown_execution since 08:44 and keeps queued input
# blocked; the warning names /discard, a chat command nothing local can type. It is a suite session,
# not his. Observed at boot 497 (13:22Z, head 81ed4d6): `hermes sessions delete <id>` asks
# "Delete session ... ? [y/N]", gets no answer on a non-interactive stdin, changes nothing, and
# prints "Pass --yes to run it unattended". So the delete passes --yes, and its status is captured
# before the output is piped, because a pipeline reports tee's status, not the delete's.
# The assignment itself was the third bug (auditor, 2026-12-18): under the runner's -e, a failing
# command substitution makes `_stuck_out=$(...)` non-zero and the subshell exits on that line -
# before _stuck_rc, before the printf, before the marker - so the delete ran, failed and said
# nothing on every boot, in all three placements. Reproduced with the runner's flags:
# ( _out=$(false); _rc=$?; echo REACHED ) & prints nothing, while ( _rc=0; _out=$(false) || _rc=$?;
# echo REACHED ) & prints rc=1. _stuck_rc is initialised first for that reason.
# Two commands, not one (boot 512, 17:05:08Z): the delete refuses with "Cannot delete session ...
# a turn was lost across a gateway restart. Acknowledge it first with: hermes sessions discard
# <id>". So discard runs first and the delete only after it returns 0; each reports its own rc and
# a failure names which of the two stopped, so a silent block is not possible again.
# Marker-gated: a failure retries next boot.
STUCK_MARK=.hermes-memory/stuck-session-discarded.done
# Diagnostic (owner via main 2026-12-18): this block has produced no line in three different
# placements - line 793, line 506 inside a backgrounded subshell, line 472 at top level - while
# boots completed successfully, so "was it reached and what did it decide" has to be a line before
# the decision is made. present= is the guard condition itself, body= is the marker's content.
echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) stuck-session: begin pwd=$(pwd) markers=$BOOT_MARKERS present=$([ -f "$STUCK_MARK" ] && echo yes || echo no) body=$(cat "$STUCK_MARK" 2>/dev/null | cut -c1-60)" | tee -a "$BOOT_MARKERS" 2>&1
if [ ! -f "$STUCK_MARK" ]; then
  ( _discard_rc=0
    _discard_out=$(timeout 60 docker exec -i hermes-live hermes sessions discard local-281a8351ad44d72b0bba88f72735ac2b6ae57f851bd04850cb5b74b924bc161d 2>&1) || _discard_rc=$?
    printf '%s\n' "$_discard_out" | tee -a "$BOOT_MARKERS"
    echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) stuck-session: discard finished rc=$_discard_rc" | tee -a "$BOOT_MARKERS"
    if [ "$_discard_rc" -ne 0 ]; then
      echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) stuck-session: stopped after discard rc=$_discard_rc (delete not attempted)" | tee -a "$BOOT_MARKERS"
    else
      _stuck_rc=0
      _stuck_out=$(timeout 60 docker exec -i hermes-live hermes sessions delete --yes local-281a8351ad44d72b0bba88f72735ac2b6ae57f851bd04850cb5b74b924bc161d 2>&1) || _stuck_rc=$?
      printf '%s\n' "$_stuck_out" | tee -a "$BOOT_MARKERS"
      echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) stuck-session: delete finished rc=$_stuck_rc" | tee -a "$BOOT_MARKERS"
      if [ "$_stuck_rc" -eq 0 ]; then
        echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) stuck-session: discard rc=0 delete rc=0" > "$STUCK_MARK"
      fi
    fi
    echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) stuck-session: subshell exit status=$?" | tee -a "$BOOT_MARKERS" ) &
else
  echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) stuck-session: already discarded at $(cat "$STUCK_MARK" 2>/dev/null | cut -d" " -f1 || echo unknown)" \
    | tee -a "$BOOT_MARKERS" 2>/dev/null || true
fi
( for i in $(seq 1 60); do curl -s -m 2 http://127.0.0.1:9222/json/version >/dev/null 2>&1 && break; sleep 2; done
  docker exec -i hermes-live python3 - >> .hermes-memory/logs/browser-proof.log 2>&1 <<'BROWSERPROBE'
import time, traceback
t0 = time.time()
stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
try:
    from patchright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.connect_over_cdp("http://127.0.0.1:9222")
        ctx = b.contexts[0] if b.contexts else b.new_context()
        pg = ctx.new_page()
        pg.goto("https://example.com/", wait_until="domcontentloaded", timeout=45000)
        title = pg.title()
        line = (pg.inner_text("h1") or "").strip().replace("\n", " ")[:80]
        print("%s BROWSER PROOF ok title=%r line=%r elapsed_ms=%d" % (stamp, title, line, int((time.time() - t0) * 1000)))
        pg.close()
except Exception:
    print("%s BROWSER PROOF failed elapsed_ms=%d" % (stamp, int((time.time() - t0) * 1000)))
    traceback.print_exc()
BROWSERPROBE
) &
# What the browser tells a site about itself, and whether his own Payhip listing
# challenges it. Runs after the proof above, same CDP endpoint, backgrounded.
( for i in $(seq 1 60); do curl -s -m 2 http://127.0.0.1:9222/json/version >/dev/null 2>&1 && break; sleep 2; done
  docker exec -i hermes-live python3 /opt/data/workspace/config/browser_fingerprint.py >> .hermes-memory/logs/browser-fingerprint.log 2>&1 || echo "browser fingerprint probe failed rc=$?" >> .hermes-memory/logs/browser-fingerprint.log
  # The boundary, proved with dummies rather than asserted (owner via main 2026-12-16):
  # fake credentials planted in /tmp, then read from the workspace side and from a real page.
  # One line per attempt in the vault log, so "not reachable" is evidence and not a claim.
  docker exec -i hermes-live python3 /opt/data/workspace/config/security_canary.py >> .hermes-memory/logs/security-canary.log 2>&1 || echo "security canary failed rc=$?" >> .hermes-memory/logs/security-canary.log
  # Context-window proof (owner via main 2026-12-16, QA finding): the config now sets
  # model.context_length, and the gateway still logged "Model context warmed: build-model ->
  # 256000 tokens (default)". One line, taken from the process that warns, settles whether the
  # value is seen at all - and if it is seen and ignored for a router alias, that is a Hermes bug
  # worth reporting upstream rather than a config we can fix by guessing.
  {
    echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) ctx-probe home=$(docker exec -i hermes-live python3 -c 'import os;print(os.path.realpath(os.path.expanduser("~/.hermes")))' 2>&1 | tail -1)"
    echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) ctx-probe rt_home=$(docker exec -i hermes-live ls -a /opt/data/.hermes 2>&1 | tr -d '\n' | cut -c1-160)"
    echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) ctx-probe rt_cfg=$(docker exec -i hermes-live grep -h context_file_max_chars /opt/data/.hermes/config.yaml 2>&1 | tr -d '\n' | cut -c1-120)"
    echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) ctx-probe vault_cfg=$(docker exec -i hermes-live grep -h context_file_max_chars /opt/data/config.yaml 2>&1 | tr -d '\n' | cut -c1-120)"
    echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) ctx-probe get=$(docker exec -i hermes-live hermes config get model.context_length 2>&1 | tail -1)"
    echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) ctx-probe cap_flat=$(docker exec -i hermes-live hermes config get context_file_max_chars 2>&1 | tail -1)"
    echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) ctx-probe cap_model=$(docker exec -i hermes-live hermes config get model.context_file_max_chars 2>&1 | tail -1)"
    echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) ctx-probe cap_agent=$(docker exec -i hermes-live hermes config get agent.context_file_max_chars 2>&1 | tail -1)"
    echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) ctx-probe warmed=$(grep -h 'Model context warmed' .hermes-memory/logs/gateway.log 2>/dev/null | tail -1)"
    echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) ctx-probe warn_lines=$(grep -hc 'Could not determine context length' .hermes-memory/logs/gateway.log 2>/dev/null | tail -1)"
    # Context-file truncation is a silent failure (owner via main 2026-12-18): prompt_builder writes a
    # TRUNCATED line into errors.log when AGENTS.md exceeds its limit and nothing else notices. The
    # count and the newest such line go to boot-markers.log, which is not rotated, so a cut rule is a
    # line someone can read rather than an inference.
    echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) context-file: truncated_lines=$(grep -c 'TRUNCATED' .hermes-memory/session-logs/errors.log 2>/dev/null || echo 0) newest=$(grep -h 'TRUNCATED' .hermes-memory/session-logs/errors.log 2>/dev/null | tail -1 | cut -c1-220)"
  } 2>&1 | tee -a .hermes-memory/logs/boot.log -a "$BOOT_MARKERS"
  # Installed versions of the packages the bot depends on for BEHAVIOUR, logged every boot
  # (owner via main 2026-12-16). The STT breakage was an unpinned pair drifting; this line makes
  # the next drift visible in a log the same day instead of in his chat weeks later, and it is
  # what a pin gets written from - a version read, never guessed.
  # Which interpreter the canary and the probes actually run, named rather than inferred (owner via
  # main 2026-12-18): the STT import failed on an image whose build-time assertion passes, and the
  # only way to tell a path problem from a version problem is to print the interpreter the container
  # resolves and whether that interpreter can see the module at all.
  # boot-markers.log as well as boot.log (owner via main 2026-12-18): this is the line that answers
  # "which interpreter", and a line whose absence is indistinguishable from a failure must not live
  # in a file that rotates within the hour. The rule for this build: absence-must-be-impossible lines
  # go to boot-markers.log; state-only lines can stay in boot.log.
  # The exit code is taken from the probe itself, not from the pipe (owner via main 2026-12-18).
  # The cause is specific and reproduced: in `cmd | sed ... || echo "$(date ...) rc=$?"` the command
  # substitution runs first and resets $?, so the line reported the date's status (0) instead of the
  # pipeline's (1 under pipefail; the branch does not even fire without pipefail). A failure line
  # that reports success is worse than no line, so the status is captured before anything else runs.
  _py_rc=""
  _py_out=$(docker exec -i hermes-live python3 -c "import sys, site, importlib.util as u; print('py: exe=%s ver=%s usersite=%s fw_found=%s' % (sys.executable, sys.version.split()[0], site.getusersitepackages(), u.find_spec('faster_whisper') is not None))" 2>&1) || _py_rc=$?
  if [ -z "$_py_rc" ]; then
    echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) $_py_out" \
      | tee -a .hermes-memory/logs/boot.log -a .hermes-memory/logs/boot-markers.log || true
  else
    echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) py: probe failed rc=$_py_rc out=$(printf '%s' "$_py_out" | tail -1 | cut -c1-160)" \
      | tee -a .hermes-memory/logs/boot.log -a .hermes-memory/logs/boot-markers.log || true
  fi
  # Same capture-then-report shape as the py: line, for the same reason (owner via main 2026-12-18):
  # this is the probe that printed "versions: probe failed rc=0" in run 480, and the 0 was the date
  # command's status, not the probe's.
  _ver_rc=""
  _ver_out=$(docker exec -i hermes-live python3 -c "import importlib.metadata as m; print(' '.join('%s=%s' % (p, m.version(p)) for p in ['patchright','faster-whisper','av','yt-dlp','requests','beautifulsoup4','lxml']))" 2>&1) || _ver_rc=$?
  if [ -z "$_ver_rc" ]; then
    echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) versions: $_ver_out" \
      | tee -a .hermes-memory/logs/boot.log -a .hermes-memory/logs/boot-markers.log || true
  else
    echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) versions: probe failed rc=$_ver_rc out=$(printf '%s' "$_ver_out" | tail -1 | cut -c1-160)" \
      | tee -a .hermes-memory/logs/boot.log -a .hermes-memory/logs/boot-markers.log || true
  fi
  # Speech-to-text, proved the same way (owner via main 2026-12-16): a generated one-second clip
  # through the same WhisperModel Hermes loads, one line in the vault. A model that cannot load
  # or download fails here, in a log, instead of in his chat.
  # This check runs ONCE PER BOOT, not on a timer (owner via main 2026-12-18). Its silence between
  # boots reads exactly like a pass, which is the ambiguity that cost a night: so every boot states
  # the cadence and the gap before the canary writes anything, into boot-markers.log, which is not
  # rotated. Nothing here may fail the boot.
  _stt_prev=$(grep -oE '^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9:]+Z' .hermes-memory/logs/stt-canary.log 2>/dev/null | tail -1) || _stt_prev=""
  echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) stt-canary: running at boot, previous entry=${_stt_prev:-none} (once per boot, not on a timer)" \
    | tee -a .hermes-memory/logs/boot-markers.log 2>/dev/null || true
  # Diagnostic (owner via main 2026-12-18): tonight's evidence reads two ways. A: the container is
  # missing while a gateway still serves from the host. B: the gateway is the container's own and
  # "already serves profile default" is the CLI declining a second one. These two commands separate
  # them and cost one boot. Output goes to boot-markers.log, which is not rotated, because a line
  # missing here would read exactly like a boot that never reached this point.
  {
    echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) diag: docker ps -a begin"
    docker ps -a --format '{{.Names}}|{{.Status}}|{{.Image}}' 2>&1 | sed 's/^/diag: /'
    echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) diag: gateway processes begin"
    ps -eo pid,ppid,etimes,cmd 2>/dev/null | grep -i '[g]ateway' | sed 's/^/diag: /' || echo "diag: no gateway process matched"
    echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) diag: state dirs begin"
    for _d in "$HOME/.hermes" "$HOME/.config" "$HOME/.local/state"; do
      [ -d "$_d" ] && ls -la "$_d" 2>&1 | head -20 | sed "s|^|diag: $_d |"
    done
    echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) diag: cron status begin"
    hermes cron status 2>&1 | head -8 | sed 's/^/diag: /'
    echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) diag: end"
  } >> .hermes-memory/logs/boot-markers.log 2>&1 || true
  docker exec -i hermes-live python3 /opt/data/workspace/config/stt_canary.py >> .hermes-memory/logs/stt-canary.log 2>&1 || echo "stt canary failed rc=$?" >> .hermes-memory/logs/stt-canary.log
) &
# ffmpeg install state, VERIFICATION ONLY (owner via main 2026-12-18): the image is supposed to
# satisfy the PM's own check by putting the pinned build on PATH (Dockerfile.base ENV PATH), so
# this block no longer installs anything and no longer writes a PATH shim. It reports what the
# container resolves and what the check says, and it says DRIFT in capitals when the check still
# complains - because the fix for that is a new image, not a repair on every boot.
# The boot of 2026-12-17T22:45:42Z is why: markers showed the pinned build present under
# /opt/data/tools (145,852,304 bytes), the check still saying "ffmpeg: outdated", the image
# read-only so /etc/profile.d could not take the shim, and the only thing that turned the check
# green being a hand-made PATH prepend. That is a workaround that hid a build defect.
# Console first, log second (owner via main 2026-12-17): this block used to write only to
# boot.log, and the boot.log that reaches the vault carried no "pm:" line at all - so a pass
# could fail on drift with no evidence of whether the install ran. Everything here is teed into
# boot-markers.log, which is not rotated.
# The block is a quoted heredoc, not a single-quoted argument (owner via main 2026-12-17): a
# single quote inside it closed the argument early and silently swallowed every later line, while
# bash -n passed because the quotes balanced across the whole file. A heredoc cannot do that, and
# its line and quote counts are printed before it runs, so the shape is visible on the console.
PM_BLOCK=$(cat <<'PMEOF'
    out=$(hermes pm doctor 2>&1 || true)
    # The whole order, not just the winner (owner via main 2026-12-18): the pin sat at
    # /usr/local/bin while /usr/bin won, and a single "which" hid that for hours. This line shows
    # every ffmpeg on PATH in order, so an ordering bug is visible instead of inferred.
    # PATH itself, and whether the pin exists where the image puts it (owner via main 2026-12-18).
    # The which -a line answered "is /usr/local/bin first" but not "why not": a PATH that never
    # carried /usr/local/bin and a binary that is not there look identical in a which -a list.
    echo "pm: PATH=$PATH"
    echo "pm: ls -l /usr/local/bin/ffmpeg: $(ls -l /usr/local/bin/ffmpeg 2>&1 | head -1 | cut -c1-160)"
    echo "pm: ls -l /usr/bin/ffmpeg: $(ls -l /usr/bin/ffmpeg 2>&1 | head -1 | cut -c1-160)"
    # The symlink at /usr/local/bin/ffmpeg points into /opt/hermes/tools and did not resolve in
    # the running container (owner via main 2026-12-18). A missing target and a target the runtime
    # user cannot traverse look identical from which -a, so name both: the user, the tools dir
    # mode, the target itself, and whether it runs. Playwright browsers live under the same dir,
    # so this is not only about ffmpeg.
    echo "pm: id: $(id 2>&1 | cut -c1-120)"
    echo "pm: ls -ld /opt/hermes/tools: $(ls -ld /opt/hermes/tools 2>&1 | head -1 | cut -c1-160)"
    echo "pm: ls -l tools ffmpeg: $(ls -l /opt/hermes/tools/ffmpeg-9.0.1-linux-x64/bin/ffmpeg 2>&1 | head -1 | cut -c1-160)"
    echo "pm: run tools ffmpeg: $(/opt/hermes/tools/ffmpeg-9.0.1-linux-x64/bin/ffmpeg -version 2>&1 | head -1 | cut -c1-100)"
    echo "pm: which -a ffmpeg: $(which -a ffmpeg 2>/dev/null | tr '\n' ' ')"
    echo "pm: which -a ffprobe: $(which -a ffprobe 2>/dev/null | tr '\n' ' ')"
    echo "pm: which: $(command -v ffmpeg) $(ffmpeg -version 2>&1 | head -1 | cut -c1-100)"
    echo "pm: login-shell which: $(bash -lc "command -v ffmpeg") $(bash -lc "ffmpeg -version 2>/dev/null" | head -1 | cut -c1-80)"
    echo "pm: doctor ffmpeg line: $(printf "%s" "$out" | grep -i ffmpeg | head -1 | cut -c1-200)"
    # DRIFT means one thing: the binary that actually runs is not the pin (owner via main
    # 2026-12-18). It used to be read from the PM doctor output, which reports the PM own install
    # state under /opt/hermes/tools - a tree the image does not carry, because hermes pm install
    # ffmpeg prints its tick at build time without creating it. That made the line red on an image
    # whose running ffmpeg is the correct 9.0.1, which is a false alarm and hides a real one. So:
    # measure the binary. The PM state gets its own line, labelled as state.
    FF_PATH="$(command -v ffmpeg 2>/dev/null)"
    FF_VER="$(ffmpeg -version 2>&1 | head -1)"
    DISTRO_VER="$(/usr/bin/ffmpeg -version 2>/dev/null | head -1)"
    if [ -z "$FF_PATH" ] || [ "$FF_PATH" = "/usr/bin/ffmpeg" ] || { [ -n "$DISTRO_VER" ] && [ "$FF_VER" = "$DISTRO_VER" ]; }; then
      echo "pm: DRIFT the ffmpeg that runs is not the pin: path=${FF_PATH:-none} version=${FF_VER:-none}"
    else
      echo "pm: pin ok - the running ffmpeg is ${FF_VER:-unknown} at ${FF_PATH:-none}"
    fi
    if printf "%s" "$out" | grep -qi "ffmpeg"; then
      echo "pm: state says outdated; the running ffmpeg is ${FF_VER:-unknown} at ${FF_PATH:-none} - PM state, not drift"
    else
      echo "pm: pm state does not mention ffmpeg"
    fi
    echo "tz: env TZ=${TZ:-unset} local=$(date "+%Y-%m-%d %H:%M %Z") utc=$(date -u "+%Y-%m-%d %H:%M")"
    echo "tz: Africa/Cairo=$(TZ=Africa/Cairo date "+%Y-%m-%d %H:%M %Z")"
    echo "tz: EET=$(TZ=EET date "+%Y-%m-%d %H:%M %Z")"
    if [ ! -e /usr/share/zoneinfo/EET ]; then
      ln -sf /usr/share/zoneinfo/Africa/Cairo /usr/share/zoneinfo/EET 2>/dev/null \
        && echo "tz: created the EET alias at boot" \
        || echo "tz: EET alias MISSING and the image is read-only - needs Dockerfile.base"
    fi
    echo "tz: EET after alias=$(TZ=EET date "+%Y-%m-%d %H:%M %Z")"
    echo "tz: zoneinfo cairo=$(ls /usr/share/zoneinfo/Africa/Cairo 2>/dev/null || echo MISSING) eet=$(ls /usr/share/zoneinfo/EET 2>/dev/null || echo MISSING)"
PMEOF
)
# Non-rotating sink for the markers a later reader needs (owner via main 2026-12-18): boot.log
# keeps only its last 400 lines, so the pm/tz/profile lines written at the start of a boot were
# rotated away before the vault ever saw them. Checked 2026-12-18T00:03Z on the vault copy: 406
# lines, zero matches for "pm:" and zero for "ffmpeg", while this block that writes both is in
# the file and ran. Everything in this section is teed here as well; this file is not rotated,
# and sync_vault.sh rsyncs it with the rest of .hermes-memory.
BOOT_MARKERS=.hermes-memory/logs/boot-markers.log
mkdir -p .hermes-memory/logs 2>/dev/null || true
# The environment every OTHER consumer sees (owner via main 2026-12-18). The export in the
# entrypoint fixes the process that starts the gateway; a `docker exec` inherits the container's
# PATH from creation instead, and the suite runs as `docker exec hermes-live python3
# config/selftest.py`. That is why eleven scenarios kept failing with FileNotFoundError: hermes
# after the gateway's own PATH was proven right, and why the two measurements disagreed. The
# container's PATH now carries /opt/hermes/bin and the venv too, and this line reads what a plain
# exec actually gets, so the next disagreement is a line rather than an argument.
echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) path: exec PATH=$(docker exec hermes-live sh -c 'echo $PATH' 2>&1 | head -1) hermes=$(docker exec hermes-live sh -c 'command -v hermes || echo NOT-FOUND' 2>&1 | head -1) python=$(docker exec hermes-live sh -c 'command -v python3 || echo NOT-FOUND' 2>&1 | head -1)" | tee -a .hermes-memory/logs/boot.log -a "$BOOT_MARKERS"
echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) markers: pm-block begin lines=$(printf '%s\n' "$PM_BLOCK" | wc -l | tr -d ' ') quotes=$(printf '%s' "$PM_BLOCK" | tr -cd "'" | wc -c | tr -d ' ')" | tee -a .hermes-memory/logs/boot.log -a "$BOOT_MARKERS"
( docker exec -i hermes-live bash -lc "$PM_BLOCK" 2>&1 | tee -a .hermes-memory/logs/boot.log -a "$BOOT_MARKERS" ) \
  || echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) pm: ffmpeg step failed (rc=$?)" 2>&1 | tee -a .hermes-memory/logs/boot.log -a "$BOOT_MARKERS"
echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) markers: pm-block end" | tee -a .hermes-memory/logs/boot.log -a "$BOOT_MARKERS"
# The self-test suite gets its own profile (owner via main 2026-12-16): a cloned profile keeps
# the same model route but its own home, so a suite turn cannot touch his session state, and its
# .env has the chat credentials removed. The suite also blanks those variables in the turn's own
# environment, and its no-send scenario fails loudly if a send tool ever appears in the tool list.
# Three layers, none of them a promise about prompt wording.
echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) markers: selftest-profile begin" | tee -a .hermes-memory/logs/boot.log -a "$BOOT_MARKERS"
( docker exec -i hermes-live bash -lc '
    # Test the path the CLI actually uses, and say which path was tested (owner via main 2026-12-18):
    # the CLI created the profile at /opt/data/profiles/selftest while this check looked at
    # $HOME/.hermes/profiles/selftest, so it reported "absent" every boot and the credential-blanking
    # step below never ran. A guard that never runs is worse than no guard, because we count it.
    for d in /opt/data/profiles/selftest "$HOME/.hermes/profiles/selftest"; do
      if [ -d "$d" ]; then echo "selftest profile: present at $d"; exit 0; fi
    done
    echo "selftest profile: absent at /opt/data/profiles/selftest and $HOME/.hermes/profiles/selftest; creating"
    hermes profile create selftest --clone 2>&1 | tail -2 || echo "selftest profile: create failed"' 2>&1 | tee -a .hermes-memory/logs/boot.log -a "$BOOT_MARKERS"
  docker exec -i hermes-live python3 - <<'PYPROFILE' 2>&1 | tee -a .hermes-memory/logs/boot.log -a "$BOOT_MARKERS"
import os
import re
CANDIDATES = ["/opt/data/profiles/selftest", os.path.expanduser("~/.hermes/profiles/selftest")]
base = next((c for c in CANDIDATES if os.path.isdir(c)), None)
if base is None:
    print("selftest profile: absent, checked %s - the suite falls back to the default profile and "
          "its no-send scenario still checks the tool list" % ", ".join(CANDIDATES))
    raise SystemExit(0)
print("selftest profile: using %s" % base)
env = os.path.join(base, ".env")
try:
    text = open(env).read()
except OSError:
    text = ""
keys = [k for k in ("TELEGRAM_TOKEN", "CHAT_ID", "MY_CHAT_ID", "TELEGRAM_CHAT_ID")
        if re.search(r"^%s=" % k, text, re.M)]
if keys:
    out = re.sub(r"^(%s)=.*$" % "|".join(keys), r"\1=", text, flags=re.M)
    open(env, "w").write(out)
    print("selftest profile: chat credentials blanked in %s/.env (%s)" % (base, ",".join(keys)))
else:
    print("selftest profile: no chat credentials in %s/.env" % base)
PYPROFILE
  echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) markers: selftest-profile end" | tee -a .hermes-memory/logs/boot.log -a "$BOOT_MARKERS"
) &
# Heartbeat turn (owner via main 2026-12-16): a scheduled prompt every 30 minutes through the
# normal turn path, so the archive hook fires and the persisted /model rehydrate happens without
# him having to send anything. Two properties are enforced after creation, not assumed:
# deliver=local (the job delivers nowhere) and enabled_toolsets=[] (it has no tools at all, so
# there is no messaging path for it to take). A cron job that could message his chat is exactly
# the thing we are not doing.
( docker exec -i hermes-live bash -lc '
    if hermes cron list 2>/dev/null | grep -q selftest-heartbeat; then
      echo "heartbeat: job already present"
    else
      hermes cron create "every 2h" "Reply with exactly one short sentence about anything you can observe without tools. Do not call any tool, do not write any file, do not send any message." --name selftest-heartbeat --deliver local 2>&1 | tail -3
    fi' >> .hermes-memory/logs/boot.log 2>&1
  docker exec -i hermes-live python3 - <<'PYHEARTBEAT' >> .hermes-memory/logs/boot.log 2>&1
import json
p = "/opt/data/workspace/.hermes-memory/cron/jobs.json"
try:
    with open(p) as fh:
        doc = json.load(fh)
except Exception as exc:
    print("heartbeat: store unreadable (%r), job NOT locked down" % (exc,))
    raise SystemExit(0)
changed = []
for job in doc.get("jobs", []):
    if job.get("name") != "selftest-heartbeat":
        continue
    # Two hours, not thirty minutes (owner via main 2026-12-16): the 30-minute cadence was for
    # proving the hook, and it did that. Every 30 minutes all night is 48 model calls a day on
    # free quota for a proof that is already in the log. The edit goes through the CLI so the
    # scheduler recomputes next_run_at instead of a hand-written field the ticker might ignore.
    if (job.get("schedule") or "").strip() != "every 2h":
        try:
            import subprocess
            out = subprocess.run(["hermes", "cron", "edit", "selftest-heartbeat",
                                  "--schedule", "every 2h"],
                                 capture_output=True, text=True, timeout=90)
            print("heartbeat: schedule %r -> every 2h rc=%d %s"
                  % (job.get("schedule"), out.returncode,
                     ((out.stdout or "") + (out.stderr or "")).strip().splitlines()[-1:][0][:120]
                     if ((out.stdout or "") + (out.stderr or "")).strip() else ""))
        except Exception as exc:
            print("heartbeat: schedule edit failed (%r), left as is" % (exc,))
    if job.get("enabled_toolsets") != []:
        job["enabled_toolsets"] = []
        changed.append("enabled_toolsets=[]")
    if job.get("deliver") != "local":
        job["deliver"] = "local"
        changed.append("deliver=local")
if changed:
    with open(p, "w") as fh:
        json.dump(doc, fh, indent=2)
print("heartbeat: %s" % ("updated " + ", ".join(changed) if changed else "already locked down"))
PYHEARTBEAT
) &
# Archive cleanup, one pass ever (owner via main 2026-12-16): the archive hook's first day wrote
# cron turns and selftest prompts into his notebook. This deletes only sources whose own text
# carries a marker from a test or cron prompt, logs every decision with the source id and the line
# it matched, and leaves anything ambiguous alone. The marker file is the record that it ran, and
# it is written only when the pass exits clean, so a failed pass retries at the next boot.
# Second generation of the marker: the first pass ran and deleted nothing because the Notebook API
# returns no source text, so it classified everything as ambiguous. The pass now decides on the
# hook's own log plus each source's createTime, and this marker makes it run once more.
ARCHIVE_CLEANUP_MARK=.hermes-memory/archive-cleanup2.done
if [ ! -f "$ARCHIVE_CLEANUP_MARK" ]; then
  ( docker exec -i hermes-live python3 /opt/data/workspace/config/notebook_archive.py --cleanup \
      >> .hermes-memory/logs/archive.log 2>&1 \
    && echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) cleanup pass finished" > "$ARCHIVE_CLEANUP_MARK" ) &
else
  # Say why it is not running (owner via main 2026-12-18): this is a one-shot, and a one-shot that
  # has already run looks exactly like a job that died - the only difference was a marker file
  # nobody read. The line names the decision and the timestamp it finished at, and nothing here may
  # fail the boot: an unreadable marker is reported as unreadable and the boot carries on.
  _cleanup_done_at=$(cat "$ARCHIVE_CLEANUP_MARK" 2>/dev/null | cut -d" " -f1) || _cleanup_done_at=""
  [ -n "$_cleanup_done_at" ] || _cleanup_done_at="unreadable marker $ARCHIVE_CLEANUP_MARK"
  echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) cleanup: skipped, one-shot already done at $_cleanup_done_at" \
    | tee -a .hermes-memory/logs/archive.log 2>/dev/null || true
fi
# PDF/Office converter, installed at boot only while the base image lacks it (owner via main
# 2026-12-16). read_file converts a PDF through firecrawl-anydoc; without it a document he sends
# falls through to the binary-file guard and the bot cannot read it. The base image is supposed to
# carry it (Dockerfile.base pip line), but that rebuild is blocked by Docker Hub throttling the
# runner IP ranges - three attempts, all 429 at metadata load - so this keeps the capability live
# and logs which path it took, so drift is seen rather than inferred.
# REMOVE THIS BLOCK once a base image built from Dockerfile.base is the one booting: the presence
# check makes it a no-op, and the log line says "present in image" instead of "installed at boot".
( docker exec -i hermes-live python3 - <<'PYCONV' 2>&1 | tee -a .hermes-memory/logs/boot.log -a "$BOOT_MARKERS"
import importlib.metadata as _md
import importlib.util
import subprocess
import sys


def _conv_version():
    try:
        return _md.version("firecrawl-anydoc")
    except Exception:
        return "version-unknown"


def _conv_module():
    for _n in NAMES:
        try:
            if importlib.util.find_spec(_n):
                return _n
        except Exception:
            pass
    return "unknown"

PIN = "firecrawl-anydoc==0.2.5"   # PyPI latest at 2026-12-16; bump only after a doc-read passes
NAMES = ("anydoc", "firecrawl_anydoc", "firecrawl_anydoc.converter")
if any(importlib.util.find_spec(n) for n in NAMES):
    # Module and version, not just "present" (owner via main 2026-12-18): the record should not need
    # a PDF read to prove a component exists, and a version is what a pin gets written from.
    print("converter: present in image module=%s version=%s" % (_conv_module(), _conv_version()))
else:
    r = subprocess.run([sys.executable, "-m", "pip", "install", "-q", "--break-system-packages", PIN],
                       capture_output=True, text=True, timeout=300)
    if r.returncode != 0:
        r = subprocess.run([sys.executable, "-m", "pip", "install", "-q", PIN],
                           capture_output=True, text=True, timeout=300)
    if r.returncode == 0:
        print("converter: installed at boot (%s) module=%s version=%s"
              % (PIN, _conv_module(), _conv_version()))
    else:
        print("converter: boot install FAILED rc=%d %s"
              % (r.returncode, (r.stderr or "").strip()[-160:]))
PYCONV
) &
# File identity (QA via main 2026-12-17): a verdict is only worth reading if the file that ran is
# the file at HEAD. A run reported new_lines= - a field that no longer exists - while another of
# its lines behaved like the newer code, and both cannot come from one file. So every boot prints
# the same checksum from both sides, side by side, and a mismatch is visible rather than inferred.
( cm=$(docker exec -i hermes-live md5sum /opt/data/workspace/config/selftest.py 2>/dev/null | awk '{print $1}')
  km=$(md5sum config/selftest.py 2>/dev/null | awk '{print $1}')
  kb=$(git hash-object config/selftest.py 2>/dev/null)
  if [ -n "$cm" ] && [ "$cm" = "$km" ]; then verdict="MATCH"; else verdict="MISMATCH"; fi
  echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) file-identity selftest.py $verdict container_md5=${cm:-none} checkout_md5=${km:-none} checkout_blob=${kb:-none} head=$(git rev-parse --short HEAD 2>/dev/null)"
) >> .hermes-memory/logs/boot.log 2>&1
# Self-test suite (owner via main 2026-12-16): the bot exercises itself at boot and every two
# hours, one line per scenario in .hermes-memory/logs/selftest.log, PASS or FAIL with the reason.
# It runs inside the container because that is where `hermes` lives, it is backgrounded so a slow
# provider can never hold the session open, and every model call it makes is a CLI one-shot, so
# nothing it does can reach his chat. A scenario that fails writes FAIL and the suite moves on.
# Full job logs, fetched with the PAT the runner already holds (owner via main 2026-12-17). The
# console window is a few thousand characters and the vault delivery was broken, so a finished
# run's verdicts were unreachable even though they existed. The logs endpoint returns a zip
# redirect, so this downloads and unzips it. The PAT never leaves the runner.
fetch_job_log() {   # $1 = run id, $2 = output file
  [ -n "${1:-}" ] || { echo "joblog: no run id, skipped"; return 1; }
  [ -n "${MY_GITHUB_PAT:-}" ] || { echo "joblog: MY_GITHUB_PAT not set, skipped"; return 1; }
  jid=$(curl -fsSL -H "Authorization: Bearer ${MY_GITHUB_PAT}" \
        "https://api.github.com/repos/${GITHUB_REPO}/actions/runs/$1/jobs?per_page=20" 2>/dev/null \
        | jq -r '[.jobs[] | select(.name | test("live-session|build"; "i"))] | .[0].id // empty' 2>/dev/null)
  [ -n "$jid" ] || { echo "joblog: no job id for run $1"; return 1; }
  if curl -fsSL -H "Authorization: Bearer ${MY_GITHUB_PAT}" \
       "https://api.github.com/repos/${GITHUB_REPO}/actions/jobs/${jid}/logs" -o "/tmp/joblog-$1.zip" 2>/dev/null; then
    if unzip -p "/tmp/joblog-$1.zip" > "$2" 2>/dev/null; then :; else cp "/tmp/joblog-$1.zip" "$2"; fi
    echo "joblog: run $1 job $jid -> $2 ($(wc -c < "$2" | tr -d ' ') bytes)"
    return 0
  fi
  echo "joblog: download FAILED for run $1 job $jid"
  return 1
}

selftest_run() {
  # tee, not append (owner via main 2026-12-17): the scenario lines were readable only after a
  # vault push that may never happen, so a finished run could be invisible for hours. With tee they
  # are in the run console the moment they are written, and the vault is a second copy, not the
  # only one.
  docker exec -i hermes-live python3 /opt/data/workspace/config/selftest.py \
    2>&1 | tee -a .hermes-memory/logs/selftest.log
  # rc is taken from the pipeline's first command, never from $? in the same word as a command
  # substitution (owner via main 2026-12-17). The old form wrote "reason=docker-exec-rc=0" on a
  # real failure, because $(date) ran first and left $? at 0 - a zero exit is success, and a real
  # failure now names its own rc on the console as well as in the log.
  st_rc=${PIPESTATUS[0]}
  if [ "$st_rc" -ne 0 ]; then
    echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) FAIL selftest reason=docker-exec-rc=$st_rc" \
      | tee -a .hermes-memory/logs/selftest.log
  fi
  # Push the log the moment the suite ends (owner via main 2026-12-17): a log that only exists
  # inside the runner is lost when the run ends, which is exactly how a whole night of verdicts
  # went unreadable. sync_vault.sh is the proven vault path - it clones/updates the private repo
  # with HERMES_VAULT_PAT and commits the tree - so the suite reuses it instead of inventing a
  # Console first, log second (owner via main 2026-12-17): a status line that lives only inside the
  # file it failed to push reports nothing. tee puts it in the run console, where nothing can
  # swallow it, and in the log for the record.
  say() { echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) selftest: $*" | tee -a .hermes-memory/logs/selftest.log; }
  # Its own full log too, so a pass can be read back after the session is gone.
  fetch_job_log "${GITHUB_RUN_ID:-}" ".hermes-memory/logs/selftest-job-${GITHUB_RUN_ID:-unknown}.log" || true
  grep -aE "PASS |FAIL |SKIP |SUMMARY" ".hermes-memory/logs/selftest-job-${GITHUB_RUN_ID:-unknown}.log" 2>/dev/null | tail -20 || true
  if [ -n "${HERMES_VAULT_PAT:-}" ]; then
    # Same lock the save loop and the shutdown flush take: a vault sync running beside a save
    # tick is a git lock collision, and a collision is how a push ends with no line anywhere.
    # The push line names the file and its bytes (owner via main 2026-12-18): "log pushed to the
    # vault" was true and useless while the vault copy stayed twenty hours stale, so the line now
    # carries the path and the size this run wrote, and the sync's own freshness line carries the
    # sha1 of both copies.
    ST_LOG="$(pwd)/.hermes-memory/logs/selftest.log"
    ST_BYTES=$(wc -c < .hermes-memory/logs/selftest.log 2>/dev/null || echo 0)
    ST_SHA=$(sha1sum .hermes-memory/logs/selftest.log 2>/dev/null | cut -c1-12)
    if flock -w 90 /tmp/git_sync.lock -c "bash config/sync_vault.sh" >/tmp/vault_push.out 2>&1; then
      say "log pushed to the vault file=$ST_LOG bytes=$ST_BYTES sha1=$ST_SHA $(grep -a 'log selftest.log' /tmp/vault_push.out 2>/dev/null | tail -1 | cut -c1-200)"
    else
      say "log push FAILED rc=$? file=$ST_LOG bytes=$ST_BYTES sha1=$ST_SHA $(tail -2 /tmp/vault_push.out 2>/dev/null | tr '\n' ' ' | cut -c1-200)"
    fi
  else
    say "log push skipped, HERMES_VAULT_PAT not set"
  fi
}
# ON by default since the send path is closed structurally (owner via main 2026-12-16): the
# suite's turns run in the selftest profile with the chat credentials blanked in both the
# profile's .env and the turn's environment, and the no-send scenario fails loudly if a send tool
# appears in the tool list. Set SELFTEST_ENABLE=0 to keep the suite out of a session.
# Every boot reads the previous pass's verdicts (owner via main 2026-12-17): a cancelled session
# still ran its suite, and its lines exist only in that job's log. The run id is looked up rather
# than written down, so this keeps working for every future boot and not just the one that
# motivated it. No PAT, no lookup, no read - the line says which.
mkdir -p .hermes-memory/logs
if [ "${SELFTEST_ENABLE:-1}" = "1" ]; then
  ( PREV_LIST=$(curl -fsSL -H "Authorization: Bearer ${MY_GITHUB_PAT:-}" \
        "https://api.github.com/repos/${GITHUB_REPO}/actions/workflows/hermes.yml/runs?per_page=20" 2>/dev/null \
        | jq -r --arg cur "${GITHUB_RUN_ID:-}" \
            '[.workflow_runs[] | select((.id|tostring) != $cur) | select(.status=="completed")] | .[0:6] | .[].id' 2>/dev/null)
    # A completed run can still have no job at all - a queued successor cancelled before it
    # started is exactly that - so the newest completed run is not necessarily readable. Walk
    # back until one of them actually yields a live-session job (first live use, 2026-12-17:
    # #297 picked #296, which never started, and stopped there).
    FETCHED=""
    for PREV_RUN in $(printf '%s' "${PREV_LIST:-}"); do
      echo "joblog: trying previous run $PREV_RUN (this run ${GITHUB_RUN_ID:-unknown})"
      if fetch_job_log "$PREV_RUN" ".hermes-memory/logs/selftest-run-$PREV_RUN.log"; then
        FETCHED="$PREV_RUN"; break
      fi
    done
    if [ -n "$FETCHED" ]; then
      grep -aE "PASS |FAIL |SKIP |SUMMARY|file-identity" ".hermes-memory/logs/selftest-run-$FETCHED.log" 2>/dev/null | tail -20 || true
    else
      echo "joblog: no completed run with a live-session job found; historical read skipped"
    fi
  ) 2>&1 | tee -a .hermes-memory/logs/boot.log
  # Liveness (QA via main 2026-12-17): a loop that dies writes nothing, which is indistinguishable
  # from a loop that has not come due. Every cycle announces itself, and the exit is recorded.
  # Interval 1200s, not 7200s (owner via main 2026-12-17): no session here has lived two hours, so
  # a two-hour loop was coverage that never happened - one boot run per session and nothing else.
  # Twenty minutes gives a normal session two or three real runs, and the boot run stays.
  ( echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) selftest: loop started interval=1200s first_run=+45s" \
      | tee -a .hermes-memory/logs/selftest.log
    sleep 45; selftest_run
    n=1
    while true; do
      sleep 1200
      n=$((n + 1))
      echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) selftest: loop tick $n" | tee -a .hermes-memory/logs/selftest.log
      selftest_run
    done
    echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) selftest: loop exited after $n ticks" >> .hermes-memory/logs/selftest.log ) &
else
  echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) selftest: not scheduled (SELFTEST_ENABLE unset); suite present, send-path guard not yet proven" \
    >> .hermes-memory/logs/selftest.log
fi
# Probe turn (owner via main 2026-12-17): the timings hooks were loaded at three gateway starts
# and had never fired once, because the bot only turns when someone messages it and an idle bot
# cannot prove a hook. This runs one real turn inside the container - hermes chat, one-shot, so it
# can never reach his chat - and asserts that a probe-stamped TOOL line appeared. Once per plugin
# version, not once per boot: the state file records the plugin's md5 and a matching hash skips
# the probe entirely, so the fifty boots after it cost nothing. It fails loudly (FAIL line in the
# non-rotating log, errors.log, and a non-zero exit) rather than quietly: a probe that cannot fail
# proves nothing.
( sleep 90; bash config/probe_turn.sh ) 2>&1 | tee -a .hermes-memory/logs/probe-turn.log &
# Self-improvement loop, one proposal per boot (owner via main 2026-12-17). The mechanism is
# config/self_improve.py: it proposes a patch with a rationale, refuses anything on the protected
# list (boot path, guard rules, secrets handling, the suite itself), backs the target up, applies,
# runs the suite, keeps the change only on failed=0 skipped=0, otherwise restores the backup, and
# writes one line to .hermes-memory/logs/self-improve.log either way. Guarded and non-fatal: a
# gate failure prints its rc and the boot continues. It is silent only if it did not run.
# Pause switch (owner via main 2026-12-18): the loop derives patches from our own error
# signatures, and tonight the signatures it reads are lines we are actively editing by hand. While
# .hermes-memory/self-improve/PAUSED exists it does not run, and the boot says so in both logs -
# a silent skip would be indistinguishable from a loop that ran and proposed nothing.
if [ -f "${DATA_DIR}/self-improve/PAUSED" ]; then
  echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) self-improve: PAUSED (${DATA_DIR}/self-improve/PAUSED present) - derive and run skipped" \
    | tee -a .hermes-memory/logs/boot.log -a .hermes-memory/logs/boot-markers.log || true
else
set +e
docker exec -i hermes-live python3 /opt/data/workspace/config/self_improve.py --derive \
  > /tmp/self-improve-derive.out 2>&1
si_d_rc=$?
docker exec -i hermes-live python3 /opt/data/workspace/config/self_improve.py --run \
  >> /tmp/self-improve-derive.out 2>&1
si_rc=$?
cat /tmp/self-improve-derive.out >> /tmp/self-improve.out 2>/dev/null || true
set -e
sed -n '1,12p' /tmp/self-improve.out 2>/dev/null | tee -a .hermes-memory/logs/boot.log || true
if [ "$si_rc" -ne 0 ] || [ "$si_d_rc" -ne 0 ]; then
  echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) self-improve: derive rc=$si_d_rc gate rc=$si_rc (boot continues)" | tee -a .hermes-memory/logs/boot.log
fi
fi

if [ "$st" = "true" ]; then
  tg_send "🟢 جلسة Hermes الحية بدأت الآن! أرسل رسالتك أو صوتك، وأرسل /stop للإغلاق."
  # Deliver the dispatch task automatically (run 4 gap: the input
  # existed but was never wired; the task had to be sent by hand).
  # Runs 5-6 lesson: a Telegram bot never receives its OWN messages,
  # so tg_send CANNOT deliver a task to the gateway. Inject it as a
  # one-shot cron job and trigger it inside the running gateway.
  if [ -n "${INITIAL_PROMPT:-}" ]; then
    # Runs 8-9 lesson: hand-written jobs.json misses BOTH the real
    # store path and the record schema (schedule is an object with
    # kind). Create the job through the official CLI inside the
    # gateway container instead: `hermes cron create <ISO> <prompt>`
    # (one-shot ISO timestamp, subcommands/cron.py) - the gateway's
    # in-process ticker fires it when due. Source-verified.
    BOOT_TS=$(date -u -d '+2 minutes' +%Y-%m-%dT%H:%M:%S+00:00)
    # APPEND, never truncate (owner via main 2026-12-16): a redirect that overwrites loses the
    # history we need to diagnose a create that failed on the previous boot. Each attempt is
    # stamped, so the file reads as a log of boots rather than one boot's output.
    ( wait_for_gateway 120
      printf '=== %s boot-task create BOOT_TS=%s prompt_chars=%d\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$BOOT_TS" "${#INITIAL_PROMPT}" >> "$(pwd)/.hermes-memory/session-logs/boot-cron-create.log"
      docker exec -e BOOT_TS="$BOOT_TS" hermes-live hermes cron create "$BOOT_TS" "$INITIAL_PROMPT" --name boot-task --deliver origin --repeat 1 >> "$(pwd)/.hermes-memory/session-logs/boot-cron-create.log" 2>&1 || log_err boot-cron "cron create failed rc=$?" ) &
    tg_send "📨 مهمة التشغيل وصلت للـ gateway."
  fi
  # Owner 2026-12-04: the live session owns the 08:00 Cairo briefing. A
  # scheduled run can never start while this session holds the lock.
  BRIEF_EPOCH=$(TZ=Africa/Cairo date -d "today 08:00" +%s); NOW_EPOCH=$(date +%s)
  [ "$BRIEF_EPOCH" -le "$NOW_EPOCH" ] && BRIEF_EPOCH=$(TZ=Africa/Cairo date -d "tomorrow 08:00" +%s)
  # Catch-up (owner 2026-12-05): a session that boots after 08:00 used to
  # skip today's briefing and wait a whole day - so a dark 08:00 meant no
  # briefing at all. If the slot already passed today and today's date is
  # not in last-briefing.txt, brief now instead. Only 08:00-11:59 Cairo so
  # a late-night boot never sends a "morning" briefing.
  BRIEF_HOUR=$(( 10#$(TZ=Africa/Cairo date +%H) ))
  if [ "$BRIEFING_MODE" != "1" ] && [ "$BRIEF_HOUR" -ge 8 ] && [ "$BRIEF_HOUR" -lt 12 ] \
     && ! grep -qx "$(TZ=Africa/Cairo date +%F)" .hermes-memory/session-logs/last-briefing.txt 2>/dev/null; then
    BRIEF_EPOCH=$(( NOW_EPOCH + 120 ))
  fi
  if [ $(( BRIEF_EPOCH - NOW_EPOCH )) -le $(( 320 * 60 )) ]; then
    BRIEF_TS=$(date -u -d "@$BRIEF_EPOCH" +%Y-%m-%dT%H:%M:%S+00:00)
    BRIEF_PROMPT="نفّذ المهام الصباحية في /opt/data/workspace/knowledge/daily_tasks.md وأرسل الملخص للمستخدم في تيليجرام، وبعد الإرسال اكتب تاريخ اليوم بتوقيت القاهرة (YYYY-MM-DD) في الملف /opt/data/workspace/.hermes-memory/session-logs/last-briefing.txt، وبعد كده سجّل إيصال بس (من غير نص الرسالة خالص) في /opt/data/workspace/.hermes-memory/memories/briefing-receipts.log: سطر واحد فيه تاريخ القاهرة، وحالة الإرسال (sent أو failed)، ورقم الرسالة اللي رجع من تيليجرام لو موجود، ووقت الإرسال. ممنوع تكتب نص الرسالة في أي ملف جوه الريبو، واقرأ /opt/data/workspace/knowledge/brief_contract.md وطبّقه حرفيًا: هو بيحدد المصادر اللي تقدر تقراها، والسطر الأخير اللي بيقول صريح إيه اللي مش قادر تشوفه النهاردة"
    # Owner 2026-12-05 via main: never tell the user "scheduled" before it IS scheduled.
    # This line used to fire immediately while the cron create ran 25s later in the
    # background, so a failed create still read as success (the 10:38 message was this
    # line). The message now waits for the create's own exit code: success on rc=0, an
    # explicit failure line otherwise, so the user never gets a false "scheduled".
    ( wait_for_gateway 120
      printf '=== %s morning-briefing create BRIEF_TS=%s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$BRIEF_TS" >> "$(pwd)/.hermes-memory/session-logs/briefing-cron-create.log"
      if docker exec -e BRIEF_TS="$BRIEF_TS" -e BRIEF_PROMPT="$BRIEF_PROMPT" hermes-live \
           hermes cron create "$BRIEF_TS" "$BRIEF_PROMPT" --name morning-briefing --deliver origin --repeat 1 \
           >> "$(pwd)/.hermes-memory/session-logs/briefing-cron-create.log" 2>&1; then
        tg_send "⏰ التذكير الصباحي متجدول جوه الجلسة الحية."
      else
        log_err briefing-cron "cron create failed rc=$?"
        tg_send "⚠️ التذكير الصباحي ما اتجدولش: إنشاء الـ cron فشل. التفاصيل في session-logs/briefing-cron-create.log"
      fi ) &
  fi
else
  tg_send "⚠️ حاوية Hermes لم تقلع في هذه الجلسة؛ سيُعاد المحاولة تلقائيًا."
fi

# 4. The safe-save loop was started above, before the gateway blocked, so it runs
# during the session instead of only during shutdown. BACKUP_PID is already set
# and is killed below.

# 5. Outbox delivery + shutdown monitor
python3 config/outbox_monitor.py

timeout 60 docker stop hermes-live >/dev/null 2>&1 || true
# PIDs may be empty when a router never started; `kill 0` would signal
# the whole process group, so only kill a real pid.
for pid in $BACKUP_PID $LITELLM_PID $FREE_ROUTER_PID $DOCKER_WRAPPER_PID; do
  case "$pid" in ''|*[!0-9]*) continue ;; esac
  [ "$pid" -gt 1 ] && kill "$pid" >/dev/null 2>&1 || true
done

# 6. Final archive, sanitize and save
# Owner 54819101: chain EVERY session end (340-min cap, relay
# request, container death) unless the user sent /stop or this was
# the one-shot morning briefing. The 6-hourly cron is the backup if
# a chain dispatch is ever missed.
# Owner 54844382: a deliberate /stop persists - record PAUSED in the
# vault repo (via the flush's sync) so the backup cron and any stray
# chain stay dark until he messages the bot again.
if [ -f "/tmp/user_stopped" ]; then
  echo "paused at $(date -u +%Y-%m-%dT%H:%M:%SZ) by user /stop" > .hermes-memory/PAUSED
fi
NEED_RELAY=0
if [ ! -f "/tmp/user_stopped" ] && [ "$BRIEFING_MODE" != "1" ]; then
  NEED_RELAY=1
fi

# Bounded save (owner via main 2026-12-06): a save that hangs must never hold the
# job open. On 2026-12-06 the shutdown flush wedged for 20+ minutes, the concurrency
# group stayed held and the bot had no session at all. Every network or subprocess
# step below has a hard timeout, the lock is taken with a short wait, and a skipped
# save is logged instead of waited on.
flock -w 60 /tmp/git_sync.lock -c '
  rm -rf .hermes-memory/.env .hermes-memory/auth* .hermes-memory/*.log .hermes-memory/cache outbox/*
  rm -f "${RUNNER_TEMP:-/tmp}/hermes-provider.env"
  timeout 120 python3 config/archive_db.py || echo "FLUSH: archive_db failed or timed out"
  timeout 120 python3 config/sanitize.py || echo "FLUSH: sanitize failed or timed out"
  timeout 60 rsync -a --ignore-existing .hermes-memory/skills/ custom_skills/ 2>/dev/null || true
  git config user.name "Hermes Agent"
  git config user.email "hermes-bot@users.noreply.github.com"
  timeout 120 python3 config/sanitize.py || echo "FLUSH: sanitize failed or timed out"
  timeout 120 git add -A -- . ":(exclude).hermes-memory" ":(exclude)outbox" || echo "FLUSH: git add failed or timed out"
  if ! git diff --staged --quiet; then
    timeout 60 git commit -m "brain(hermes): save and archive memory and skills" || echo "FLUSH: commit failed or timed out"
    timeout 180 git pull --rebase --autostash -X ours || echo "FLUSH: pull failed or timed out"
    timeout 180 git push || echo "FLUSH: push failed or timed out"
  fi
  timeout 240 bash config/sync_vault.sh 2>&1 || echo "FLUSH: vault sync failed or timed out"
' || echo "FLUSH: save block failed or git_sync lock busy after 60s (rc=$?)"

if [ "$NEED_RELAY" -eq 1 ] && [ -n "$MY_GITHUB_PAT" ]; then
  tg_send "🔄 تجديد تلقائي للجلسة لإكمال المهام..."
  # A delivery grace, not a readiness wait: tg_send already waited for Telegram's answer.
  # Poll the API's own health for up to 10s instead of sleeping a flat 10.
  for i in $(seq 1 5); do curl -s -m 2 "${TG_API}/getMe" >/dev/null 2>&1 && break; sleep 2; done
  # A queued task for the next session travels with this dispatch. GitHub keeps only
  # the newest pending run in the concurrency group, so a hand-dispatched run carrying
  # an initial_prompt is cancelled the moment the chain queues its successor (#125,
  # #126 and #128 all died that way on 2026-12-13). The relay is the dispatch that
  # survives, so a queued task rides with it, and the session deletes the file.
  RELAY_PAYLOAD='{"event_type":"wake_hermes"}'
  if [ -s config/next_boot_prompt.md ]; then
    RELAY_PAYLOAD=$(python3 -c 'import json;print(json.dumps({"event_type":"wake_hermes","client_payload":{"initial_prompt":open("config/next_boot_prompt.md",encoding="utf-8").read(),"reason":"queued_task"}}))')
    echo "RELAY: carrying a queued task from config/next_boot_prompt.md"
  fi
  rc=$(curl -s --max-time 30 -o /dev/null -w "%{http_code}" -X POST "https://api.github.com/repos/${GITHUB_REPO}/dispatches" \
    -H "Authorization: Bearer ${MY_GITHUB_PAT}" \
    -H "Accept: application/vnd.github+json" \
    -d "$RELAY_PAYLOAD")
  [ "$rc" = "204" ] || log_crit relay "chain dispatch HTTP $rc — the 6-hourly cron is the only backup now"
else
  tg_send "🔴 تم إغلاق الجلسة وحفظ الذاكرة بأمان."
fi
# Always hand the webhook back to the worker at session end: it is
# the cold-start path for user messages while no run is live (the
# chained run's boot deletes it again above).
if [ -n "${WORKER_URL}" ]; then
  curl -s --max-time 30 "${TG_API}/setWebhook?url=${WORKER_URL}" >/dev/null || true
fi
