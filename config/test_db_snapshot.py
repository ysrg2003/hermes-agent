#!/usr/bin/env python3
"""Prove the vault snapshot keeps committed WAL data, and that it cannot leak another chat.

This is a recovery check, not an incident: it answers "if we restored from the vault, would the
turn the writer just read still be there?" with a scratch database, never with real traffic.
"""
import os
import sqlite3
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import db_snapshot as D  # noqa: E402
import kv_snapshot as K  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else " " + str(detail)))
    if not cond:
        FAILS.append(name)


def build(path):
    c = sqlite3.connect(path)
    c.execute("PRAGMA journal_mode=WAL")
    c.execute("CREATE TABLE sessions (id TEXT PRIMARY KEY, chat_id TEXT, started_at REAL, last_activity_at REAL)")
    c.execute("""CREATE TABLE messages (id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT,
                 role TEXT, content TEXT, timestamp REAL, active INTEGER DEFAULT 1,
                 compacted INTEGER DEFAULT 0, platform_message_id TEXT)""")
    c.execute("INSERT INTO sessions VALUES ('S-his','900',100,100)")
    c.execute("INSERT INTO sessions VALUES ('S-other','555',100,100)")
    c.execute("INSERT INTO messages (session_id, role, content, timestamp, platform_message_id) "
              "VALUES ('S-his','assistant','the reply he got',100,1198)")
    c.commit()
    return c  # keep the connection OPEN: this is the live-writer case


with tempfile.TemporaryDirectory() as d:
    src = os.path.join(d, "state.db")
    conn = build(src)

    # A committed turn written while the connection stays open: it lives in the -wal, not yet
    # in the main file. This is exactly the data a plain file copy can lose.
    conn.execute("INSERT INTO messages (session_id, role, content, timestamp) "
                 "VALUES ('S-his','user','his message after the last checkpoint',200)")
    conn.commit()
    wal = os.path.getsize(src + "-wal") if os.path.exists(src + "-wal") else 0
    check("the committed turn is sitting in the WAL, not the main file", wal > 0, wal)

    plain = os.path.join(d, "plain-copy.db")
    with open(src, "rb") as fh, open(plain, "wb") as out:
        out.write(fh.read())
    c2 = sqlite3.connect("file:%s?mode=ro" % plain, uri=True)
    try:
        n = c2.execute("SELECT COUNT(*) FROM messages WHERE content LIKE '%after the last checkpoint%'").fetchone()[0]
    except sqlite3.OperationalError:
        # Even the schema can still be in the WAL, which is a stronger version of the same loss.
        n = 0
    finally:
        c2.close()
    check("a plain file copy loses the uncheckpointed turn (the bug this fixes)", n == 0, n)

    snap = os.path.join(d, "snapshot.db")
    pages, size = D.snapshot(src, snap)
    check("the snapshot is a real file", pages > 0 and size > 0, (pages, size))
    check("no sidecars are left beside the snapshot",
          not os.path.exists(snap + "-wal") and not os.path.exists(snap + "-shm"))

    c3 = sqlite3.connect("file:%s?mode=ro" % snap, uri=True)
    try:
        got = c3.execute("SELECT COUNT(*) FROM messages WHERE content LIKE '%after the last checkpoint%'").fetchone()[0]
        other = c3.execute("SELECT COUNT(*) FROM messages WHERE session_id='S-other'").fetchone()[0]
    finally:
        c3.close()
    check("the uncheckpointed turn survives into the snapshot", got == 1, got)

    # Restore fidelity: the writer reads the snapshot exactly as it reads the live store, and
    # another chat's turns must never appear in his chat's payload.
    conn.execute("INSERT INTO messages (session_id, role, content, timestamp) "
                 "VALUES ('S-other','user','another chat private question',210)")
    conn.commit()
    D.snapshot(src, snap)
    sid, turns, err = K.turns_from_state_db(snap, 900, since_ts=150.0, outgoing_msg_id=1198)
    texts = [t["text"] for t in turns]
    check("the snapshot still binds his chat by the outgoing message", sid == "S-his" and not err, (sid, err))
    check("another chat's turn is not in his payload",
          all("another chat private question" not in t for t in texts), texts)
    check("his own later turn is in the payload",
          any("after the last checkpoint" in t for t in texts), texts)

    conn.close()

print()
if FAILS:
    print("%d FAILED: %s" % (len(FAILS), ", ".join(FAILS)))
    sys.exit(1)
print("all cases pass")
