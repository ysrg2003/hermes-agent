#!/usr/bin/env python3
"""How long a message actually waits inside a live session.

Reads the gateway's own store (state.db) read-only and reports the gap between each user turn
and the assistant turn that followed it. With a session already running, that gap IS the wait a
message experiences: no boot, no dispatch, no cold start, just the turn itself. It is a
measurement, not a target.

Nothing here writes: the store is opened mode=ro, and every failure prints one line and exits 0
so a save-loop tick can never be broken by a measurement.
"""
import json
import os
import sqlite3
import statistics
import sys
import time

CANDIDATES = [
    ".hermes-memory/state.db",
    ".hermes-memory/.hermes/state.db",
    os.path.join(os.environ.get("HERMES_HOME") or "/opt/data", ".hermes/state.db"),
]

MIN_GAP = 0.5
MAX_GAP = 1800.0


def pick(paths):
    best = None
    for p in paths:
        if not p or not os.path.isfile(p):
            continue
        try:
            conn = sqlite3.connect("file:%s?mode=ro" % p, uri=True, timeout=10)
            conn.execute("SELECT 1 FROM messages LIMIT 1").fetchone()
            conn.close()
        except Exception:
            continue
        mtime = os.stat(p).st_mtime
        if best is None or mtime > best[1]:
            best = (p, mtime)
    return best[0] if best else None


def rows_for(conn):
    cols = [r[1] for r in conn.execute("PRAGMA table_info(messages)").fetchall()]
    where = ["role IN ('user','assistant')", "content IS NOT NULL", "content != ''", "timestamp > 0"]
    if "active" in cols:
        where.append("active = 1")
    if "compacted" in cols:
        where.append("compacted = 0")
    sql = ("SELECT session_id, role, timestamp FROM messages WHERE " + " AND ".join(where)
           + " ORDER BY session_id, timestamp")
    return conn.execute(sql).fetchall()


def gaps(conn, limit_sessions=40):
    out = []
    per_session = {}
    for sid, role, ts in rows_for(conn):
        per_session.setdefault(sid, []).append((role, float(ts)))
    for sid, seq in list(per_session.items())[-limit_sessions:]:
        pending = None
        for role, ts in seq:
            if role == "user":
                pending = ts
            elif role == "assistant" and pending is not None:
                delta = ts - pending
                if MIN_GAP <= delta <= MAX_GAP:
                    out.append((sid, pending, ts, delta))
                pending = None
    return out


def summarise(pairs):
    if not pairs:
        return None
    deltas = sorted(p[3] for p in pairs)
    p90 = deltas[min(len(deltas) - 1, int(round(0.9 * (len(deltas) - 1))))]
    last = max(pairs, key=lambda p: p[2])
    return {
        "pairs": len(deltas),
        "median_s": round(statistics.median(deltas), 1),
        "p90_s": round(p90, 1),
        "max_s": round(max(deltas), 1),
        "last_turn": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(last[2])),
    }


def main(argv=None):
    argv = argv if argv is not None else sys.argv[1:]
    as_json = "--json" in argv
    paths = [a for a in argv if not a.startswith("--")] or CANDIDATES
    db = pick(paths)
    if not db:
        print("turn timing: no state.db with a messages table in %s" % ", ".join(paths))
        return 0
    try:
        conn = sqlite3.connect("file:%s?mode=ro" % db, uri=True, timeout=10)
        pairs = gaps(conn)
        conn.close()
    except Exception as exc:
        print("turn timing: unreadable (%s)" % type(exc).__name__)
        return 0
    s = summarise(pairs)
    if not s:
        print("turn timing: no user->assistant pair in %s" % db)
        return 0
    s["db"] = db
    if as_json:
        print(json.dumps(s))
    else:
        print("turn timing: pairs=%d median=%ss p90=%ss max=%ss last=%s (%s)"
              % (s["pairs"], s["median_s"], s["p90_s"], s["max_s"], s["last_turn"], db))
    return 0


if __name__ == "__main__":
    sys.exit(main())
