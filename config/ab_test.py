#!/usr/bin/env python3
"""A/B test: language leakage via router (fast-model) vs direct Gemini call.

Router arm: 8 calls to local LiteLLM router (same as chat).
Direct arm: 8 calls to the same provider+model as fast-model resolves to
(gemini-4-hydrogen via Gemini API), same temperature.
Logs raw outputs to .hermes-memory/session-logs/ab-language-test.md
"""
import json
import os
import re
import time
import urllib.request

ROUTER = "http://127.0.0.1:4000/v1/chat/completions"
PROMPT = (
    "اشرح لي بالتفصيل كيف تنظم يومك كباحث: من أين تبدأ صباحاً، "
    "وكيف تختار موضوعاً لبحث جديد، وكيف تتحقق من مصادر المراجع، "
    "وماذا تفعل في نهاية اليوم قبل النوم؟"
)

# direct arm target: the model fast-model resolves to (from probe)
DIRECT = {
    "provider": "gemini",
    "model": "gemini-4-hydrogen",
    "env_key": "GEMINI_KEY_9",
}
TEMPERATURE = 0.7

ARABIC_RE = re.compile(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF]")
LATIN_RE = re.compile(r"[A-Za-z]")
DIGITS_PUNCT_RE = re.compile(r"[0-9\s\.,!؟?؛:;،\-\(\)\[\]{}\"'`«»—…٪%_]")
# Known script families to identify scripts
SCRIPTS = {
    "han": re.compile(r"[\u4E00-\u9FFF\u3400-\u4DBF]"),
    "hangul": re.compile(r"[\uAC00-\uD7AF\u1100-\u11FF\u3130-\u318F]"),
    "hiragana": re.compile(r"[\u3040-\u309F]"),
    " katakana": re.compile(r"[\u30A0-\u30FF]"),
    "cyrillic": re.compile(r"[\u0400-\u04FF]"),
    "devanagari": re.compile(r"[\u0900-\u097F]"),
    "hebrew": re.compile(r"[\u0590-\u05FF]"),
    "greek": re.compile(r"[\u0370-\u03FF]"),
}


def log(msg):
    print(msg, flush=True)


def detect_scripts(text):
    """Return set of scripts found (outside arabic/latin/digits/punct)."""
    found = set()
    # strip allowed chars, then check what remains for script hits
    residue = "".join(
        c for c in text
        if not ARABIC_RE.match(c) and not LATIN_RE.match(c)
        and not DIGITS_PUNCT_RE.match(c)
    )
    for name, rx in SCRIPTS.items():
        if rx.search(residue):
            found.add(name)
    return found, residue


def strip_thinking(text):
    """Remove <think>...</think> and similar blocks."""
    return re.sub(r"<think>[\s\S]*?</think>", "", text)


def router_call(i, results):
    body = {
        "model": "fast-model",
        "messages": [{"role": "user", "content": PROMPT}],
        "temperature": TEMPERATURE,
        "max_tokens": 2000,
    }
    t0 = time.time()
    try:
        req = urllib.request.Request(
            ROUTER,
            data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json",
                     "Authorization": "Bearer free-llm"})
        with urllib.request.urlopen(req, timeout=120) as res:
            data = json.loads(res.read().decode())
    except Exception as e:
        results.append({"arm": "router", "i": i, "error": str(e), "latency": time.time() - t0})
        log(f"router #{i}: ERROR {e}")
        return
    model = data.get("model", "?")
    content = ""
    for ch in data.get("choices", []):
        content = ch.get("message", {}).get("content") or ""
        if not content:
            # fall back to thinking blocks
            tb = ch.get("message", {}).get("thinking_blocks") or []
            content = " ".join(
                b.get("thinking") or b.get("content") or "" for b in tb)
    latency = time.time() - t0
    scripts, residue = detect_scripts(content)
    results.append({
        "arm": "router", "i": i, "model": model, "latency": latency,
        "content": content, "scripts": sorted(scripts),
        "leak": bool(scripts), "residue_sample": residue[:120],
    })
    log(f"router #{i}: model={model} leak={bool(scripts)} scripts={sorted(scripts)} latency={latency:.1f}s len={len(content)}")


def direct_call(i, results):
    key = os.environ.get(DIRECT["env_key"], "")
    if not key:
        results.append({"arm": "direct", "i": i, "error": f"no key {DIRECT['env_key']}"})
        return
    url = ("https://generativelanguage.googleapis.com/v1beta/models/"
           f"{DIRECT['model']}:generateContent?key={key}")
    body = {
        "contents": [{"parts": [{"text": PROMPT}]}],
        "generationConfig": {"temperature": TEMPERATURE, "maxOutputTokens": 2000},
    }
    t0 = time.time()
    try:
        req = urllib.request.Request(url, data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=120) as res:
            data = json.loads(res.read().decode())
    except urllib.error.HTTPError as e:
        results.append({"arm": "direct", "i": i, "error": f"HTTP {e.code}: {e.read().decode()[:300]}", "latency": time.time() - t0})
        log(f"direct #{i}: HTTP {e.code}")
        return
    except Exception as e:
        results.append({"arm": "direct", "i": "direct", "i": i, "error": str(e)})
        log(f"direct #{i}: ERROR {e}")
        return
    model = data.get("modelVersion", "?")
    content = ""
    try:
        cand = data["candidates"][0]
        parts = cand.get("content", {}).get("parts", [])
        content = "".join(p.get("text", "") for p in parts)
    except (KeyError, IndexError):
        content = ""
    latency = time.time() - t0
    scripts, residue = detect_scripts(content)
    results.append({
        "arm": "direct", "i": i, "model": model, "latency": latency,
        "content": content, "scripts": sorted(scripts),
        "leak": bool(scripts), "residue_sample": residue[:120],
    })
    log(f"direct #{i}: model={model} leak={bool(scripts)} scripts={sorted(scripts)} latency={latency:.1f}s len={len(content)}")


def main():
    results = []
    log(f"prompt: {PROMPT[:60]}...")
    for i in range(1, 9):
        router_call(i, results)
        time.sleep(2)
    log("router arm done (8 calls)")
    for i in range(1, 9):
        direct_call(i, results)
        time.sleep(2)
    log("direct arm done (8 calls)")

    # Save raw JSON
    raw_path = "/tmp/ab_results.json"
    with open(raw_path, "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=1)
    log(f"raw results: {raw_path}")

    # Summary numbers
    router = [r for r in results if r.get("arm") == "router"]
    direct = [r for r in results if r.get("arm") == "direct"]
    r_leaks = [r for r in router if r.get("leak")]
    d_leaks = [r for r in direct if r.get("leak")]
    r_models = {}
    for r in router:
        r_models[r.get("model", "?")] = r_models.get(r.get("model", "?"), 0) + 1
    d_models = {}
    for r in direct:
        d_models[r.get("model", "?")] = d_models.get(r.get("model", "?"), 0) + 1
    print("SUMMARY")
    print(f"router leaks: {len(r_leaks)}/{len(router)}")
    print(f"direct leaks: {len(d_leaks)}/{len(direct)}")
    print(f"router models: {r_models}")
    print(f"direct models: {d_models}")
    print(f"router scripts seen: {sorted(set(s for r in r_leaks for s in r['scripts']))}")
    print(f"direct scripts seen: {sorted(set(s for r in d_leaks for s in r['scripts']))}")


if __name__ == "__main__":
    main()
