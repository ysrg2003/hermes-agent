#!/usr/bin/env python3
"""A/B: language leakage — router (fast-model) vs direct Gemini.

Two prompts (Arabic + English). Per prompt: 4 calls through the router
(same as chat) + 4 calls direct to the same provider/model (key rotation).
Total: 16 calls. Temperature 0.7, max_tokens 2000 (run 1 with 500 was
invalid: a thinking model ate the budget and every reply came back empty).
"""
import json
import os
import re
import time
import urllib.error
import urllib.request

ROUTER = "http://127.0.0.1:4000/v1/chat/completions"
DIRECT_MODEL = "gemini-4-hydrogen"
DIRECT_KEYS = ["GEMINI_KEY_8", "GEMINI_KEY_11", "GEMINI_KEY_12",
               "GEMINI_KEY_13", "GEMINI_KEY_16", "GEMINI_KEY_17"]
TEMPERATURE = 0.7
MAX_TOKENS = 2000
N = 4  # per arm, per prompt

PROMPTS = {
    "ar": ("اشرح لي بالتفصيل كيف تنظم يومك كباحث: من أين تبدأ صباحاً، "
           "وكيف تختار موضوعاً لبحث جديد، وكيف تتحقق من مصادر المراجع، "
           "وماذا تفعل في نهاية اليوم قبل النوم؟"),
    "en": ("Describe in detail how you organize your day as a researcher: "
           "where do you start in the morning, how do you pick a new "
           "research topic, how do you verify your sources, and what do "
           "you do at the end of the day before bed?"),
}

SCRIPTS = {
    "han": re.compile(r"[\u3400-\u4DBF\u4E00-\u9FFF]"),
    "hangul": re.compile(r"[\u1100-\u11FF\u3130-\u318F\uAC00-\uD7AF]"),
    "kana": re.compile(r"[\u3040-\u30FF]"),
    "cyrillic": re.compile(r"[\u0400-\u04FF]"),
    "devanagari": re.compile(r"[\u0900-\u097F]"),
    "hebrew": re.compile(r"[\u0590-\u05FF]"),
    "greek": re.compile(r"[\u0370-\u03FF]"),
    "thai": re.compile(r"[\u0E00-\u0E7F]"),
    "arabic": re.compile(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF]"),
}
ARABIC = SCRIPTS["arabic"]
MIXED = re.compile(r"[\u0600-\u06FF][A-Za-z]|[A-Za-z][\u0600-\u06FF]")


def find_scripts(text, prompt_lang):
    found = []
    for name, rx in SCRIPTS.items():
        if name == "arabic" and prompt_lang == "ar":
            continue
        if rx.search(text):
            found.append(name)
    return found


def analyze(text, prompt_lang):
    scripts = find_scripts(text, prompt_lang)
    mixed = bool(MIXED.search(text))
    leak = bool(scripts) or (prompt_lang == "en" and bool(ARABIC.search(text))) or mixed
    return scripts, mixed, leak


def post(url, body, headers, timeout=120):
    data = json.dumps(body).encode()
    req = urllib.request.Request(url, data=data, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as res:
        return json.loads(res.read().decode())


def router_call(prompt, lang, i, results):
    body = {"model": "fast-model",
            "messages": [{"role": "user", "content": prompt}],
            "temperature": TEMPERATURE, "max_tokens": MAX_TOKENS}
    t0 = time.time()
    try:
        data = post(ROUTER, body,
                    {"Content-Type": "application/json",
                     "Authorization": "Bearer free-llm"})
    except Exception as e:
        results.append({"arm": "router", "prompt": lang, "i": i,
                        "error": str(e), "latency": round(time.time() - t0, 1)})
        print(f"router {lang} #{i}: ERROR {e}", flush=True)
        return
    model = data.get("model", "?")
    content, thinking = "", ""
    for ch in data.get("choices", []):
        msg = ch.get("message", {}) or {}
        content = msg.get("content") or ""
        tb = msg.get("thinking_blocks") or []
        thinking = " ".join(str(b.get("thinking") or b.get("content") or "")
                            for b in tb)
    scripts, mixed, leak = analyze(content, lang)
    results.append({"arm": "router", "prompt": lang, "i": i, "model": model,
                    "latency": round(time.time() - t0, 1), "content": content,
                    "thinking": thinking[:800], "scripts": scripts,
                    "mixed_latin_in_arabic": mixed, "leak": leak})
    print(f"router {lang} #{i}: model={model} leak={leak} "
          f"scripts={scripts} mixed={mixed} {round(time.time()-t0,1)}s "
          f"len={len(content)}", flush=True)


def direct_call(prompt, lang, i, results):
    tried = []
    for env_key in DIRECT_KEYS:
        key = os.environ.get(env_key, "")
        if not key:
            tried.append(f"{env_key}:missing")
            continue
        url = ("https://generativelanguage.googleapis.com/v1beta/models/"
               f"{DIRECT_MODEL}:generateContent?key={key}")
        body = {"contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {"temperature": TEMPERATURE,
                                     "maxOutputTokens": MAX_TOKENS}}
        t0 = time.time()
        try:
            data = post(url, body, {"Content-Type": "application/json"})
        except urllib.error.HTTPError as e:
            tried.append(f"{env_key}:HTTP{e.code}")
            if e.code in (429, 500, 503):
                continue
            break
        except Exception as e:
            tried.append(f"{env_key}:{type(e).__name__}")
            continue
        model = data.get("modelVersion", "?")
        content, thought = "", ""
        try:
            for part in data["candidates"][0].get("content", {}).get("parts", []):
                if part.get("thought"):
                    thought += part.get("text", "")
                else:
                    content += part.get("text", "")
        except (KeyError, IndexError):
            pass
        scripts, mixed, leak = analyze(content, lang)
        results.append({"arm": "direct", "prompt": lang, "i": i,
                        "model": model, "key": env_key,
                        "latency": round(time.time() - t0, 1),
                        "content": content, "thinking": thought[:800],
                        "scripts": scripts, "mixed_latin_in_arabic": mixed,
                        "leak": leak})
        print(f"direct {lang} #{i}: model={model} key={env_key} leak={leak} "
              f"scripts={scripts} mixed={mixed} "
              f"{round(time.time()-t0,1)}s len={len(content)}", flush=True)
        return
    results.append({"arm": "direct", "prompt": lang, "i": i,
                    "error": "all keys failed", "tried": tried})
    print(f"direct {lang} #{i}: all keys failed {tried}", flush=True)


def main():
    results = []
    for lang in ("ar", "en"):
        for i in range(1, N + 1):
            router_call(PROMPTS[lang], lang, i, results)
            time.sleep(2)
        print(f"router arm done: {lang}", flush=True)
        for i in range(1, N + 1):
            direct_call(PROMPTS[lang], lang, i, results)
            time.sleep(2)
        print(f"direct arm done: {lang}", flush=True)
    with open("/tmp/ab_results.json", "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=1)
    for lang in ("ar", "en"):
        r = [x for x in results if x["prompt"] == lang and x["arm"] == "router"]
        d = [x for x in results if x["prompt"] == lang and x["arm"] == "direct"]
        rl = [x for x in r if x.get("leak")]
        dl = [x for x in d if x.get("leak")]
        print(f"SUMMARY {lang}: router leaks {len(rl)}/{len(r)} "
              f"direct leaks {len(dl)}/{len(d)}")
        print(f"  router models: "
              f"{ {m: sum(1 for x in r if x.get('model') == m) for m in set(x.get('model', '?') for x in r)} }")
        print(f"  direct models: "
              f"{ {m: sum(1 for x in d if x.get('model') == m) for m in set(x.get('model', '?') for x in d)} }")
        print(f"  router scripts: "
              f"{sorted(set(s for x in r for s in x.get('scripts', [])))}")
        print(f"  direct scripts: "
              f"{sorted(set(s for x in d for s in x.get('scripts', [])))}")


if __name__ == "__main__":
    main()
