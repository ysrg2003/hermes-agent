#!/usr/bin/env python3
"""Task-weight-aware Capability-First Waterfall router builder.

Discovers every free LLM key in the environment, lists the models each key
can actually use, live-pings candidates, sorts them lightest-first, and
writes /tmp/dynamic_router.yaml for LiteLLM plus knowledge/available_models.md.

Routing policy (owner amendment 51885371):
  * Light tasks use the LIGHTEST verified working model. Light is the default.
  * Heavy tasks (AGENTS.md stage 1 classification) climb to heavy models.
  * Escalation on failure/complexity: LiteLLM fallbacks walk each chain
    upward, across keys of the same provider, then across providers.
  * This preserves free quotas: heavyweight models are only touched when
    the task is heavy or every lighter model failed.

Seeds: config/verified_models.json is PROBE TRUTH (owner override 2026-12-03
22:28): regenerated per key on every full verify (FORCE_MODEL_VERIFY=1 or the
daily scheduled run) - for each key, exactly the models that answered a tiny
real completion on that key's quota. Official docs are secondary hints only.
Runtime pings still decide what is actually usable today.

Verified endpoints (Dec 2026):
  Gemini       https://generativelanguage.googleapis.com/v1beta
  Groq         https://api.groq.com/openai/v1
  OpenRouter   https://openrouter.ai/api/v1
  Cerebras     https://api.cerebras.ai/v1
  Cohere       https://api.cohere.com/v2
  Mistral      https://api.mistral.ai/v1
  NVIDIA NIM   https://integrate.api.nvidia.com/v1
  SambaNova    https://api.sambanova.ai/v1
  Cloudflare   https://api.cloudflare.com/client/v4/accounts/<acct>/ai
"""
import os, json, re, time, urllib.request
from concurrent.futures import ThreadPoolExecutor

FREE_LLM_PORT = os.environ.get("FREE_LLM_PORT", "4001")
CF_ACCOUNT = os.environ.get("CLOUDFLARE_ACCOUNT_ID", "")
CF_ACCT_BY_KEY = {}  # env_key -> paired Cloudflare account id

HEAVY_HINTS = ["pro", "405b", "235b", "550b", "480b", "120b", "70b", "72b",
               "large", "ultra", "command-a-plus", "kimi-k3"]
LIGHT_HINTS = ["flash-lite", "lite", "mini", "nano", "small", "1b", "3b", "4b",
               "7b", "8b", "9b", "12b", "14b", "r7b", "micro", "guard"]


# Families excluded from the CHAT alias only (see the chat-alias block below).
# Populated from the A/B language test (owner via main 2026-12-04), never from
# origin: a family that shows zero leaks in both arms stays. Override at run
# time with HERMES_CHAT_EXCLUDE="glm,minimax".
import os as _os
CHAT_EXCLUDE = [f.strip().lower() for f in
                _os.environ.get("HERMES_CHAT_EXCLUDE", "").split(",") if f.strip()]


def size_b(model_id):
    m = re.search(r"(\d+(?:\.\d+)?)b", model_id.lower())
    return float(m.group(1)) if m else None


def _mk_hint(h):
    # Boundary-safe hint matching (verifier 2026-12-03): bare substring
    # matching misclassified - "mini" matched "gemini"/"minimaxai", "7b"
    # matched "27b", "1b" would match "41b". Size-style hints (start with
    # a digit) need a non-alphanumeric left edge so 27b/120b stay out of
    # 7b/1b; word hints need letter boundaries so gemini stays out of mini
    # and nemotron out of pro.
    if h[0].isdigit():
        return re.compile(r"(?<![0-9a-z])" + re.escape(h) + r"(?![0-9])")
    return re.compile(r"(?<![a-z])" + re.escape(h) + r"(?![a-z])")


HEAVY_RES = [_mk_hint(h) for h in HEAVY_HINTS]
LIGHT_RES = [_mk_hint(h) for h in LIGHT_HINTS]


# Official-docs tier overrides (2026-12-03; per-model sources cited in
# knowledge/model_evals.md): real classes the name heuristics cannot see.
TIER_OVERRIDES = {
    # Cohere docs: Command A is "our most performant model to date" (flagship
    # class, 256k ctx) - the id carries no size/hint so heuristics read fast.
    "command-a-03-2025": "heavy",
}


def tier(model_id):
    m = model_id.lower()
    for key, t in TIER_OVERRIDES.items():
        if key in m:
            return t
    if any(r.search(m) for r in HEAVY_RES):
        s = size_b(m)
        if s is not None and s < 20:
            return "light"
        return "heavy"
    if any(r.search(m) for r in LIGHT_RES):
        return "light"
    s = size_b(m)
    if s is not None:
        if s < 20:
            return "light"
        if s >= 60:
            return "heavy"
    return "fast"


# Owner's within-tier ordering (2026-12-03 22:26): strongest model first
# through all its keys. Ranks grounded in the sourced classification
# (knowledge/model_evals.md, per-model dated citations; published evidence
# first, in-house confirmation only). Substring keys; first hit wins after
# sorting by length so "gemini-2.5-flash-lite" never matches the
# "gemini-2.5-flash" rank. This rule SUPERSEDES lightest-first-in-light
# (51885371) - same rule now applies to every tier.
MODEL_STRENGTH = [
    # Gemini 4 / 3.1 Pro: strongest per ai.google.dev - not on our free keys
    # today; ranked so they take the head the day they verify.
    "gemini-4-carbon", "gemini-4-neon", "gemini-4-hydrogen", "gemini-3.1-pro",
    # Google: "frontier-class performance rivaling larger models".
    "gemini-3-flash-preview",
    # Cohere: latest Command A MoE flagship; then "our most performant model".
    "command-a-plus", "command-a-03",
    # Flagship heavies (provider docs).
    "mistral-large", "nemotron-3-ultra-550b", "gpt-oss-120b",
    "nemotron-3.5-super-vl", "llama-3.3-70b",
    # Strong mids.
    "gemini-2.5-flash", "c4ai-aya-expanse", "c4ai-aya-vision", "qwen3.8-27b",
    "gpt-oss-20b", "glm-4.7-flash", "minimax-m3.1-flash",
    # Budget class.
    "gemini-3.5-flash-lite", "gemini-2.5-flash-lite", "gemma-4-26b",
    "command-r7b", "tiny-aya",
]
_STRENGTH_KEYS = sorted(MODEL_STRENGTH, key=len, reverse=True)
_STRENGTH_RANK = {k: i for i, k in enumerate(MODEL_STRENGTH)}


# --- Provider order and chain shape: declared once, in config -----------------------------
# Owner via main 2026-12-15: the order used to live only in this file, and every tier chain
# carried every verified model of every provider. Both now come from config/router_policy.yaml
# next to this script: `provider_order` is the single owner of who answers first, and
# `models_per_provider` keeps one model per provider in every chain. All keys of that model
# still appear - a key is a quota, not a model.
_POLICY_DEFAULTS = {
    "provider_order": ["cohere", "nvidia", "cloudflare-ai", "groq", "gemini"],
    "light_models": [],
    "vision_exclude": [],
    "models_per_provider": 1,
}


def _load_router_policy():
    """Read the order and chain shape from config/router_policy.yaml.

    Deliberately a two-key line parse, not a YAML import: the policy must be readable in
    every environment this script runs in, and a missing or malformed file has to leave the
    built-in order in place rather than cost the bot its chain.
    """
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "router_policy.yaml")
    pol = dict(_POLICY_DEFAULTS)
    try:
        with open(path, "r", encoding="utf-8") as fh:
            raw = fh.read()
    except OSError:
        return pol, "%s absent, built-in order" % path
    try:
        order = []
        light = list(pol.get("light_models") or [])
        mpp = pol["models_per_provider"]
        for line in raw.splitlines():
            s = line.split("#", 1)[0].strip()
            if s.startswith("provider_order:"):
                val = s.split(":", 1)[1].strip().strip("[]")
                order = [x.strip().strip("\"'") for x in val.split(",") if x.strip()]
            elif s.startswith("models_per_provider:"):
                mpp = max(1, int(s.split(":", 1)[1].strip()))
            elif s.startswith("light_models:"):
                val = s.split(":", 1)[1].strip().strip("[]")
                light = [x.strip().strip("\"'") for x in val.split(",") if x.strip()]
                pol["light_models"] = light
            elif s.startswith("vision_models:"):
                val = s.split(":", 1)[1].strip().strip("[]")
                pol["vision_models"] = [x.strip().strip("\"'") for x in val.split(",") if x.strip()]
            elif s.startswith("vision_exclude:"):
                val = s.split(":", 1)[1].strip().strip("[]")
                pol["vision_exclude"] = [x.strip().strip("\"'") for x in val.split(",") if x.strip()]
        if order:
            pol["provider_order"] = order
            pol["_order_source"] = "yaml"
        pol["models_per_provider"] = mpp
        return pol, "%s read" % path
    except Exception as exc:
        return pol, "%s unreadable (%r), built-in order" % (path, exc)


def _order_state_path():
    """Where the measured provider order lives: the vault tree, next to the other state."""
    base = os.environ.get("HERMES_MEMORY_DIR") or ".hermes-memory"
    return os.path.join(base, "state", "provider_order.json")


def _measured_order():
    """Read the last measured order. Read once, at import, never in front of the gateway."""
    try:
        with open(_order_state_path(), "r", encoding="utf-8") as fh:
            data = json.load(fh)
        order = [p for p in data.get("order", []) if isinstance(p, str) and p]
        if order:
            return order, "vault, measured %s" % (data.get("measured_at") or "at an unknown time",)
    except FileNotFoundError:
        return None, "nothing measured yet"
    except Exception as exc:
        return None, "vault order unreadable (%r)" % (exc,)
    return None, "nothing measured yet"


def _write_measured_order(tried, valid):
    """Record who actually answered, per provider, as the order the next boot will read.

    The measurement is the answer rate the verify pass just produced: of the candidates a
    provider offered, how many returned a real completion. A provider that stopped answering
    drops behind one that answers, and a provider that recovers climbs back on the next
    refresh. Ties keep the current order. Called after the router is built, never before it.
    """
    tried_pairs = {(c[0], c[1]) for c in tried}
    answered = {}
    for c in valid:
        if (c[0], c[1]) in tried_pairs:
            answered[c[0]] = answered.get(c[0], 0) + 1
    tried_n = {}
    for c in tried:
        tried_n[c[0]] = tried_n.get(c[0], 0) + 1
    rows = []
    for prov, n in tried_n.items():
        got = answered.get(prov, 0)
        rows.append({"provider": prov, "answered": got, "tried": n,
                     "rate": round(got / n, 4) if n else 0.0})
    if not rows:
        return
    rows.sort(key=lambda r: (-r["rate"], provider_rank(r["provider"])))
    payload = {"measured_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
               "order": [r["provider"] for r in rows],
               "providers": rows,
               "note": ("answer rate from the verify pass; read at the next boot and never "
                        "computed in front of the gateway")}
    path = _order_state_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, indent=1, sort_keys=True)
    print("router: provider order measured - "
          + ", ".join("%s %d/%d" % (r["provider"], r["answered"], r["tried"]) for r in rows))


_POLICY, _POLICY_NOTE = _load_router_policy()
# Three layers (owner via main 2026-12-16): an explicit provider_order in router_policy.yaml is
# a deliberate human override and wins; otherwise the order measured on the last verify is the
# default; the built-in list stays as the floor when neither exists.
if _POLICY.get("_order_source"):
    _ORDER_SOURCE = "router_policy.yaml override"
else:
    _measured, _why = _measured_order()
    if _measured:
        _POLICY["provider_order"] = (_measured
                                     + [q for q in _POLICY["provider_order"]
                                        if q not in _measured])
        _ORDER_SOURCE = _why
    else:
        _ORDER_SOURCE = "built-in list (%s)" % (_why,)
PROVIDER_ORDER = _POLICY["provider_order"]
PROVIDER_PRIORITY = {p: i for i, p in enumerate(PROVIDER_ORDER)}
print("router: provider order from %s: %s" % (_ORDER_SOURCE, ",".join(PROVIDER_ORDER)))


def provider_rank(provider):
    """0 answers first, higher is later. A provider missing from the order ranks after every
    listed one; the order's own last entry (gemini today) is last resort by position."""
    return PROVIDER_PRIORITY.get(provider, len(PROVIDER_ORDER))


def _keep_first_models(chain, n):
    """Keep the first n distinct models of each provider, with every key of those models."""
    kept = {}
    out = []
    for c in chain:
        prov, model = c[0], c[1]
        pairs = kept.setdefault(prov, [])
        if model in pairs:
            out.append(c)
        elif len(pairs) < n:
            pairs.append(model)
            out.append(c)
    return out


def _tier_timeout(tier_name):
    """Seconds a single attempt gets for this tier, from the measured shapes."""
    # light/fast 30, not 20 (owner via main 2026-12-17): a healthy light attempt was measured at
    # 15.2 s to first token, so 20 left five seconds of margin and a cap that cuts healthy calls
    # is worse than the stall it prevents - every cut becomes a retry and the turn gets slower
    # while looking busier. 30 s is still less than half the 79.5 s stall.
    defaults = {"light": 30, "fast": 30, "heavy": 45}
    env_name = "ROUTER_TIMEOUT_%s" % str(tier_name).upper()
    try:
        return int(os.environ.get(env_name, defaults.get(tier_name, 45)))
    except Exception:
        return defaults.get(tier_name, 45)


def _timings_note(line):
    """Append one line to the non-rotating timeline, where numbers that outlive a boot live.

    Owner via main 2026-12-17: the light-tier and published-count lines were written to boot.log,
    which keeps only 400 lines, and by the next check they had already rotated out - the same
    lesson as every other number tonight. boot.log stays as a second copy for the boot narrative;
    this is the durable one. Never raises: a router that cannot write a note still routes.
    """
    try:
        base = os.environ.get("TOOL_TIMINGS_LOG")
        if not base:
            base = os.path.join(os.getcwd(), ".hermes-memory", "logs", "tool-timings.log")
        os.makedirs(os.path.dirname(base), exist_ok=True)
        with open(base, "a", encoding="utf-8") as fh:
            fh.write("%s %s\n" % (time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), line))
    except Exception as exc:
        print("router: timings note failed (%r)" % (exc,))


def _boot_note(line):
    """Append one line to the vault-side boot log, same candidate paths the guard writes."""
    home = os.path.expanduser("~")
    paths = []
    for base in (os.path.join(os.getcwd(), ".hermes-memory", "logs"),
                 os.path.join(home, "logs"),
                 os.path.join(home, ".hermes-memory", "logs")):
        cand = os.path.join(base, "boot.log")
        if cand not in paths:
            paths.append(cand)
    for path in paths:
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            try:
                with open(path, "r", encoding="utf-8", errors="replace") as fh:
                    lines = fh.read().splitlines()[-400:]
            except OSError:
                lines = []
            lines.append(str(line)[:600])
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("\n".join(lines[-400:]) + "\n")
        except Exception:
            continue


def strength_rank(model_id):
    m = model_id.lower()
    for k in _STRENGTH_KEYS:
        if k in m:
            return (0, _STRENGTH_RANK[k])
    s = size_b(m)
    return (1, -(s or 0.0), m)


def light_key(cand):
    s = size_b(cand[1])
    return (0, s) if s is not None else (1, 0)


# Capability division (owner 55260905): models are also routed by WHAT they
# can do, not only by weight. Vision is the one capability free providers
# actually vary on; search is tool-side (web/x_search toolsets), image/video
# generation is tool-side (FAL/xAI keys), audio is edge-tts/faster-whisper -
# none of those are LLM-route properties. Heuristic from the model id; every
# Gemini chat model is multimodal.
VISION_HINTS = ["vision", "pixtral", "omni", "gemini", "gpt-4o", "llama-4",
                "-vl", "vl-", "internvl", "llava", "minicpm-v", "moondream",
                "paligemma", "gemma-4", "gemma3", "qwen2-vl", "qwen2.5-vl"]


def is_vision(model_id):
    m = model_id.lower()
    return any(x in m for x in VISION_HINTS)


def fetch_json(url, headers=None, payload=None, timeout=8):
    data = json.dumps(payload).encode() if payload else None
    # Groq (and other Cloudflare-fronted APIs) answer the default Python-urllib
    # agent with 403 (error 1010); that silently dropped Groq from every verify.
    req_headers = {"Content-Type": "application/json", "User-Agent": "hermes-router/1.0"}
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, data=data, headers=req_headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as res:
            return res.status, json.loads(res.read().decode())
    except Exception:
        return 0, None


# Verified OpenAI-compatible base URLs for providers sealed into GH Actions
# secrets 2026-12-03 (all returned HTTP 200 on /v1/models at seal time).
# Wire these into CHAT_URLS/LITELLM_PREFIX when their keys are routed.
#   routeway  -> https://api.routeway.ai/v1        (ROUTEWAY_API_KEY)
#   runcrate  -> https://api.runcrate.ai/v1        (RUNCRATE_API_KEY)
#   hanzo     -> https://api.hanzo.ai/v1           (HANZO_API_KEY)
#   plugsky   -> https://api.plugsky.com/v1        (PLUGSKY_API_KEY)
#   cheapllm  -> https://cheapllm.shop/v1          (CHEAPLLM_API_KEY)
#     WARNING: api.cheapllm.ai exists but 401s these keys; cheapllm.shop is
#     the working base (per free-llm providers data + live test 2026-12-03).
#   meganova  -> https://api.meganova.ai/v1        (MEGANOVA_API_KEY)
#   gonka     -> https://proxy.gonkabroker.com/v1  (GONKA_API_KEY)
#   llmkiwi   -> https://api.llm.kiwi/v1           (LLMKIWI_API_KEY)
CHAT_URLS = {
    "groq": "https://api.groq.com/openai/v1/chat/completions",
    "openrouter": "https://openrouter.ai/api/v1/chat/completions",
    "cerebras": "https://api.cerebras.ai/v1/chat/completions",
    "mistral": "https://api.mistral.ai/v1/chat/completions",
    "nvidia": "https://integrate.api.nvidia.com/v1/chat/completions",
    "sambanova": "https://api.sambanova.ai/v1/chat/completions",
}

# LiteLLM model prefixes per provider. cloudflare-ai uses the OpenAI-compatible
# endpoint with an explicit api_base; cohere uses its native litellm provider.
LITELLM_PREFIX = {
    "gemini": "gemini/", "groq": "groq/", "openrouter": "openrouter/",
    "cerebras": "cerebras/", "cohere": "cohere_chat/", "mistral": "mistral/",
    "nvidia": "nvidia_nim/", "sambanova": "sambanova/", "cloudflare-ai": "openai/",
}


def ping_status(candidate):
    """HTTP status of one tiny real completion (0 = no answer)."""
    provider, model, env_key, api_key = candidate
    if provider == "gemini":
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
        status, _ = fetch_json(url, payload={
            "contents": [{"parts": [{"text": "hi"}]}],
            "generationConfig": {"maxOutputTokens": 4}}, timeout=6)
        return status
    if provider == "cohere":
        status, _ = fetch_json(
            "https://api.cohere.com/v2/chat",
            headers={"Authorization": f"Bearer {api_key}"},
            payload={"model": model, "messages": [{"role": "user", "content": "hi"}], "max_tokens": 4},
            timeout=6)
        return status
    if provider == "cloudflare-ai":
        status, _ = fetch_json(
            f"https://api.cloudflare.com/client/v4/accounts/{CF_ACCT_BY_KEY.get(env_key, CF_ACCOUNT)}/ai/v1/chat/completions",
            headers={"Authorization": f"Bearer {api_key}"},
            payload={"model": model, "messages": [{"role": "user", "content": "hi"}], "max_tokens": 4},
            timeout=6)
        return status
    if provider in CHAT_URLS:
        status, _ = fetch_json(
            CHAT_URLS[provider],
            headers={"Authorization": f"Bearer {api_key}"},
            payload={"model": model, "messages": [{"role": "user", "content": "hi"}], "max_tokens": 4},
            timeout=6)
        return status
    return 0


TOOL_OK = {}  # (provider, model) -> True/False, measured by a real tool-call request


def tool_ping(candidate):
    """True when the model answers a tiny request with a real tool call.
    Measured per (provider, model) on a working key; used to rank the heavy chain
    (owner via main 2026-12-04: tool-calling-capable models first for heavy)."""
    provider, model, env_key, api_key = candidate
    prompt = "Call the get_time tool now. Do not answer in text."
    tool = {"type": "function", "function": {"name": "get_time", "description": "Return the time",
            "parameters": {"type": "object", "properties": {}, "required": []}}}
    try:
        if provider == "gemini":
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
            st, d = fetch_json(url, payload={"contents": [{"parts": [{"text": prompt}]}],
                "tools": [{"functionDeclarations": [{"name": "get_time", "description": "Return the time",
                                                     "parameters": {"type": "object", "properties": {"x": {"type": "string"}}}}]}],
                "generationConfig": {"maxOutputTokens": 64}}, timeout=10)
            parts = (((d or {}).get("candidates") or [{}])[0].get("content") or {}).get("parts") or []
            return st == 200 and any("functionCall" in x for x in parts)
        if provider == "cohere":
            st, d = fetch_json("https://api.cohere.com/v2/chat", headers={"Authorization": f"Bearer {api_key}"},
                payload={"model": model, "messages": [{"role": "user", "content": prompt}], "tools": [tool], "max_tokens": 64}, timeout=10)
            return st == 200 and bool(((d or {}).get("message") or {}).get("tool_calls"))
        if provider == "cloudflare-ai":
            url = f"https://api.cloudflare.com/client/v4/accounts/{CF_ACCT_BY_KEY.get(env_key, CF_ACCOUNT)}/ai/v1/chat/completions"
        elif provider in CHAT_URLS:
            url = CHAT_URLS[provider]
        else:
            return False
        st, d = fetch_json(url, headers={"Authorization": f"Bearer {api_key}"},
            payload={"model": model, "messages": [{"role": "user", "content": prompt}], "tools": [tool], "max_tokens": 64}, timeout=10)
        ch = ((d or {}).get("choices") or [{}])[0]
        return st == 200 and bool((ch.get("message") or {}).get("tool_calls"))
    except Exception:
        return False


def ping_model(candidate):
    return candidate if ping_status(candidate) == 200 else None


def ping_key_group(group):
    """One key's candidates are pinged ONE AT A TIME. Parallel pings on a
    single key trip its own rate limit (trial keys allow ~20 req/min) and
    the 429s were being counted as dead models (probe 2026-12-04: a key that
    answers 11/11 one at a time lost most of its models in the parallel
    verify). A 429/503 gets one retry after a short pause."""
    # Candidates arrive strongest-first. Stop pinging a tier once a key has N working
    # models in it: Gemini lists ~90 models per key and an uncapped ladder had 1371
    # rungs (a 700-step fallback chain at 45s a step is not a ladder). Capping
    # BEFORE the ping (first N by seed order) was worse: it dropped Gemini from
    # 164 to 57 rungs because the first N were not all served on every key.
    # The cap is per (key, tier): a flat per-key cap filled with fast-tier
    # models would leave the light tier with no Gemini flash-lite rungs.
    cap = int(os.environ.get("HERMES_MAX_MODELS_PER_TIER_PER_KEY", "6"))
    ok = []
    per_tier = {}
    for cand in group:
        t = tier(cand[1])
        if per_tier.get(t, 0) >= cap:
            continue
        st = ping_status(cand)
        if st in (429, 503):
            time.sleep(3)
            st = ping_status(cand)
        if st == 200:
            ok.append(cand)
            per_tier[t] = per_tier.get(t, 0) + 1
            if t == "heavy" and (cand[0], cand[1]) not in TOOL_OK:
                TOOL_OK[(cand[0], cand[1])] = tool_ping(cand)
            elif t == "heavy" and not TOOL_OK[(cand[0], cand[1])]:
                TOOL_OK[(cand[0], cand[1])] = tool_ping(cand)  # retry on another key
    return ok


def verify_candidates(candidates):
    groups = {}
    for c in candidates:
        groups.setdefault(c[2], []).append(c)
    with ThreadPoolExecutor(max_workers=15) as ex:
        results = list(ex.map(ping_key_group, groups.values()))
    order = {id(c): i for i, c in enumerate(candidates)}
    flat = [c for grp in results for c in grp]
    flat.sort(key=lambda c: order.get(id(c), 0))
    return flat


def load_seed():
    try:
        here = os.path.dirname(os.path.abspath(__file__))
        with open(os.path.join(here, "verified_models.json")) as f:
            return json.load(f).get("verified", {})
    except Exception:
        return {}


def _registry_filter_valid(valid):
    """Drop withdrawn models from a list of (provider, model, env_key, key_value).

    The probe cache is up to 20 hours old, and a cache-hit boot never pings anything, so a
    model withdrawn since the last verify would otherwise be seated on every boot after it.
    Same rule as seeded(): the registry's dead list wins, and a failure here keeps the pool.
    """
    try:
        import model_registry as _R
        by_prov = {}
        for row in valid:
            by_prov.setdefault(row[0], []).append(row)
        kept = []
        for prov, rows in by_prov.items():
            allowed = set(_R.filter_listed(prov, [r[1] for r in rows]))
            for row in rows:
                if row[1] in allowed:
                    kept.append(row)
                else:
                    print("router: not seating %s on %s (withdrawn)" % (row[1], prov))
        return kept or list(valid)
    except Exception as _e:
        print("router: registry filter skipped (%r)" % (_e,))
        return list(valid)


def discover_all():
    seed = load_seed()
    candidates = []
    ignore_keys = ("TELEGRAM", "GITHUB", "AGENTMAIL", "VERCEL", "SUPABASE", "WORKER",
                   "NOTEBOOKLM", "FREE_LLM", "GH_TOKEN", "MY_CHAT_ID", "CLOUDFLARE_ACCOUNT")

    def seeded(provider, listed):
        # Withdrawn models never become candidates (config/model_registry.py). A provider
        # keeps listing a model for weeks after it stops answering - that is how
        # gemini-2.5-pro sat at the head of the chain - so the listing alone is not trusted.
        try:
            import model_registry as _R
            _before = list(listed)
            listed = _R.filter_listed(provider, _before)
            for _m in _before:
                if _m not in listed:
                    print("router: not seating %s on %s (withdrawn)" % (_m, provider))
        except Exception as _e:
            print("router: registry filter skipped (%r)" % (_e,))
        order = seed.get(provider, [])
        return [m for m in order if m in listed] + [m for m in listed if m not in order]

    for env_key, val in os.environ.items():
        if not val or any(x in env_key for x in ignore_keys):
            continue
        if "KEY" not in env_key and "TOKEN" not in env_key:
            continue

        if "GEMINI" in env_key or "GOOGLE" in env_key:
            _, data = fetch_json(f"https://generativelanguage.googleapis.com/v1beta/models?key={val}")
            if data and "models" in data:
                listed = [m["name"].replace("models/", "") for m in data["models"]
                          if "generateContent" in m.get("supportedGenerationMethods", [])]
                listed = [m for m in listed if not any(b in m for b in ["tts", "image", "audio", "embedding", "aqa", "banana"])]
                for m in seeded("gemini", listed):
                    candidates.append(("gemini", m, env_key, val))

        elif "GROQ" in env_key:
            _, data = fetch_json("https://api.groq.com/openai/v1/models", {"Authorization": f"Bearer {val}"})
            if data and "data" in data:
                listed = [m["id"] for m in data["data"]
                          if not any(x in m["id"] for x in ["whisper", "guard", "tts", "vision"])]
                for m in seeded("groq", listed):
                    candidates.append(("groq", m, env_key, val))

        elif "OPENROUTER" in env_key:
            continue  # Disabled due to exhausted credits (402)
            # _, data = ...
            if data and "data" in data:
                listed = [m["id"] for m in data["data"] if m["id"].endswith(":free")]
                for m in seeded("openrouter", listed):
                    candidates.append(("openrouter", m, env_key, val))

        elif "CEREBRAS" in env_key:
            _, data = fetch_json("https://api.cerebras.ai/v1/models", {"Authorization": f"Bearer {val}"})
            if data and "data" in data:
                for m in seeded("cerebras", [m["id"] for m in data["data"]]):
                    candidates.append(("cerebras", m, env_key, val))

        elif "COHERE" in env_key:
            _, data = fetch_json("https://api.cohere.com/v2/models", {"Authorization": f"Bearer {val}"})
            if data and "models" in data:
                listed = [m["name"] for m in data["models"] if "chat" in (m.get("endpoints") or [])]
                for m in seeded("cohere", listed):
                    candidates.append(("cohere", m, env_key, val))

        elif "MISTRAL" in env_key:
            _, data = fetch_json("https://api.mistral.ai/v1/models", {"Authorization": f"Bearer {val}"})
            if data and "data" in data:
                for m in seeded("mistral", [m["id"] for m in data["data"]]):
                    candidates.append(("mistral", m, env_key, val))

        elif "NVIDIA" in env_key or "NVAPI" in env_key:
            _, data = fetch_json("https://integrate.api.nvidia.com/v1/models", {"Authorization": f"Bearer {val}"})
            if data and "data" in data:
                listed = [m["id"] for m in data["data"]
                          if not any(x in m["id"] for x in ["guard", "embed", "safety", "video", "gliner", "starcoder", "ising", "calibration"])]
                for m in seeded("nvidia", listed):
                    candidates.append(("nvidia", m, env_key, val))

        elif "SAMBANOVA" in env_key:
            _, data = fetch_json("https://api.sambanova.ai/v1/models", {"Authorization": f"Bearer {val}"})
            if data and "data" in data:
                for m in seeded("sambanova", [m["id"] for m in data["data"]]):
                    candidates.append(("sambanova", m, env_key, val))

        elif "CLOUDFLARE" in env_key:
            # Per-key account pairing: CLOUDFLARE_AI_KEY_N uses
            # CLOUDFLARE_ACCOUNT_ID_N when present, else the default account.
            _suffix = env_key.rsplit("_", 1)[-1]
            cf_acct = (os.environ.get(f"CLOUDFLARE_ACCOUNT_ID_{_suffix}")
                       if _suffix.isdigit() else "") or CF_ACCOUNT
            if not cf_acct:
                continue
            CF_ACCT_BY_KEY[env_key] = cf_acct
            _, data = fetch_json(
                f"https://api.cloudflare.com/client/v4/accounts/{cf_acct}/ai/models/search",
                {"Authorization": f"Bearer {val}"})
            if data and "result" in data:
                listed = [m["name"] for m in data["result"]
                          if m.get("task", {}).get("name") == "Text Generation"]
                for m in seeded("cloudflare-ai", listed):
                    candidates.append(("cloudflare-ai", m, env_key, val))

    # Boot speed: reuse the last live-verified list when it is fresh
    # (<20h). Pinging every candidate costs ~2 minutes on every boot; a
    # cached list boots instantly and LiteLLM fallbacks + 45s timeouts
    # route around the few entries that died since. The daily scheduled
    # run (GITHUB_EVENT_NAME=schedule) always does a full re-verify, and
    # FORCE_MODEL_VERIFY=1 forces one manually. Key VALUES are never
    # cached - only (provider, model, env var name); values are resolved
    # from the environment at boot.
    cache_path = os.path.join("knowledge", "model_cache.json")
    # Scoped verify (owner via main 2026-12-15): a forced verify used to re-ping the whole
    # catalog - 349 models - to seat one provider, which is how a quota problem starts. A
    # forced verify now pings only the providers that answered today, a few ids each, and
    # keeps everything else the chain already trusts without pinging it. The daily scheduled
    # run is unchanged: it stays a full verify.
    _forced = os.environ.get("FORCE_MODEL_VERIFY") == "1"
    _scheduled = os.environ.get("GITHUB_EVENT_NAME") == "schedule"
    _scope_env = os.environ.get("VERIFY_SCOPE")
    if _scope_env is None and _forced:
        _scope_env = "cohere,nvidia,cloudflare-ai,groq"
    VERIFY_SCOPE = [p.strip() for p in (_scope_env or "").split(",") if p.strip()] if not _scheduled else []
    force_verify = bool(_forced or _scheduled or VERIFY_SCOPE)
    cached = None
    if not force_verify and os.path.exists(cache_path):
        try:
            with open(cache_path) as cf:
                cached = json.load(cf)
        except Exception:
            cached = None
    valid = []
    # Three layers (owner via main 2026-12-16): a fresh measurement first, the last measured
    # ladder second, the built-in order last. A boot must never wait on a network probe to
    # relearn what it already knew, so a ladder past its limit is used and labelled rather than
    # thrown away, and the refresh happens behind the session: start_routers.sh reads
    # /tmp/router-cache-state.txt and re-runs this script with FORCE_MODEL_VERIFY=1.
    CACHE_TTL = 20 * 3600
    _age = (time.time() - cached.get("ts", 0)) if cached else None
    _usable = bool(cached) and bool(cached.get("valid") or cached.get("tool_ok"))
    if _usable:
        for pm in cached.get("tool_ok", []):
            TOOL_OK[(pm[0], pm[1])] = True
        for provider, model, env_key in cached.get("valid", []):
            val = os.environ.get(env_key)
            if val:
                valid.append((provider, model, env_key, val))
        age_min = int(_age / 60)
        _before = len(valid)
        valid = _registry_filter_valid(valid)
        if len(valid) != _before:
            print(f"router: cache filtered {_before} -> {len(valid)} (withdrawn models dropped)")
        if _age < CACHE_TTL:
            print(f"model cache hit: reusing {len(valid)} verified models "
                  f"({age_min} min old), skipping live pings")
            _state = "fresh"
        else:
            print(f"model cache STALE ({age_min} min old): reusing {len(valid)} rungs as the "
                  f"last known good ladder, refresh runs in the background")
            _state = "stale %.1fh" % (_age / 3600)
    else:
        _state = "none"
    try:
        with open("/tmp/router-cache-state.txt", "w") as _sf:
            _sf.write(_state + "\n")
    except Exception:
        pass
    # Seat a provider that has a key but no cached rung (owner via main 2026-12-15). The
    # cache held 349 rungs while nvidia - which answered today - had none, so the chain
    # could not seat it no matter what order it used. This pings only the missing provider's
    # first few ids and adds them, then rewrites the cache so it happens once, not every boot.
    _pfx = {"cohere": "COHERE", "nvidia": "NVIDIA", "cloudflare-ai": "CLOUDFLARE", "groq": "GROQ"}
    try:
        _have = {c[0] for c in valid}
        _missing = [p for p, pre in _pfx.items()
                    if p not in _have and any(k.startswith(pre) and v for k, v in os.environ.items())]
        if _missing:
            _by = {}
            for _c in candidates:
                if _c[0] in _missing:
                    _by.setdefault(_c[0], []).append(_c)
            _ping = [c for p in _missing for c in _by.get(p, [])[:3]]
            _new = verify_candidates(_ping) if _ping else []
            print("router: seat %s - %d rung(s) pinged, %d answered"
                  % (",".join(_missing), len(_ping), len(_new)))
            if _new:
                valid = valid + _new
                try:
                    os.makedirs("knowledge", exist_ok=True)
                    with open(cache_path, "w") as cf:
                        json.dump({"ts": time.time(),
                                   "valid": [[c[0], c[1], c[2]] for c in valid],
                                   "tool_ok": [[p, m] for (p, m), ok in TOOL_OK.items() if ok]}, cf)
                except Exception:
                    pass
    except Exception as _e:
        print("router: seat check skipped (%r)" % (_e,))

    # verifier 2026-12-03: this was `if not cached or not valid` with `valid`
    # defined only inside the cache branch - a STALE cache raised NameError,
    # swallowed by `|| true` in hermes.yml, and the router never rebuilt.
    if not valid:
        if VERIFY_SCOPE:
            _by = {}
            for c in candidates:
                if c[0] in VERIFY_SCOPE:
                    _by.setdefault(c[0], []).append(c)
            _ping = [c for p in VERIFY_SCOPE for c in _by.get(p, [])[:3]]
            _rest = [c for c in candidates if c[0] not in VERIFY_SCOPE]
            print("router: scoped verify %s - %d rung(s) pinged, %d kept unpinged"
                  % (",".join(VERIFY_SCOPE), len(_ping), len(_rest)))
            valid = verify_candidates(_ping) + _rest
            try:
                _write_measured_order(_ping, valid)
            except Exception as _e:
                print("router: provider order not recorded (%r)" % (_e,))
        else:
            valid = verify_candidates(candidates)
            try:
                _write_measured_order(candidates, valid)
            except Exception as _e:
                print("router: provider order not recorded (%r)" % (_e,))
        os.makedirs("knowledge", exist_ok=True)
        with open(cache_path, "w") as cf:
            json.dump({"ts": time.time(),
                       "valid": [[p, m, k] for p, m, k, _ in valid],
                       "tool_ok": [[p, m] for (p, m), ok in TOOL_OK.items() if ok]}, cf)
        # Probe truth (owner override 2026-12-03 22:28): on every FULL verify
        # the seed file itself is rebuilt from what actually answered - per
        # key, the exact model list that returned a tiny real completion on
        # that key's quota. Official docs are secondary hints only; the probe
        # decides. Key NAMES only, never values.
        per_key = {}
        for provider, model, env_key, _ in valid:
            entry = per_key.setdefault(env_key, {"provider": provider,
                                                 "models": []})
            entry["models"].append(model)
        union = {}
        for provider, model, env_key, _ in valid:
            union.setdefault(provider, []).append((strength_rank(model), model))
        here = os.path.dirname(os.path.abspath(__file__))
        # Per-key refresh report: what each key discovered (listed), what answered
        # (working), what vanished or appeared since the previous full verify.
        old_pk = {}
        try:
            with open(os.path.join(here, "verified_models.json")) as of:
                old_pk = json.load(of).get("per_key", {})
        except Exception:
            pass
        listed_n, work_n, tool_n, added_n, gone_n = {}, {}, {}, {}, {}
        for c in candidates:
            listed_n[c[0]] = listed_n.get(c[0], 0) + 1
        for ek, ent in per_key.items():
            pv = ent["provider"]
            work_n[pv] = work_n.get(pv, 0) + len(ent["models"])
            old = set((old_pk.get(ek) or {}).get("models", []))
            new = set(ent["models"])
            added_n[pv] = added_n.get(pv, 0) + len(new - old)
            gone_n[pv] = gone_n.get(pv, 0) + len(old - new)
            ent["tool_calling"] = [m for m in ent["models"] if TOOL_OK.get((pv, m))]
            tool_n[pv] = tool_n.get(pv, 0) + len(ent["tool_calling"])
        for ek in old_pk:
            if ek not in per_key:
                pv = old_pk[ek].get("provider", "?")
                gone_n[pv] = gone_n.get(pv, 0) + len(old_pk[ek].get("models", []))
        refresh = {pv: {"listed": listed_n.get(pv, 0), "working": work_n.get(pv, 0),
                        "tool_calling": tool_n.get(pv, 0), "added": added_n.get(pv, 0),
                        "vanished": gone_n.get(pv, 0)}
                   for pv in sorted(set(listed_n) | set(work_n))}
        for pv, r in refresh.items():
            print(f"model refresh {pv}: listed {r['listed']} working {r['working']} "
                  f"tool-calling(heavy) {r['tool_calling']} +{r['added']} -{r['vanished']}")
        seed_doc = {
            "note": ("PROBE TRUTH - regenerated on every full verify "
                     "(FORCE_MODEL_VERIFY=1 or the daily scheduled run). "
                     "per_key: the exact models that answered a tiny "
                     "completion on that key. verified: per-provider union "
                     "ordered by the sourced strength ranks (hint layer). "
                     "Official docs are secondary hints (owner 22:28)."),
            "generated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "per_key": per_key,
            "refresh": refresh,
            "verified": {p: [m for _, m in sorted(v)]
                         for p, v in union.items()},
        }
        with open(os.path.join(here, "verified_models.json"), "w") as vf:
            json.dump(seed_doc, vf, ensure_ascii=False, indent=1)
        print(f"probe truth: {len(per_key)} keys, {len(valid)} working "
              "(provider, model, key) rungs -> verified_models.json")

    # De-duplicate + owner ordering rule (2026-12-03 22:26, his words):
    # WITHIN A TIER, ORDER BY MODEL STRENGTH ACROSS KEYS - the strongest
    # model is used through ALL of its keys one after another (each key has
    # its own quota), then the next-strongest through all its keys, down to
    # the weakest. Same model on N keys = N adjacent chain steps.
    # Strength ranks: the sourced classification (knowledge/model_evals.md,
    # published evidence first). Unlisted models rank by size (desc).
    # Distinct rungs only (owner via main 2026-12-15): the probe, cache and seat paths can
    # hand back the same provider+model+key more than once, and a chain that repeats a rung
    # retries a rate-limited key five times before moving on - a bug, not a safety margin.
    # Keep the first occurrence (the ordering below already decided it), drop the repeats.
    _seen_rung = set()
    _dedup = []
    for _c in valid:
        _k = (_c[0], _c[1], _c[2])
        if _k in _seen_rung:
            continue
        _seen_rung.add(_k)
        _dedup.append(_c)
    if len(_dedup) != len(valid):
        print("router: dedupe %d -> %d distinct rung(s)" % (len(valid), len(_dedup)))
        _boot_note("router: dedupe %d -> %d distinct rung(s)" % (len(valid), len(_dedup)))
    valid = _dedup

    by_pair = {}
    for c in valid:
        by_pair.setdefault((c[0], c[1]), []).append(c)
    tier_groups = {"light": [], "fast": [], "heavy": []}
    for (provider, model), group in by_pair.items():
        tier_groups[tier(model)].append(group)
    # Quota-aware ordering (owner via main 2026-12-14): a key the router sidelined - a daily
    # quota 429 is out until the reset, a per-minute one for a minute - moves to the tail of
    # the ordered list, so the head of every chain is a rung that can actually answer. Nothing
    # is dropped: the sidelined rungs stay in the ladder, just never at the front, and a key
    # returns to its natural place by itself once its sidelining expires.
    # This block used to reference `ordered` before it was assigned and then re-order a
    # variable the chain build below never read: every boot printed "quota ordering skipped
    # (UnboundLocalError ...)" and the reorder would have been a no-op anyway. It now works on
    # `valid` itself, and the chain build below applies it through model_registry.order_chain.
    _R = None
    _reg = None
    try:
        import model_registry as _R
        _reg = _R.load()
        _sidelined = [c for c in valid if _R.key_blocked(_reg, c[0], c[2])]
        if _sidelined:
            print("router: quota order - %d rung(s) on sidelined keys moved to the tail"
                  % len(_sidelined))
            for _c in _sidelined[:3]:
                _e = _R.key_blocked(_reg, _c[0], _c[2]) or {}
                print("router: sidelined %s/%s (%s until %s)" % (
                    _c[0], _c[2], _e.get("evidence", "?"),
                    time.strftime("%Y-%m-%dT%H:%MZ", time.gmtime(_e.get("until") or 0))))
        else:
            print("router: quota order - no sidelined keys, chain order unchanged")
    except Exception as _e:
        print("router: quota ordering skipped (%r)" % (_e,))
        _R = None
        _reg = None

    # Policy ids are verified even on a cache hit (owner via main 2026-12-18). The cache held
    # five rungs that did not include either light id the policy names, so a fresh cache meant
    # those ids were never tried, could never verify, and the light tier stayed empty forever -
    # a check that cannot succeed. One ping each, only for ids the cache does not already carry.
    # A 200 seats the id from measurement and it lands in the cache next write; anything else is
    # named in the light-tier line, so the policy stops implying depth we do not have.
    _policy_ids = []
    for _list in ("light_models", "vision_models"):
        for _spec in (_POLICY.get(_list) or []):
            if "/" in str(_spec) and str(_spec) not in _policy_ids:
                _policy_ids.append(str(_spec))
    _POLICY_UNVERIFIED = []
    for _spec in _policy_ids:
        _p, _m = _spec.split("/", 1)
        if any(c[0] == _p and c[1] == _m for c in valid):
            continue
        _prefixes = {"gemini": ("GEMINI", "GOOGLE"), "groq": ("GROQ",), "cohere": ("COHERE",),
                     "nvidia": ("NVIDIA", "NVAPI"), "cloudflare-ai": ("CLOUDFLARE",),
                     "mistral": ("MISTRAL",), "cerebras": ("CEREBRAS",),
                     "sambanova": ("SAMBANOVA",)}
        _key = None
        for _env, _val in os.environ.items():
            if not _val or "KEY" not in _env:
                continue
            if any(x in _env for x in ("FREE_LLM", "GH_TOKEN", "MY_CHAT_ID")):
                continue
            if any(_env.startswith(pf) for pf in _prefixes.get(_p, ())):
                _key = (_env, _val)
                break
        if not _key:
            _POLICY_UNVERIFIED.append("%s (no key in this run)" % _spec)
            print("router: policy id %s has no key in this run, not pinging it" % _spec)
            continue
        try:
            _st = ping_status((_p, _m, _key[0], _key[1]))
        except Exception as _e:
            _st = 0
            print("router: policy id %s ping raised %r" % (_spec, _e))
        if _st == 200:
            valid.append((_p, _m, _key[0], _key[1]))
            print("router: policy id %s verified on this boot (it was absent from the cache)" % _spec)
        else:
            _POLICY_UNVERIFIED.append("%s (status=%s)" % (_spec, _st))
            print("router: policy id %s did NOT answer on our keys this boot (status=%s)" % (_spec, _st))

    chains = {}
    # Provider priority (owner via main 2026-12-15): the chain used to lead with the rungs
    # that 429 - groq and gemini - and put the three that answer at the back, so his next
    # message walked into a rate limit before it reached a working model. Order now leads
    # with the measured answerers, keeps model strength as the tie-break inside each
    # provider, and demotes gemini to last resort. Ids are still probe-verified only: this
    # reorders `valid`, it does not add a rung.
    for t, groups in tier_groups.items():
        if t == "heavy":
            # tool-calling-capable first (measured), then provider priority, then strength
            groups.sort(key=lambda g: (0 if TOOL_OK.get((g[0][0], g[0][1])) else 1,
                                       provider_rank(g[0][0]), strength_rank(g[0][1])))
        else:
            groups.sort(key=lambda g: (provider_rank(g[0][0]), strength_rank(g[0][1])))
        chains[t] = (_R.order_chain(groups, _reg) if _reg is not None
                     else [c for g in groups for c in g])
    # One model per provider (owner via main 2026-12-15, declared in router_policy.yaml):
    # the order is only meaningful if each provider contributes one model to a chain, so a
    # rate-limited model moves the chain to the NEXT provider instead of to that provider's
    # next model. Keys of the kept model all stay - each key is its own quota.
    # Explicit light tier (owner via main 2026-12-17): tier() seated nothing, so the "cheapest"
    # alias was served by the heavy chain. The policy names the models allowed to serve light, and
    # they are seated only if this boot probe-verified them. Nothing is invented here: an
    # unverified entry is reported and left out rather than seated to make the line look better.
    if not chains.get("light"):
        _want = _POLICY.get("light_models") or []
        _seated = []
        for _spec in _want:
            if "/" not in str(_spec):
                continue
            _p, _m = str(_spec).split("/", 1)
            _keys = [c for c in valid if c[0] == _p and c[1] == _m]
            if _keys:
                chains["light"].extend(_keys)
                _seated.append(str(_spec))
        # Both the console and the vault-side boot log (owner via main 2026-12-17): the console
        # line lives only in the run log, and the run log's own viewer renders lazily, so the
        # number could not be read back when it mattered. boot.log syncs to the vault.
        if not chains["light"] and valid:
            # Ladder fallback (owner via main 2026-12-18): an empty light tier does not fail, it
            # hands the turn to light-fallback, and that route was measured at 79.5 s three times
            # in one night - the first hop of every light turn was the slowest thing we have. So
            # when no policy id verified, seat the lightest verified rung instead of leaving the
            # tier empty, and say so: the line must not read as the policy being satisfied.
            _pool = [c for c in valid if tier(c[1]) == "light"] or list(valid)
            _pool.sort(key=lambda c: (0 if tier(c[1]) == "light" else 1,
                                      size_b(c[1]) if size_b(c[1]) is not None else 10 ** 6,
                                      provider_rank(c[0])))
            chains["light"] = [_pool[0]]
            _msg = ("router: light tier seated from the ladder because the policy ids did not "
                    "verify (%d rung(s)): %s/%s%s"
                    % (len(chains["light"]), _pool[0][0], _pool[0][1],
                       ("; unverified policy ids: " + ", ".join(_POLICY_UNVERIFIED))
                       if _POLICY_UNVERIFIED else ""))
        elif _seated:
            _msg = ("router: light tier seated from policy light_models=%s (%d rung(s))"
                    % (",".join(_seated), len(chains["light"])))
        else:
            _msg = ("router: light tier empty - policy light_models=%s, none verified this boot"
                    % (",".join(str(x) for x in _want) or "unset"))
        print(_msg)
        _boot_note(_msg)
        _timings_note(_msg)

    _per_provider = int(_POLICY.get("models_per_provider") or 1)
    if _per_provider > 0:
        for _t in list(chains):
            chains[_t] = _keep_first_models(chains[_t], _per_provider)
    print("router: policy order=%s models_per_provider=%d (%s)" % (
        ">".join(PROVIDER_ORDER), _per_provider, _POLICY_NOTE))
    print("router: chains after policy light=%d fast=%d heavy=%d rung(s)" % (
        len(chains["light"]), len(chains["fast"]), len(chains["heavy"])))
    _boot_note("router: policy order=%s models_per_provider=%d chains light=%d fast=%d heavy=%d" % (
        ">".join(PROVIDER_ORDER), _per_provider,
        len(chains["light"]), len(chains["fast"]), len(chains["heavy"])))
    ordered = [c for g in by_pair.values() for c in g]
    if _reg is not None:
        ordered = _R.order_chain([[c] for c in ordered], _reg)

    lines = ["model_list:"]
    # Canonical ordering (owner 55270380): every division links into ONE
    # authoritative escalation ladder. Task classes enter at their rung;
    # every rung walks upward through the tiers to the Free-LLM net.
    report = [f"# Live-verified working models ({len(valid)})",
              "",
              "## Canonical escalation ladder (owner 55270380)",
              "One authoritative order; task classes enter at their rung and every",
              "rung walks upward, across keys then providers, to the Free-LLM net.",
              "",
              "Entry points by task class:",
              "- user Q&A / everyday chat -> `fast-model` (fast chain first)",
              "- cheap side tasks (classify/approve/title/monitor) -> `light-model`",
              "- vision tasks -> `vision-model` (vision-capable rungs only)",
              "- coding / complex reasoning -> `heavy-model` (heavy RESERVED)",
              "",
              "Ladder: light chain -> fast chain -> heavy chain -> Free-LLM net.",
              "Each alias walks its own tier first, then links into the rest of",
              "the ladder (fast-model: fast->light->heavy; heavy-model: heavy->fast->light).",
              ""]
    steps = {}
    step_of = {}
    # Named _cap_counts, not _cap: the chain-shortening loop below iterates `for _cap in
    # (2, 3, 4, 6, 99)`, which left _cap holding an int and made this block raise
    # TypeError at the published-count line - so build_router died before writing
    # /tmp/dynamic_router.yaml and the proxy never started (boot of 2026-12-17T23:15Z).
    _cap_counts = {"rungs": [], "fallbacks": [], "aliases": []}
    for t in ["light", "fast", "heavy"]:
        names = []
        for idx, (provider, model, env_key, _) in enumerate(chains[t], 1):
            sname = f"{t}-{idx}"
            step_of[(provider, model, env_key)] = sname
            names.append(sname)
            entry = [
                f"  - model_name: {sname}",
                f"    litellm_params:",
                f"      model: {LITELLM_PREFIX[provider]}{model}",
                f"      api_key: os.environ/{env_key}",
                # Per-tier per-attempt cap (owner via main 2026-12-17). Measured: one light-fallback
                # attempt took 79.5 s to produce its first token with request_timeout and
                # stream_timeout both set to 45, so one global number was both too generous for a
                # light turn and unenforced. A light or fast turn has no business waiting this
                # long; a heavy model doing real work may. Numbers come from the measurements, not
                # from taste: light/fast 30 s, heavy 45 s, env-overridable.
                f"      timeout: %s" % _tier_timeout(t),
            ]
            _cap_counts["rungs"].append(sname)
            if provider == "cloudflare-ai":
                entry.append(f"      api_base: https://api.cloudflare.com/client/v4/accounts/{CF_ACCT_BY_KEY.get(env_key, CF_ACCOUNT)}/ai/v1")
            if provider == "nvidia":
                # nvidia_nim rejects a parameter the gateway always sends and answers
                # UnsupportedParamsError, so that rung failed on every turn it was tried
                # (2026-12-15: "FAIL group=fast-11 provider=nvidia_nim ... UnsupportedParamsError").
                # drop_params makes LiteLLM strip what the provider will not take instead of
                # failing the rung. Scoped to nvidia only; other providers keep the params.
                entry.append("      drop_params: true")
            lines.extend(entry)
            vis = " [vision]" if is_vision(model) else ""
            report.append(f"- **{sname}**: `{provider}/{model}` ({env_key}){vis}")
        # last-resort: Free-LLM router answers with any free model currently up
        #
        # The tier fallback carries the same cap as its own tier (owner via main 2026-12-18).
        # The auditor's reading of the 85.0 s attempt: the gateway calls the ALIAS first, so the
        # numbered rung's timeout never applied to the first attempt, and the line that recorded
        # it was group=light-fallback - a rung emitted with no timeout at all, inheriting the
        # router-level 45, which is above the 30 anyway. A fallback rung is built inside the
        # per-tier loop, so its tier is known here and it takes the same number rather than a
        # new one.
        fb = f"{t}-fallback"
        lines.extend([
            f"  - model_name: {fb}",
            f"    litellm_params:",
            f"      model: openai/auto",
            f"      api_base: http://127.0.0.1:{FREE_LLM_PORT}/v1",
            f"      api_key: os.environ/FREE_LLM_API_KEY",
            f"      timeout: %s" % _tier_timeout(t),
        ])
        _cap_counts["fallbacks"].append(fb)
        names.append(fb)
        steps[t] = names

    # Aliases = the three tier divisions (owner 55234012), each BACKED by
    # its own chain's first model, then chained across tiers:
    #   light-model = light chain first  -> cheap side tasks (auxiliary.*)
    #   fast-model  = fast chain first   -> everyday chat (strongest
    #                 conversational free first; owner feedback Dec 2026:
    #                 lightest-first answers felt generic), then light, heavy
    #   heavy-model = heavy chain first  -> heavy tasks, then fast, light
    # NOTE: fast-model was mistakenly backed by the LIGHT chain's first
    # model (a ~4B) until Dec 3 - the "light tier feels weak" finding was
    # partly this, not just the models.
    # Chat-alias composition (owner via main 2026-12-04): the leak the owner
    # saw (CJK, Cyrillic, Norwegian fragments inside Arabic replies) comes from
    # specific families in the fast tier, so the CHAT alias - and only the chat
    # alias - drops the families the A/B measured as leaking, and puts the
    # Arabic-built Aya models first. build-model and the light tier are
    # untouched: long structured English output is their job.
    # Gated on measurement: HERMES_CHAT_EXCLUDE is filled from the A/B result,
    # never from a model's country of origin.
    def _chat_excluded(model_id):
        return any(f and f in model_id.lower() for f in CHAT_EXCLUDE)

    def _chat_priority(cand):
        model_id = cand[1].lower()
        if "aya" in model_id:            # Cohere Aya: built for Arabic
            return 0
        return 1

    chat_fast = [c for c in chains["fast"] if not _chat_excluded(c[1])]
    chat_fast.sort(key=_chat_priority)
    chat_fast_names = [step_of[c[:3]] for c in chat_fast if c[:3] in step_of]
    if not chat_fast_names:              # never leave chat without a route
        chat_fast_names = list(steps["fast"])

    light_model_chain = steps["light"] + steps["fast"] + steps["heavy"]
    fast_model_chain = chat_fast_names + steps["light"] + steps["heavy"]
    heavy_model_chain = steps["heavy"] + steps["fast"] + steps["light"]

    # Provider headroom (owner via main 2026-12-12): one provider's quota
    # failing must not stall a reply, so each alias chain starts on two
    # different providers and no single provider owns more than two of the
    # first ten slots. Order inside the same tier is preserved otherwise.
    def _diversify(chain, inv):
        def prov(n):
            return inv[n][0] if n in inv else n
        out, seen = [], set()
        for n in chain:
            p = prov(n)
            if p not in seen:
                seen.add(p)
                out.append(n)
        for n in chain:
            if n not in out:
                out.append(n)
        capped, cnt = [], {}
        for cap in (2, 3, 4, 6, 99):
            for n in out:
                if len(capped) >= 10:
                    break
                if n in capped:
                    continue
                p = prov(n)
                if cnt.get(p, 0) >= cap:
                    continue
                capped.append(n)
                cnt[p] = cnt.get(p, 0) + 1
        for n in out:
            if len(capped) >= 10:
                break
            if n not in capped:
                capped.append(n)
        return capped

    try:
        _inv0 = {v: k for k, v in step_of.items()}
        light_model_chain = _diversify(light_model_chain, _inv0)
        fast_model_chain = _diversify(fast_model_chain, _inv0)
        heavy_model_chain = _diversify(heavy_model_chain, _inv0)
        for _nm, _ch in (("light", light_model_chain), ("fast", fast_model_chain),
                         ("heavy", heavy_model_chain)):
            print("router alias %s-model head: %s" % (
                _nm, " ".join("%d:%s" % (i, (_inv0[n][0] if n in _inv0 else n))
                              for i, n in enumerate(_ch[:4], 1))))
    except Exception as _e:
        print(f"alias diversify skipped ({_e!r})")

    # Capability alias (owner 55260905): vision-model = vision-capable models
    # only, fast chain first (vision tasks deserve capable models), then
    # light, then heavy. If nothing vision-capable verified today, back it
    # with the fast chain so the route still answers (and aux falls back to
    # the main agent on failure).
    vision_valid = [c for c in valid if is_vision(c[1])]
    # Explicit vision candidates from the policy (owner via main 2026-12-18). The capability
    # heuristic left the vision ladder with two rungs, and one of them answered 200 with no
    # content, so an image returned 502 with nowhere to walk. These entries are seated only when
    # this boot probe-verified them, exactly like light_models: nothing is invented, an entry that
    # does not verify is named and left out, and the boot says which happened. The provider id is
    # the one the verified map uses (gemini, groq, cohere, nvidia, cloudflare-ai), never a display
    # name: "google-ai-studio/..." matches no rung, which is why the light tier seated nothing
    # from its gemini entry.
    _vwant = [str(x) for x in (_POLICY.get("vision_models") or [])]
    _vseated = []
    _vmissing = []
    if _vwant:
        for _spec in _vwant:
            if "/" not in _spec:
                continue
            _p, _m = _spec.split("/", 1)
            _keys = [c for c in valid if c[0] == _p and c[1] == _m]
            if not _keys:
                _vmissing.append(_spec)
                continue
            if any((c[0], c[1]) == (_p, _m) for c in vision_valid):
                continue
            vision_valid.extend(_keys)
            _vseated.append(_spec)
        _vmsg = ("router: vision seated from policy vision_models=%s (%d rung(s))%s"
                 % (",".join(_vseated) or "none", len(_vseated),
                    "" if not _vmissing else "; not verified this boot: %s" % ",".join(_vmissing)))
        print(_vmsg)
        _boot_note(_vmsg)
        _timings_note(_vmsg)
    vision_chains = {"light": [], "fast": [], "heavy": []}
    for c in vision_valid:
        vision_chains[tier(c[1])].append(c)
    if _per_provider > 0:
        for _t in list(vision_chains):
            vision_chains[_t] = _keep_first_models(vision_chains[_t], _per_provider)
    vision_names = []
    for t in ["fast", "light", "heavy"]:
        for idx, (provider, model, env_key, _) in enumerate(vision_chains[t], 1):
            vname = f"vision-{t}-{idx}"
            vision_names.append(vname)
            entry = [
                f"  - model_name: {vname}",
                f"    litellm_params:",
                f"      model: {LITELLM_PREFIX[provider]}{model}",
                f"      api_key: os.environ/{env_key}",
            ]
            if provider == "cloudflare-ai":
                entry.append(f"      api_base: https://api.cloudflare.com/client/v4/accounts/{CF_ACCT_BY_KEY.get(env_key, CF_ACCOUNT)}/ai/v1")
            if provider == "nvidia":
                entry.append("      drop_params: true")
            lines.extend(entry)
    # Documented vision exclusions (owner via main 2026-12-17): a rung that answered 200 with no
    # content is kept out of the vision chains until a later probe shows it answering. The entry
    # and its timestamped evidence live in router_policy.yaml, not in someone's memory.
    _vex = [str(x) for x in (_POLICY.get("vision_exclude") or [])]
    if _vex:
        _dropped = []
        for _t in list(vision_chains):
            _keep = []
            for _c in vision_chains[_t]:
                _spec = "%s/%s" % (_c[0], _c[1])
                if any(_spec == v or _c[1] == v.split("/", 1)[-1] for v in _vex):
                    _dropped.append(_spec)
                    continue
                _keep.append(_c)
            vision_chains[_t] = _keep
        _msg = ("router: vision excluded %s (policy vision_exclude, %d rung(s) dropped)"
                % (",".join(sorted(set(_dropped))) or "none seated", len(_dropped)))
        print(_msg)
        _boot_note(_msg)
        _timings_note(_msg)

    if vision_names:
        vision_names.append("fast-fallback")
    else:
        vision_names = list(fast_model_chain)

    # The gateway asks the router for the alias names "fast-model" and
    # "heavy-model" (see config/config.yaml). LiteLLM's fallback map only
    # engages for deployments that exist in model_list, so publish each
    # alias as a real deployment (the first verified model of its chain);
    # the fallback map then walks the numbered chain on failure.
    # Build/content alias (owner via main 2026-12-03 22:15): Gemini BY NAME.
    # Under pure size rules no Gemini tiers heavy (every free Gemini chat
    # model is flash-class), but the owner's direction is that building and
    # content run on Gemini quality - so the build chain is headed by the
    # first live-verified Gemini (seed priority order), walks the rest of
    # today's verified Geminis, then the heavy chain, then the ladder.
    gemini_valid = [c for c in ordered if c[0] == "gemini"]
    if _reg is not None and gemini_valid:
        # A head is only worth having if the key behind it can answer. While at least one
        # Gemini key is usable the owner's Gemini-first rule stands; when every Gemini key is
        # sidelined the chain starts on the heavy tier instead of burning a dead first hop.
        _gemini_usable = [c for c in gemini_valid if not _R.key_blocked(_reg, c[0], c[2])]
        if not _gemini_usable:
            print("router: build chain - every Gemini key is sidelined, starting on the heavy tier")
        gemini_valid = _gemini_usable
    gemini_step_names = [step_of[c[:3]] for c in gemini_valid if c[:3] in step_of]
    build_chain = gemini_step_names + steps["heavy"] + steps["fast"] + steps["light"]
    # Fallback-chain bound (owner via main 2026-12-06): the first API steps (Gemini keys
    # first, then other free keys), then the Free-LLM router, then the local last-resort
    # (google.com/ai once, else a plain-Arabic line). The primary stays build-model.
    # Provider diversity (owner via main 2026-12-06): ten Gemini keys are one provider with ten
    # chances, not a fallback chain. Keep the first 4 Gemini steps, then the best step of each
    # other provider that passed the probe, then the rest; the cut below keeps 10. On any error
    # the old order is used unchanged.
    _old_chain = list(build_chain)
    _inv = {}
    try:
        _inv = {v: k for k, v in step_of.items()}
        _div, _seen = [], set()
        for _n in steps["heavy"] + steps["fast"] + steps["light"]:
            _p = _inv.get(_n, ("",))[0]
            if _p and _p != "gemini" and _p not in _seen:
                _seen.add(_p)
                _div.append(_n)
        _merged = []
        for _n in gemini_step_names[:4] + _div + build_chain:
            if _n not in _merged:
                _merged.append(_n)
        build_chain = _merged
    except Exception as _e:
        build_chain = _old_chain
        print(f"chain diversify skipped ({_e!r})")
    # Provider cap (owner via main 2026-12-08): eight of the twelve slots sat on
    # one provider, so that provider cooling down left almost nothing to answer
    # on. Keep the order but never let one provider own more than CAP slots
    # until the other providers run out, raising CAP only to keep the chain
    # full. The four leading Gemini steps the owner asked for stay in place.
    try:
        def _prov(n):
            return _inv[n][0] if n in _inv else n
        _capped = []
        for _cap in (2, 3, 4, 6, 99):
            _cnt = {}
            for _n in _capped:
                _cnt[_prov(_n)] = _cnt.get(_prov(_n), 0) + 1
            for _n in build_chain:
                if len(_capped) >= 10:
                    break
                if _n in _capped:
                    continue
                if _cnt.get(_prov(_n), 0) >= _cap:
                    continue
                _capped.append(_n)
                _cnt[_prov(_n)] = _cnt.get(_prov(_n), 0) + 1
        if len(_capped) < 10:
            for _n in build_chain:
                if len(_capped) >= 10:
                    break
                if _n not in _capped:
                    _capped.append(_n)
        build_chain = _capped
        _pc = {}
        for _n in build_chain:
            _pc[_prov(_n)] = _pc.get(_prov(_n), 0) + 1
        print("router chain providers: " + " ".join(
            "%s=%d" % kv for kv in sorted(_pc.items())) +
            " (max %d on one provider)" % max(_pc.values() or [0]))
    except Exception as _e:
        print(f"provider cap skipped ({_e!r})")
    build_chain = build_chain[:10] + ["fast-fallback", "last-resort"]
    try:
        print("router chain (build-model): " + " ".join(
            "%d:%s=%s/%s" % (i, n, _inv[n][0], _inv[n][2]) if n in _inv else "%d:%s" % (i, n)
            for i, n in enumerate(build_chain, 1)))
    except Exception as _e:
        print(f"router chain line skipped ({_e!r})")
    alias_src = {
        "light-model": (chains["light"] or chains["fast"] or chains["heavy"]),
        "fast-model": (chains["fast"] or chains["light"] or chains["heavy"]),
        "heavy-model": (chains["heavy"] or chains["fast"] or chains["light"]),
        "build-model": (gemini_valid or chains["heavy"] or chains["fast"]
                        or chains["light"]),
        "vision-model": (vision_chains["fast"] or vision_chains["light"]
                         or vision_chains["heavy"] or chains["fast"]
                         or chains["light"] or chains["heavy"]),
    }
    for alias, src in alias_src.items():
        if not src:
            continue
        provider, model, env_key, _ = src[0]
        entry = [
            f"  - model_name: {alias}",
            f"    litellm_params:",
            f"      model: {LITELLM_PREFIX[provider]}{model}",
            f"      api_key: os.environ/{env_key}",
        ]
        if provider == "cloudflare-ai":
            entry.append(f"      api_base: https://api.cloudflare.com/client/v4/accounts/{CF_ACCT_BY_KEY.get(env_key, CF_ACCOUNT)}/ai/v1")
        if provider == "nvidia":
            # The aliases needed the same treatment as the rungs (owner via main 2026-12-17).
            # build-model resolved to an nvidia model, so every build-model call answered
            # "FAIL group=build-model provider=nvidia status=400 err=UnsupportedParamsError" and
            # only then walked the fallback map to heavy-1, which has drop_params and served.
            # That is one guaranteed failed attempt and one wasted request per call, measured at
            # 20:07:34Z and 20:07:43Z in the same job log. The parameter the provider refuses is
            # reasoning_effort, which the gateway always sends; LiteLLM can only strip it when
            # drop_params is set on the deployment that receives it.
            entry.append("      drop_params: true")
        # The alias carries the cap too (owner via main 2026-12-18), for the same reason the
        # fallback rung does: the gateway's first call is to the alias, so a timeout that only
        # sits on the numbered rungs is a cap the first attempt never sees. The tier is the
        # alias's own where its name states it, and otherwise the tier of the model the alias
        # actually resolves to - derived from the same function that classifies every rung, not
        # a number typed here.
        _alias_tier = {"light-model": "light", "fast-model": "fast",
                       "heavy-model": "heavy"}.get(alias) or tier(model)
        entry.append("      timeout: %s" % _tier_timeout(_alias_tier))
        _cap_counts["aliases"].append(alias)
        lines.extend(entry)

    # Where the cap actually sits, as a number a later reader can check (owner via main
    # 2026-12-18). Before this line the only way to answer "did the alias get the cap?" was to
    # read a yaml inside the container that never reaches the vault, and the answer was no for
    # every alias and every tier fallback - which is why an attempt recorded as group=light-fallback
    # ran to 85.0 s against a 30 s cap. Counts, not a promise.
    _cap_msg = ("router: per-attempt timeout applied to %d tier rung(s), %d tier fallback(s), "
                "%d alias(es) (light=%ss fast=%ss heavy=%ss, last-resort uncapped)"
                % (len(_cap_counts["rungs"]), len(_cap_counts["fallbacks"]),
                   len(_cap_counts["aliases"]),
                   _tier_timeout("light"), _tier_timeout("fast"), _tier_timeout("heavy")))
    print(_cap_msg)
    _boot_note(_cap_msg)
    _timings_note(_cap_msg)

    # Last-resort deployment + per-attempt fallback log (owner via main 2026-12-06).
    # The callback line is added only if its file really was copied next to the yaml, so a
    # missing file can never stop the router from booting.
    # Pin the router version (owner via main 2026-12-06): this runs before hermes.yml does
    # `pip install litellm[proxy]`, so a constraint file keeps a boot from upgrading it.
    # 1.112.2 is the version the scratch tests ran on.
    try:
        os.makedirs(os.path.expanduser("~/.config/pip"), exist_ok=True)
        open("/tmp/pip-constraints.txt", "w").write("litellm==1.112.2\n")
        open(os.path.expanduser("~/.config/pip/pip.conf"), "w").write("[global]\nconstraint = /tmp/pip-constraints.txt\n")
    except Exception as _e:
        print(f"litellm pin not written ({_e!r})")
    _cb = []
    try:
        import shutil as _sh, subprocess as _sp, sys as _sys
        _here = os.path.dirname(os.path.abspath(__file__))
        _m = {sn: {"provider": k[0], "model": k[1], "env_key": k[2]} for k, sn in step_of.items()}
        for _a, _src in alias_src.items():
            if _src:
                _m[_a] = {"provider": _src[0][0], "model": _src[0][1], "env_key": _src[0][2]}
        _m["last-resort"] = {"provider": "web-google-ai", "model": "google.com/ai", "env_key": "none"}
        json.dump(_m, open("/tmp/router_steps.json", "w"))
        _sh.copy(os.path.join(_here, "router_hooks.py"), "/tmp/router_hooks.py")
        _cb = [1]
    except Exception as _e:
        print(f"router hooks: not installed ({_e!r})")
    lines.extend([
        "  - model_name: last-resort",
        "    litellm_params:",
        "      model: openai/auto",
        "      api_base: http://127.0.0.1:4002/v1",
        "      api_key: x",
    ])
    try:
        _sp.Popen(["bash", "-c", "pip install -q patchright >/tmp/lr-pip.log 2>&1; exec python3 " + os.path.join(_here, "last_resort.py")],
                  stdout=open("/tmp/last-resort.log", "w"), stderr=_sp.STDOUT, start_new_session=True)
    except Exception as _e:
        print(f"last-resort server not started ({_e!r})")
    # Per-rung fallbacks (2026-12-12). Every numbered rung is selectable by name,
    # but only the five aliases had a fallback entry, so a 429 on a rung like
    # light-20 stalled the turn instead of failing over: the log line read
    # "no fallback model group was found for it". Each rung now walks the rest of
    # its own ladder, then last-resort, which is what the alias entries do too.
    extra_fb = []
    for _t in ("light", "fast", "heavy"):
        _chain = list(steps.get(_t) or [])
        for _i, _name in enumerate(_chain):
            _rest = _chain[_i + 1:] + ["last-resort"]
            if _rest:
                extra_fb.append('    - {%s: %s}' % (json.dumps(_name), json.dumps(_rest)))
    for _t in ("fast", "light", "heavy"):
        _vchain = ["vision-%s-%d" % (_t, _j) for _j in range(1, len(vision_chains[_t]) + 1)]
        if _vchain:
            _vchain.append("fast-fallback")
        for _i, _name in enumerate(_vchain):
            _rest = _vchain[_i + 1:] + ["last-resort"]
            if _rest:
                extra_fb.append('    - {%s: %s}' % (json.dumps(_name), json.dumps(_rest)))

    lines.extend([
        "",
        "router_settings:",
        "  fallbacks:",
        f"    - {{\"light-model\": {json.dumps(light_model_chain)}}}",
        f"    - {{\"fast-model\": {json.dumps(fast_model_chain)}}}",
        f"    - {{\"heavy-model\": {json.dumps(heavy_model_chain)}}}",
        f"    - {{\"build-model\": {json.dumps(build_chain)}}}",
        f"    - {{\"vision-model\": {json.dumps(vision_names)}}}",
        *extra_fb,
        # Two internal retries: one stall should cost one retry, not the whole turn.
        "  num_retries: %s" % os.environ.get("ROUTER_NUM_RETRIES", "2"),
        # Owner via main 2026-12-08: a cooling provider must drop out of the chain
        # for a short window, never bench the bot for an hour. 3600s with
        # allowed_fails 0 meant one 429 took every step out for the full hour and
        # the gateway could only answer "No deployments available for selected
        # model" (run 85, 08:35-08:37Z). Window and failure budget stay
        # env-overridable so the self-test can prove the expiry; production
        # defaults are 120s and 2.
        "  allowed_fails: %s" % os.environ.get("ROUTER_ALLOWED_FAILS", "2"),
        "  cooldown_time: %s" % os.environ.get("ROUTER_COOLDOWN_SECS", "120"),
        "  max_fallbacks: 12",
        "  allowed_fails_policy:",
        # A 429 is not a flaky failure, it is a quota answer: the next attempt against the same
        # deployment will be refused the same way and still costs the wait. One is enough to cool
        # it (owner via main 2026-12-17: QA measured a four-character turn at 132.4s with
        # "FAIL status=429 RouterRateLimitError, then SERVED after 2 failed attempts"). The
        # window is the same cooldown_time above and it expires on its own, so a recovered key
        # comes back without anyone clearing anything.
        "    RateLimitErrorAllowedFails: %s" % os.environ.get("ROUTER_ALLOWED_FAILS_429", "1"),
        # Free providers often hang instead of failing; cap each attempt so
        # the fallback chain reaches a healthy model in seconds instead of
        # stalling on LiteLLM's 600s default (the cause of silent replies).
        # A stall on a provider READ is not covered by the request timeout alone: the
        # connection opens, the stream starts, and then nothing arrives. QA measured the
        # shape on 2026-12-17 (16:39Z run: four tool-heavy scenarios "timeout after 240s"
        # while plain-prompt answered in 18.4s, errors.log carrying httpcore.ReadTimeout
        # and httpx.ReadTimeout). stream_timeout caps the streaming read, and the retries
        # let the proxy walk to the next rung itself instead of handing the stall back.
        # Router-level wall for one attempt. The per-attempt numbers that decide what he feels are
        # the client's: providers.free-router.request_timeout_seconds = 30 and
        # agent.api_max_retries = 2 with agent.auto_recovery_cycles = 0 (gateway_config.sh).
        # worst case = our budget 2 x 30 = 60s, plus the core's ungated primary-transport rebuild,
        # which can add one more 30s (NousResearch/hermes-agent#150580), so the ceiling is about
        # 90s and not 60; the router ladder is the first line, the core retry is the second.
        # Change one of those numbers and this line is wrong - change it too.
        "  timeout: %s" % os.environ.get("ROUTER_TIMEOUT", "45"),
        # Kill switch: ROUTER_STREAM_TIMEOUT=0 omits the key entirely, so a proxy that does not
        # accept it can be brought back with an env change instead of a code push.
        *(["  stream_timeout: %s" % os.environ.get("ROUTER_STREAM_TIMEOUT", "45")]
          if os.environ.get("ROUTER_STREAM_TIMEOUT", "45") not in ("", "0") else []),
        "",
        "litellm_settings:",
        "  request_timeout: %s" % os.environ.get("ROUTER_TIMEOUT", "45"),
        *([ "  callbacks: router_hooks.proxy_handler_instance" ] if _cb else []),
    ])

    with open("/tmp/dynamic_router.yaml", "w") as f:
        f.write("\n".join(lines))

    # What the proxy will actually advertise (owner via main 2026-12-15): the chat /model
    # menu counts model entries per provider, and that number has been quoted to the owner
    # as if it meant working models. Count what this file publishes, by kind, so the answer
    # can be measured instead of inferred.
    _pub = [ln.split("model_name:", 1)[1].strip() for ln in lines if "model_name:" in ln]
    _pub_rung = [n for n in _pub if __import__("re").match(r"^(light|fast|heavy)-\d+$", n)]
    _pub_vis = [n for n in _pub if n.startswith("vision-")]
    _pub_alias = [n for n in _pub if n in ("light-model", "fast-model", "heavy-model",
                                           "build-model", "vision-model", "fast-fallback")]
    _pub_other = [n for n in _pub if n not in _pub_rung and n not in _pub_vis
                  and n not in _pub_alias]
    _published = ("router: published %d model entr(ies) - tier rungs %d, vision rungs %d, aliases %d"
                  % (len(_pub), len(_pub_rung), len(_pub_vis), len(_pub_alias)))
    _boot_note(_published)
    _timings_note(_published)
    print("router: published %d model entr(ies) - tier rungs %d, vision rungs %d, "
          "aliases %d, other %d (%s)" % (len(_pub), len(_pub_rung), len(_pub_vis),
                                         len(_pub_alias), len(_pub_other),
                                         ",".join(_pub_other[:6])))
    _boot_note("router: published %d model entries - tier rungs %d vision rungs %d aliases %d other %d"
               % (len(_pub), len(_pub_rung), len(_pub_vis), len(_pub_alias), len(_pub_other)))

    # Self-check before the gateway ever reads this file, so the live boot is never
    # the first parse. If the yaml does not parse, or any deployment is left without
    # a fallback, rewrite it in the alias-only shape that shipped before the
    # per-rung entries, and say so loudly: a malformed router config takes the whole
    # bot down, and a silent one would be worse.
    try:
        import yaml as _yaml
        _doc = _yaml.safe_load("\n".join(lines))
        _names = [m["model_name"] for m in _doc["model_list"]]
        _fb = _doc["router_settings"]["fallbacks"]
        _keys = [k for e in _fb for k in e.keys()]
        _bad = [e for e in _fb if not isinstance(e, dict) or len(e) != 1
                or not isinstance(list(e.values())[0], list)]
        # last-resort is the end of every ladder: it has nothing to fall back to,
        # and demanding one made this check reject a good file and silently degrade
        # to the alias-only shape (caught by router_validate run 49013030349).
        _terminal = {"last-resort"}
        _missing = [n for n in _names if n not in _keys and n not in _terminal]
        if _bad or _missing:
            raise ValueError("fallbacks malformed or incomplete: bad=%r missing=%r"
                             % (_bad[:3], _missing[:5]))
        print("router yaml self-check: parsed, %d deployments, %d fallback entries, "
              "every deployment covered" % (len(_names), len(_fb)))
    except ImportError:
        print("router yaml self-check skipped: pyyaml not importable here")
    except Exception as _e:
        print("router yaml self-check FAILED (%r); rewriting without the per-rung entries" % _e)
        _safe = [ln for ln in lines if ln not in extra_fb]
        with open("/tmp/dynamic_router.yaml", "w") as f:
            f.write("\n".join(_safe))
        try:
            import yaml as _yaml2
            _yaml2.safe_load(open("/tmp/dynamic_router.yaml").read())
            print("router yaml rewritten in the alias-only shape and parses")
        except Exception as _e2:
            print("router yaml STILL unparsable (%r): the gateway will fail to start" % _e2)
    os.makedirs("knowledge", exist_ok=True)
    report += ["", "Task map lives in config.yaml (auxiliary + router_model). Owner rules:",
               "heavy tier RESERVED for programming/complex work (55268409); everyday",
               "Q&A never consumes it (55266362); vision tasks only to vision-capable",
               "rungs (55260905). All divisions link into this one ladder (55270380)."]
    with open("knowledge/available_models.md", "w") as f:
        f.write("\n".join(report))
    print(f"live-verified {len(valid)} working models "
          f"(light {len(chains['light'])}, fast {len(chains['fast'])}, heavy {len(chains['heavy'])})")


if __name__ == "__main__":
    discover_all()
