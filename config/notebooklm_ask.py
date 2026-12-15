#!/usr/bin/env python3
"""Ask a Gemini Notebook (NotebookLM) notebook a question through the web endpoint.

The official API (notebook.googleapis.com) can store and read sources but cannot answer a
question, so asking goes through the same endpoint the web app uses:

  POST https://notebooklm.google.com/_/LabsTailwindUi/data/google.internal.labs.tailwind.orchestration.v1.LabsTailwindOrchestrationService/GenerateFreeFormStreamed

That endpoint is UNOFFICIAL. It is not documented, it can change without notice, and it
authenticates with the user's Google session cookies. It is used here for exactly one thing:
asking a question and reading the answer. Writing to a notebook stays on the official
create_source path in config/notebooklm.py, so only this one call rides the unofficial route.

Contract with the caller (owner via main 2026-12-15):
  - read only: this script asks. It never creates, renames or deletes anything.
  - secrets never leave the environment: cookies, the CSRF token and the session id are read
    from env and are never printed, logged or written to a file.
  - it fails loudly: a non-zero exit with the HTTP status on stderr, so the caller can fall
    back to the normal provider chain instead of going quiet.

Usage:
  python3 config/notebooklm_ask.py ask --notebook <id-or-url> --question "..." \
      [--source <source-id> ...] [--history history.json] [--timeout 120]

Env (all from GitHub Secrets / the session env, never the repo):
  NOTEBOOKLM_COOKIES   the Cookie header value from an authenticated notebooklm.google.com tab
  NOTEBOOKLM_CSRF      WIZ_global_data SNlM0e
  NOTEBOOKLM_SID       WIZ_global_data FdrFJe (optional but the web client sends it)
  NOTEBOOKLM_BL        build label (optional; a recent default is used)

history.json is a JSON list of {"role": "user"|"assistant", "text": "..."} in oldest-first
order. Passing the notebook's own history keeps our prompt small: the transcript is not
replayed into the model request.
"""
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

ENDPOINT = ("https://notebooklm.google.com/_/LabsTailwindUi/data/"
            "google.internal.labs.tailwind.orchestration.v1."
            "LabsTailwindOrchestrationService/GenerateFreeFormStreamed")
ORIGIN = "https://notebooklm.google.com"
DEFAULT_BL = "boq_labs-tailwind-frontend_20260802.02_p0"
USER_AGENT = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
              "Chrome/131.0.0.0 Safari/537.36")
UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.I)


def env(name):
    v = os.environ.get(name)
    if not v:
        sys.exit("missing %s (set it in the environment; never in the repo)" % name)
    return v


def notebook_id(raw):
    """Accept a bare id or any URL that carries one."""
    raw = raw.strip()
    m = re.search(r"([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})", raw, re.I)
    if not m:
        sys.exit("no notebook id found in %r" % raw[:80])
    return m.group(1)


def build_params(source_ids, question, history, conversation_id, nb_id):
    turns = []
    for t in history or []:
        role = 1 if t.get("role") == "user" else 2
        turns.append([t.get("text", ""), None, role])
    return [
        [[[sid]] for sid in source_ids],
        question,
        turns if turns else None,
        [2, None, [1], [1]],
        conversation_id,
        None,
        None,
        nb_id,
        1,
    ]


def post(url, body, headers, timeout):
    req = urllib.request.Request(url, data=body.encode("utf-8"), headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")[:2000]
    except Exception as e:
        return None, "request failed: %r" % (e,)


def envelopes(text):
    """Every wrb.fr envelope in a streamed chunked payload."""
    out = []
    dec = json.JSONDecoder()
    i = 0
    while True:
        j = text.find('["wrb.fr"', i)
        if j < 0:
            break
        try:
            obj, end = dec.raw_decode(text, j)
        except Exception:
            i = j + 1
            continue
        if isinstance(obj, list):
            out.append(obj)
        i = end
    return out


def parse_answer(text):
    envs = envelopes(text)
    parseable = 0
    final_row = best_marked = best_plain = None
    conv = None
    for env in envs:
        if env and env[0] == "wrb.fr" and len(env) > 5 and isinstance(env[5], (list, dict, str)):
            blob = json.dumps(env[5])
            if "UserDisplayableError" in blob:
                return None, None, 0, "notebook rejected the request (quota reached or feature unavailable)"
        if len(env) < 3 or not isinstance(env[2], str):
            continue
        try:
            inner = json.loads(env[2])
        except Exception:
            continue
        if not isinstance(inner, list):
            continue
        parseable += 1
        row = inner[0] if inner else None
        if not isinstance(row, list) or not row or not isinstance(row[0], str) or not row[0]:
            continue
        cb = row[2] if len(row) > 2 else None
        if isinstance(cb, list) and cb and isinstance(cb[0], str):
            conv = cb[0]
        tb = row[4] if len(row) > 4 else None
        is_answer = isinstance(tb, list) and tb and tb[-1] == 1
        is_final = len(inner) > 4 and inner[4] is True
        if is_answer:
            if is_final:
                final_row = row
            if best_marked is None or len(row[0]) > len(best_marked[0]):
                best_marked = row
        elif best_plain is None or len(row[0]) > len(best_plain[0]):
            best_plain = row
    if parseable == 0:
        return None, None, 0, "no parseable chunks - the session may have expired or the wire format changed"
    chosen = final_row or best_marked or best_plain
    return (chosen[0] if chosen else ""), conv, parseable, None


def cmd_ask(argv):
    import argparse
    ap = argparse.ArgumentParser(prog="notebooklm_ask.py ask")
    ap.add_argument("--notebook", required=True)
    ap.add_argument("--question", required=True)
    ap.add_argument("--source", action="append", default=[])
    ap.add_argument("--history", default="")
    ap.add_argument("--conversation", default="")
    ap.add_argument("--timeout", type=int, default=120)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)

    cookies = env("NOTEBOOKLM_COOKIES")
    csrf = env("NOTEBOOKLM_CSRF")
    sid = os.environ.get("NOTEBOOKLM_SID", "")
    bl = os.environ.get("NOTEBOOKLM_BL", DEFAULT_BL)
    nb = notebook_id(a.notebook)

    history = None
    if a.history:
        with open(a.history, "r", encoding="utf-8") as fh:
            history = json.load(fh)

    params = build_params(a.source, a.question, history, a.conversation or None, nb)
    body = "f.req=%s&at=%s&" % (
        urllib.parse.quote(json.dumps([None, json.dumps(params)])),
        urllib.parse.quote(csrf),
    )
    q = {"bl": bl, "hl": "en", "_reqid": "100000", "rt": "c"}
    if sid:
        q["f.sid"] = sid
    url = ENDPOINT + "?" + urllib.parse.urlencode(q)
    headers = {
        "Content-Type": "application/x-www-form-urlencoded;charset=UTF-8",
        "Cookie": cookies,
        "User-Agent": USER_AGENT,
        "origin": ORIGIN,
        "referer": "%s/notebook/%s" % (ORIGIN, nb),
        "x-same-domain": "1",
    }
    status, text = post(url, body, headers, a.timeout)
    if status is None:
        sys.stderr.write("notebooklm_ask: %s\n" % text)
        return 3
    if status != 200:
        sys.stderr.write("notebooklm_ask: HTTP %s from the notebook endpoint\n" % status)
        if text:
            sys.stderr.write("notebooklm_ask: body %s\n" % text.replace("\n", " ")[:300])
        return 2
    answer, conv, chunks, err = parse_answer(text)
    if err:
        sys.stderr.write("notebooklm_ask: %s (HTTP 200, %d chunk(s))\n" % (err, chunks))
        return 4
    if a.json:
        print(json.dumps({"answer": answer, "conversation_id": conv, "chunks": chunks}))
    else:
        print(answer)
    return 0


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        sys.stderr.write(__doc__)
        return 0
    cmd, rest = argv[0], argv[1:]
    if cmd == "ask":
        return cmd_ask(rest)
    sys.stderr.write("unknown command %r (only 'ask'; ingest stays on the official API: "
                     "python3 config/notebooklm.py add-text --notebook NAME --file PATH)\n" % cmd)
    return 64


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
