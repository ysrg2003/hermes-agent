"""Last-resort model: a tiny OpenAI-compatible server on 127.0.0.1:4002.

It is the final step of the router chain. It only runs after every API path failed.
One attempt: ask google.com/ai in a fresh headless Chrome, no login, hard cap
LAST_RESORT_SECS (default 60). If that returns text, the text is the answer. If it
fails, is blocked or times out, the answer is one short plain-Arabic line saying the
models are down and the bot will retry. It never hangs: the browser runs in a child
process that is killed at the cap.

NOT COUNTED ON (owner via main 2026-12-06): from a datacenter IP Google answers its
/sorry robot check (3 of 3 scratch runs), so the web step does not produce answers. It stays
in the code, fails cleanly inside the cap, and what actually goes out is the Arabic line.
The real last link of the chain should be another free API provider.

Each request prints one line starting "last-resort:".
"""
import json
import os
import subprocess
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = int(os.environ.get("LAST_RESORT_PORT", "4002"))
CAP = int(os.environ.get("LAST_RESORT_SECS", "60"))
HERE = os.path.dirname(os.path.abspath(__file__))
WORKER = os.path.join(HERE, "last_resort_web.py")
DOWN_LINE = "كل النماذج واقفة دلوقتي. هحاول تاني بعد شوية."


def log(msg):
    print("last-resort: " + msg, flush=True)


def last_user_text(body):
    msgs = body.get("messages") or []
    for m in reversed(msgs):
        if m.get("role") == "user":
            c = m.get("content")
            if isinstance(c, list):
                c = " ".join(p.get("text", "") for p in c if isinstance(p, dict))
            return (c or "").strip()
    return ""


def ask_web(prompt):
    if not prompt:
        return None, "empty prompt"
    t0 = time.time()
    try:
        p = subprocess.run([sys.executable, WORKER], input=prompt[:1500], capture_output=True,
                           text=True, timeout=CAP)
        out = (p.stdout or "").strip()
        why = (p.stderr or "").strip().splitlines()[-1:] or ["no output"]
        if p.returncode == 0 and out:
            return out, "ok in %.1fs" % (time.time() - t0)
        return None, "worker rc=%s %s" % (p.returncode, why[0][:160])
    except subprocess.TimeoutExpired:
        return None, "timeout after %ds" % CAP
    except Exception as exc:
        return None, "error %r" % (exc,)


def completion(text, model, stream):
    now = int(time.time())
    if stream:
        a = {"id": "lr", "object": "chat.completion.chunk", "created": now, "model": model,
             "choices": [{"index": 0, "delta": {"role": "assistant", "content": text}, "finish_reason": None}]}
        b = {"id": "lr", "object": "chat.completion.chunk", "created": now, "model": model,
             "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]}
        return ("data: %s\n\ndata: %s\n\ndata: [DONE]\n\n" % (
            json.dumps(a, ensure_ascii=False), json.dumps(b, ensure_ascii=False))).encode()
    return json.dumps({"id": "lr", "object": "chat.completion", "created": now, "model": model,
                       "choices": [{"index": 0, "message": {"role": "assistant", "content": text},
                                    "finish_reason": "stop"}],
                       "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}},
                      ensure_ascii=False).encode()


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, data, ctype="application/json"):
        self.send_response(code)
        self.send_header("Content-Type", ctype + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self._send(200, b'{"status":"ok"}')

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        try:
            body = json.loads(self.rfile.read(n) or b"{}")
        except Exception:
            body = {}
        stream = bool(body.get("stream"))
        model = body.get("model") or "last-resort"
        prompt = last_user_text(body)
        log("engaged: all API paths failed, trying google.com/ai once (cap %ds, prompt %d chars)" % (CAP, len(prompt)))
        text, why = ask_web(prompt)
        if text:
            log("web answer returned (%d chars), %s" % (len(text), why))
        else:
            log("web step failed (%s); answering with the plain-Arabic all-down line" % why)
            text = DOWN_LINE
        self._send(200, completion(text, model, stream), "text/event-stream" if stream else "application/json")


if __name__ == "__main__":
    log("server up on 127.0.0.1:%d" % PORT)
    ThreadingHTTPServer(("127.0.0.1", PORT), H).serve_forever()
