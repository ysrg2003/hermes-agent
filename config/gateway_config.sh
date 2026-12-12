#!/usr/bin/env bash
# Restore the gateway's runtime config at boot (owner via main 2026-12-06).
#
# .hermes-memory/config.yaml had vanished from the vault, so `hermes gateway run`
# booted on Hermes's built-in default - provider openrouter, model z-ai/glm-5.3 -
# and that free account has no credits. Every real prompt died with
# HTTP 402 "Prompt tokens limit exceeded: 70778 > 2843" and the bot answered nothing.
#
# The gateway config is CODE, not state, so it is re-applied after the vault restore
# from the newest known-good copy Hermes itself saved. Route: primary build-model and
# first fallback build-model - the chain build_router.py builds with the Gemini models
# first by name, so the gateway rides the free Gemini path and no OpenRouter model can
# be picked for it. The LiteLLM router behind it starts later in the same job.
set -u
RESTORE_DIR="${HERMES_VAULT_RESTORE:-/tmp/hermes-vault-restore}"
BAK_DIR="$RESTORE_DIR/.hermes-memory/backups/config"
TARGET=.hermes-memory/config.yaml

# Sort by NAME, not mtime: in a fresh clone every file has the checkout time, so
# `ls -t` picked an arbitrary backup (2026-12-06: it restored the Dec 3 copy).
GWCFG=$(ls -1 "$BAK_DIR"/config.yaml.good.* 2>/dev/null | sort | tail -1)
if [ -z "$GWCFG" ] || [ ! -s "$GWCFG" ]; then
  echo "gateway config: NO known-good backup in the vault - the gateway would boot on built-in defaults (openrouter glm-5.3, no credits)"
  exit 0
fi

cp "$GWCFG" "$TARGET"
sed -i -E 's/^  default: fast-model/  default: build-model/' "$TARGET"
sed -i '/^fallback_providers:/a\  - provider: free-router\n    model: build-model' "$TARGET"
echo "gateway config: restored from $(basename "$GWCFG") ($(wc -c < "$TARGET") bytes)"
echo "gateway config route:"; sed -n '/^model:/,/^providers:/p' "$TARGET"
echo "gateway config fallbacks:"; sed -n '/^fallback_providers:/,/^$/p' "$TARGET"

# docmd plugin (owner via main 2026-12-06): inbound documents and huge pastes become one
# .md file plus an outline, so the model reads sections instead of a pasted wall of text.
# Copied from the repo at every boot (code, not state) and enabled with one config line.
# Proof is the "docmd: plugin loaded" line the gateway prints when it registers the hook.
# Message batching (owner via main 2026-12-12): when he sends several messages in
# a row they become ONE turn, the way the main agent handles them. Hermes's own
# switch is display.busy_input_mode: queue (buffer follow-ups and merge the text);
# the window is ours: 10s of quiet, 20s hard cap, so a burst of three or four
# messages is answered together instead of piecemeal. The gateway logs
# "debouncing follow-up (busy_text_mode=queue, window=..s)" when it merges, which
# is the proof to look for in agent.log.
if grep -q '^display:' "$TARGET"; then
  if grep -q -E '^[[:space:]]+busy_input_mode:' "$TARGET"; then
    sed -i -E 's/^[[:space:]]+busy_input_mode:.*/  busy_input_mode: queue/' "$TARGET"
  else
    sed -i '/^display:/a\  busy_input_mode: queue' "$TARGET"
  fi
else
  printf '\ndisplay:\n  busy_input_mode: queue\n' >> "$TARGET"
fi
ENVF=.hermes-memory/.env
touch "$ENVF"
grep -q '^HERMES_GATEWAY_BUSY_TEXT_DEBOUNCE_SECONDS=' "$ENVF" || echo 'HERMES_GATEWAY_BUSY_TEXT_DEBOUNCE_SECONDS=10' >> "$ENVF"
grep -q '^HERMES_GATEWAY_BUSY_TEXT_HARD_CAP_SECONDS=' "$ENVF" || echo 'HERMES_GATEWAY_BUSY_TEXT_HARD_CAP_SECONDS=20' >> "$ENVF"
echo "batching: $(grep -E 'busy_input_mode' "$TARGET" | head -1 | tr -d ' ') $(grep -E 'BUSY_TEXT_(DEBOUNCE|HARD_CAP)' "$ENVF" | tr '\n' ' ')"

PLUG_SRC=config/plugins/docmd
if [ -f "$PLUG_SRC/__init__.py" ]; then
 mkdir -p .hermes-memory/plugins/docmd
 cp "$PLUG_SRC/plugin.yaml" "$PLUG_SRC/__init__.py" .hermes-memory/plugins/docmd/
 if grep -q '^plugins:' "$TARGET"; then
  if grep -q -E '^[[:space:]]*-[[:space:]]*docmd([[:space:]]|$)' "$TARGET"; then
   echo "docmd plugin: config already has a plugins: block that lists docmd (enabled, nothing to add)"
  else
   echo "docmd plugin: config has a plugins: block WITHOUT docmd, NOT enabled (needs a manual line)"
  fi
 else
  printf '\nplugins:\n  enabled:\n  - docmd\n' >> "$TARGET"
  echo "docmd plugin: installed to .hermes-memory/plugins/docmd and enabled in config.yaml"
 fi
else
 echo "docmd plugin: source missing in repo, not installed"
fi
