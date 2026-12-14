#!/usr/bin/env python3
"""Model registry: what each provider actually offers right now, and what it has retired.

Why this exists (2026-12-13): the router's candidate list was a static file in the repo, so a
model the provider had withdrawn (gemini-2.5-pro, retired 2026-12-01) kept being tried on every
message until the provider answered 404 and the router fell back. The bot reported the failure to
the user instead of routing around it. A list in the repo is a list that goes stale silently.

Rules this module encodes:
  1. Discovery has the last word. The seed list below only covers a cold start; once a provider
     has been asked what it offers, the answer replaces the seed for that provider.
  2. Negative memory with a TTL. A model that answers 404 / not_found / model_decommissioned is
     dead for that key until a re-discovery clears it. A transient failure (429, 5xx, timeout)
     never retires a model: those stay in rotation.
  3. No provider-side rerouting is trusted. Gemini's docs promised 2.5-pro requests would
     auto-reroute to 3.8-flash; the bot got a hard 404 on that exact model. So a 404 is dead,
     and we route ourselves.
  4. Every skip is named. `skip_note()` returns the line the router logs, so a later report can
     say which model was retired and which one took over instead of guessing.

Stdlib only, no network at import time. The HTTP call is injected so tests run offline.
"""
import json
import os
import time

DAY = 86400
DEAD_TTL = 7 * DAY          # a retired model stays dead for a week unless discovery clears it
TRANSIENT_TTL = 300         # a 429/5xx is remembered briefly, but never retires anything

# Cold-start seed, from the provider docs on 2026-12-13. Discovery corrects it; it exists so a
# first boot is not blind. `dead` entries are known-retired ids that must not be seeded.
SEED = {
    "gemini": {
        "models": ["gemini-4-hydrogen", "gemini-3.8-flash", "gemini-3.5-flash-lite"],
        "dead": ["gemini-2.5-pro", "gemini-2.5-flash", "gemini-2.0-flash", "gemini-2.0-flash-lite"],
        "soon_dead": {"gemini-4-argon": "removed from AI Studio 2026-12-15"},
        "note": "avoid the gemini-flash-latest style aliases: they hot-swap on release",
    },
    "groq": {
        "models": ["openai/gpt-oss-120b", "openai/gpt-oss-20b", "qwen/qwen3.8-27b"],
        "dead": ["llama-3.3-70b-versatile", "llama-3.1-8b-instant", "qwen/qwen3.6-27b", "groq/compound"],
        "note": "llama 3.x went Enterprise-only on 2026-08-16",
    },
    "openrouter": {
        "models": ["nvidia/nemotron-3.5-lightning:free", "google/gemma-4-31b-it:free",
                   "meta/muse-ember-1.1:free", "nvidia/nemotron-3-ultra-550b-a55b:free", "openrouter/free"],
        "dead": [],
        "note": "free = both prompt and completion prices are 0",
    },
    "together": {"models": ["Prism-ML/Ternary-Bonsai-27B"], "dead": [], "note": "one free chat model"},
    # No free route at all: Mistral free mode answers 402 code 2314, Cerebras is a 30-day $5 trial
    # that needs a verified card. Both are dropped rather than left as failing rungs.
    "mistral": {"models": [], "dead": [], "note": "no free API route (402 code 2314)"},
    "cerebras": {"models": [], "dead": [], "note": "no free API route (trial needs a card)"},
}

# Discovery endpoints, verified 2026-12-13. auth: "header" = Authorization: Bearer, "goog" =
# x-goog-api-key, "none" = public.
DISCOVERY = {
    "gemini": {"url": "https://generativelanguage.googleapis.com/v1beta/models", "auth": "goog"},
    "groq": {"url": "https://api.groq.com/openai/v1/models", "auth": "header"},
    "openrouter": {"url": "https://openrouter.ai/api/v1/models", "auth": "none"},
    "cerebras": {"url": "https://api.cerebras.ai/v1/models", "auth": "header"},
    "mistral": {"url": "https://api.mistral.ai/v1/models", "auth": "header"},
    "together": {"url": "https://api.together.xyz/v1/models", "auth": "header"},
}

RETIRE_MARKERS = ("404", "not_found", "not found", "model_decommissioned", "decommissioned",
                  "no longer available", "is not a valid model")


def registry_path():
    """Where the registry lives, in the same place for the hook and for the router build.

    The container mounts the memory directory at /opt/data (HOME=/opt/data), so that is the
    first choice: the hook writes it while serving, build_router reads it at the next boot.
    """
    env = os.environ.get("HERMES_MEMORY_DIR")
    if env:
        return os.path.join(env, "model_registry.json")
    for base in ("/opt/data", os.environ.get("HERMES_HOME") or "", os.getcwd()):
        if base and os.path.isdir(base):
            return os.path.join(base, "model_registry.json")
    return os.path.join(".hermes-memory", "model_registry.json")


def load(path=None):
    path = path or registry_path()
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            data.setdefault("providers", {})
            data.setdefault("dead", {})
            data.setdefault("transient", {})
            data.setdefault("keys", {})
            return data
    except (OSError, ValueError):
        pass
    return {"providers": {}, "dead": {}, "transient": {}, "keys": {}, "seeded_at": None}


def save(data, path=None):
    path = path or registry_path()
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1, sort_keys=True)
    os.replace(tmp, path)
    return path


# --- discovery ---------------------------------------------------------------------------
def parse_models(provider, payload):
    """Model ids a provider says it offers for chat, from its own /models payload."""
    out = []
    if provider == "gemini":
        for m in payload.get("models") or []:
            methods = m.get("supportedGenerationMethods") or []
            if "generateContent" not in methods:
                continue
            name = (m.get("name") or "").split("/")[-1]
            if name:
                out.append(name)
    elif provider == "openrouter":
        for m in payload.get("data") or []:
            pricing = m.get("pricing") or {}
            try:
                free = float(pricing.get("prompt", "1")) == 0 and float(pricing.get("completion", "1")) == 0
            except (TypeError, ValueError):
                free = False
            if free and m.get("id"):
                out.append(m["id"])
    else:
        for m in payload.get("data") or []:
            if m.get("id"):
                out.append(m["id"])
    return sorted(set(out))


def discover(provider, key, http_get, now=None):
    """Ask one provider what it offers. Returns (models, error). Never raises."""
    spec = DISCOVERY.get(provider)
    if not spec:
        return [], "no discovery endpoint for %s" % provider
    headers = {}
    if spec["auth"] == "goog":
        headers["x-goog-api-key"] = key
    elif spec["auth"] == "header":
        headers["Authorization"] = "Bearer " + (key or "")
    try:
        status, body = http_get(spec["url"], headers)
    except Exception as exc:  # noqa: BLE001 - discovery must never take the router down
        return [], "request failed: %s" % exc
    if status != 200:
        return [], "HTTP %s" % status
    try:
        payload = json.loads(body)
    except ValueError:
        return [], "unparseable body"
    return parse_models(provider, payload), None


def apply_discovery(data, provider, models, now=None):
    """Discovery has the last word about models a provider STOPPED listing.

    It must not un-retire a model the provider still lists. That is exactly how
    gemini-2.5-pro kept being tried: the catalog listed it for weeks after it stopped
    answering, so a discovery pass that trusted the listing would clear the 404 evidence and
    put the dead model back at the head of the chain every day. A dead entry is cleared only
    when the model disappears from the discovered list, or when its TTL runs out.
    """
    now = now or time.time()
    listed = set(models)
    # Keep the provider's own listing order (newest first on every one of them); a set()
    # would hand back an alphabetical pool and throw that signal away.
    data["providers"][provider] = {"models": list(dict.fromkeys(models)), "discovered_at": now}
    for model in list(data["dead"]):
        prov, _, name = model.partition("|")
        if prov == provider and name not in listed:
            data["dead"].pop(model, None)
    return data


def should_discover(data, provider, now=None, interval=DAY):
    now = now or time.time()
    entry = (data.get("providers") or {}).get(provider) or {}
    last = entry.get("discovered_at") or 0
    return (now - last) >= interval


# --- negative memory ---------------------------------------------------------------------
def _k(provider, model):
    return "%s|%s" % (provider, model)


def is_dead(data, provider, model, now=None):
    now = now or time.time()
    entry = (data.get("dead") or {}).get(_k(provider, model))
    if not entry:
        return False
    if entry.get("until") and entry["until"] < now:
        data["dead"].pop(_k(provider, model), None)
        return False
    return True


def record_failure(data, provider, model, status, body="", now=None):
    """Classify a failure. Returns "retired", "transient", or "ignored".

    A 404 / not_found / decommissioned answer retires the model for this provider until a
    re-discovery clears it. Anything else - 429, 5xx, a timeout, an unparseable error - is
    transient and must not remove a working model from rotation.
    """
    now = now or time.time()
    text = ("%s %s" % (status or "", body or "")).lower()
    retired = str(status) == "404" or any(marker in text for marker in RETIRE_MARKERS)
    if retired:
        data.setdefault("dead", {})[_k(provider, model)] = {
            "evidence": ("%s" % (body or status))[:200], "at": now, "until": now + DEAD_TTL,
        }
        return "retired"
    if str(status) in ("429", "500", "502", "503", "504") or status is None:
        data.setdefault("transient", {})[_k(provider, model)] = {"status": str(status), "at": now,
                                                                 "until": now + TRANSIENT_TTL}
        return "transient"
    return "ignored"


# --- what the router may use ---------------------------------------------------------------
QUOTA_MINUTE_BACKOFF = 60          # a plain per-minute 429: a short rest, then try again
QUOTA_DAY_SECONDS = 24 * 3600      # a daily-quota 429: out until the reset


def _quota_kind(status, body):
    """Which kind of 429 this was, from the status and a sanitised body hint.

    Daily-quota and per-minute rate limits look identical in the status code and need opposite
    treatment: one is out for the rest of the day, the other for a minute. Only the words are
    inspected, and the caller passes a hint rather than the provider's raw text, so nothing
    that could carry key material is ever stored.
    """
    if str(status) != "429":
        return None
    t = ("%s" % (body or "")).lower()
    if any(w in t for w in ("quota", "per day", "daily", "rpd", "billing")):
        return "daily"
    return "minute"


def record_key_failure(data, provider, env_key, status, hint="", now=None):
    """Sideline a KEY (not just a model). Returns "daily", "minute" or None."""
    now = now or time.time()
    kind = _quota_kind(status, hint)
    if not kind:
        return None
    until = now + (QUOTA_DAY_SECONDS if kind == "daily" else QUOTA_MINUTE_BACKOFF)
    data.setdefault("keys", {})["%s|%s" % (provider, env_key)] = {
        "kind": kind, "at": now, "until": until,
        "evidence": "daily quota exhausted" if kind == "daily" else "rate limited",
    }
    return kind


def key_blocked(data, provider, env_key, now=None):
    """The sidelining entry for this key, or None. Expired entries are cleared on read."""
    now = now or time.time()
    k = "%s|%s" % (provider, env_key)
    entry = (data.get("keys") or {}).get(k)
    if not entry:
        return None
    if entry.get("until") and entry["until"] < now:
        (data.get("keys") or {}).pop(k, None)
        return None
    return entry


def order_valid(data, valid, now=None):
    """Stable partition of (provider, model, env_key, value) rows: usable keys first.

    Nothing is dropped and the relative order inside each group is kept, so the owner's
    strength order still decides within the usable set. A sidelined key goes last: never at the
    head, and it can come back the moment its sidelining expires.
    """
    now = now or time.time()
    free, blocked = [], []
    for row in valid:
        if key_blocked(data, row[0], row[2], now):
            blocked.append(row)
        else:
            free.append(row)
    return free + blocked


def order_chain(groups, data, now=None):
    """Flatten one tier's model groups into a chain, sidelined keys last.

    `groups` is a list of lists of (provider, model, env_key, ...) rows, one list per model,
    already in the owner's strength order. The result keeps that order inside two classes:
    models with at least one usable key come first, models whose every key is sidelined come
    after them, and inside a model its usable keys come before its sidelined ones. Nothing is
    dropped, so a sidelined rung comes back by itself when its sidelining expires.
    """
    now = now or time.time()

    def sid(c):
        return key_blocked(data, c[0], c[2], now)

    ordered_groups = sorted(groups, key=lambda g: 0 if any(not sid(c) for c in g) else 1)
    out = []
    for g in ordered_groups:
        out.extend(sorted(g, key=lambda c: 1 if sid(c) else 0))
    return out


def candidates(data, provider, now=None):
    """Model ids the router may try for this provider, in preference order, dead ones removed."""
    now = now or time.time()
    entry = (data.get("providers") or {}).get(provider)
    if entry and entry.get("models"):
        pool = list(entry["models"])
    else:
        seed = SEED.get(provider) or {}
        pool = list(seed.get("models") or [])
    # The seed's dead list is a hard rule, not a hint: a stored pool can still name a model the
    # provider withdrew (the pool was written before the withdrawal, and is_dead only knows about
    # failures recorded at runtime). filter_listed applies the same rule to fresh listings, so a
    # model withdrawn last week could not come back through a stale stored pool - except here.
    seed_dead = set((SEED.get(provider) or {}).get("dead") or [])
    return [m for m in pool if m not in seed_dead and not is_dead(data, provider, m, now)]


def filter_listed(provider, listed):
    """Drop withdrawn models from a provider's live listing before anything can seat them.

    The seed's dead list applies from the very first build, with an empty registry, so a model
    the provider keeps listing after withdrawing it is never a candidate again. Returns the
    input unchanged on any error, and never returns an empty list: a broken registry must not
    empty the pool.
    """
    try:
        reg = load()
        dead = set((SEED.get(provider) or {}).get("dead") or [])
        for k in (reg.get("dead") or {}):
            prov, _, name = k.partition("|")
            if prov == provider:
                dead.add(name)
        kept = [m for m in listed if m not in dead]
        return kept or list(listed)
    except Exception:
        return list(listed)


def skip_note(data, provider, retired_model, chosen_model, now=None):
    """The log line that makes a substitution auditable instead of invisible."""
    now = now or time.time()
    entry = (data.get("dead") or {}).get(_k(provider, retired_model)) or {}
    why = (entry.get("evidence") or "retired").replace("\n", " ")[:120]
    return "router: skipped %s on %s (retired: %s) -> %s" % (
        retired_model, provider, why, chosen_model or "no candidate left")


def provider_notes():
    """Human-readable notes for the providers that have no free route at all."""
    return {p: s.get("note") for p, s in SEED.items() if not s.get("models")}
