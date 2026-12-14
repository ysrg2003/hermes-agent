#!/usr/bin/env python3
"""Write a small boot report the outside world can actually read.

Why this exists: the things that prove the boot path works - the index line, the goal-check
results, the writer's on/off line, save-loop errors, the model that served the first turn -
were only in the run log, and the run log viewer does not hand them out. So the session writes
them to .hermes-memory/session-logs/boot-<stamp>.md, which syncs to the vault, and anyone can
read a file.

Every section is best effort and independent: a missing input prints a line saying so rather
than failing the report or, worse, printing nothing and looking clean. The report is capped and
only the newest ones are kept, so it cannot grow without limit.

  python3 config/boot_report.py write            # first tick of a session
  python3 config/boot_report.py write --refresh  # later tick, same session, fills in the turn
"""
import argparse
import json
import os
import re
import sys
import time

CAP_BYTES = 8192
KEEP = 20
ERROR_RE = re.compile(r"ERROR|Traceback|rc=\d|FAILED|refused|no such file", re.I)


def mem_dir():
    return os.environ.get("HERMES_MEMORY_DIR") or ".hermes-memory"


def logs_dir(mem):
    d = os.path.join(mem, "session-logs")
    os.makedirs(d, exist_ok=True)
    return d


def session_id():
    """Stable for one container boot, so a later tick refreshes the same report."""
    sid = os.environ.get("GITHUB_RUN_ID")
    if sid:
        return "run" + sid
    try:
        with open("/proc/sys/kernel/random/boot_id") as fh:
            return "boot" + fh.read().strip()[:8]
    except Exception:
        return "boot" + time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())


def _read_json(path):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return None


def index_lines(mem):
    idx = _read_json(os.path.join(mem, "memory-index.json"))
    if not idx:
        return ["- no index built yet (memory-index.json absent)"]
    when = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(idx.get("built_at") or 0))
    return ["- indexed %d file(s), %d terms, built %s" % (idx.get("n") or 0, len(idx.get("df") or {}), when)]


def goal_lines(mem):
    data = _read_json(os.path.join(mem, "goals.json"))
    if data is None:
        return ["- no goals store (goals.json absent)"]
    out, watched = [], 0
    for g in data.get("goals") or []:
        if not g.get("watch") or g.get("status") != "open":
            continue
        watched += 1
        lr = g.get("last_result") or {}
        if not lr:
            out.append("- %s (%s): not checked yet" % (g.get("title") or "?", g.get("id") or "?"))
        else:
            at = time.strftime("%H:%MZ", time.gmtime(lr.get("at") or 0))
            out.append("- %s (%s): %s - %s at %s" % (
                g.get("title") or "?", g.get("id") or "?", lr.get("result") or "?", lr.get("detail") or "", at))
    if not watched:
        return ["- no open goal carries a watch"]
    return out


def writer_lines(mem):
    flag = os.environ.get("EDGE_SNAPSHOT_WRITE")
    state = "on (EDGE_SNAPSHOT_WRITE=1)" if flag == "1" else "off (EDGE_SNAPSHOT_WRITE is not 1)"
    out = ["- writer is %s" % state]
    logged = [l for l in tail(os.path.join(mem, "session-logs", "save_loop.log"), 400)
              if "edge snapshot" in l.lower()]
    if logged:
        out.append("- save loop said: %s" % logged[-1].strip()[:160])
    else:
        out.append("- save loop has not logged an edge snapshot line yet (state above is from the env)")
    return out


def tail(path, n):
    try:
        with open(path, encoding="utf-8", errors="ignore") as fh:
            return fh.readlines()[-n:]
    except Exception:
        return []


TICK_RE = re.compile(r"=== save-loop tick (\S+) ===")


def error_lines(mem):
    """Errors with the tick they happened in.

    Without the tick an old failure reads as a current one, which is the same lie as a clean
    line covering a broken step. Each message is deduped with a count and the tick it was last
    seen in, and the newest tick is printed so a stale error is obvious at a glance.
    """
    path = os.path.join(mem, "session-logs", "save_loop.log")
    lines = tail(path, 400)
    if not lines:
        return ["- no save_loop.log yet (nothing to judge)"]
    tick, entries = "unknown", []
    for line in lines:
        m = TICK_RE.search(line)
        if m:
            tick = m.group(1)
            continue
        if ERROR_RE.search(line):
            entries.append((tick, line.strip()))
    if not entries:
        return ["- none in the last 400 save-loop lines"]
    agg = {}
    for t, msg in entries:
        key = re.sub(r"\d+", "N", msg)[:120]
        rec = agg.setdefault(key, {"msg": msg, "ticks": [], "n": 0})
        rec["n"] += 1
        rec["ticks"].append(t)
    out = ["- x%d, last seen in tick %s: %s" % (v["n"], v["ticks"][-1], v["msg"][:180])
           for v in list(agg.values())[-6:]]
    out.append("- newest tick in the log: %s" % entries[-1][0])
    return out


def router_lines(mem):
    dirs = [os.path.join(mem, "runtime"), os.environ.get("HERMES_HOME") or "", "/opt/data/runtime"]
    served, ledger = None, None
    for d in dirs:
        if not d:
            continue
        p = os.path.join(d, "last_served.json")
        if served is None and os.path.isfile(p):
            served = _read_json(p)
        if ledger is None:
            today = os.path.join(d, "usage-%s.jsonl" % time.strftime("%Y-%m-%d"))
            if os.path.isfile(today):
                ledger = today
    out = []
    if served:
        out.append("- served: model=%s provider=%s key=%s group=%s fallback_from=%s" % (
            served.get("model"), served.get("provider"), served.get("key"),
            served.get("group"), served.get("fallback_from") or "none"))
    else:
        out.append("- no turn served yet in this session (last_served.json absent)")
    if ledger:
        rows = tail(ledger, 40)
        counts = {}
        for r in rows:
            try:
                rec = json.loads(r)
            except Exception:
                continue
            k = (rec.get("kind") or "?", rec.get("provider") or "?")
            counts[k] = counts.get(k, 0) + 1
        if counts:
            out.append("- ledger today: " + ", ".join("%s/%s x%d" % (k[0], k[1], v) for k, v in sorted(counts.items())))
    return out


def build(mem=None):
    mem = mem or mem_dir()
    stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    parts = [
        "# Boot report %s" % stamp,
        "",
        "session: %s  run: %s" % (session_id(), os.environ.get("GITHUB_RUN_ID") or "unknown"),
        "",
        "## memory index",
        *index_lines(mem),
        "",
        "## goal checks",
        *goal_lines(mem),
        "",
        "## snapshot writer",
        *writer_lines(mem),
        "",
        "## save loop errors",
        *error_lines(mem),
        "",
        "## model that answered",
        *router_lines(mem),
        "",
    ]
    text = "\n".join(parts)
    if len(text.encode("utf-8")) > CAP_BYTES:
        text = text.encode("utf-8")[:CAP_BYTES].decode("utf-8", "ignore") + "\n[truncated at %d bytes]\n" % CAP_BYTES
    return text


def write(mem=None, refresh=False):
    mem = mem or mem_dir()
    d = logs_dir(mem)
    path = os.path.join(d, "boot-%s.md" % session_id())
    if os.path.exists(path) and not refresh:
        return path, False
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(build(mem))
    prune(d)
    return path, True


def prune(d, keep=KEEP):
    reports = sorted(f for f in os.listdir(d) if f.startswith("boot-") and f.endswith(".md"))
    for name in reports[:-keep]:
        try:
            os.remove(os.path.join(d, name))
        except Exception:
            pass
    return len(reports)


def main(argv):
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    wp = sub.add_parser("write")
    wp.add_argument("--mem")
    wp.add_argument("--refresh", action="store_true")
    sp = sub.add_parser("show")
    sp.add_argument("--mem")
    ns = ap.parse_args(argv[1:])
    if ns.cmd == "show":
        print(build(ns.mem))
        return 0
    path, wrote = write(ns.mem, ns.refresh)
    print("boot report %s: %s" % ("written" if wrote else "already exists", path))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
