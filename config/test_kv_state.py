#!/usr/bin/env python3
"""Offline proofs for reading snapshot turns from the gateway's own state.db."""
import os
import sqlite3
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kv_snapshot as K  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else " " + str(detail)))
    if not cond:
        FAILS.append(name)


def make_db(path):
    c = sqlite3.connect(path)
    c.execute("CREATE TABLE sessions (id TEXT PRIMARY KEY, chat_id TEXT, started_at REAL, last_activity_at REAL)")
    c.execute("""CREATE TABLE messages (id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT,
                 role TEXT, content TEXT, timestamp REAL, active INTEGER DEFAULT 1,
                 compacted INTEGER DEFAULT 0)""")
    c.execute("INSERT INTO sessions VALUES ('S-old','900',100,100)")
    c.execute("INSERT INTO sessions VALUES ('S-new','900',200,300)")
    c.execute("INSERT INTO sessions VALUES ('S-other','555',200,300)")
    rows = [
        ("S-new", "user", "old turn before the watermark", 150, 1, 0),
        ("S-new", "user", "my key is sk-abcdefghijklmnopqrstuvwx1234 by mistake", 250, 1, 0),
        ("S-new", "assistant", "noted, I will not repeat it", 251, 1, 0),
        ("S-new", "tool", "tool output must never be a turn", 252, 1, 0),
        ("S-new", "assistant", "", 253, 1, 0),
        ("S-new", "user", "inactive turn", 254, 0, 0),
        ("S-new", "user", "compacted turn", 255, 1, 1),
        ("S-new", "user", "after the watermark", 260, 1, 0),
        ("S-other", "user", "another chat", 300, 1, 0),
    ]
    c.executemany("INSERT INTO messages (session_id, role, content, timestamp, active, compacted) VALUES (?,?,?,?,?,?)", rows)
    c.commit()
    c.close()


with tempfile.TemporaryDirectory() as d:
    db = os.path.join(d, "state.db")
    make_db(db)

    sid, turns, err = K.turns_from_state_db(db, 900, since_ts=200.0)
    check("newest session for the chat is used", sid == "S-new", sid)
    check("no error on a healthy read", err is None, err)
    texts = [t["text"] for t in turns]
    check("turns older than the watermark are excluded", all("old turn" not in t for t in texts), texts)
    check("tool messages are never turns", all("tool output" not in t for t in texts), texts)
    check("empty content is skipped", all(t for t in texts))
    check("inactive and compacted turns are skipped",
          all("inactive" not in t and "compacted" not in t for t in texts), texts)
    check("only this chat's session is read", all("another chat" not in t for t in texts))
    check("a secret in a turn is redacted", all("sk-abcdefghijklmnopqrstuvwx1234" not in t for t in texts), texts)
    check("the newest turn is present", any("after the watermark" in t for t in texts), texts)

    sid, turns, err = K.turns_from_state_db(db, 900, since_ts=99999.0)
    check("nothing newer than the watermark refuses", err is not None and not turns, (err, turns))
    check("the refusal names the reason", "no turn newer" in (err or ""), err)

    sid, turns, err = K.turns_from_state_db(db, 12345, since_ts=0.0)
    check("a chat with no session refuses", err is not None and "no session for chat" in err, err)

    sid, turns, err = K.turns_from_state_db(os.path.join(d, "missing.db"), 900)
    check("a missing database refuses instead of raising", err is not None, err)

    # A newer session that names the chat only in session_key must still be found.
    c = sqlite3.connect(db)
    c.execute("ALTER TABLE sessions ADD COLUMN session_key TEXT")
    c.execute("INSERT INTO sessions (id, chat_id, started_at, last_activity_at, session_key) "
              "VALUES ('S-key','telegram:900',400,400,'telegram:900')")
    c.execute("INSERT INTO messages (session_id, role, content, timestamp) VALUES ('S-key','user','keyed turn',401)")
    c.commit(); c.close()
    sid, turns, err = K.turns_from_state_db(db, 900, since_ts=400.5)
    check("a session naming the chat only in session_key is found", sid == "S-key", (sid, err))

    sid, turns, err = K.turns_from_state_db(db, 900, since_ts=200.0, max_turns=1)
    check("max_turns caps the payload", len(turns) == 1, len(turns))

print()
if FAILS:
    print("%d FAILED: %s" % (len(FAILS), ", ".join(FAILS)))
    sys.exit(1)
print("all cases pass")

# --- candidate measurement: the live store must win over a stale synced copy -----------------
with tempfile.TemporaryDirectory() as d:
    live = os.path.join(d, "live.db")
    stale = os.path.join(d, "stale.db")
    make_db(live)
    make_db(stale)
    c = sqlite3.connect(live)
    c.execute("INSERT INTO messages (session_id, role, content, timestamp) VALUES ('S-new','user','live turn one',500)")
    c.execute("INSERT INTO messages (session_id, role, content, timestamp) VALUES ('S-new','assistant','live turn two',501)")
    c.commit(); c.close()

    f_live = K.db_facts(live, since_ts=400.0)
    f_stale = K.db_facts(stale, since_ts=400.0)
    check("facts report size and mtime", f_live["size"] > 0 and f_live["mtime"].endswith("Z"), f_live)
    check("facts count the turns after the watermark", f_live["newer_messages"] == 2, f_live)
    check("a stale copy shows zero newer turns", f_stale["newer_messages"] == 0, f_stale)
    check("a missing file returns None instead of raising", K.db_facts(os.path.join(d, "nope.db")) is None)

    chosen, _ = K.choose_state_db(900, since_ts=400.0, candidates=[stale, live])
    check("the store with live turns wins", chosen == live, chosen)
    chosen, _ = K.choose_state_db(900, since_ts=400.0, candidates=[os.path.join(d, "nope.db")])
    check("no candidate at all chooses nothing", chosen is None, chosen)

# --- the gateway index names a session that carries no chat column ---------------------------
with tempfile.TemporaryDirectory() as d:
    db = os.path.join(d, "state.db")
    make_db(db)
    c = sqlite3.connect(db)
    # A live "local-" session with no chat_id at all, exactly like production.
    c.execute("INSERT INTO sessions (id, chat_id, started_at, last_activity_at) VALUES ('local-abc',NULL,900,900)")
    c.execute("INSERT INTO messages (session_id, role, content, timestamp) VALUES ('local-abc','user','live local turn',901)")
    c.commit(); c.close()

    sid, turns, err = K.turns_from_state_db(db, 900, since_ts=900.5)
    check("without the index the local session is invisible (the production bug)",
          err is not None and not turns, (sid, err))

    sid, turns, err = K.turns_from_state_db(db, 900, since_ts=900.5, preferred_session="local-abc")
    check("the index-named session is used even with no chat column", sid == "local-abc" and not err, (sid, err))
    check("its turns are the ones returned",
          turns and "live local turn" in turns[0]["text"], turns)

    sid, turns, err = K.turns_from_state_db(db, 900, since_ts=0.0, preferred_session="not-in-db")
    check("an index naming a session this store lacks falls back and still proves chat",
          sid in ("S-new", "S-key"), (sid, err))

# --- binding by the bot's own last outgoing message -------------------------------------------
with tempfile.TemporaryDirectory() as d:
    db = os.path.join(d, "state.db")
    make_db(db)
    c = sqlite3.connect(db)
    c.execute("ALTER TABLE messages ADD COLUMN platform_message_id TEXT")
    # The reply the bot actually sent, recorded in a session the index does not name.
    c.execute("INSERT INTO sessions (id, chat_id, started_at, last_activity_at) VALUES ('local-reply',NULL,1000,1000)")
    c.execute("INSERT INTO messages (session_id, role, content, timestamp, platform_message_id) "
              "VALUES ('local-reply','assistant','the reply the bot sent',1000,1198)")
    c.execute("INSERT INTO messages (session_id, role, content, timestamp) VALUES ('local-reply','user','his next message',1100)")
    c.commit(); c.close()

    conn = sqlite3.connect("file:%s?mode=ro" % db, uri=True)
    conn.row_factory = sqlite3.Row
    sid, how = K.session_by_outgoing(conn, 1198, 1000.0)
    conn.close()
    check("the session that wrote the outgoing message is found by its id", sid == "local-reply", (sid, how))
    check("the binding names how it was made", "message id" in (how or ""), how)

    sid, turns, err = K.turns_from_state_db(db, 900, since_ts=1000.0, outgoing_msg_id=1198)
    check("the outgoing-message binding is used before the chat match",
          sid == "local-reply" and not err, (sid, err))
    check("its later turns come back", turns and any("his next message" in t["text"] for t in turns), turns)

    # A message id the store does not know falls back to the assistant turn near the timestamp.
    sid2, how2 = K.session_by_outgoing(
        sqlite3.connect("file:%s?mode=ro" % db, uri=True), 424242, 1000.0)
    check("an unknown id falls back to the assistant turn at that moment", sid2 == "local-reply", (sid2, how2))

print()
if FAILS:
    print("%d FAILED: %s" % (len(FAILS), ", ".join(FAILS)))
    sys.exit(1)
print("all cases pass (with candidate selection, index binding and outgoing-message binding)")
