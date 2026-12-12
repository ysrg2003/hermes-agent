#!/usr/bin/env python3
"""Free-tier model headroom: many providers, many keys, one safe answer.

Why: a single provider running out of quota used to reach the user as a raw 429
dump. This module spreads work across every provider and key it can find, cools
down whatever answers 429/5xx, and when everything is spent it raises one short
sentence instead of a provider error.

No provider is hardcoded as the one to use. Providers are discovered from the
environment, and any OpenAI-compatible endpoint works:

  HERMES_KEY_POOL='{"groq": ["k1", "k2"], "cerebras": ["k3"]}'   # one secret
  HERMES_KEY_GROQ__1=k1, HERMES_KEY_GROQ__2=k2                   # one var per key
  GROQ_API_KEY=k1, GROQ_API_KEYS=k1,k2                           # common names
  HERMES_KEY_MYPROVIDER_BASE_URL=https://host/v1                  # unknown provider

A provider with no known base URL needs the _BASE_URL variable; it is never
guessed.
"""
import json
import os
import random
import time

USER_FACING = "مش قادر أرد دلوقتي، جرّب تاني بعد دقيقة."

# Base URLs only. Nothing here picks a provider; a provider is used when a key
# for it exists in the environment.
KNOWN_BASE = {
    "groq": "https://api.groq.com/openai/v1",
    "cerebras": "https://api.cerebras.ai/v1",
    "openrouter": "https://openrouter.ai/api/v1",
    "mistral": "https://api.mistral.ai/v1",
    "together": "https://api.together.xyz/v1",
    "deepinfra": "https://api.deepinfra.com/v1/openai",
    "sambanova": "https://api.sambanova.ai/v1",
    "hyperbolic": "https://api.hyperbolic.xyz/v1",
    "github": "https://models.inference.ai.azure.com",
    "nvidia": "https://integrate.api.nvidia.com/v1",
    "scaleway": "https://api.scaleway.ai/v1",
    "fireworks": "https://api.fireworks.ai/inference/v1",
    # Gemini through its OpenAI-compatible surface. The native API is a different
    # shape, so this base is the compatibility one.
    "gemini": "https://generativelanguage.googleapis.com/v1beta/openai",
    # Cohere's compatibility surface. Unproven here: nothing calls it until
    # verified_models.json lists cohere, and the thin answer path only uses
    # providers that file lists, so a wrong base can cost a cooldown, not a reply.
    "cohere": "https://api.cohere.ai/compatibility/v1",
}

# model used per provider when the caller does not name one
# Defaults must match what config/verified_models.json lists as working for the
# key; the 2026-12-12 probe truth shows groq answering on openai/gpt-oss-120b, not
# on the older llama id, which is what made the first thin run fail.
KNOWN_MODEL = {
    "groq": "openai/gpt-oss-120b",
    "gemini": "gemini-4-hydrogen",
    "nvidia": "nvidia/nemotron-3-ultra-550b-a55b",
    "cohere": "c4ai-aya-expanse-32b",
    "cerebras": "llama-3.3-70b",
    "openrouter": "meta-llama/llama-3.3-70b-instruct:free",
    "mistral": "mistral-small-latest",
    "together": "meta-llama/Llama-3.3-70B-Instruct-Turbo-Free",
    "deepinfra": "meta-llama/Meta-Llama-3.1-70B-Instruct",
    "sambanova": "Meta-Llama-3.3-70B-Instruct",
    "github": "gpt-4o-mini",
}

# Keyless rungs: no account, no key, no card. OFF by default as of 2026-12-12,
# by the owner's privacy call: the anonymous Pollinations endpoint serves
# community models that carry their own retention and training terms, one of its
# routers is described as logging and training on requests, and the backend
# behind the anonymous name is unverified. He already declined two providers on
# exactly that basis, so this must never answer a real message. Tests and
# history-free synthetic tasks may set HERMES_ALLOW_KEYLESS=1.
KEYLESS = {
    "pollinations": {
        "base": "https://text.pollinations.ai/openai",
        "model": "openai",
        "min_interval": 45.0,
    },
}
_last_keyless = None  # None = never used; 0.0 would look "just used" on a fresh VM
ALLOW_KEYLESS = (os.environ.get("HERMES_ALLOW_KEYLESS") or "").strip().lower() in ("1", "true", "yes")

COOLDOWN_429 = 90.0      # a rate-limited key rests this long
COOLDOWN_5XX = 30.0      # a broken endpoint rests this long
COOLDOWN_HARD = 900.0    # after three misses in a row, rest much longer

_state = {}  # (provider, key) -> {"until": ts, "fails": n}


class PoolExhausted(RuntimeError):
    """Every provider and key is cooling down or failed."""

    def __init__(self, detail=""):
        super().__init__(USER_FACING)
        self.detail = detail


def _providers():
    """Discover provider -> [keys] from the environment. Order is stable."""
    found = {}

    def add(provider, keys):
        provider = provider.strip().lower()
        clean = [k.strip() for k in keys if k and k.strip()]
        if provider and clean:
            found.setdefault(provider, [])
            for k in clean:
                if k not in found[provider]:
                    found[provider].append(k)

    blob = os.environ.get("HERMES_KEY_POOL", "").strip()
    if blob:
        try:
            data = json.loads(blob)
            if isinstance(data, dict):
                for provider, keys in data.items():
                    if isinstance(keys, str):
                        keys = [keys]
                    if isinstance(keys, list):
                        add(provider, keys)
        except Exception:
            pass

    for name, value in os.environ.items():
        up = name.upper()
        if up.startswith("HERMES_KEY_") and "__" in up:
            provider = up[len("HERMES_KEY_"):].split("__", 1)[0]
            add(provider, value.split(","))
        elif up.endswith("_API_KEYS"):
            add(up[: -len("_API_KEYS")], value.split(","))
        elif up.endswith("_API_KEY"):
            add(up[: -len("_API_KEY")], [value])

    return found


def _base_url(provider):
    explicit = os.environ.get("HERMES_KEY_%s_BASE_URL" % provider.upper())
    return (explicit or KNOWN_BASE.get(provider) or "").rstrip("/")


def _model(provider, requested=None):
    return requested or os.environ.get("HERMES_KEY_%s_MODEL" % provider.upper()) \
        or KNOWN_MODEL.get(provider) or ""


def _resting(provider, key):
    st = _state.get((provider, key))
    return bool(st and st["until"] > time.monotonic())


def _cool(provider, key, seconds):
    st = _state.setdefault((provider, key), {"until": 0.0, "fails": 0})
    st["fails"] += 1
    st["until"] = time.monotonic() + min(seconds * (2 ** (st["fails"] - 1)), COOLDOWN_HARD)


def _post(url, payload, headers, timeout):
    """Thin network call. The selftest replaces this."""
    import urllib.error
    import urllib.request
    req = urllib.request.Request(url, data=json.dumps(payload).encode(), headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", "replace")
    except Exception as exc:
        return 0, "%s: %s" % (type(exc).__name__, str(exc)[:120])


def candidates(requested_provider=None):
    """Ready (provider, key) pairs, spread across providers rather than in runs."""
    pool = _providers()
    if requested_provider:
        pool = {k: v for k, v in pool.items() if k == requested_provider.strip().lower()}
    by_provider = []
    for provider, keys in pool.items():
        ready = [k for k in keys if not _resting(provider, k)]
        if ready and _base_url(provider):
            by_provider.append([(provider, k) for k in ready])
    random.shuffle(by_provider)
    out, i = [], 0
    while any(i < len(group) for group in by_provider):
        for group in by_provider:
            if i < len(group):
                out.append(group[i])
        i += 1
    return out


def complete(messages, model=None, timeout=45, provider=None, models=None, only=None):
    """One answer from whichever provider and key is free. Never raises a provider error.

    models: {provider: model} so each provider gets the model that was verified for
    it. only: the providers a caller is allowed to use at all, so a path that must
    not guess can refuse instead of trying something unverified.
    """
    tried, last = [], ""
    allow = set(only) if only is not None else None
    for prov, key in candidates(provider):
        if allow is not None and prov not in allow:
            continue
        url = _base_url(prov) + "/chat/completions"
        chosen = (models or {}).get(prov) or model
        payload = {"model": _model(prov, chosen), "messages": messages, "max_tokens": 1024}
        if not payload["model"]:
            _cool(prov, key, COOLDOWN_HARD)
            last = "no model for %s" % prov
            continue
        headers = {"Authorization": "Bearer " + key, "Content-Type": "application/json"}
        status, body = _post(url, payload, headers, timeout)
        if status == 200:
            try:
                data = json.loads(body)
                text = (data.get("choices") or [{}])[0].get("message", {}).get("content", "")
                if text:
                    return text
            except Exception:
                pass
            _cool(prov, key, COOLDOWN_5XX)
            last = "unreadable body from %s" % prov
        elif status in (401, 403):
            _cool(prov, key, COOLDOWN_HARD)
            last = "%s rejected the key (%s)" % (prov, status)
        elif status == 429:
            _cool(prov, key, COOLDOWN_429)
            last = "%s rate limited" % prov
        elif status >= 500 or status == 0:
            _cool(prov, key, COOLDOWN_5XX)
            last = "%s failed (%s)" % (prov, status or "network")
        else:
            _cool(prov, key, COOLDOWN_5XX)
            last = "%s answered %s" % (prov, status)
        tried.append("%s:%s" % (prov, last))
    # Last rung: providers that need no key at all, one call at a time. Disabled
    # unless HERMES_ALLOW_KEYLESS is set, so a real message can never reach one.
    if not ALLOW_KEYLESS:
        tried.append("keyless: disabled (HERMES_ALLOW_KEYLESS not set)")
    else:
        for name, spec in KEYLESS.items():
            if not _keyless_ready(name, spec):
                tried.append("%s: throttled (one call per %.0fs)" % (name, spec["min_interval"]))
                continue
            text = _keyless_call(name, spec, messages, model, timeout)
            if text:
                return text
            tried.append("%s: no answer" % name)
    raise PoolExhausted("; ".join(tried) or "no provider keys in the environment")


def _keyless_ready(name, spec):
    """True when this keyless rung has not been used inside its interval.

    None means never used. A 0.0 sentinel is wrong: time.monotonic() counts from
    boot, and on a fresh CI runner or container it can be smaller than the
    interval, which made the first call look throttled (measured 2026-12-12).
    """
    return _last_keyless is None or (time.monotonic() - _last_keyless) >= spec["min_interval"]


def _keyless_call(name, spec, messages, model, timeout):
    global _last_keyless
    _last_keyless = time.monotonic()
    url = spec["base"].rstrip("/") + "/chat/completions"
    payload = {"model": model or spec["model"], "messages": messages, "max_tokens": 1024}
    status, body = _post(url, payload, {"Content-Type": "application/json"}, timeout)
    if status == 200:
        try:
            data = json.loads(body)
            text = (data.get("choices") or [{}])[0].get("message", {}).get("content", "")
            if text:
                return text
        except Exception:
            pass
    return None


def export_style():
    """Same keys, named the way build_router.py already discovers them.

    build_router scans the environment for any variable whose name holds KEY or
    TOKEN and whose value is a provider key (GROQ, GEMINI, CEREBRAS, ... in the
    name). So a key stored in the JSON pool or in the vault has to be written out
    under that shape to reach the router. This returns {ENV_NAME: key} with
    provider-native names, first key plain and the rest numbered.
    """
    out = {}
    for provider, keys in _providers().items():
        base = "%s_API_KEY" % provider.upper()
        for i, key in enumerate(keys):
            out[base if i == 0 else "%s_%d" % (base, i + 1)] = key
    return out


def status():
    """Names, counts and cooldowns only - never a key, never a key fragment."""
    """Names and cooldown only - never a key, never a key fragment."""
    out = {}
    for provider, keys in _providers().items():
        out[provider] = {
            "keys": len(keys),
            "ready": sum(1 for k in keys if not _resting(provider, k)),
            "base_url": bool(_base_url(provider)),
            "model": _model(provider),
        }
    for name, spec in KEYLESS.items():
        out[name] = {"keys": 0,
                     "ready": 1 if (ALLOW_KEYLESS and _keyless_ready(name, spec)) else 0,
                     "base_url": True, "model": spec["model"], "keyless": True,
                     "enabled": ALLOW_KEYLESS}
    return out
