"""Force provider failures and show the router walking the chain.

No real keys, no Telegram, never the live session. Upstreams are local stubs:
  4101 answers 402, 4102 answers 429, 4103 answers 200, 4104 answers 500.
The router uses the same settings as build_router.py (num_retries 1, allowed_fails 1,
cooldown 60, timeout 45) plus max_fallbacks, the router_hooks callback, and the real
last_resort.py as the last step (it really tries google.com/ai once).

Scenario A: primary 402 -> key 2 gives 429 -> key 3 answers. Expect FAIL, FAIL, SERVED.
Scenario A2: same request again at once. Expect the cooled-down keys NOT retried.
Scenario B: every API step fails -> last-resort engages -> web text or the Arabic line.
"""
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
HITS = {}


def stub(port, code):
    class S(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _j(self, c, o):
            d = json.dumps(o).encode()
            self.send_response(c)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(d)))
            self.end_headers()
            self.wfile.write(d)

        def do_GET(self):
            self._j(200, {"hits": HITS.get(port, 0)})

        def do_POST(self):
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            HITS[port] = HITS.get(port, 0) + 1
            if code == 200:
                self._j(200, {"id": "x", "object": "chat.completion", "created": 1, "model": "m",
                              "choices": [{"index": 0, "message": {"role": "assistant", "content": "answer from key 3"},
                                           "finish_reason": "stop"}],
                              "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}})
            else:
                self._j(code, {"error": {"message": "stub %d" % code, "type": "stub", "code": str(code)}})
    srv = ThreadingHTTPServer(("127.0.0.1", port), S)
    threading.Thread(target=srv.serve_forever, daemon=True).start()


for p, c in ((4101, 402), (4102, 429), (4103, 200), (4104, 500)):
    stub(p, c)


def dep(name, port, env):
    return ["  - model_name: %s" % name, "    litellm_params:", "      model: openai/stub",
            "      api_base: http://127.0.0.1:%d/v1" % port, "      api_key: os.environ/%s" % env]


# Same numbers build_router.py now writes in production (owner via main 2026-12-08):
# a short cooldown window and a two-failure budget per deployment, so one cooling
# provider drops out for its window instead of benching every step for an hour.
AF = int(os.environ.get("ROUTER_ALLOWED_FAILS", "2"))
CD = int(os.environ.get("ROUTER_COOLDOWN_SECS", "120"))
print("SELFTEST settings: allowed_fails=%d cooldown_time=%ds num_retries=1 timeout=45 (production values)" % (AF, CD))

lines = ["model_list:"]
lines += dep("build-model", 4101, "KEY_0") + dep("step-2", 4102, "KEY_1") + dep("step-3", 4103, "KEY_2")
lines += dep("cap-a1", 4102, "KEY_1") + dep("cap-b1", 4103, "KEY_2")
lines += dep("down-1", 4101, "KEY_0") + dep("down-2", 4102, "KEY_1") + dep("down-3", 4104, "KEY_3")
lines += dep("solo-1", 4102, "KEY_1")
lines += ["  - model_name: last-resort", "    litellm_params:", "      model: openai/auto",
          "      api_base: http://127.0.0.1:4002/v1", "      api_key: x"]
lines += ["", "router_settings:", "  fallbacks:",
          '    - {"build-model": ["step-2", "step-3", "last-resort"]}',
          '    - {"down-1": ["down-2", "down-3", "last-resort"]}',
          '    - {"cap-a1": ["cap-b1", "last-resort"]}',
          "  num_retries: 1", "  allowed_fails: %d" % AF, "  cooldown_time: %d" % CD, "  timeout: 45", "  max_fallbacks: 12",
          "  allowed_fails_policy:", "    RateLimitErrorAllowedFails: %d" % AF,
          "", "litellm_settings:", "  request_timeout: 45", "  callbacks: router_hooks.proxy_handler_instance", ""]
open("/tmp/fb_router.yaml", "w").write("\n".join(lines))
shutil.copy(os.path.join(HERE, "router_hooks.py"), "/tmp/router_hooks.py")
json.dump({"build-model": {"provider": "stub-gemini", "env_key": "KEY_0"},
           "step-2": {"provider": "stub-groq", "env_key": "KEY_1"},
           "step-3": {"provider": "stub-cerebras", "env_key": "KEY_2"},
           "down-1": {"provider": "stub-gemini", "env_key": "KEY_0"},
           "down-2": {"provider": "stub-groq", "env_key": "KEY_1"},
           "down-3": {"provider": "stub-mistral", "env_key": "KEY_3"},
           "cap-a1": {"provider": "stub-gemini", "env_key": "KEY_1"},
           "cap-b1": {"provider": "stub-groq", "env_key": "KEY_2"},
           "last-resort": {"provider": "web-google-ai", "env_key": "none"}},
          open("/tmp/router_steps.json", "w"))

env = dict(os.environ, KEY_0="k0", KEY_1="k1", KEY_2="k2", KEY_3="k3", ROUTER_STEPS_JSON="/tmp/router_steps.json",
           LAST_RESORT_SECS="60", PYTHONPATH="/tmp", LITELLM_MASTER_KEY="sk-selftest-local-only")
lr = subprocess.Popen([sys.executable, os.path.join(HERE, "last_resort.py")], env=env,
                      stdout=open("/tmp/fb_lr.log", "w"), stderr=subprocess.STDOUT)
lt = subprocess.Popen(["litellm", "--config", "/tmp/fb_router.yaml", "--port", "4000", "--host", "127.0.0.1"],
                      env=env, stdout=open("/tmp/fb_litellm.log", "w"), stderr=subprocess.STDOUT)
for _ in range(60):
    try:
        urllib.request.urlopen("http://127.0.0.1:4000/health/liveliness", timeout=2)
        break
    except Exception:
        time.sleep(2)
else:
    print("SELFTEST router never came up")
    print(open("/tmp/fb_litellm.log").read()[-3000:])
    sys.exit(1)


def ask(model, label):
    req = urllib.request.Request("http://127.0.0.1:4000/v1/chat/completions", method="POST",
                                 headers={"Content-Type": "application/json", "Authorization": "Bearer sk-selftest-local-only"},
                                 data=json.dumps({"model": model, "max_tokens": 16,
                                                  "messages": [{"role": "user", "content": "In one sentence, what is the capital of France?"}]}).encode())
    t0 = time.time()
    try:
        r = json.load(urllib.request.urlopen(req, timeout=120))
        out = r["choices"][0]["message"]["content"]
    except Exception as exc:
        out = "REQUEST FAILED %r" % (exc,)
    print("SELFTEST %s: model=%s took %.1fs -> reply: %s" % (label, model, time.time() - t0, out[:300].replace("\n", " ")))
    print("SELFTEST stub hits 4101=%s 4102=%s 4103=%s 4104=%s" % tuple(HITS.get(p, 0) for p in (4101, 4102, 4103, 4104)))


def show(tag):
    time.sleep(1.5)
    print("--- %s: router log lines ---" % tag)
    for f in ("/tmp/fb_litellm.log", "/tmp/fb_lr.log"):
        for l in open(f, errors="replace"):
            if "router-fallback:" in l or "last-resort:" in l or "router-hook-debug:" in l or "RateLimit" in l or "allback" in l or "ooldown" in l or "InternalServer" in l:
                print(l.rstrip()[:260])


ask("build-model", "A (primary 402)")
show("after A")
mark = {p: HITS.get(p, 0) for p in (4101, 4102)}
ask("build-model", "A2 (same request again, cooldown)")
print("SELFTEST A2 new hits on 4101/4102 = %d/%d (0/0 means cooled-down keys were not retried)" % (
    HITS.get(4101, 0) - mark[4101], HITS.get(4102, 0) - mark[4102]))
ask("down-1", "B (every API step fails)")
show("after B")

# Scenario C is the owner's rule from 2026-12-08: one provider cooling down drops
# out of the chain for its window and the bot still answers on what is left.
print("SELFTEST C: one provider 429s, a healthy provider must answer while it cools")
m1 = {p: HITS.get(p, 0) for p in (4102, 4103)}
ask("cap-a1", "C1a (gemini 429, groq healthy)")
ask("cap-a1", "C1b (burn the gemini failure budget)")
print("SELFTEST C1 new hits gemini(4102)=%d groq(4103)=%d" % (
    HITS.get(4102, 0) - m1[4102], HITS.get(4103, 0) - m1[4103]))
m2 = {p: HITS.get(p, 0) for p in (4102, 4103)}
ask("cap-a1", "C2 (same group again while gemini cools)")
print("SELFTEST C2 new hits gemini(4102)=%d (0 = cooling provider skipped) groq(4103)=%d (1 = healthy provider answered)" % (
    HITS.get(4102, 0) - m2[4102], HITS.get(4103, 0) - m2[4103]))
print("SELFTEST C3: waiting %ds for the cooldown window to end" % (CD + 5))
time.sleep(CD + 5)
m3 = HITS.get(4102, 0)
ask("cap-a1", "C3 (window over)")
print("SELFTEST C3 new hits gemini(4102)=%d (>0 = window ended, provider back in the chain)" % (
    HITS.get(4102, 0) - m3))
# Scenario U is the owner's rule from 2026-12-12: when everything fails, the
# text he receives is one short sentence, never the provider dump.
print("SELFTEST U: real 429 text through the outbound guard")
clean_outbound = None
try:
    import sys as _sys
    _sys.path.insert(0, "/tmp/lr")
    from outbound_guard import clean_outbound as _co
    clean_outbound = _co
except Exception as exc:
    print("SELFTEST U guard import FAILED: %r" % (exc,))
if clean_outbound is not None:
    raw = ""
    try:
        req = urllib.request.Request("http://127.0.0.1:4000/v1/chat/completions", method="POST",
                                     headers={"Content-Type": "application/json", "Authorization": "Bearer sk-selftest-local-only"},
                                     data=json.dumps({"model": "solo-1", "max_tokens": 16,
                                                      "messages": [{"role": "user", "content": "In one sentence, what is the capital of France?"}]}).encode())
        urllib.request.urlopen(req, timeout=120)
        print("SELFTEST U UNEXPECTED: solo-1 answered, expected a 429")
    except Exception as exc:
        raw = repr(exc)
        try:
            raw += " " + exc.read().decode("utf-8", "replace")[:600]
        except Exception:
            pass
    visible = clean_outbound(raw)
    print("SELFTEST U raw error text: %s" % raw[:220].replace("\n", " "))
    print("SELFTEST U USER-VISIBLE: %s" % visible)
    print("SELFTEST U verdict: %s" % ("PASS" if visible == "مش قادر أرد دلوقتي، جرّب تاني بعد دقيقة." else "FAIL"))

lt.terminate()
lr.terminate()
