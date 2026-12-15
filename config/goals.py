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


def add(data, title, due=None, watch=None, url=None, expect=None, now=None, urls=None):
    """Add a goal. `urls` is a list: one goal can watch several pages that share a fate.

    The owner asked for two goals, not five: his two Payhip listings are one goal, his three
    Centum pages are another. So a goal carries a list and the check aggregates it.
    """
    now = now or time.time()
    if watch and watch not in WATCH_KINDS:
        raise ValueError("watch must be one of %s" % (", ".join(WATCH_KINDS),))
    watch_urls = [u for u in (urls or ([url] if url else [])) if u]
    goal = {"id": _next_id(data), "title": title.strip(), "status": "open",
            "created": now, "due": due, "watch": watch,
            "url": watch_urls[0] if watch_urls else None,
            "urls": watch_urls, "expect": expect,
            "last_check": None, "last_result": None}
    data["goals"].append(goal)
    return goal


def find(data, gid):
    for g in data["goals"]:
        if g.get("id") == gid:
            return g
    return None


PROBE_LABEL = "probe:v1"
# Hosts the edge probe is for. Payhip answers 403 to a datacenter address while the page is
# up, so the runner can only ever say "unknown" about it; every other page is checked
# directly, which is cheaper and needs no secret. HERMES_PROBE_HOSTS overrides the list.
PROBE_HOSTS = ("payhip.com",)


def _probe_wanted(url):
    hosts = os.environ.get("HERMES_PROBE_HOSTS")
    if hosts is not None:
        return any(h.strip() and h.strip() in url for h in hosts.split(","))
    return any(h in url for h in PROBE_HOSTS)


def _probe(url, timeout):
    """((status, title) or None, reason) fetched through the edge worker.

    The reason is carried back instead of dropped: a probe that silently fails is the same
    disease as a "?" in a log line, and it left the first edge check looking like a plain
    runner-side block.

    Payhip answers 403 to a datacenter address while the page is up, so a runner-side check can
    only ever say "unknown" about the one thing that is money. The worker fetches from
    Cloudflare's egress, which is the side that does get the page. It returns only status and
    title: no body, nothing private.
    """
    worker = (os.environ.get("WORKER_URL") or "").rstrip("/")
    secret = os.environ.get("TELEGRAM_TOKEN") or ""
    if not worker or not secret:
        return None, "no WORKER_URL/TELEGRAM_TOKEN in env"
    import hashlib
    import hmac
    import urllib.parse
    tok = hmac.new(secret.encode(), PROBE_LABEL.encode(), hashlib.sha256).hexdigest()
    q = worker + "/probe?url=" + urllib.parse.quote(url, safe="")
    req = urllib.request.Request(q, headers={"x-probe-token": tok,
                                              "User-Agent": "hermes-goals/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read(4000).decode("utf-8", "replace") or "{}")
    except urllib.error.HTTPError as e:
        return None, "worker HTTP %d" % e.code
    except Exception as e:
        return None, "worker %s" % type(e).__name__
    if not data.get("ok"):
        return None, "worker said %s" % (data.get("error") or "not ok")[:60]
    return (int(data.get("status") or 0), (data.get("title") or "")[:120]), "ok"


def _challenge_title(title):
    """True when the title says the page is a bot challenge, not the page."""
    t = (title or "").lower()
    return any(m in t for m in ("just a moment", "attention required", "checking your browser",
                                "access denied", "verify you are human"))


def _classify(kind, url, expect, timeout):
    """(result, detail) for one URL, edge first, direct second."""
    if not _probe_wanted(url):
        return _watch_one(kind, url, expect, timeout)
    if os.environ.get("HERMES_PROBE_VIA_EDGE", "1") != "0":
        probed, why = _probe(url, timeout)
    else:
        probed, why = None, "edge disabled"
    if probed is not None:
        status, title = probed
        if kind == "http_ok":
            # First live edge run (2026-12-15): Payhip answered the worker with 403 and the
            # title "Just a moment...", its bot challenge, while the page itself is up. So a
            # non-200 through the edge is NOT automatically a failure - a challenge or a
            # throttle is still unknown, exactly as it is on the direct path. Only a status
            # that means the page is really broken, and no challenge title, is failed.
            if 200 <= status < 400:
                res = "ok"
            elif status in (403, 429, 503) or _challenge_title(title):
                res = "unknown"
            else:
                res = "failed"
            return res, "edge HTTP %d%s" % (status, (" " + title) if title else "")
    res, detail = _watch_one(kind, url, expect, timeout)
    return res, "%s (edge: %s)" % (detail, why)


def _watch_one(kind, url, expect, timeout):
    """(result, detail) for one URL, fetched directly."""
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = r.read(200000).decode("utf-8", "replace")
            status = r.status
    except urllib.error.HTTPError as e:
        # A bot-block is not an outage. Payhip answers 403 to a datacenter address and Blogger
        # answers 429 to a burst; recording either as "failed" would cry wolf on a page that is
        # up. Only a page that answers badly (404, 5xx) is a real failure.
        if e.code in (403, 429, 503):
            return "unknown", "blocked HTTP %d" % e.code
        return "failed", "HTTP %d" % e.code
    except Exception as e:
        return "unknown", "unreachable: %s" % type(e).__name__
    if kind == "http_ok":
        return ("ok" if 200 <= status < 400 else "failed"), "HTTP %d" % status
    if kind == "url_contains":
        want = expect or ""
        return ("ok" if want and want in body else "failed"), "contains %r: %s" % (want, want in body)
    if kind == "ics_parses":
        return ("ok" if "BEGIN:VCALENDAR" in body else "failed"), "icalendar marker present: %s" % ("BEGIN:VCALENDAR" in body)
    return "unknown", "unknown check kind"


def run_watch(goal, timeout=20):
    """Run one watch and return (result, detail). Result is ok / failed / unknown.

    unknown is a real answer: a check that could not run proves nothing, and recording it as ok
    is how a watch quietly stops watching. A goal with several URLs reports failed if any page
    failed (that is the money case), unknown only when nothing failed but something could not be
    checked, and ok only when every page answered.
    """
    kind = goal.get("watch")
    urls = list(goal.get("urls") or ([goal["url"]] if goal.get("url") else []))
    if not kind or not urls:
        return "unknown", "no check configured"
    expect = goal.get("expect")
    results = []
    for u in urls:
        res, detail = _classify(kind, u, expect, timeout)
        results.append((u, res, detail))
    if any(r[1] == "failed" for r in results):
        agg = "failed"
    elif any(r[1] == "unknown" for r in results):
        agg = "unknown"
    else:
        agg = "ok"
    detail = "; ".join("%s %s (%s)" % (u, r, d) for u, r, d in results)
    return agg, detail


def check_all(data, now=None):
    now = now or time.time()
    changed = []
    for g in data["goals"]:
        if g.get("status") != "open" or not g.get("watch"):
            continue
        res, detail = run_watch(g)
        # The stored value is the whole result dict; comparing it to the new result string made
        # every check look like a change, which is the daily "all fine" noise this must never be.
        before = (g.get("last_result") or {}).get("result")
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
    a.add_argument("--url", action="append", default=[],
                   help="page this goal watches (repeat for several; all must answer)")
    a.add_argument("--expect")
    d = sub.add_parser("done")
    d.add_argument("id")
    sub.add_parser("list")
    sub.add_parser("check")
    sub.add_parser("report")
    ns = ap.parse_args(argv[1:])

    data = load()
    if ns.cmd == "add":
        g = add(data, ns.title, due=ns.due, watch=ns.watch, urls=ns.url, expect=ns.expect)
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
