#!/usr/bin/env python3
"""A tiny OpenAI-compatible endpoint backed by the key pool.

Why: the bot's cold start is dominated by pulling a 1.1 GB base image (and more
with browser and whisper layers) just to answer a text message. The gateway only
needs an OpenAI-shaped endpoint; it does not need LiteLLM, the free-LLM router,
or the big image. This serves /v1/chat/completions from config/key_pool.py, which
already spreads across every provider key and answers with one plain sentence
when everything is spent.

Standard library only, so a thin job needs nothing but python and the agent.

Usage: python3 config/thin_proxy.py --port 4000
"""
import argparse
import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import key_pool  # noqa: E402


def _completion(model, messages):
    text = key_pool.complete(messages, model=model)
    return {
        "id": "chatcmpl-thin",
        "object": "chat.completion",
        "created": int(time.time()),
        "model": model or "thin-model",
        "choices": [{"index": 0, "message": {"role": "assistant", "content": text},
                     "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
    }


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def _json(self, code, payload):
        body = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path.startswith("/health"):
            return self._json(200, {"status": "ok"})
        if self.path.startswith("/v1/models"):
            ids = [{"id": "thin-model", "object": "model"}]
            for name in key_pool.status():
                ids.append({"id": "thin-%s" % name, "object": "model"})
            return self._json(200, {"object": "list", "data": ids})
        return self._json(404, {"error": "not found"})

    def do_POST(self):
        if not self.path.startswith("/v1/chat/completions"):
            return self._json(404, {"error": "not found"})
        try:
            length = int(self.headers.get("Content-Length") or 0)
            payload = json.loads(self.rfile.read(length) or b"{}")
        except Exception:
            return self._json(400, {"error": "bad json"})
        try:
            return self._json(200, _completion(payload.get("model"), payload.get("messages") or []))
        except key_pool.PoolExhausted:
            return self._json(200, {
                "id": "chatcmpl-thin", "object": "chat.completion", "created": 0,
                "model": payload.get("model") or "thin-model",
                "choices": [{"index": 0, "finish_reason": "stop",
                             "message": {"role": "assistant", "content": key_pool.USER_FACING}}],
                "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
            })

    def log_message(self, fmt, *args):
        sys.stderr.write("thin_proxy: " + (fmt % args) + "\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=4000)
    ap.add_argument("--allow-empty", action="store_true",
                    help="start with no keyed provider; only for a timing run that sends no messages")
    args = ap.parse_args()
    provs = key_pool.status()
    keyed = [n for n, v in provs.items() if not v.get("keyless")]
    keyless_on = [n for n, v in provs.items() if v.get("keyless") and v.get("enabled")]
    if not keyed and not keyless_on and not args.allow_empty:
        print("thin_proxy: refusing to serve: no keyed provider in the environment and the "
              "keyless rungs are disabled (HERMES_ALLOW_KEYLESS not set). Nothing here may "
              "answer a real message through a keyless provider.", flush=True)
        return 2
    srv = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    print("thin_proxy: listening on 127.0.0.1:%d providers=%s"
          % (args.port, ",".join(sorted(key_pool.status())) or "none"), flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
