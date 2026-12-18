#!/usr/bin/env bash
# Start both model routers and prove them before the gateway boots.
#
# Extracted from the live-session run block in .github/workflows/hermes.yml:
# that block must stay under config/check_workflow.py's 20,000-char guard
# (GitHub refuses the whole workflow file above 21,000), so the router
# section lives here and the workflow calls it in one line.
#
# Behaviour is unchanged from the inline version: a router that fails to come
# up dumps its diagnostics and the session still boots (the gateway degrades
# rather than dying). PIDs are written to /tmp so the workflow can kill the
# same processes at shutdown.
set -u

# Phase clock (owner via main 2026-12-16): the router phase was 141 s of a 364 s boot and
# nobody could say what was inside it. Every phase now stamps a TIMING line, so the next boot
# attributes the seconds instead of guessing. Times are UTC, same clock as the pull lines.
t() { echo "TIMING router-$1 $(date -u +%T)"; }
t start

# 1. Free-LLM router (last-resort fallback, port 4001).
#    Auto-imports GROQ_API_KEY / GEMINI_API_KEY / OPENROUTER_API_KEY
#    from the environment; extra numbered keys are added explicitly.
# One network resolution instead of one per key (owner via main 2026-12-16). Measured on this
# box: a single `npx -y github:nejib1/Free-LLM ...` costs 4.5 s cold and 1.7 s warm, while the
# same binary called directly costs 0.05 s, and installing the package once costs 2.8 s. The
# key feed below calls the CLI once per key, so this is the difference between a boot that
# spends a minute and a half on npm resolution and one that spends seconds. If the install
# fails, FLL falls back to npx and the old path runs exactly as before.
FLL_BIN=/tmp/free-llm-cli/node_modules/.bin/free-llm
[ -x "$FLL_BIN" ] || npm i --prefix /tmp/free-llm-cli --no-audit --no-fund github:nejib1/Free-LLM >/tmp/free-llm-install.log 2>&1 || true
if [ -x "$FLL_BIN" ]; then FLL="$FLL_BIN"; else FLL="npx -y github:nejib1/Free-LLM"; tail -3 /tmp/free-llm-install.log 2>/dev/null || true; fi
echo "free-llm cli: $FLL"
t free-llm-cli
# Catalog filter (owner via main 2026-12-14): the net refetches its model catalog from the
# network every few hours, so patching its files cannot hold. This filters the catalog, leaves
# it as the net's own cache with a pinned refresh window, and serves our copy for any manual
# refresh. One line in the log names the source and the ids it removed; a failure prints
# NOT FILTERED and the net boots exactly as it did before.
python3 config/free_llm_catalog.py > /tmp/free-llm-catalog.log 2>&1 &
echo $! > /tmp/hermes-free-catalog.pid
sleep 4
cat /tmp/free-llm-catalog.log
t catalog
$FLL start --port 4001 >/tmp/free-llm.log 2>&1 &
FREE_ROUTER_PID=$!
echo "$FREE_ROUTER_PID" > /tmp/hermes-free-llm.pid
sleep 6
t free-llm-started
KEYS_MAIN=0
for var in $(env | grep -oE '^(GROQ|GEMINI|OPENROUTER|CEREBRAS)_KEY_[0-9]+' | sort -u); do
  provider=$(echo "$var" | cut -d_ -f1 | tr 'A-Z' 'a-z')
  [ "$provider" = "gemini" ] && provider="google"
  $FLL keys add "$provider" "${!var}" >/dev/null 2>&1 || true
  KEYS_MAIN=$((KEYS_MAIN+1))
done
t "keys-main($KEYS_MAIN)"
# Sealed extra platforms (verifier 2026-12-03): the net claimed 8
# extra providers but only 4 were wired. Feed every sealed key in.
KEYS_SEALED=0
for var in ROUTEWAY_API_KEY RUNCRATE_API_KEY HANZO_API_KEY PLUGSKY_API_KEY CHEAPLLM_API_KEY MEGANOVA_API_KEY GONKA_API_KEY LLMKIWI_API_KEY; do
  [ -n "${!var}" ] || continue
  provider=$(echo "$var" | cut -d_ -f1 | tr 'A-Z' 'a-z')
  $FLL keys add "$provider" "${!var}" >/dev/null 2>&1 || true
  KEYS_SEALED=$((KEYS_SEALED+1))
done
t "keys-sealed($KEYS_SEALED)"

# 2. Capability-First Waterfall router (LiteLLM, port 4000)
t build-router-start
# A broken generator must cost the new ladder, not the whole bot (owner via main 2026-12-18).
# On 2026-12-17T23:15Z a TypeError inside build_router.py (a loop variable shadowing a dict)
# meant it never wrote /tmp/dynamic_router.yaml, so litellm started against a missing file,
# the proxy never listened on 4000, and every turn failed for forty minutes. The build now runs
# under a guard: a non-zero exit, a missing yaml, or a yaml that does not parse and carry the
# five aliases all fall back to the last yaml that passed this same check, which is cached in
# .hermes-memory (non-rotating) on every good build. The guard always says which yaml the proxy
# is about to use and why, so a fallback can never read as a successful build.
ROUTER_YAML=/tmp/dynamic_router.yaml
ROUTER_CACHE="$PWD/.hermes-memory/router-last-good.yaml"
mkdir -p "$PWD/.hermes-memory/logs" 2>/dev/null || true
# The gate runs before the generator, not after it (owner via main 2026-12-18). It used to be a
# script nobody called, which made "pre-push" a name rather than a mechanism. It costs about two
# seconds and it drives build_router against fixture probe truth, so a generator that cannot
# produce a sound ladder is caught before the proxy is launched instead of after a turn fails.
# On a gate failure the router is NOT built from that tree: the guard below falls back to the last
# yaml that passed, and the line says the gate is why.
python3 config/prepush_router_check.py 2>&1 | tee /tmp/router-gate.log
GATE_RC=${PIPESTATUS[0]}
GATE_LAST=$(tail -1 /tmp/router-gate.log 2>/dev/null | cut -c1-300)
ROUTER_WHY=""
if [ "$GATE_RC" -ne 0 ]; then
  ROUTER_WHY="the gate rejected the generator ($GATE_LAST)"
  echo "router: GATE FAIL $GATE_LAST - not building a router from a generator the gate rejects" \
    | tee -a .hermes-memory/logs/boot.log -a .hermes-memory/logs/boot-markers.log
else
  echo "router: GATE PASS $GATE_LAST" \
    | tee -a .hermes-memory/logs/boot.log -a .hermes-memory/logs/boot-markers.log
python3 config/build_router.py 2>&1 | tee /tmp/router-build.log
ROUTER_RC=${PIPESTATUS[0]}
ROUTER_CHECK=$(python3 - "$ROUTER_YAML" <<'PYROUTER' 2>&1
import sys
try:
    import yaml
except Exception as exc:
    print("no-yaml-module:%s" % type(exc).__name__)
    raise SystemExit(1)
path = sys.argv[1]
import os
if not os.path.exists(path):
    print("no-yaml-file")
    raise SystemExit(1)
try:
    doc = yaml.safe_load(open(path, encoding="utf-8"))
except Exception as exc:
    print("unreadable:%s" % type(exc).__name__)
    raise SystemExit(1)
if not isinstance(doc, dict):
    print("not-a-mapping")
    raise SystemExit(1)
names = [str(m.get("model_name")) for m in (doc.get("model_list") or [])]
if not names:
    print("no-model-list")
    raise SystemExit(1)
need = ["light-model", "fast-model", "heavy-model", "build-model", "vision-model"]
missing = [n for n in need if n not in names]
if missing:
    print("missing-aliases:%s" % ",".join(missing))
    raise SystemExit(1)
print("ok:entries=%d" % len(names))
PYROUTER
)
if [ "$ROUTER_RC" -ne 0 ]; then
  ROUTER_WHY="build_router exited $ROUTER_RC"
elif [ "${ROUTER_CHECK#ok:}" = "$ROUTER_CHECK" ]; then
  ROUTER_WHY="yaml rejected ($ROUTER_CHECK)"
fi
fi
if [ -n "$ROUTER_WHY" ]; then
  if [ -s "$ROUTER_CACHE" ]; then
    cp -f "$ROUTER_CACHE" "$ROUTER_YAML"
    ROUTER_GUARD="router: GUARD FELL BACK to the cached last-good yaml because $ROUTER_WHY - the proxy will run the previous ladder, not the one this commit built"
  else
    ROUTER_GUARD="router: GUARD FAILED and there is no cached yaml to fall back on ($ROUTER_WHY) - the proxy is starting with whatever file is there, if any"
  fi
else
  cp -f "$ROUTER_YAML" "$ROUTER_CACHE"
  ROUTER_GUARD="router: GUARD build ok ($ROUTER_CHECK), cached as the last-good yaml"
fi
echo "$ROUTER_GUARD" | tee -a .hermes-memory/logs/boot.log -a .hermes-memory/logs/boot-markers.log
t build-router-done
# Ladder refresh behind the session (owner via main 2026-12-16): build_router.py writes which
# layer it used to /tmp/router-cache-state.txt. A stale ladder keeps serving this session, and
# the measurement that replaces it runs here, in the background, so the gateway never waits on
# a few hundred pings. Its own TIMING line lands in /tmp/router-refresh.log.
if grep -q '^stale' /tmp/router-cache-state.txt 2>/dev/null; then
  echo "router: ladder $(cat /tmp/router-cache-state.txt), refreshing in the background"
  ( FORCE_MODEL_VERIFY=1 python3 config/build_router.py > /tmp/router-refresh.log 2>&1 || true
    echo "TIMING router-refresh-done $(date -u +%T)" >> /tmp/router-refresh.log ) &
fi
pip install -q 'litellm[proxy]'
# The router writes its per-request lines into the same timeline the gateway's tool and turn
# hooks write to (owner via main 2026-12-17). Say the path explicitly instead of letting the
# callback guess: it runs HERE, on the runner, where the container's /opt/data/workspace does
# not exist - which is exactly why every router line was silently unwritable until now.
export TOOL_TIMINGS_LOG="$PWD/.hermes-memory/logs/tool-timings.log"
mkdir -p "$(dirname "$TOOL_TIMINGS_LOG")" 2>/dev/null || true
echo "router: timings log=$TOOL_TIMINGS_LOG"
litellm --config /tmp/dynamic_router.yaml --port 4000 --host 127.0.0.1 2>&1 | tee /tmp/litellm.log &
LITELLM_PID=$!
echo "$LITELLM_PID" > /tmp/hermes-litellm.pid
t litellm-launched
# Readiness gate: the gateway is useless without a live router, so
# prove it before booting and dump diagnostics when it fails.
ROUTER_OK=0
for i in $(seq 1 45); do
  if curl -sf http://127.0.0.1:4000/health/liveliness >/dev/null 2>&1; then
    ROUTER_OK=1; break
  fi
  sleep 2
done
t "litellm-ready($ROUTER_OK)"
if [ "$ROUTER_OK" != "1" ]; then
  echo "=== LITELLM NOT LISTENING ON 4000 - DUMPING DIAGNOSTICS ==="
  echo "--- litellm.log ---"; cat /tmp/litellm.log || true
  echo "--- router-build.log ---"; cat /tmp/router-build.log || true
  echo "--- dynamic_router.yaml ---"; cat /tmp/dynamic_router.yaml || true
  echo "--- free-llm.log ---"; cat /tmp/free-llm.log || true
  echo "=== END DIAGNOSTICS ==="
  # A dark proxy with a green boot is the worst combination we have had (owner via main
  # 2026-12-18): on 2026-12-17T23:15Z the diagnostics printed and the session served anyway, so
  # every turn failed with APIConnectionError and only the suite noticed, twenty minutes later.
  # The boot ends here, loudly, instead of serving with no models behind it.
  echo "router: BOOT FAIL the proxy is not answering on 4000 after the readiness gate - failing the boot rather than serving with no models behind it" | tee -a .hermes-memory/logs/boot.log -a .hermes-memory/logs/boot-markers.log
  exit 1
fi
# Smoke-test a real model round-trip through the router.
echo "=== ROUTER SMOKE TEST ==="
curl -s -m 90 -X POST http://127.0.0.1:4000/v1/chat/completions             -H "Content-Type: application/json"             -d '{"model":"fast-model","messages":[{"role":"user","content":"say ok"}],"max_tokens":8}'             | head -c 2000 || true
echo
echo "=== END SMOKE TEST ==="

# Ordering rule check, moved BEHIND the router (owner via main 2026-12-16). It used to run
# before build_router and cost 36 s of a 248 s boot; its assertion also named a provider
# rather than the rule, so it failed on a correct chain. It runs here, in the background, and
# still writes its line to the boot log: the rule keeps a sidelined key off the head of a
# chain, and the build says the rule ran instead of "skipped".
( t quota-tests-start
  if python3 config/test_quota_order.py > /tmp/quota_tests.log 2>&1; then
    echo "router: quota ordering tests: $(grep -c ' ok$' /tmp/quota_tests.log) passed"
  else
    echo "router: WARNING quota ordering tests failed"
    tail -6 /tmp/quota_tests.log
  fi
  t quota-tests-done ) &
