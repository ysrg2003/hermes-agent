#!/usr/bin/env python3
"""Offline proofs for goals and watches. No network."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import goals as G  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else " " + str(detail)))
    if not cond:
        FAILS.append(name)


with tempfile.TemporaryDirectory() as tmp:
    path = os.path.join(tmp, "goals.json")
    d = G.load(path)
    g1 = G.add(d, "ship the edge path", due="2026-12-20")
    g2 = G.add(d, "feed parses", watch="ics_parses", url="https://x/feed.ics")
    G.save(d, path)

    back = G.load(path)
    check("round trip keeps both goals", len(back["goals"]) == 2, back)
    check("ids are stable and sequential", [g["id"] for g in back["goals"]] == ["g1", "g2"])

    check("a watch with no check yet says so", "not checked yet" in G.report(back))
    check("a plain goal shows its due date", "due 2026-12-20" in G.report(back))

    # a check that cannot run must record unknown, never ok
    g = G.find(back, "g2")
    res, detail = G.run_watch(dict(g, url="http://127.0.0.1:9/none"))
    check("an unreachable watch is unknown, not ok", res == "unknown", (res, detail))

    g["last_result"] = {"result": "failed", "detail": "HTTP 500", "at": 1}
    check("a failed watch is shown as failed", "watch: failed (HTTP 500)" in G.report(back))

    G.find(back, "g1")["status"] = "done"
    check("a done goal leaves the report", "ship the edge path" not in G.report(back))
    check("the watch goal stays", "feed parses" in G.report(back))

    try:
        G.add(back, "bad", watch="carrier_pigeon")
        check("an unknown watch kind is refused", False)
    except ValueError:
        check("an unknown watch kind is refused", True)

print()
if FAILS:
    print("%d FAILED: %s" % (len(FAILS), ", ".join(FAILS)))
    sys.exit(1)
print("all cases pass")
