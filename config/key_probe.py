#!/usr/bin/env python3
"""One-shot per-key probe. Prints provider + ordinal + HTTP status + short reason.
Never prints key names or values. Output is safe for a public job log."""
import os, json, re, urllib.request, urllib.error

def call(url, key, body=None, hdr="Bearer"):
    h = {"Authorization": f"{hdr} {key}", "Content-Type": "application/json", "User-Agent": "hermes-key-probe"}
    if "generativelanguage" in url:
        h = {"x-goog-api-key": key, "Content-Type": "application/json"}
    req = urllib.request.Request(url, data=json.dumps(body).encode() if body else None, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=25) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")
    except Exception as e:
        return 0, type(e).__name__

def reason(code, text):
    t = re.sub(r"\s+", " ", text)[:200]
    for k in os.environ.values():
        if len(k) > 8:
            t = t.replace(k, "***")
    return t

P = {  # provider -> (models url, chat url, env prefixes)
 "gemini": ("https://generativelanguage.googleapis.com/v1beta/models?pageSize=5", None, ["GEMINI_KEY_"]),
 "cohere": ("https://api.cohere.com/v1/models?page_size=5", None, ["COHERE_KEY_"]),
 "nvidia": ("https://integrate.api.nvidia.com/v1/models", None, ["NVIDIA_KEY_"]),
 "groq": ("https://api.groq.com/openai/v1/models", "https://api.groq.com/openai/v1/chat/completions", ["GROQ_KEY_"]),
 "cerebras": ("https://api.cerebras.ai/v1/models", "https://api.cerebras.ai/v1/chat/completions", ["CEREBRAS_KEY_"]),
 "mistral": ("https://api.mistral.ai/v1/models", "https://api.mistral.ai/v1/chat/completions", ["MISTRAL_KEY_"]),
 "sambanova": ("https://api.sambanova.ai/v1/models", "https://api.sambanova.ai/v1/chat/completions", ["SAMBANOVA_KEY_"]),
 "openrouter": ("https://openrouter.ai/api/v1/auth/key", "https://openrouter.ai/api/v1/chat/completions", ["OPENROUTER_KEY_"]),
}
env = os.environ
for prov, (murl, curl, prefixes) in P.items():
    keys = sorted([k for k in env if any(k.startswith(p) for p in prefixes) and env[k]],
                  key=lambda k: int(re.sub(r"\D", "", k) or 0))
    for i, k in enumerate(keys, 1):
        code, text = call(murl, env[k])
        extra = ""
        if code == 200:
            try:
                d = json.loads(text)
                ids = [m.get("id") or m.get("name") for m in (d.get("data") or d.get("models") or [])]
                ids = [x for x in ids if x and not re.search(r"whisper|guard|embed|tts|rerank|image|audio", str(x), re.I)]
                extra = f"models_listed>={len(ids)}"
                if curl and ids and prov != "openrouter":
                    c2, t2 = call(curl, env[k], {"model": ids[0], "messages": [{"role": "user", "content": "hi"}], "max_tokens": 4})
                    extra += f" chat={c2}" + ("" if c2 == 200 else " " + reason(c2, t2))
                if prov == "openrouter":
                    extra += " " + reason(code, text)[:120]
            except Exception as e:
                extra = "parse:" + type(e).__name__
        else:
            extra = reason(code, text)
        print(f"{prov} #{i}: list={code} {extra}", flush=True)

# Cloudflare: every token against every account id
accts = [env[k] for k in sorted(env) if k.startswith("CLOUDFLARE_ACCOUNT_ID") and env[k]]
toks = [env[k] for k in ["CLOUDFLARE_API_TOKEN", "CLOUDFLARE_AI_KEY_3", "CLOUDFLARE_AI_KEY_4", "CLOUDFLARE_KEY_2"] if env.get(k)]
for i, t in enumerate(toks, 1):
    code, text = call("https://api.cloudflare.com/client/v4/user/tokens/verify", t)
    out = f"cloudflare token #{i}: verify={code} {reason(code, text)[:100]}"
    for j, a in enumerate(accts, 1):
        c2, t2 = call(f"https://api.cloudflare.com/client/v4/accounts/{a}/ai/v1/chat/completions", t,
                      {"model": "@cf/meta/llama-3.1-8b-instruct", "messages": [{"role": "user", "content": "hi"}], "max_tokens": 4})
        out += f" | acct{j} chat={c2}" + ("" if c2 == 200 else " " + reason(c2, t2)[:80])
    print(out, flush=True)
