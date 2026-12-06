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
