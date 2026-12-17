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
# Fallback ladder is CODE too (owner via main 2026-12-15). Every boot used to append one
# more build-model rung to the restored backup, so the list grew without bound: the copy the
# gateway booted on today carried at least 54 identical rungs, and an empty reply walks the
# whole ladder, so one turn could spend dozens of model calls and drain every free quota at
# once. Rebuild it to a fixed short ladder on every boot so it can never creep back.
python3 - <<'PYEOF_LADDER'
import re

path = ".hermes-memory/config.yaml"
LADDER = ["build-model", "fast-model"]
try:
    text = open(path).read()
except OSError:
    raise SystemExit(0)
block = "\n".join(["fallback_providers:"] +
                  ["  - provider: free-router\n    model: %s" % m for m in LADDER]) + "\n"
pat = re.compile(r"^fallback_providers:\n(?:[ \t]+-.*\n|[ \t]+.*\n)*", re.M)
if pat.search(text):
    out = pat.sub(block, text, count=1)
else:
    out = text.rstrip("\n") + "\n\n" + block
if out != text:
    open(path, "w").write(out)
    print("gateway config: fallback ladder rebuilt to %d rungs (%s)" % (len(LADDER), ", ".join(LADDER)))
PYEOF_LADDER
echo "gateway config: restored from $(basename "$GWCFG") ($(wc -c < "$TARGET") bytes)"
# Local speech-to-text, as CODE (owner via main 2026-12-16). The runtime config named the model
# under stt.local but never selected a provider, and Hermes picks the provider from stt.provider
# - so nothing chose local Whisper and the bot told him it cannot hear voice notes while
# faster-whisper sat in the image unused. This runs after the restore so a known-good copy can
# never take it back, and it is idempotent: it only ever adds the one missing line.
python3 - <<'PYEOF_STT'
import re

path = ".hermes-memory/config.yaml"
try:
    text = open(path).read()
except OSError:
    raise SystemExit(0)
if re.search(r"^stt:\n(?:[ \t]+.*\n)*?[ \t]+provider:", text, re.M):
    raise SystemExit(0)
if re.search(r"^stt:\n", text, re.M):
    out = re.sub(r"^stt:\n", "stt:\n  provider: local\n", text, count=1, flags=re.M)
else:
    out = text.rstrip("\n") + "\n\nstt:\n  provider: local\n  local:\n    model: \"small\"\n"
if out != text:
    open(path, "w").write(out)
    print("gateway config: stt.provider set to local (local Whisper, no API key)")
PYEOF_STT
# What the /model menu offers, as CODE (owner via main 2026-12-16). The menu is the router's
# own /v1/models, and that lists every deployment in the built yaml - including the numbered
# rungs (light-1, fast-3) that nobody should switch to, which is how a dead id got picked
# before. The router yaml is untouched: its rungs carry the fallback maps the chains ride on.
# Instead the gateway is told what to publish - the five aliases the config actually names -
# and live discovery is turned off so the rungs cannot reappear. Merges into an existing
# models map, so a hand-written pin is never thrown away, and it is idempotent.
python3 - <<'PYEOF_MODELS'
import re

path = ".hermes-memory/config.yaml"
ALIASES = ["build-model", "light-model", "fast-model", "heavy-model", "vision-model"]
try:
    text = open(path).read()
except OSError:
    raise SystemExit(0)

lines = text.split("\n")
# Locate the named provider entry the gateway routes through.
start = None
for i, ln in enumerate(lines):
    if re.match(r"^  free-router:\s*$", ln):
        start = i
        break
if start is None:
    print("gateway config: no providers: free-router: entry, menu list left alone")
    raise SystemExit(0)

# Extent of that entry: every following line indented four or more spaces (blank lines stop it).
end = start + 1
while end < len(lines) and (lines[end].strip() == "" or lines[end].startswith("    ")):
    if lines[end].strip() == "":
        break
    end += 1
body = lines[start + 1:end]

changed = False
# discover_models: false - live discovery is what put the router's raw rungs in the menu.
if not any(re.match(r"^    discover_models:\s*false\s*$", b) for b in body):
    body = [b for b in body if not re.match(r"^    discover_models:", b)]
    body.append("    discover_models: false")
    changed = True

# models: the five published aliases. Merge into an existing map rather than replace it,
# so a per-model pin written by hand is never thrown away.
midx = None
for j, b in enumerate(body):
    if re.match(r"^    models:\s*$", b):
        midx = j
        break
if midx is None:
    body.extend(["    models:"] + ["      %s: {}" % a for a in ALIASES])
    changed = True
else:
    mend = midx + 1
    while mend < len(body) and body[mend].startswith("      "):
        mend += 1
    have = set()
    for b in body[midx + 1:mend]:
        m = re.match(r"^      ([^:#\s]+):", b)
        if m:
            have.add(m.group(1))
    missing = [a for a in ALIASES if a not in have]
    if missing:
        body[midx + 1:midx + 1] = ["      %s: {}" % a for a in missing]
        changed = True

if changed:
    out = "\n".join(lines[:start + 1] + body + lines[end:])
    open(path, "w").write(out)
    print("gateway config: menu list set to %d aliases (%s), live discovery off"
          % (len(ALIASES), ", ".join(ALIASES)))
PYEOF_MODELS
# Context window for the router alias, as CODE (owner via main 2026-12-16). Hermes logs
# "Could not determine context length for model 'build-model' ... falling back to 256,000 tokens":
# build-model is a router alias, not a model id, so no provider publishes a window for it and
# Hermes guesses. A guess that is too big 400s the first long conversation mid-way. So the window
# is set to the SMALLEST among the models the chain can actually pick - the safe direction:
#   qwen/qwen3.8-27b on Groq       131,072  (console.groq.com/docs/models, read 2026-12-16)
#   openai/gpt-oss-120b           131,072  (developers.openai.com model page, read 2026-12-16)
#   nvidia/nemotron-3-ultra-550b  up to 1M  (build.nvidia.com model card, read 2026-12-16)
# build-model resolves to the NVIDIA rung today (knowledge/available_models.md, 2026-12-16), but
# the alias can move, so it gets the smallest. Under-promising costs compaction headroom;
# over-promising costs a broken turn. Revisit this number when the chain changes.
python3 - <<'PYEOF_CTX'
import re

path = ".hermes-memory/config.yaml"
WANT = 131072
try:
    text = open(path).read()
except OSError:
    raise SystemExit(0)
m = re.search(r"^model:\n((?:[ \t]+.*\n)*)", text, re.M)
if not m:
    print("gateway config: no model: block, context_length left alone")
    raise SystemExit(0)
body = m.group(1)
if re.search(r"^  context_length:\s*%d\s*$" % WANT, body, re.M):
    raise SystemExit(0)
if re.search(r"^  context_length:", body, re.M):
    new_body = re.sub(r"^  context_length:.*$", "  context_length: %d" % WANT, body, count=1, flags=re.M)
else:
    new_body = body + "  context_length: %d\n" % WANT
out = text[:m.start(1)] + new_body + text[m.end(1):]
if out != text:
    open(path, "w").write(out)
    print("gateway config: model.context_length set to %d (smallest window in the chain)" % WANT)
PYEOF_CTX
# Context length per published alias, as CODE (owner via main 2026-12-16). The boot proof settled
# it: `hermes config get model.context_length` prints 131072 - the process sees the value - and
# the gateway still logs "Model context warmed: build-model -> 256000 tokens (default)". So the
# top-level key is read but not applied to a router ALIAS; what Hermes documents for a custom
# endpoint is the per-model key under the provider, providers.<name>.models.<id>.context_length.
# Same number and same reasoning as above: the smallest window in the chain, 131,072.
python3 - <<'PYEOF_CTXLEN'
import re

path = ".hermes-memory/config.yaml"
WANT = "131072"
ALIASES = ["build-model", "light-model", "fast-model", "heavy-model", "vision-model"]
try:
    lines = open(path).read().split("\n")
except OSError:
    raise SystemExit(0)
try:
    start = next(i for i, l in enumerate(lines) if re.match(r"^  free-router:\s*$", l))
except StopIteration:
    print("gateway config: no providers: free-router: entry, per-model context length skipped")
    raise SystemExit(0)
try:
    midx = next(i for i in range(start + 1, len(lines))
                if re.match(r"^    models:\s*$", lines[i]))
except StopIteration:
    print("gateway config: no models map under free-router, per-model context length skipped")
    raise SystemExit(0)
changed = 0
i = midx + 1
while i < len(lines):
    line = lines[i]
    m = re.match(r"^      ([A-Za-z0-9_.-]+):\s*(\{\})?\s*$", line)
    if not m:
        break
    alias = m.group(1)
    if alias in ALIASES:
        if m.group(2) is not None:
            lines[i] = "      %s:" % alias
            lines.insert(i + 1, "        context_length: %s" % WANT)
            changed += 1
            i += 1
        else:
            j = i + 1
            has = False
            while j < len(lines) and lines[j].startswith("        "):
                if re.match(r"^        context_length:", lines[j]):
                    has = True
                    if lines[j].strip() != "context_length: %s" % WANT:
                        lines[j] = "        context_length: %s" % WANT
                        changed += 1
                j += 1
            if not has:
                lines.insert(i + 1, "        context_length: %s" % WANT)
                changed += 1
                i += 1
    i += 1
if changed:
    open(path, "w").write("\n".join(lines))
    print("gateway config: per-model context_length=%s written for %d alias entries" % (WANT, changed))
PYEOF_CTXLEN
# Client-side request timeout (owner via main 2026-12-18). Hermes hands a timeout to its OpenAI
# client only when the provider config names one: hermes_cli/timeouts.py reads
# providers.<id>.request_timeout_seconds (or providers.<id>.models.<model>.timeout_seconds), and
# agent/agent_init.py applies it only when it is not None. Nothing set it, so the client ran on
# the SDK default while the proxy's own per-deployment timeout did not cut time-to-first-token:
#   2026-12-17T22:08:19Z router-req: OVERCAP group=light-fallback deployment=7222523c... ttft=85.0s cap=30s status=ok reason=first-token-over-cap
# A stalled attempt has to die at the client we control, and the number has to match the retry
# budget below, because what he feels is attempts x timeout, not the timeout.
# worst case = our budget 2 x 30 = 60s, plus the core's ungated primary-transport rebuild, which can add one more 30s (NousResearch/hermes-agent#150580), so the ceiling is about 90s and not 60; the router ladder is the first line, the core retry is the second.
# 30 s is double the slowest healthy first token measured so far (15.2 s) and a third of the
# 180 s wall the suite used to hit, so a slow-but-real turn survives and a stall does not. The
# value is read back from the file and printed, because a key written where the loader does not
# look is the same as no key at all.
python3 - <<'PYEOF_REQTIMEOUT'
import re

path = ".hermes-memory/config.yaml"
WANT = 30
COMMENT = ("    # worst case = our budget 2 x 30 = 60s, plus the core's ungated primary-transport "
           "rebuild, one more 30s (NousResearch/hermes-agent#150580): ceiling about 90s, not 60.")
KEY = "    request_timeout_seconds: %d" % WANT
try:
    lines = open(path).read().split("\n")
except OSError:
    raise SystemExit(0)
try:
    start = next(i for i, l in enumerate(lines) if re.match(r"^  free-router:\s*$", l))
except StopIteration:
    print("gateway config: no providers: free-router: entry, request timeout skipped")
    raise SystemExit(0)
end = len(lines)
for i in range(start + 1, len(lines)):
    line = lines[i]
    if not line.strip():
        continue
    if len(line) - len(line.lstrip(" ")) <= 2:
        end = i
        break
have = None
for i in range(start + 1, end):
    m = re.match(r"^    request_timeout_seconds:\s*(\S+)\s*$", lines[i])
    if m:
        have = (i, m.group(1))
        break
if have and have[1] == str(WANT):
    print("gateway config: request_timeout_seconds=%d already set under free-router" % WANT)
else:
    if have:
        lines[have[0]] = KEY
        print("gateway config: request_timeout_seconds %s -> %d under free-router"
              % (have[1], WANT))
    else:
        lines.insert(start + 1, KEY)
        lines.insert(start + 1, COMMENT)
        print("gateway config: request_timeout_seconds=%d written under free-router" % WANT)
    open(path, "w").write("\n".join(lines))
# Read it back from the file as the loader would, so "written" and "readable" are two facts.
try:
    back = [l for l in open(path).read().split("\n")
            if re.match(r"^    request_timeout_seconds:", l)]
    print("gateway config: request_timeout_seconds readback=%s"
          % (back[0].split(":", 1)[1].strip() if back else "MISSING"))
except OSError as exc:
    print("gateway config: request_timeout_seconds readback FAILED (%s)" % type(exc).__name__)
PYEOF_REQTIMEOUT
# Retry budget for one chat turn (owner via main 2026-12-18): api_max_retries wraps each model
# API call and defaults to 3, which with a 45 s client timeout made a stalled turn 135 s before
# anything else ran. 2 is the number the arithmetic uses.
# worst case = our budget 2 x 30 = 60s, plus the core's ungated primary-transport rebuild, which can add one more 30s (NousResearch/hermes-agent#150580), so the ceiling is about 90s and not 60; the router ladder is the first line, the core retry is the second.
# Change one of the three numbers and this line is wrong - change it too.
# agent.auto_recovery_cycles is set to 0 in the same block (owner via main 2026-12-18). It
# defaults to 5 and runs AFTER retries and the fallback chain are both spent, with jittered waits
# of 15/30/60/60/60s, so it could extend a failed turn to roughly 315 s - which would make the
# 90 s line above a fiction. The path exists for a provider outage, but the router ladder now
# carries three models per provider, thirty keys and per-tier fallbacks, so a total outage is the
# case where five more minutes would not have helped: a turn that ends at 90 s with a stated
# failure he can re-send is better than one that sits for five minutes and ends the same way.
python3 - <<'PYEOF_RETRIES'
import re

path = ".hermes-memory/config.yaml"
WANT = 2
COMMENT = ("  # worst case = our budget 2 x 30 = 60s, plus the core's ungated primary-transport "
           "rebuild, one more 30s (NousResearch/hermes-agent#150580): ceiling about 90s, not 60.")
KEY = "  api_max_retries: %d" % WANT
try:
    lines = open(path).read().split("\n")
except OSError:
    raise SystemExit(0)
start = None
for i, l in enumerate(lines):
    if re.match(r"^agent:\s*$", l):
        start = i
        break
if start is None:
    while lines and lines[-1] == "":
        lines.pop()
    lines.extend(["", "agent:", COMMENT, KEY, ""])
    open(path, "w").write("\n".join(lines))
    print("gateway config: agent.api_max_retries=%d written with a new agent: block" % WANT)
else:
    end = len(lines)
    for i in range(start + 1, len(lines)):
        line = lines[i]
        if not line.strip():
            continue
        if len(line) - len(line.lstrip(" ")) <= 0:
            end = i
            break
    have = None
    for i in range(start + 1, end):
        m = re.match(r"^  api_max_retries:\s*(\S+)\s*$", lines[i])
        if m:
            have = (i, m.group(1))
            break
    if have and have[1] == str(WANT):
        print("gateway config: agent.api_max_retries=%d already set" % WANT)
    else:
        if have:
            lines[have[0]] = KEY
            print("gateway config: agent.api_max_retries %s -> %d" % (have[1], WANT))
        else:
            lines.insert(start + 1, KEY)
            lines.insert(start + 1, COMMENT)
            print("gateway config: agent.api_max_retries=%d written under agent:" % WANT)
        open(path, "w").write("\n".join(lines))
try:
    back = [l for l in open(path).read().split("\n") if re.match(r"^  api_max_retries:", l)]
    print("gateway config: api_max_retries readback=%s"
          % (back[0].split(":", 1)[1].strip() if back else "MISSING"))
except OSError as exc:
    print("gateway config: api_max_retries readback FAILED (%s)" % type(exc).__name__)
# auto_recovery_cycles = 0, in the same agent: section, because it is the other half of the same
# number: with it at its default of 5 the turn can sit ~315 s after the 90 s budget is spent.
CYCLES = "  auto_recovery_cycles: 0"
try:
    lines = open(path).read().split("\n")
except OSError:
    raise SystemExit(0)
start = None
for i, l in enumerate(lines):
    if re.match(r"^agent:\s*$", l):
        start = i
        break
if start is None:
    print("gateway config: no agent: section for auto_recovery_cycles - skipped")
else:
    end = len(lines)
    for i in range(start + 1, len(lines)):
        line = lines[i]
        if not line.strip():
            continue
        if len(line) - len(line.lstrip(" ")) <= 0:
            end = i
            break
    have = None
    for i in range(start + 1, end):
        if re.match(r"^  auto_recovery_cycles:", lines[i]):
            have = i
            break
    if have is not None and lines[have].strip() == "auto_recovery_cycles: 0":
        print("gateway config: agent.auto_recovery_cycles=0 already set")
    else:
        if have is not None:
            lines[have] = CYCLES
            print("gateway config: agent.auto_recovery_cycles %s -> 0"
                  % lines[have].strip())
        else:
            lines.insert(start + 1, CYCLES)
            print("gateway config: agent.auto_recovery_cycles=0 written under agent:")
        open(path, "w").write("\n".join(lines))
try:
    back = [l for l in open(path).read().split("\n") if re.match(r"^  auto_recovery_cycles:", l)]
    print("gateway config: auto_recovery_cycles readback=%s"
          % (back[0].split(":", 1)[1].strip() if back else "MISSING"))
except OSError as exc:
    print("gateway config: auto_recovery_cycles readback FAILED (%s)" % type(exc).__name__)
PYEOF_RETRIES
# Stored /model overrides, as CODE (owner via main 2026-12-16). The gateway persists a /model
# pick per session - in the gateway_routing table of state.db, mirrored to sessions.json - and
# rehydrates it at startup. On 2026-12-16 it rehydrated model=light-20, a rung the router no
# longer publishes, so every turn in that session ran on a model that does not exist and the
# config rewrite could never see it because it is session state, not config. Rule, same as the
# config rewrite: any stored override whose model is not in the published set becomes
# build-model, and the before/after goes to boot.log, which is committed to the vault and can
# actually be read back. Runs after the restore and before the gateway starts, so no session
# can rehydrate a dead id, and it is idempotent: a second run repairs nothing.
# Stored /model overrides, as CODE (owner via main 2026-12-16). The gateway persists a /model
# pick per session - in the gateway_routing table of state.db, mirrored to sessions.json - and
# rehydrates it at startup. On 2026-12-16 it rehydrated model=light-20, a rung the router no
# longer publishes, so every turn in that session ran on a model that does not exist, and the
# config rewrite could never see it because it is session state, not config. Rules, both
# validated against the LIVE config: a stored model must be in the published set (else
# build-model), and a stored provider must be one the config declares with an empty or matching
# base_url (else the configured default provider with no base_url - the mirror carried
# provider=gemini and Google's endpoint for a router alias, which is how a router alias ends up
# sent to Google). Every before/after goes to boot.log, which is committed to the vault and can
# be read back. Runs after the restore and before the gateway starts, so no session can
# rehydrate a dead id or a dead route; transactional, backed up once, idempotent, and it can
# never fail the boot.
python3 - <<'PYEOF_OVERRIDE'
import json
import os
import sqlite3

PUBLISHED = ["build-model", "light-model", "fast-model", "heavy-model", "vision-model"]
HOME = ".hermes-memory"
LOG = os.path.join(HOME, "logs", "boot.log")


def _bl(line):
    """The boot log is committed to the vault, so it is the one place a boot decision can be
    read back. A print alone proves nothing to anyone outside the runner."""
    try:
        os.makedirs(os.path.dirname(LOG), exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as fh:
            fh.write(str(line)[:600] + "\n")
    except Exception:
        pass


def _live_providers():
    """Read the providers the live config actually declares, and the default provider.

    Deliberately the same two-level line parse the other boot blocks use: this must work in
    every environment the script runs in, and a missing key has to leave the check off rather
    than rewrite a stored provider against a guess.
    """
    path = os.path.join(HOME, "config.yaml")
    default = ""
    apis = {}
    try:
        text = open(path, encoding="utf-8").read()
    except OSError:
        return default, apis
    section = None
    for raw in text.split("\n"):
        line = raw.split("#", 1)[0].rstrip()
        if not line.strip():
            continue
        if not line.startswith(" "):
            section = line.split(":", 1)[0].strip()
            continue
        if section == "model" and line.strip().startswith("provider:"):
            default = line.split(":", 1)[1].strip().strip("\"'")
        elif section.startswith("providers"):
            if line.startswith("  ") and not line.startswith("    ") and line.strip().endswith(":"):
                section = "providers:" + line.strip()[:-1]
            elif section.startswith("providers:") and line.strip().startswith("api:"):
                apis[section.split(":", 1)[1]] = line.split(":", 1)[1].strip().strip("\"'")
    return default, apis


def _fix_model(value):
    if not isinstance(value, str):
        return None
    v = value.strip()
    if not v or v in PUBLISHED:
        return None
    return "build-model"


def _fix_route(provider, base_url, default, apis):
    """Return (provider, base_url) when the stored route is wrong, else None.

    A stored provider must be one the config declares, and a stored base_url must be empty or
    point at that provider's own endpoint. The 2026-12-16 rehydrate carried provider=gemini and
    Google's base_url for a router alias: the model check passed it and nothing checked the
    route, so a router alias was sent to Google's API. Same principle as the model rule - a
    stored name for something that changes is checked against the live config - so a mismatch
    is corrected to the configured default with no base_url rather than carried forward.
    """
    p = (provider or "").strip() if isinstance(provider, str) else ""
    b = (base_url or "").strip() if isinstance(base_url, str) else ""
    if not apis or not default:
        return None
    ok = p in apis
    if ok and b:
        api = apis.get(p, "").strip().rstrip("/")
        bb = b.rstrip("/")
        ok = bool(api) and (bb == api or bb.startswith(api) or api.startswith(bb))
    if ok:
        return None
    return default, ""


def _repair_json(path, default, apis):
    try:
        with open(path, encoding="utf-8") as fh:
            doc = json.load(fh)
    except Exception as exc:
        _bl("session override: %s unreadable (%r), left alone" % (path, exc))
        return
    hits = 0
    entries = doc.values() if isinstance(doc, dict) else doc
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        ov = entry.get("model_override")
        if not isinstance(ov, dict):
            continue
        new = _fix_model(ov.get("model"))
        if new:
            _bl("session override: %s model %r -> %s" % (path, ov.get("model"), new))
            ov["model"] = new
            hits += 1
        route = _fix_route(ov.get("provider"), ov.get("base_url"), default, apis)
        if route:
            _bl("session override: %s route provider=%r base_url=%r -> provider=%r base_url=''"
                % (path, ov.get("provider"), ov.get("base_url"), route[0]))
            ov["provider"], ov["base_url"] = route
            hits += 1
    if hits:
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(doc, fh, indent=2)
        os.replace(tmp, path)
    _bl("session override: %s checked, %d repaired" % (path, hits))


def _repair_db(path, default, apis):
    try:
        con = sqlite3.connect(path)
    except Exception as exc:
        _bl("session override: %s unreadable (%r), left alone" % (path, exc))
        return
    repaired = 0
    seen = []
    try:
        tables = [r[0] for r in con.execute(
            "SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
        for t in tables:
            try:
                cols = [r[1] for r in con.execute("PRAGMA table_info(%s)" % t).fetchall()]
            except Exception:
                continue
            plain = [c for c in cols if c in ("model", "model_name")]
            prov = [c for c in cols if c in ("provider", "provider_name")]
            base = [c for c in cols if c in ("base_url", "api_base")]
            tbl = t.lower()
            jsonish = [c for c in cols
                       if "override" in c.lower() or "routing" in c.lower()
                       or (("session" in tbl or "routing" in tbl)
                           and c.lower() in ("meta", "metadata", "state", "data",
                                             "payload", "config", "value"))]
            if not plain and not prov and not jsonish:
                continue
            seen.append("%s(%s)" % (t, ",".join(cols)))
            if plain:
                for rid, val in con.execute(
                        "SELECT rowid, %s FROM %s WHERE %s IS NOT NULL" % (plain[0], t, plain[0])):
                    new = _fix_model(val)
                    if new:
                        con.execute("UPDATE %s SET %s=? WHERE rowid=?" % (t, plain[0]), (new, rid))
                        _bl("session override: %s.%s row %s %r -> %s" % (t, plain[0], rid, val, new))
                        repaired += 1
            if prov and base:
                q = "SELECT rowid, %s, %s FROM %s" % (prov[0], base[0], t)
                for rid, pv, bv in con.execute(q).fetchall():
                    route = _fix_route(pv, bv, default, apis)
                    if route:
                        con.execute("UPDATE %s SET %s=?, %s=? WHERE rowid=?" % (t, prov[0], base[0]),
                                    (route[0], route[1], rid))
                        _bl("session override: %s row %s route provider=%r base_url=%r -> "
                            "provider=%r base_url=''" % (t, rid, pv, bv, route[0]))
                        repaired += 1
            for c in jsonish:
                for rid, val in con.execute(
                        "SELECT rowid, %s FROM %s WHERE %s IS NOT NULL" % (c, t, c)).fetchall():
                    if not isinstance(val, str) or "model" not in val:
                        continue
                    try:
                        obj = json.loads(val)
                    except Exception:
                        continue
                    if not isinstance(obj, dict):
                        continue
                    touched = False
                    new = _fix_model(obj.get("model"))
                    if new:
                        obj["model"] = new
                        touched = True
                        _bl("session override: %s.%s row %s json model -> %s" % (t, c, rid, new))
                    ov = obj.get("model_override")
                    if isinstance(ov, dict):
                        new = _fix_model(ov.get("model"))
                        if new:
                            ov["model"] = new
                            touched = True
                            _bl("session override: %s.%s row %s json model_override -> %s"
                                % (t, c, rid, new))
                        route = _fix_route(ov.get("provider"), ov.get("base_url"), default, apis)
                        if route:
                            _bl("session override: %s.%s row %s json route provider=%r "
                                "base_url=%r -> provider=%r base_url=''"
                                % (t, c, rid, ov.get("provider"), ov.get("base_url"), route[0]))
                            ov["provider"], ov["base_url"] = route
                            touched = True
                    if touched:
                        con.execute("UPDATE %s SET %s=? WHERE rowid=?" % (t, c),
                                    (json.dumps(obj), rid))
                        repaired += 1
        con.commit()
    except Exception as exc:
        _bl("session override: %s repair aborted (%r), nothing written" % (path, exc))
        try:
            con.rollback()
        except Exception:
            pass
        con.close()
        return
    con.close()
    _bl("session override: %s checked (%d candidate tables), %d repaired"
        % (path, len(seen), repaired))
    for s in seen[:6]:
        _bl("session override: table %s" % s)


def main():
    default, apis = _live_providers()
    if apis:
        _bl("session override: live providers %s, default %r"
            % (",".join(sorted(apis)), default))
    else:
        _bl("session override: no providers block read from config, route check off")
    db = os.path.join(HOME, "state.db")
    mirror = os.path.join(HOME, "sessions", "sessions.json")
    found = False
    if os.path.exists(db):
        found = True
        bak = db + ".pre-override-repair"
        try:
            if not os.path.exists(bak):
                with open(db, "rb") as src, open(bak, "wb") as dst:
                    dst.write(src.read())
        except Exception as exc:
            _bl("session override: backup of state.db failed (%r), repair skipped" % (exc,))
            return
        _repair_db(db, default, apis)
    if os.path.exists(mirror):
        found = True
        _repair_json(mirror, default, apis)
    if not found:
        _bl("session override: no session store under %s, nothing to check" % HOME)


main()
PYEOF_OVERRIDE
# Point the filesystem MCP server at a directory that exists (owner via main 2026-12-15).
# The 2026-12-15 boot parked it: "MCP server 'filesystem' failed initial connection after 3
# attempts ... Connection closed". server-filesystem exits immediately when the directory it
# is given is not there, and the config names /workspace while this container's checkout is
# /opt/data/workspace. Rewrite the root only when /workspace is missing, so a container that
# really has it is left alone.
python3 - <<'PYEOF_FSROOT'
import os
import re

def _bl(line):
    """Also put the decision in the boot.log the guard writes, which is committed to the
    vault and can actually be read back (the gateway log is too large to grep through the
    web view, so its print alone proves nothing)."""
    try:
        d = ".hermes-memory/logs"
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "boot.log"), "a", encoding="utf-8") as fh:
            fh.write(str(line)[:600] + "\n")
    except Exception:
        pass


path = ".hermes-memory/config.yaml"
want = "/workspace"
# The bot's own knowledge lives in the repo checkout, which is also the session's working
# directory, so that is the tree the filesystem server should be allowed to read.
candidates = ["/opt/data/workspace", "/opt/data", os.getcwd()]
if os.path.isdir(want):
    _msg = "gateway config: filesystem root %s exists, left alone" % want
    print(_msg); _bl(_msg)
    raise SystemExit(0)
have = ""
for c in candidates:
    if c and os.path.isdir(c):
        have = c
        break
if not have:
    _msg = "gateway config: no existing filesystem root found, left %s in place" % want
    print(_msg); _bl(_msg)
    raise SystemExit(0)
try:
    text = open(path).read()
except OSError:
    raise SystemExit(0)
# Match the bare path as well as a quoted one: the mcp args list may hold either form.
new, n = re.subn(r"(?<![\w/])%s(?![\w/])" % re.escape(want), have, text)
if n:
    open(path, "w").write(new)
    _msg = "gateway config: filesystem MCP root %s -> %s (%d occurrence(s); the old path does not exist here)" % (want, have, n)
    print(_msg); _bl(_msg)
else:
    _msg = "gateway config: filesystem MCP root %s not found in %s, nothing rewritten" % (want, path)
    print(_msg); _bl(_msg)
PYEOF_FSROOT

# Drop an MCP server the bot never calls (owner via main 2026-12-15). The agentmail server
# answers tools/list with 54 tools and 219,351 characters of schema - fourteen times the
# github and filesystem servers together - and nothing in this repo or in the skill catalog
# calls any of them. A tool the bot never calls is pure cost on every turn, so it is removed
# here, in the one place that already rewrites this config on every boot.
python3 - <<'PYEOF_AGENTMAIL'
import os
import re

# Parked until something shows agentmail actually registering: the 2026-12-15 boot shows the
# npx MCP children failing, so dropping one of them would change nothing. Flip
# DROP_AGENTMAIL_MCP=1 to arm it.
if os.environ.get("DROP_AGENTMAIL_MCP", "0") != "1":
    raise SystemExit(0)

path = ".hermes-memory/config.yaml"
DROP = "agentmail"
try:
    text = open(path).read()
except OSError:
    raise SystemExit(0)
lines = text.split("\n")
out = []
i = 0
removed = 0
while i < len(lines):
    line = lines[i]
    if re.match(r"^\s{2}%s:\s*$" % DROP, line):
        indent = len(line) - len(line.lstrip())
        i += 1
        while i < len(lines):
            nxt = lines[i]
            if nxt.strip() and (len(nxt) - len(nxt.lstrip())) <= indent:
                break
            i += 1
        removed += 1
        continue
    out.append(line)
    i += 1
new = "\n".join(out)
if removed and new != text:
    open(path, "w").write(new)
    print("gateway config: dropped the %s MCP server (%d block) - it costs schema on every turn and nothing calls it" % (DROP, removed))
PYEOF_AGENTMAIL

# A restored backup predates any model that was withdrawn after it was saved, and every first
# turn then pays a 404 before the router falls back (2026-12-14: gemini-2.5-pro, twice in his
# chat). The restore must not carry a dead id forward: rewrite it to a live one and say so.
python3 - <<'PYEOF'
import re

DEAD = {
    "gemini-2.5-pro": "gemini-4-hydrogen",
    "gemini-2.5-flash": "gemini-3.8-flash",
    "gemini-2.0-flash": "gemini-3.8-flash",
    "gemini-2.0-flash-lite": "gemini-3.5-flash-lite",
}
path = ".hermes-memory/config.yaml"
try:
    text = open(path).read()
except OSError:
    raise SystemExit(0)
hits = []


def fix(m):
    val = m.group(2)
    new = DEAD.get(val)
    if not new:
        return m.group(0)
    hits.append("%s -> %s" % (val, new))
    return m.group(1) + new


fixed = re.sub(r"^(\s*(?:model|default)\s*:\s*)([A-Za-z0-9._/-]+)\s*$", fix, text, flags=re.M)
if fixed != text:
    open(path, "w").write(fixed)
print("gateway config dead-model rewrite: " + (", ".join(sorted(set(hits))) if hits else "none found"))
PYEOF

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
# Agent isolation (2026-12-13). The key is delegation.worktree_isolation: with it true the
# runtime gives every delegated child its own git worktree, so a child cannot edit the live
# checkout. It was off until today, and the 2026-12-13 run proved the cost - the child edited
# /opt/data/workspace/config/sanitize.py directly on main. The runtime config is restored from
# a vault backup at boot, so the setting has to be re-applied here or it disappears on restart.
if grep -q '^delegation:' "$TARGET"; then
  if grep -q -E '^[[:space:]]+worktree_isolation:' "$TARGET"; then
    sed -i -E 's/^[[:space:]]+worktree_isolation:.*/  worktree_isolation: true/' "$TARGET"
  else
    sed -i '/^delegation:/a\  worktree_isolation: true' "$TARGET"
  fi
else
  printf '\ndelegation:\n  worktree_isolation: true\n' >> "$TARGET"
fi
echo "isolation: $(grep -E '^[[:space:]]+worktree_isolation:' "$TARGET" | head -1 | tr -d ' ')"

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

# guard plugin (owner via main 2026-12-12). The outbound guard never loaded from
# sitecustomize: the venv site-packages is root-owned (uid 1001 cannot write) and
# a venv ignores the user site, so every boot ended in GUARD_PLACED=none or
# "No module named outbound_guard". The plugin system is loaded from
# $HERMES_HOME/plugins, which this script owns, so the guard installs itself there.
GUARD_SRC=config/plugins/guard
if [ -f "$GUARD_SRC/__init__.py" ]; then
  mkdir -p .hermes-memory/plugins/guard
  cp "$GUARD_SRC/plugin.yaml" "$GUARD_SRC/__init__.py" .hermes-memory/plugins/guard/
  python3 - "$TARGET" <<'PYEOF'
import sys
path = sys.argv[1]
lines = open(path, encoding='utf-8').read().split('\n')
try:
    start = next(i for i, l in enumerate(lines) if l.strip() == 'plugins:' and not l.startswith(' '))
except StopIteration:
    lines += ['', 'plugins:', '  enabled:', '  - guard']
    open(path, 'w', encoding='utf-8').write('\n'.join(lines))
    print('guard plugin: added a plugins: block with guard enabled')
    sys.exit(0)
end = len(lines)
for i in range(start + 1, len(lines)):
    l = lines[i]
    if l and not l.startswith(' ') and not l.startswith('-'):
        end = i
        break
block = lines[start:end]
names = [l.strip().lstrip('- ').strip() for l in block if l.strip().startswith('- ')]
if 'guard' in names:
    print('guard plugin: already enabled in config.yaml (%s)' % ', '.join(names))
else:
    ins = None
    for i, l in enumerate(block):
        if l.strip().startswith('- '):
            ins = i + 1
    if ins is None:
        for i, l in enumerate(block):
            if l.strip() == 'enabled:':
                ins = i + 1
                block.insert(i + 1, '  - guard')
                break
        if ins is None:
            block += ['  enabled:', '  - guard']
    else:
        block.insert(ins, '  - guard')
    lines[start:end] = block
    open(path, 'w', encoding='utf-8').write('\n'.join(lines))
    print('guard plugin: enabled in config.yaml (%s)' % ', '.join(names + ['guard']))
PYEOF
  echo "guard plugin: files in .hermes-memory/plugins/guard: $(ls .hermes-memory/plugins/guard 2>/dev/null | tr '\n' ' ')"
else
  echo "guard plugin: source missing in repo, not installed"
fi

# timings plugin (owner via main 2026-12-17). A turn stopped answering and nothing in errors.log
# named the tool or the provider read it stopped in. The core is not our repo; its plugin hooks
# are, and the core only runs a plugin that is under $HERMES_HOME/plugins AND named in
# config.yaml's plugins.enabled list - which is why the first version, sitting only in
# config/plugins/, wrote no file at all and looked like a probe that works.
#
# The entry goes into the enabled: list specifically. Inserting after the last "- " line in the
# plugins: block would land in a disabled: list the moment config.yaml grows one, and the plugin
# would silently not load - the same invisible failure one layer down. If the enabled: list
# cannot be identified unambiguously this refuses and prints that, rather than guessing.
TIMINGS_SRC=config/plugins/timings
if [ -f "$TIMINGS_SRC/__init__.py" ]; then
  mkdir -p .hermes-memory/plugins/timings
  cp "$TIMINGS_SRC/plugin.yaml" "$TIMINGS_SRC/__init__.py" .hermes-memory/plugins/timings/
  python3 - "$TARGET" <<'PYEOF'
import re
import sys

path = sys.argv[1]
lines = open(path, encoding='utf-8').read().split('\n')
try:
    start = next(i for i, l in enumerate(lines) if l.strip() == 'plugins:' and not l.startswith(' '))
except StopIteration:
    lines += ['', 'plugins:', '  enabled:', '  - timings']
    open(path, 'w', encoding='utf-8').write('\n'.join(lines))
    print('timings plugin: added a plugins: block with timings enabled')
    sys.exit(0)
end = len(lines)
for i in range(start + 1, len(lines)):
    l = lines[i]
    if l and not l.startswith(' ') and not l.startswith('-'):
        end = i
        break
block = lines[start:end]
enabled = [i for i, l in enumerate(block) if l.strip() == 'enabled:']
if len(enabled) != 1:
    print('timings plugin: REFUSED to edit config.yaml - found %d enabled: lists under plugins:, '
          'cannot tell which one the loader reads. Files are in .hermes-memory/plugins/timings, '
          'the entry was NOT added.' % len(enabled))
    sys.exit(0)
e = enabled[0]
# Collect the existing items and the indent they actually use. The first version inserted
# "  - timings" while every other item sat at four spaces, which left the list as one item
# followed by stray lines - a malformed block that would have stopped EVERY plugin loading,
# guard and archive included (caught on the live config.yaml 2026-12-17T19:15Z).
items, indents = [], []
i = e + 1
while i < len(block):
    m = re.match(r'^(\s*)-\s*(\S+)\s*$', block[i])
    if not m:
        break
    indents.append(m.group(1))
    items.append(m.group(2))
    i += 1
indent = max(set(indents), key=indents.count) if indents else '  '
rebuilt = ['%s- %s' % (indent, n) for n in items]
if 'timings' not in items:
    rebuilt = rebuilt + ['%s- timings' % indent]
changed = rebuilt != block[e + 1:i]
want = items + ([] if 'timings' in items else ['timings'])
block[e + 1:i] = rebuilt
if not changed:
    print('timings plugin: already in plugins.enabled (%s)' % ', '.join(items))
    sys.exit(0)

original = open(path, 'rb').read()
lines[start:end] = block
open(path, 'w', encoding='utf-8').write('\n'.join(lines))

# Verify with the loader the core uses, and restore the previous bytes if the result is not
# loadable or does not carry every name it had (owner via main 2026-12-17). An installer that can
# leave config.yaml unloadable took every plugin down at 18:50Z, guard and archive included.
try:
    import yaml
    doc = yaml.safe_load(open(path, encoding='utf-8').read())
    got = ((doc or {}).get('plugins') or {}).get('enabled')
    if not isinstance(got, list):
        raise ValueError('plugins.enabled is %r, not a list' % (type(got).__name__,))
    missing = [n for n in want if n not in got]
    if missing:
        raise ValueError('enabled list lost %r (has %r)' % (missing, got))
except Exception as exc:
    with open(path, 'wb') as fh:
        fh.write(original)
    print('timings plugin: REFUSED - config.yaml would not load (%r); previous bytes restored, '
          'the entry was NOT kept' % (exc,))
    sys.exit(1)
print('timings plugin: plugins.enabled now %s (indent=%r)' % (', '.join(got), indent))
PYEOF
  _timings_loader=$(python3 - "$TARGET" <<'PYLOAD'
import sys
try:
    import yaml
    doc = yaml.safe_load(open(sys.argv[1], encoding='utf-8').read())
    en = ((doc or {}).get('plugins') or {}).get('enabled')
    print(','.join(en) if isinstance(en, list) else 'INVALID(%r)' % (en,))
except Exception as exc:
    print('UNREADABLE(%r)' % (exc,))
PYLOAD
)
  # boot.log is a 400-line rotating tail (checked 2026-12-17T19:31Z: exactly 400 lines, and none
  # of the boot-start lines such as "paths: DATA_DIR" survive), so a boot-start line written only
  # there is evicted by the boot's own probe output and reads as if it was never written. Keep a
  # non-rotating copy so the question "did the loader see timings" has an answer later.
  _timings_line="timings plugin: loader sees plugins.enabled=[$_timings_loader]"
  echo "$_timings_line" | tee -a .hermes-memory/logs/boot.log
  echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) $_timings_line" >> .hermes-memory/session-logs/timings-boot.log 2>/dev/null || true
  echo "timings plugin: files in .hermes-memory/plugins/timings: $(ls .hermes-memory/plugins/timings 2>/dev/null | tr '\n' ' ')"
  echo "timings plugin: live plugins block in $TARGET:"
  awk '/^plugins:/{f=1} f&&/^[^ ]/&&!/^plugins:/{f=0} f{print "  cfg| " $0}' "$TARGET" 2>/dev/null | head -20
else
  echo "timings plugin: source missing in repo, not installed"
fi
# archive plugin (owner via main 2026-12-17). The archive shell hook cannot do this job: its
# payload carries no chat or sender identity, so notebook_archive's gate refused every turn with
# reason=no-chat-identity and the notebook stayed empty. The plugin runs inside the gateway,
# records session_id -> chat id on pre_llm_call and decides on post_llm_call, then hands the
# composed payload to config/notebook_archive.py, so the gate and the archive code are unchanged.
#
# The first version of this block appended "enabled:" and "- archive" blindly, produced a second
# "enabled:" key, and left /opt/data/config.yaml unparseable at line 243 - so Hermes fell back to
# last good settings and ran with no plugins at all while the log said "enabled in config.yaml"
# (QA via main 2026-08-33... see the 06:42Z doctor line "could not parse plugin selection").
# Rules now: handle the inline-list form, never add a second key, back the file up, and put it
# back if the result does not parse. Nothing here reports success without a check behind it.
ARCHIVE_SRC=config/plugins/archive
if [ -f "$ARCHIVE_SRC/__init__.py" ]; then
  mkdir -p .hermes-memory/plugins/archive
  cp "$ARCHIVE_SRC/plugin.yaml" "$ARCHIVE_SRC/__init__.py" .hermes-memory/plugins/archive/
  python3 - "$TARGET" archive <<'PYEOF'
import re
import shutil
import sys

path, name = sys.argv[1], sys.argv[2]
backup = path + ".pre-archive-plugin"
shutil.copyfile(path, backup)
text = open(path, encoding='utf-8').read()
lines = text.split('\n')

try:
    start = next(i for i, l in enumerate(lines)
                 if l.strip() == 'plugins:' and not l.startswith(' '))
except StopIteration:
    lines += ['', 'plugins:', '  enabled:', '  - ' + name]
    open(path, 'w', encoding='utf-8').write('\n'.join(lines))
    print('archive plugin: added a plugins: block with %s enabled' % name)
    sys.exit(0)

end = len(lines)
for i in range(start + 1, len(lines)):
    l = lines[i]
    if l and not l.startswith(' ') and not l.startswith('-'):
        end = i
        break
block = lines[start:end]
# Say what the block actually looks like before touching it: the first attempt guessed at the
# shape, wrote a second enabled: key, and the runtime fell back to last good settings. Indentation
# is shown as dots so a tab or a nested mapping is visible in one line.
print('archive plugin: plugins block at line %d, %d line(s): %s'
      % (start + 1, len(block), ' | '.join(l.replace(' ', '.')[:60] for l in block[:8])))

changed = False
for i, l in enumerate(block):
    stripped = l.strip()
    if stripped.startswith('enabled:'):
        value = stripped[len('enabled:'):].strip()
        if value.startswith('['):
            # inline list: add inside the brackets, keep the existing entries
            inner = value.strip('[]').strip()
            items = [x.strip().strip('\'"') for x in inner.split(',') if x.strip()]
            if name in items:
                print('archive plugin: already enabled in config.yaml (%s)' % ', '.join(items))
                sys.exit(0)
            items.append(name)
            indent = l[:len(l) - len(l.lstrip())]
            block[i] = indent + 'enabled: [' + ', '.join(items) + ']'
            changed = True
        else:
            # block list: append after the last item of THIS key, or right after the key
            key_indent = l[:len(l) - len(l.lstrip())]
            items = []
            ins = i + 1
            item_indent = key_indent + '  '
            for j in range(i + 1, len(block)):
                nl = block[j]
                if nl.strip().startswith('- '):
                    items.append(nl.strip()[2:].strip())
                    item_indent = nl[:len(nl) - len(nl.lstrip())]
                    ins = j + 1
                elif nl.strip():
                    break
            if name in items:
                print('archive plugin: already enabled in config.yaml (%s)' % ', '.join(items))
                sys.exit(0)
            # Indent like the items that are already there, not like their key. The real file
            # keeps "enabled:" at 2 and its items at 4; indenting the new item at 2 made the block
            # mapping invalid, which is what "yaml error: while parsing a block mapping" was
            # (measured from the vault copy of /opt/data/config.yaml, 2026-12-17).
            block.insert(ins, item_indent + '- ' + name)
            changed = True
        break
else:
    block += ['  enabled:', '  - ' + name]
    changed = True

if not changed:
    print('archive plugin: nothing to change in config.yaml')
    sys.exit(0)

lines[start:end] = block
open(path, 'w', encoding='utf-8').write('\n'.join(lines))

# Validate the way the runtime will, then undo the edit if it does not parse.
try:
    import yaml
    yaml.safe_load(open(path, encoding='utf-8').read())
    ok, why = True, 'yaml ok'
except ImportError:
    keys = [l.split(':')[0].strip() for l in open(path, encoding='utf-8')
            if l and not l.startswith((' ', '#')) and ':' in l]
    dupes = [k for k in set(keys) if keys.count(k) > 1]
    ok, why = (not dupes), ('duplicate top-level keys: %s' % ','.join(dupes) if dupes else
                            'no yaml module, duplicate-key check only')
except Exception as exc:
    ok, why = False, 'yaml error: %s' % str(exc)[:160]

if not ok:
    shutil.copyfile(backup, path)
    print('archive plugin: ENABLE FAILED (%s) - config.yaml restored from backup' % why)
    sys.exit(1)
print('archive plugin: enabled in config.yaml (%s)' % why)
PYEOF
  echo "archive plugin: files in .hermes-memory/plugins/archive: $(ls .hermes-memory/plugins/archive 2>/dev/null | tr '\n' ' ')"
  # Which file did the edit land in, and is it the one the gateway reads? Print both resolved
  # paths and the entry count, so "enabled" is never again a claim about a file nobody loaded.
  echo "archive plugin: TARGET=$TARGET resolved=$(readlink -f "$TARGET" 2>/dev/null) archive_entries=$(grep -c '^ *- *archive$' "$TARGET" 2>/dev/null || echo 0)"
  echo "archive plugin: data-config=$(readlink -f /opt/data/config.yaml 2>/dev/null || echo absent) memory-config=$(readlink -f .hermes-memory/config.yaml 2>/dev/null || echo absent) same=$([ "$(readlink -f /opt/data/config.yaml 2>/dev/null)" = "$(readlink -f .hermes-memory/config.yaml 2>/dev/null)" ] && echo yes || echo no)"
  echo "archive plugin: loaded-by-hermes=$(hermes plugins list 2>&1 | grep -ci archive || echo 0)"
  echo "archive plugin: doctor says $(hermes doctor 2>&1 | grep -iE "plugin selection|could not parse|formatting error" | head -1 | cut -c1-160 || echo 'no parse complaint')"
else
  echo "archive plugin: source missing in repo, not installed"
fi
