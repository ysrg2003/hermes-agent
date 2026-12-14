#!/usr/bin/env python3
"""Publish the session's own state facts to the worker, so "what is your status" can be
answered at the edge in milliseconds instead of a 19-second session round trip.

Facts only: the model that served the last turn (last_served.json) and the day's ledger tally
(usage-YYYY-MM-DD.jsonl). No turns, no memory text, no user content.

Nothing here may break the save loop: every failure path prints one line and exits 0.
"""
import argparse
import hashlib
import hmac
import json
import os
import sys
import time
import urllib.error
import urllib.request

LABEL = "hermes-snapshot-v1"
DEFAULT_WORKER = "https://hermes-bridge.yousefghaben2003.workers.dev"
DEFAULT_CHAT = "9250975826"


def read_json(path):
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            return json.load(f)
    except Exception:
        return None


def discover(dirs):
    """First last_served.json and first today's ledger found in any candidate dir."""
    served, ledger = None, None
    for d in dirs:
        if not d:
            continue
        if served is None:
            served = read_json(os.path.join(d, "last_served.json"))
        if ledger is None:
            p = os.path.join(d, "usage-%s.jsonl" % time.strftime("%Y-%m-%d"))
            if os.path.isfile(p):
                ledger = p
    return served, ledger


def tally(ledger_path, limit=40):
    rows = []
    if ledger_path:
        try:
            with open(ledger_path, "r", encoding="utf-8", errors="replace") as f:
                rows = [l for l in f.read().splitlines() if l.strip()][-limit:]
        except Exception:
            rows = []
    total, counts = 0, {}
    for line in rows:
        try:
            rec = json.loads(line)
        except Exception:
            continue
        if not isinstance(rec, dict):
            continue
        total += 1
        name = rec.get("model") or rec.get("provider") or "unknown"
        name = str(name)[:60]
        counts[name] = counts.get(name, 0) + 1
    models = [{"model": k, "n": v} for k, v in sorted(counts.items(), key=lambda kv: -kv[1])][:5]
    return total, models


def chat_ids(raw):
    """MY_CHAT_ID holds a comma-separated list, so one value is not one chat."""
    out = []
    for part in str(raw or "").replace(";", ",").split(","):
        p = part.strip()
        if p.isdigit() and p not in out:
            out.append(p)
    return out or [DEFAULT_CHAT]


def payload(chat, served, ledger_path):
    s = served if isinstance(served, dict) else {}
    total, models = tally(ledger_path)
    body = {"chat_id": int(chat), "last_served": {}, "ledger": {"total": total, "models": models}}
    for k in ("model", "provider", "key", "group", "fallback_from"):
        v = s.get(k)
        if isinstance(v, str) and v:
            body["last_served"][k] = v[:80]
    return body


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--state-dir", action="append", default=[],
                    help="directory holding last_served.json and usage-YYYY-MM-DD.jsonl (repeatable)")
    ap.add_argument("--chat-id", default=os.environ.get("MY_CHAT_ID") or DEFAULT_CHAT)
    ap.add_argument("--worker-url", default=os.environ.get("WORKER_URL") or DEFAULT_WORKER)
    ap.add_argument("--token-env", default="TELEGRAM_TOKEN")
    ap.add_argument("--dry-run", action="store_true", help="print the payload, post nothing")
    ap.add_argument("--timeout", type=float, default=20.0)
    a = ap.parse_args(argv)

    dirs = list(a.state_dir) or [
        os.path.join(os.environ.get("HERMES_MEMORY_ROOT") or ".hermes-memory", "runtime"),
        os.environ.get("HERMES_HOME") or "",
        "/opt/data/runtime",
    ]
    served, ledger = discover(dirs)
    ids = chat_ids(a.chat_id)
    bodies = [payload(c, served, ledger) for c in ids]
    if not any(b["last_served"] or b["ledger"]["total"] for b in bodies):
        print("edge state: nothing to publish (no last_served.json, no ledger rows) dirs=%s"
              % ",".join([d for d in dirs if d]))
        return 0
    if a.dry_run:
        for b in bodies:
            print("edge state: dry run payload=%s" % json.dumps(b, ensure_ascii=False))
        return 0
    secret = os.environ.get(a.token_env) or ""
    if not secret:
        print("edge state: %s not set, not publishing" % a.token_env)
        return 0
    tok = hmac.new(secret.encode(), LABEL.encode(), hashlib.sha256).hexdigest()
    for b in bodies:
        post(a.worker_url, tok, b, a.timeout)
    return 0


def post(worker_url, tok, body, timeout):
    url = worker_url.rstrip("/") + "/state"
    req = urllib.request.Request(
        url, data=json.dumps(body).encode(), method="POST",
        headers={
            "Content-Type": "application/json",
            "x-snapshot-token": tok,
            # A bare urllib user agent is refused at the edge (403) before the worker ever
            # sees the request; the name is what makes this a known caller rather than a bot.
            "User-Agent": "hermes-edge-state/1.0",
        })
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            out = r.read().decode("utf-8", "replace")[:200]
            print("edge state: posted chat=%s served=%s ledger=%s HTTP %s %s" % (
                body["chat_id"], body["last_served"].get("model") or "none",
                body["ledger"]["total"], r.status, out))
    except urllib.error.HTTPError as e:
        try:
            detail = e.read().decode("utf-8", "replace")[:200]
        except Exception:
            detail = ""
        print("edge state: post refused HTTP %s %s" % (e.code, detail))
    except Exception as e:
        print("edge state: post failed (%s)" % (str(e)[:160],))


if __name__ == "__main__":
    sys.exit(main())
