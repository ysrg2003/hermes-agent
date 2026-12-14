#!/usr/bin/env python3
"""Offline proofs for the boot report. Every section must state what it could not read."""
import json
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import boot_report as B  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else " " + str(detail)))
    if not cond:
        FAILS.append(name)


with tempfile.TemporaryDirectory() as mem:
    os.makedirs(os.path.join(mem, "session-logs"))

    # Empty memory dir: every section says so instead of looking clean.
    text = B.build(mem)
    check("missing index is stated", "no index built yet" in text, text[:200])
    check("missing goals store is stated", "no goals store" in text)
    check("missing router state is stated", "no turn served yet" in text)
    check("missing save log is stated", "no save_loop.log yet" in text)

    # Index + goals + writer line + errors.
    json.dump({"built_at": time.time(), "n": 19, "df": {"a": 1, "b": 2}}, open(os.path.join(mem, "memory-index.json"), "w"))
    json.dump({"goals": [
        {"id": "g1", "title": "Feed", "status": "open", "watch": {"kind": "ics_parses"},
         "last_result": {"result": "ok", "detail": "icalendar marker present: True", "at": time.time()}},
        {"id": "g2", "title": "Page", "status": "open", "watch": {"kind": "http_ok"},
         "last_result": {"result": "unknown", "detail": "unreachable: URLError", "at": time.time()}},
        {"id": "g3", "title": "Closed", "status": "done", "watch": {"kind": "http_ok"}},
    ]}, open(os.path.join(mem, "goals.json"), "w"))
    with open(os.path.join(mem, "session-logs", "save_loop.log"), "w") as fh:
        fh.write("=== save-loop tick 2026-12-14T01:00:00Z ===\n")
        fh.write("tick: ok\nedge snapshot: off (EDGE_SNAPSHOT_WRITE is not 1)\n")
        fh.write("profile save rc=1\n")
        fh.write("=== save-loop tick 2026-12-14T02:00:00Z ===\n")
        fh.write("goals check rc=1\n")
    os.environ.pop("EDGE_SNAPSHOT_WRITE", None)
    text = B.build(mem)
    check("index line carries the count", "indexed 19 file(s)" in text, text)
    check("ok goal is reported", "Feed (g1): ok" in text)
    check("unknown goal is reported as unknown", "Page (g2): unknown" in text)
    check("a closed goal is not reported", "Closed" not in text)
    check("writer off is stated", "writer is off" in text)
    check("the save loop's own line is quoted", "edge snapshot: off" in text)
    check("an error line is surfaced", "goals check rc=1" in text)
    check("each error carries the tick it happened in",
          "last seen in tick 2026-12-14T02:00:00Z: goals check rc=1" in text, text)
    check("an older error keeps its own tick, so it cannot read as current",
          "last seen in tick 2026-12-14T01:00:00Z: profile save rc=1" in text)
    check("the newest tick is printed", "newest tick in the log: 2026-12-14T02:00:00Z" in text)

    os.environ["EDGE_SNAPSHOT_WRITE"] = "1"
    check("writer on is stated", "writer is on" in text or "writer is on" in B.build(mem))
    os.environ.pop("EDGE_SNAPSHOT_WRITE")

    # Router: served record plus ledger tally.
    rt = os.path.join(mem, "runtime")
    os.makedirs(rt)
    json.dump({"model": "llama-3.3-70b", "provider": "groq", "key": "GROQ_API_KEY_2",
               "group": "groq-70b", "fallback_from": "gemini (gemini)"},
              open(os.path.join(rt, "last_served.json"), "w"))
    today = os.path.join(rt, "usage-%s.jsonl" % time.strftime("%Y-%m-%d"))
    with open(today, "w") as fh:
        fh.write(json.dumps({"kind": "attempt", "provider": "gemini"}) + "\n")
        fh.write(json.dumps({"kind": "served", "provider": "groq"}) + "\n")
    text = B.build(mem)
    check("served model is reported", "served: model=llama-3.3-70b provider=groq" in text)
    check("fallback source is reported", "fallback_from=gemini" in text)
    check("ledger tally is reported", "attempt/gemini x1" in text and "served/groq x1" in text)

    # Cap: a huge log cannot make the report unbounded.
    with open(os.path.join(mem, "session-logs", "save_loop.log"), "a") as fh:
        fh.write(("ERROR " + "x" * 300 + "\n") * 500)
    text = B.build(mem)
    check("report stays under the cap", len(text.encode()) <= B.CAP_BYTES + 60, len(text.encode()))

    # One report per session, refreshed in place, and old ones pruned.
    os.environ["GITHUB_RUN_ID"] = "999"
    p1, wrote1 = B.write(mem)
    p2, wrote2 = B.write(mem)
    check("first write creates the report", wrote1 and os.path.isfile(p1))
    check("a second tick does not create a second file", p2 == p1 and not wrote2)
    _, wrote3 = B.write(mem, refresh=True)
    check("refresh rewrites the same path", wrote3 and os.path.isfile(p1))
    for i in range(25):
        open(os.path.join(mem, "session-logs", "boot-old-%02d.md" % i), "w").write("x")
    B.prune(os.path.join(mem, "session-logs"))
    left = [f for f in os.listdir(os.path.join(mem, "session-logs")) if f.startswith("boot-")]
    check("old reports are pruned to the keep limit", len(left) <= B.KEEP, len(left))
    os.environ.pop("GITHUB_RUN_ID")

print()
if FAILS:
    print("%d FAILED: %s" % (len(FAILS), ", ".join(FAILS)))
    sys.exit(1)
print("all cases pass")
