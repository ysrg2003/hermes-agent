#!/usr/bin/env python3
"""Write the edge context snapshot: the session's half of the fast path.

The worker's /snapshot endpoint stores what the edge gate reads. Nothing in this repo ever
wrote it, so every real chat would have answered "no_snapshot" for ever - the release tests
only passed because the workflow seeded the key itself.

Auth is DERIVED, not a second stored secret: HMAC-SHA256 of a fixed label keyed by the webhook
secret both sides already hold (the Telegram token). The derived value is never stored, and it
is not the webhook secret - leaking it gains an attacker nothing practical beyond the HMAC.

Usage (the save loop calls this after each save):
  python3 config/kv_snapshot.py --chat 12345 --watermark 678 \\
      --summary-file /tmp/summary.txt --turns-file /tmp/turns.json

The secret comes from TELEGRAM_TOKEN or TG_TOKEN in the environment. Nothing is printed
except a short status line: the token and the snapshot contents are never echoed.
"""
import argparse
import hashlib
import hmac
import json
import os
import sys
import urllib.request

LABEL = b"hermes-snapshot-v1"
DEFAULT_URL = "https://hermes-bridge.yousefghaben2003.workers.dev/snapshot"


def derived_token(secret):
    return hmac.new(secret.encode("utf-8"), LABEL, hashlib.sha256).hexdigest()


def push(snapshot, token, url=DEFAULT_URL, timeout=20):
    body = json.dumps(snapshot).encode("utf-8")
    req = urllib.request.Request(url, data=body, method="POST", headers={
        "Content-Type": "application/json", "x-snapshot-token": token})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read().decode("utf-8", "replace")[:200]
    except Exception as e:
        return 0, repr(e)[:200]


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("--chat", required=True)
    ap.add_argument("--watermark", required=True, type=int)
    ap.add_argument("--summary-file")
    ap.add_argument("--turns-file")
    ap.add_argument("--url", default=DEFAULT_URL)
    a = ap.parse_args(argv[1:])

    secret = os.environ.get("TELEGRAM_TOKEN") or os.environ.get("TG_TOKEN") or ""
    if not secret:
        print("no secret in the environment (TELEGRAM_TOKEN/TG_TOKEN): refusing to send")
        return 2

    summary = ""
    if a.summary_file:
        with open(a.summary_file, encoding="utf-8") as fh:
            summary = fh.read()[:4000]
    turns = []
    if a.turns_file:
        with open(a.turns_file, encoding="utf-8") as fh:
            data = json.load(fh)
        turns = data if isinstance(data, list) else data.get("turns", [])

    snap = {"chat_id": int(a.chat), "last_inbound_msg_id": a.watermark,
            "summary": summary, "turns": turns}
    status, body = push(snap, derived_token(secret), a.url)
    print("snapshot push: HTTP %s %s" % (status, body))
    return 0 if status == 200 else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
