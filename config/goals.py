#!/usr/bin/env python3
"""Goals and watches: what he is trying to do, and what the bot is keeping an eye on.

A goal is a line he would recognise: what, by when, and whether it is still open. A watch is a
goal with a check attached - a URL that should answer, a feed that should still parse, a page
that should contain a string. A watch never guesses: it records what the check actually saw, and
a check that cannot run is recorded as unknown rather than as fine.

Store: .hermes-memory/goals.json (one small file, no database).

  python3 config/goals.py add "Finish the Hermes edge path" --due 2026-12-20
  python3 config/goals.py add "Deploy page is up" --watch http_ok --url https://example.test/
  python3 config/goals.py list
  python3 config/goals.py done <id>
  python3 config/goals.py check          # run every watch, record results
  python3 config/goals.py report         # the block the brief reads
"""
import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request

STORE = os.environ.get("HERMES_GOALS_FILE") or os.path.join(
    os.environ.get("HERMES_MEMORY_DIR") or ".hermes-memory", "goals.json")
UA = "hermes-goals/1.0"
WATCH_KINDS = ("http_ok", "url_contains", "ics_parses")


def load(path=None):
    path = path or STORE
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        if isinstance(data, dict) and isinstance(data.get("goals"), list):
            return data
    except Exception:
        pass
    return {"goals": [], "version": 1}


def save(data, path=None):
    path = path or STORE
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=1, ensure_ascii=False, sort_keys=True)
    os.replace(tmp, path)
    return path


def _next_id(data):
    n = 1
    for g in data["goals"]:
        try:
            n = max(n, int(str(g.get("id", "g0")).lstrip("g")) + 1)
        except Exception:
            continue
    return "g%d" % n


def add(data, title, due=None, watch=None, url=None, expect=None, now=None):
    now = now or time.time()
    if watch and watch not in WATCH_KINDS:
        raise ValueError("watch must be one of %s" % (", ".join(WATCH_KINDS),))
    goal = {"id": _next_id(data), "title": title.strip(), "status": "open",
            "created": now, "due": due, "watch": watch, "url": url, "expect": expect,
            "last_check": None, "last_result": None}
    data["goals"].append(goal)
    return goal


def find(data, gid):
    for g in data["goals"]:
        if g.get("id") == gid:
            return g
    return None


def run_watch(goal, timeout=20):
    """Run one watch and return (result, detail). Result is ok / failed / unknown.

    unknown is a real answer: a check that could not run proves nothing, and recording it as ok
    is how a watch quietly stops watching.
    """
    kind, url = goal.get("watch"), goal.get("url")
    if not kind or not url:
        return "unknown", "no check configured"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = r.read(200000).decode("utf-8", "replace")
            status = r.status
    except urllib.error.HTTPError as e:
        return "failed", "HTTP %d" % e.code
    except Exception as e:
        return "unknown", "unreachable: %s" % type(e).__name__
    if kind == "http_ok":
        return ("ok" if 200 <= status < 400 else "failed"), "HTTP %d" % status
    if kind == "url_contains":
        want = goal.get("expect") or ""
        return ("ok" if want and want in body else "failed"), "contains %r: %s" % (want, want in body)
    if kind == "ics_parses":
        return ("ok" if "BEGIN:VCALENDAR" in body else "failed"), "icalendar marker present: %s" % ("BEGIN:VCALENDAR" in body)
    return "unknown", "unknown check kind"


def check_all(data, now=None):
    now = now or time.time()
    changed = []
    for g in data["goals"]:
        if g.get("status") != "open" or not g.get("watch"):
            continue
        res, detail = run_watch(g)
        before = g.get("last_result")
        g["last_check"] = now
        g["last_result"] = {"result": res, "detail": detail, "at": now}
        if before != res:
            changed.append((g, before, res, detail))
    return changed


def report(data, now=None):
    """The block a brief can paste. Says unknown where a check could not run."""
    now = now or time.time()
    open_goals = [g for g in data["goals"] if g.get("status") == "open"]
    if not open_goals:
        return "No open goals recorded."
    lines = []
    for g in open_goals:
        line = "- %s (%s)" % (g["title"], g["id"])
        if g.get("due"):
            line += ", due %s" % g["due"]
        lr = g.get("last_result") or {}
        if g.get("watch"):
            if not lr:
                line += " | watch: not checked yet"
            else:
                line += " | watch: %s (%s)" % (lr.get("result"), lr.get("detail"))
        lines.append(line)
    return "\n".join(lines)


def main(argv):
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("add")
    a.add_argument("title")
    a.add_argument("--due")
    a.add_argument("--watch", choices=WATCH_KINDS)
    a.add_argument("--url")
    a.add_argument("--expect")
    d = sub.add_parser("done")
    d.add_argument("id")
    sub.add_parser("list")
    sub.add_parser("check")
    sub.add_parser("report")
    ns = ap.parse_args(argv[1:])

    data = load()
    if ns.cmd == "add":
        g = add(data, ns.title, due=ns.due, watch=ns.watch, url=ns.url, expect=ns.expect)
        save(data)
        print("added %s: %s" % (g["id"], g["title"]))
    elif ns.cmd == "done":
        g = find(data, ns.id)
        if not g:
            print("no goal %s" % ns.id)
            return 1
        g["status"] = "done"
        g["done_at"] = time.time()
        save(data)
        print("done %s: %s" % (g["id"], g["title"]))
    elif ns.cmd == "list":
        print(report(data))
    elif ns.cmd == "check":
        changed = check_all(data)
        save(data)
        if not changed:
            print("watches checked: nothing changed")
        for g, before, res, detail in changed:
            print("watch %s: %s -> %s (%s)" % (g["id"], before or "none", res, detail))
    elif ns.cmd == "report":
        print(report(data))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
