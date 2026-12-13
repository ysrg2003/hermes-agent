#!/bin/bash
# Dump the gateway's session database schema, read-only, so the edge snapshot writer can be
# wired to a real column instead of a guess. It writes a file and prints one line; it never
# prints message contents, and it opens the database with mode=ro so it cannot change it.
set -u
OUT=".hermes-memory/session-logs/state-schema.txt"
mkdir -p .hermes-memory/session-logs
python3 - "$OUT" <<'PY' 2>&1 | tail -3
import os, sqlite3, sys
out = sys.argv[1]
cands = [".hermes-memory/.hermes/state.db", ".hermes-memory/state.db", "/opt/data/.hermes/state.db"]
lines = []
found = [p for p in cands if os.path.exists(p)]
lines.append("candidates: %s" % (found or "none of %s" % cands))
for p in found:
    lines.append("=== %s (%d bytes)" % (p, os.path.getsize(p)))
    try:
        c = sqlite3.connect("file:%s?mode=ro" % p, uri=True)
        tables = [r[0] for r in c.execute("select name from sqlite_master where type='table'")]
        for t in tables:
            sql = c.execute("select sql from sqlite_master where name=?", (t,)).fetchone()[0]
            lines.append("\nTABLE %s\n%s" % (t, sql))
            try:
                lines.append("rows: %d" % c.execute("select count(*) from %s" % t).fetchone()[0])
            except Exception as e:
                lines.append("rows: err %r" % (e,))
    except Exception as e:
        lines.append("open failed: %r" % (e,))
open(out, "w", encoding="utf-8").write("\n".join(lines) + "\n")
print("state_inspect: wrote %s (%d lines, %d db)" % (out, len(lines), len(found)))
summary = os.environ.get("GITHUB_STEP_SUMMARY")
if summary:
    with open(summary, "a", encoding="utf-8") as fh:
        fh.write("### session state schema (read-only)\n```\n" + "\n".join(lines)[:12000] + "\n```\n")
PY
