#!/usr/bin/env python3
"""Capability-First Waterfall router builder.

Discovers every free LLM key in the environment, lists the models each key
can actually use, live-pings every candidate, classifies models as
heavy/fast, and writes /tmp/dynamic_router.yaml for LiteLLM plus
knowledge/available_models.md as a report.

Verified endpoints (Dec 2026):
  Gemini     https://generativelanguage.googleapis.com/v1beta
  Groq       https://api.groq.com/openai/v1
  OpenRouter https://openrouter.ai/api/v1
  Cerebras   https://api.cerebras.ai/v1
"""
import os, json, urllib.request
from concurrent.futures import ThreadPoolExecutor

FREE_LLM_PORT = os.environ.get("FREE_LLM_PORT", "4001")
FREE_LLM_KEY = os.environ.get("FREE_LLM_API_KEY", "free-llm")


def classify_model(model_id):
    m = model_id.lower()
    if any(x in m for x in ["pro", "o1", "o3", "r1", "405b", "235b", "claude-3-5",
                            "claude-3-7", "sonnet", "70b", "72b", "120b", "480b",
                            "gpt-oss-120b", "large"]):
        return "heavy"
    return "fast"


def fetch_json(url, headers=None, payload=None, timeout=8):
    data = json.dumps(payload).encode() if payload else None
    req_headers = {"Content-Type": "application/json"}
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, data=data, headers=req_headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as res:
            return res.status, json.loads(res.read().decode())
    except Exception:
        return 0, None


def ping_model(candidate):
    provider, model, env_key, api_key = candidate
    if provider == "gemini":
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
        status, _ = fetch_json(url, payload={
            "contents": [{"parts": [{"text": "hi"}]}],
            "generationConfig": {"maxOutputTokens": 1}}, timeout=6)
        return candidate if status == 200 else None

    endpoints = {
        "groq": "https://api.groq.com/openai/v1/chat/completions",
        "openrouter": "https://openrouter.ai/api/v1/chat/completions",
        "cerebras": "https://api.cerebras.ai/v1/chat/completions",
    }
    if provider in endpoints:
        status, _ = fetch_json(
            endpoints[provider],
            headers={"Authorization": f"Bearer {api_key}"},
            payload={"model": model, "messages": [{"role": "user", "content": "hi"}], "max_tokens": 1},
            timeout=6)
        return candidate if status == 200 else None
    return None


def discover_all():
    candidates = []
    ignore_keys = ("TELEGRAM", "GITHUB", "AGENTMAIL", "VERCEL", "SUPABASE", "WORKER",
                   "NOTEBOOKLM", "FREE_LLM", "GH_TOKEN", "MY_CHAT_ID")

    for env_key, val in os.environ.items():
        if not val or any(x in env_key for x in ignore_keys):
            continue
        if "KEY" not in env_key and "TOKEN" not in env_key:
            continue

        if "GEMINI" in env_key or "GOOGLE" in env_key:
            url = f"https://generativelanguage.googleapis.com/v1beta/models?key={val}"
            _, data = fetch_json(url)
            if data and "models" in data:
                for m in data["models"]:
                    if "generateContent" in m.get("supportedGenerationMethods", []):
                        name = m["name"].replace("models/", "")
                        if not any(b in name for b in ["tts", "image", "audio", "embedding", "aqa"]):
                            candidates.append(("gemini", name, env_key, val))

        elif "GROQ" in env_key:
            url = "https://api.groq.com/openai/v1/models"
            _, data = fetch_json(url, {"Authorization": f"Bearer {val}"})
            if data and "data" in data:
                for m in data["data"]:
                    mid = m["id"]
                    if not any(x in mid for x in ["whisper", "guard", "tts", "vision"]):
                        candidates.append(("groq", mid, env_key, val))

        elif "OPENROUTER" in env_key:
            url = "https://openrouter.ai/api/v1/models"
            _, data = fetch_json(url, {"Authorization": f"Bearer {val}"})
            if data and "data" in data:
                for m in data["data"]:
                    mid = m["id"]
                    if mid.endswith(":free"):
                        candidates.append(("openrouter", mid, env_key, val))

        elif "CEREBRAS" in env_key:
            url = "https://api.cerebras.ai/v1/models"
            _, data = fetch_json(url, {"Authorization": f"Bearer {val}"})
            if data and "data" in data:
                for m in data["data"]:
                    candidates.append(("cerebras", m["id"], env_key, val))

    with ThreadPoolExecutor(max_workers=15) as ex:
        valid_models = [res for res in ex.map(ping_model, candidates) if res is not None]

    heavy_models = [m for m in valid_models if classify_model(m[1]) == "heavy"]
    fast_models = [m for m in valid_models if classify_model(m[1]) == "fast"]

    # Capability-First Waterfall: heavy chain tries every heavy model first,
    # then degrades to fast models; fast chain is the mirror image.
    heavy_chain = heavy_models + fast_models
    fast_chain = fast_models + heavy_models

    lines = ["model_list:"]
    heavy_steps = []
    fast_steps = []
    report = [f"# Live-verified working models ({len(valid_models)})\n"]

    for idx, (provider, model, env_key, _) in enumerate(heavy_chain, 1):
        sname = f"heavy-{idx}"
        heavy_steps.append(sname)
        lines.extend([
            f"  - model_name: {sname}",
            f"    litellm_params:",
            f"      model: {provider}/{model}",
            f"      api_key: os.environ/{env_key}",
        ])
        report.append(f"- **{sname}**: `{provider}/{model}` ({env_key})")

    for idx, (provider, model, env_key, _) in enumerate(fast_chain, 1):
        sname = f"fast-{idx}"
        fast_steps.append(sname)
        lines.extend([
            f"  - model_name: {sname}",
            f"    litellm_params:",
            f"      model: {provider}/{model}",
            f"      api_key: os.environ/{env_key}",
        ])

    # Last-resort aliases: the Free-LLM router (port 4001) answers with any
    # free model that is up right now, even with no keys at all.
    for alias in ["heavy-fallback", "fast-fallback", "heavy-model", "fast-model"]:
        lines.extend([
            f"  - model_name: {alias}",
            f"    litellm_params:",
            f"      model: openai/auto",
            f"      api_base: http://127.0.0.1:{FREE_LLM_PORT}/v1",
            f"      api_key: os.environ/FREE_LLM_API_KEY",
        ])

    heavy_steps.append("heavy-fallback")
    fast_steps.append("fast-fallback")

    lines.extend([
        "",
        "router_settings:",
        "  fallbacks:",
        f"    - {{\"heavy-model\": {json.dumps(heavy_steps)}}}",
        f"    - {{\"fast-model\": {json.dumps(fast_steps)}}}",
        "  num_retries: 1",
        "  allowed_fails: 1",
        "  cooldown_time: 60",
    ])

    with open("/tmp/dynamic_router.yaml", "w") as f:
        f.write("\n".join(lines))

    os.makedirs("knowledge", exist_ok=True)
    with open("knowledge/available_models.md", "w") as f:
        f.write("\n".join(report))

    print(f"live-verified {len(valid_models)} working models "
          f"({len(heavy_models)} heavy, {len(fast_models)} fast)")


if __name__ == "__main__":
    discover_all()
