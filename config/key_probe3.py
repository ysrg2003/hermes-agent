#!/usr/bin/env python3
"""Probe round 3: error bodies for the keys that failed, and Cloudflare per-model."""
import os, json, re, time, urllib.request, urllib.error
env = os.environ
def call(url, key, body=None):
    h = {"Authorization": f"Bearer {key}", "Content-Type": "application/json", "User-Agent": "hermes-key-probe"}
    req = urllib.request.Request(url, data=json.dumps(body).encode() if body else None, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=25) as r:
            return r.status, dict(r.headers), r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read().decode("utf-8", "replace")
    except Exception as e:
        return 0, {}, type(e).__name__
def clean(t, n=220):
    t = re.sub(r"\s+", " ", t)[:n]
    for v in env.values():
        if len(v) > 8: t = t.replace(v, "***")
    return t
def chat(url, key, model):
    return call(url, key, {"model": model, "messages": [{"role": "user", "content": "hi"}], "max_tokens": 4})
RL = ("retry-after", "x-ratelimit-remaining-requests", "x-ratelimit-remaining-tokens", "x-ratelimit-limit-requests", "x-ratelimit-reset-requests", "x-ratelimit-remaining-requests-day")

# Cohere: body + rate-limit headers of the failing key
for i, k in enumerate(sorted(e for e in env if e.startswith("COHERE_KEY_") and env[e]), 1):
    c, h, t = chat("https://api.cohere.com/v2/chat", env[k], "command-r7b-12-2024")
    print(f"cohere #{i}: chat={c} hdr={ {x: h.get(x) for x in RL if h.get(x)} } body={clean(t,260) if c!=200 else 'ok'}", flush=True)
# Groq: every listed model with body of failures
for k in sorted(e for e in env if e.startswith("GROQ_KEY_") and env[e]):
    c, h, t = call("https://api.groq.com/openai/v1/models", env[k])
    ids = [m["id"] for m in json.loads(t)["data"]]
    for m in ids:
        c2, h2, t2 = chat("https://api.groq.com/openai/v1/chat/completions", env[k], m)
        print(f"groq model {m}: {c2} {'' if c2==200 else clean(t2,140)}", flush=True); time.sleep(1)
# Cerebras / Mistral / SambaNova: every listed model (cap 15), status + first body
for name, lurl, curl, pre in [
  ("cerebras", "https://api.cerebras.ai/v1/models", "https://api.cerebras.ai/v1/chat/completions", "CEREBRAS_KEY_"),
  ("mistral", "https://api.mistral.ai/v1/models", "https://api.mistral.ai/v1/chat/completions", "MISTRAL_KEY_"),
  ("sambanova", "https://api.sambanova.ai/v1/models", "https://api.sambanova.ai/v1/chat/completions", "SAMBANOVA_KEY_")]:
    for k in sorted(e for e in env if e.startswith(pre) and env[e]):
        c, h, t = call(lurl, env[k]); ids = [m["id"] for m in json.loads(t)["data"]]
        ok, bad = [], {}
        for m in ids[:15]:
            c2, h2, t2 = chat(curl, env[k], m)
            if c2 == 200: ok.append(m)
            else: bad[c2] = bad.get(c2, 0) + 1
            time.sleep(0.5)
        print(f"{name}: listed={len(ids)} tried={min(15,len(ids))} ok={len(ok)} ok_models={ok[:5]} fail_hist={bad}", flush=True)
# Cloudflare: each token x account, try up to 8 text models
toks = [("API_TOKEN", env.get("CLOUDFLARE_API_TOKEN")), ("AI_KEY_3", env.get("CLOUDFLARE_AI_KEY_3")), ("AI_KEY_4", env.get("CLOUDFLARE_AI_KEY_4")), ("KEY_2", env.get("CLOUDFLARE_KEY_2"))]
accts = [("acct_default", env.get("CLOUDFLARE_ACCOUNT_ID")), ("acct_4", env.get("CLOUDFLARE_ACCOUNT_ID_4"))]
for ti, (tn, tv) in enumerate(toks, 1):
    if not tv: continue
    for ai, (an, av) in enumerate(accts, 1):
        if not av: continue
        c, h, t = call(f"https://api.cloudflare.com/client/v4/accounts/{av}/ai/models/search?per_page=60", tv)
        if c != 200:
            print(f"cloudflare token#{ti} acct#{ai}: search={c}", flush=True); continue
        names = [m["name"] for m in json.loads(t)["result"] if m.get("task", {}).get("name") == "Text Generation"]
        res = []
        for m in names[:10]:
            c2, h2, t2 = chat(f"https://api.cloudflare.com/client/v4/accounts/{av}/ai/v1/chat/completions", tv, m)
            res.append((m.split("/")[-1], c2))
            time.sleep(0.5)
        print(f"cloudflare token#{ti} acct#{ai}: text_models={len(names)} results={res}", flush=True)
