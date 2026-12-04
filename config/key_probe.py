#!/usr/bin/env python3
"""One-shot per-key probe. Prints provider + ordinal + HTTP status + short reason.
Never prints key names or values. Output is safe for a public job log."""
import os, json, re, urllib.request, urllib.error
if os.path.exists('config/key_probe3.py') and os.environ.get('PROBE_OLD')!='1':
    import runpy; runpy.run_path('config/key_probe3.py'); raise SystemExit(0)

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

# ---- Section 2: per-model sequential pings (the router pings 15 in parallel) ----
import time, collections
def hist(codes):
    return dict(collections.Counter(codes))

def seq_probe(label, list_url, chat_url, key, pick, extra_hdr=None, per_model_sleep=0.0, limit=40, cohere=False):
    code, text = call(list_url, key)
    try:
        ids = pick(json.loads(text))
    except Exception:
        print(f"{label}: list={code} unparsed", flush=True); return
    codes, ok = [], []
    for m in ids[:limit]:
        body = {"model": m, "messages": [{"role": "user", "content": "hi"}], "max_tokens": 4}
        c, t = call(chat_url, key, body)
        codes.append(c)
        if c == 200: ok.append(m)
        time.sleep(per_model_sleep)
    print(f"{label}: listed={len(ids)} tried={len(codes)} status_hist={hist(codes)} ok={len(ok)}", flush=True)

for k in sorted(e for e in env if e.startswith("GROQ_KEY_") and env[e]):
    seq_probe("groq seq", "https://api.groq.com/openai/v1/models", "https://api.groq.com/openai/v1/chat/completions", env[k],
              lambda d: [m["id"] for m in d["data"] if not any(x in m["id"] for x in ["whisper","guard","tts","vision"])], per_model_sleep=1.0)
for i, k in enumerate(sorted(e for e in env if e.startswith("COHERE_KEY_") and env[e]), 1):
    seq_probe(f"cohere seq #{i}", "https://api.cohere.com/v2/models", "https://api.cohere.com/v2/chat", env[k],
              lambda d: [m["name"] for m in d["models"] if "chat" in (m.get("endpoints") or [])], per_model_sleep=3.2)
for i, k in enumerate(sorted(e for e in env if e.startswith("OPENROUTER_KEY_") and env[e]), 1):
    code, text = call("https://openrouter.ai/api/v1/models", env[k])
    try:
        free = [m["id"] for m in json.loads(text)["data"] if m["id"].endswith(":free")]
    except Exception:
        free = []
    codes = []
    for m in free[:8]:
        c, t = call("https://openrouter.ai/api/v1/chat/completions", env[k], {"model": m, "messages": [{"role": "user", "content": "hi"}], "max_tokens": 4})
        codes.append((c, reason(c, t)[:60] if c != 200 else ""))
        time.sleep(1)
    print(f"openrouter chat #{i}: free_listed={len(free)} tried={len(codes)} ok={sum(1 for c,_ in codes if c==200)} first_errors={[x for x in codes if x[0]!=200][:2]}", flush=True)
accts2 = [env[k] for k in sorted(env) if k.startswith("CLOUDFLARE_ACCOUNT_ID") and env[k]]
for i, t in enumerate(toks, 1):
    for j, a in enumerate(accts2, 1):
        c, tx = call(f"https://api.cloudflare.com/client/v4/accounts/{a}/ai/models/search?per_page=40", t)
        names = []
        try: names = [m["name"] for m in json.loads(tx)["result"] if m.get("task", {}).get("name") == "Text Generation"]
        except Exception: pass
        res = "no-models"
        if names:
            c2, t2 = call(f"https://api.cloudflare.com/client/v4/accounts/{a}/ai/v1/chat/completions", t, {"model": names[0], "messages": [{"role": "user", "content": "hi"}], "max_tokens": 4})
            res = f"chat={c2}" + ("" if c2 == 200 else " " + reason(c2, t2)[:70])
        print(f"cloudflare token #{i} acct{j}: search={c} text_models={len(names)} {res}", flush=True)
