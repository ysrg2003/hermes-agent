#!/usr/bin/env python3
"""Write the edge context snapshot: the session's half of the fast path.

The worker's /snapshot endpoint stores what the edge gate reads. Nothing in this repo ever
wrote it, so every real chat would have answered "no_snapshot" for ever - the release tests
only passed because the workflow seeded the key itself.

Auth is DERIVED, not a second stored secret: HMAC-SHA256 of a fixed label keyed by the webhook
secret both sides already hold (the Telegram token). The derived value is never stored, and it
is not the webhook secret - leaking it gains an attacker nothing practical beyond the HMAC.

Usage (the save loop calls this after each save):
  python3 config/kv_snapshot.py --chat 12345 --watermark 678 \\
      --summary-file /tmp/summary.txt --turns-file /tmp/turns.json

The secret comes from TELEGRAM_TOKEN or TG_TOKEN in the environment. Nothing is printed
except a short status line: the token and the snapshot contents are never echoed.
"""
import argparse
import glob
import hashlib
import hmac
import json
import os
import re
import sys
import time
import urllib.request

LABEL = b"hermes-snapshot-v1"
DEFAULT_URL = "https://hermes-bridge.yousefghaben2003.workers.dev/snapshot"


def derived_token(secret):
    return hmac.new(secret.encode("utf-8"), LABEL, hashlib.sha256).hexdigest()


def push(snapshot, token, url=DEFAULT_URL, timeout=20):
    body = json.dumps(snapshot).encode("utf-8")
    # A real User-Agent matters: the worker sits behind Cloudflare, which answers a bare
    # python-urllib POST with 403 before the worker ever sees it. curl was getting through and
    # urllib was not, which is exactly what the first live run showed.
    req = urllib.request.Request(url, data=body, method="POST", headers={
        "Content-Type": "application/json",
        "User-Agent": "hermes-snapshot/1.0 (+https://github.com/ysrg2003/hermes-agent)",
        "x-snapshot-token": token})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read().decode("utf-8", "replace")[:200]
    except Exception as e:
        return 0, repr(e)[:200]


_HERE = os.path.dirname(os.path.abspath(__file__))
try:
    sys.path.insert(0, _HERE)
    from sanitize import PATTERNS as _SECRET_PATTERNS  # the same redaction the save loop uses
except Exception:  # a missing sanitizer must never stop redaction, so keep a local copy
    _SECRET_PATTERNS = [r"sk-[a-zA-Z0-9\-_]{20,}", r"AIza[0-9A-Za-z\-_]{30,}", r"gsk_[a-zA-Z0-9]{20,}",
                        r"ghp_[a-zA-Z0-9]{30,}", r"github_pat_[a-zA-Z0-9_]{30,}", r"hf_[a-zA-Z0-9]{20,}",
                        r"nvapi-[a-zA-Z0-9\-_]{20,}", r"\d{8,10}:[a-zA-Z0-9_-]{35}"]


def redact(text):
    """Strip anything shaped like a credential out of a turn before it can leave the session.

    The dump is a credential-bearing file by nature, but a person can also paste a key into a
    message body. Either way it must not reach the snapshot: the edge would then hold it in KV.
    """
    out = text or ""
    for pat in _SECRET_PATTERNS:
        out = re.sub(pat, "[REDACTED_SECRET]", out)
    return out


def session_for_chat(sessions_path, chat_id):
    """The session id the gateway itself records for this chat, or None.

    sessions.json maps "agent:main:telegram:dm:<chat>" to a session id. That is the only
    trustworthy link between a chat and a dump, and without it the dump's turns could belong
    to anybody.
    """
    try:
        with open(sessions_path, encoding="utf-8") as fh:
            data = json.load(fh)
    except Exception:
        return None
    for key, val in (data or {}).items():
        if not isinstance(val, dict):
            continue
        if str(key).endswith(":dm:%s" % chat_id) or str(val.get("session_key", "")).endswith(":dm:%s" % chat_id):
            sid = val.get("session_id")
            if sid:
                return str(sid)
    return None


def dump_meta(path):
    """(session_id, timestamp_string) from a dump - metadata only, never the messages."""
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except Exception:
        return None, None
    return data.get("session_id"), data.get("timestamp")


def _dump_epoch(ts):
    if not ts:
        return 0.0
    for fmt in ("%Y-%m-%dT%H:%M:%S.%f", "%Y-%m-%dT%H:%M:%S"):
        try:
            return time.mktime(time.strptime(ts[:26], fmt))
        except Exception:
            continue
    return 0.0


def watermark_from_sent_index(path):
    """(chat_id, watermark) from the gateway's own record of what it sent.

    In a private chat Telegram increments message ids for EVERY message in either direction, so
    the id immediately before an incoming message is the bot's own last outgoing one. That is
    what this returns, and it is the anchor the edge gate checks: incoming == watermark + 1.
    Reading only ids and timestamps - the text in this file is never touched.
    """
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    best = {}
    for k, v in (data or {}).items():
        chat, _, mid = str(k).partition(":")
        if not chat.isdigit() or not mid.isdigit():
            continue
        ts = (v or {}).get("ts") or 0
        cur = best.get(chat)
        if cur is None or ts > cur[0]:
            best[chat] = (ts, int(mid))
    if not best:
        return None, None, None
    chat = max(best, key=lambda c: best[c][0])
    return int(chat), best[chat][1], best[chat][0]


STATE_DB_CANDIDATES = (
    ".hermes-memory/state.db",
    ".hermes-memory/.hermes/state.db",
    os.path.join(os.environ.get("HOME") or "/opt/data", ".hermes", "state.db"),
    "/opt/data/.hermes/state.db",
)


def db_facts(path, since_ts=0.0):
    """What a state.db file actually holds, without reading any message text.

    The vault-synced copy and the gateway's live store are not necessarily the same file, and a
    stale copy looks exactly like a wrong query. These numbers tell them apart: mtime, size,
    session count, the newest session, and how many turns exist after the watermark.
    """
    try:
        st = os.stat(path)
    except Exception:
        return None
    facts = {"path": path, "size": st.st_size,
             "mtime": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(st.st_mtime)),
             "sessions": None, "newest_session": None, "newer_messages": None}
    try:
        import sqlite3
        conn = sqlite3.connect("file:%s?mode=ro" % path, uri=True, timeout=10)
        conn.row_factory = sqlite3.Row
        facts["sessions"] = conn.execute("SELECT COUNT(*) FROM sessions").fetchone()[0]
        cols = [r[1] for r in conn.execute("PRAGMA table_info(sessions)").fetchall()]
        order = "COALESCE(last_activity_at, started_at)" if "last_activity_at" in cols else "started_at"
        row = conn.execute("SELECT id FROM sessions ORDER BY %s DESC LIMIT 1" % order).fetchone()
        facts["newest_session"] = row["id"] if row else None
        facts["newer_messages"] = conn.execute(
            "SELECT COUNT(*) FROM messages WHERE timestamp >= ? AND role IN ('user','assistant')",
            (float(since_ts or 0),)).fetchone()[0]
        conn.close()
    except Exception as exc:
        facts["error"] = type(exc).__name__
    return facts


def choose_state_db(chat_id, since_ts=0.0, candidates=None):
    """(path, facts) for the store that actually holds the live turns.

    Every candidate is measured and printed, so the choice is evidence rather than an assumption.
    The winner is the file with the most turns after the watermark, newest mtime breaking a tie.
    """
    best, best_key = None, None
    for path in (candidates or STATE_DB_CANDIDATES):
        facts = db_facts(path, since_ts)
        if not facts:
            print("state.db candidate %s: absent" % path)
            continue
        print("state.db candidate %s: mtime=%s size=%s sessions=%s newest=%s newer=%s%s"
              % (path, facts["mtime"], facts["size"], facts["sessions"],
                 facts["newest_session"], facts["newer_messages"],
                 (" error=" + facts["error"]) if facts.get("error") else ""))
        key = (facts.get("newer_messages") or 0, facts.get("mtime") or "")
        if best_key is None or key > best_key:
            best, best_key = path, key
    return best, None


def _turns_for(conn, sid, since_ts, max_turns, max_chars, quiet=False):
    """(turns, error) for one session id, shared by both binding paths."""
    rows = conn.execute(
        "SELECT role, content, timestamp FROM messages "
        "WHERE session_id = ? AND active = 1 AND compacted = 0 "
        "AND role IN ('user', 'assistant') AND content IS NOT NULL AND content != '' "
        "AND timestamp >= ? ORDER BY timestamp ASC",
        (sid, float(since_ts or 0))).fetchall()
    turns = []
    for r in rows[-max_turns:]:
        text = (r["content"] or "").strip()
        if not text:
            continue
        turns.append({"role": r["role"], "text": redact(text[:max_chars])})
    if not turns:
        return [], "session %s has no turn newer than %s: refusing" % (sid, since_ts)
    return turns, None


def session_by_outgoing(conn, msg_id, ts, window=180.0):
    """The session that produced the bot's last outgoing message, or None.

    The strongest binding available: the sent index records the id and time of the bot's own
    last message to this chat, and state.db records which session wrote a message at that
    moment. A session named by chat id or by the session index can be stale - on 2026-12-14 the
    index still pointed at a 2026-12-03 session while the reply itself came from another one -
    but the session that actually wrote that message cannot be.
    """
    try:
        row = conn.execute(
            "SELECT session_id FROM messages WHERE CAST(platform_message_id AS TEXT) = ? "
            "ORDER BY timestamp DESC LIMIT 1", (str(msg_id),)).fetchone()
        if row and row[0]:
            return str(row[0]), "message id %s" % msg_id
    except Exception:
        pass
    if ts:
        try:
            row = conn.execute(
                "SELECT session_id, timestamp FROM messages WHERE role = 'assistant' "
                "AND ABS(timestamp - ?) <= ? ORDER BY ABS(timestamp - ?) ASC LIMIT 1",
                (float(ts), float(window), float(ts))).fetchone()
            if row and row[0]:
                return str(row[0]), "assistant turn at %s (+-%.0fs)" % (
                    time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(row[1])), window)
        except Exception:
            pass
    return None, None


def turns_from_state_db(db_path, chat_id, since_ts=0.0, max_turns=8, max_chars=800,
                        preferred_session=None, outgoing_msg_id=None):
    """(session_id, turns, error) read from the gateway's own session store.

    Request dumps are a debugging feature the agent does not write in production: on 2026-12-14
    the writer found none in any candidate directory, so the edge path could never have a real
    snapshot. state.db is the store the gateway itself uses, and it carries the binding that
    matters: sessions.chat_id names the chat, messages.session_id names the session. So the
    turns for THIS chat are provable without a dump file.

    Fail closed, exactly like the dump path: no session for the chat, or no message newer than
    the outgoing message the watermark came from, means nothing is written. Only ids and counts
    are ever printed; message text goes into the snapshot only after redaction.
    """
    try:
        import sqlite3
        conn = sqlite3.connect("file:%s?mode=ro" % db_path, uri=True, timeout=10)
    except Exception as exc:
        return None, [], "cannot open %s read-only: %s" % (db_path, type(exc).__name__)
    try:
        conn.row_factory = sqlite3.Row
        # The chat id is stored in more than one shape across the gateway's history (bare digits
        # in older rows, prefixed or suffixed in newer ones), and matching only the bare form
        # picked a session from 2026-12-03 while the live one was invisible. Match any column
        # that names the chat, take the newest, and say what matched so the next surprise is
        # visible instead of silent.
        # 1. the session that wrote the bot's last outgoing message: strongest binding.
        if outgoing_msg_id:
            sid_out, how = session_by_outgoing(conn, outgoing_msg_id, since_ts)
            if sid_out:
                turns, err = _turns_for(conn, sid_out, since_ts, max_turns, max_chars)
                if err is None:
                    print("state.db: session %s bound by %s for chat %s" % (sid_out, how, chat_id))
                    return sid_out, turns, None
                print("state.db: session %s bound by %s has no turn after the watermark"
                      % (sid_out, how))
        if preferred_session:
            # The gateway's own session index names the session that serves this chat. That is a
            # stronger binding than a name search: the live session in state.db is often a
            # "local-..." row that carries no chat column at all, so matching on chat_id alone
            # finds an old Telegram session and misses the conversation entirely.
            hit = conn.execute("SELECT id FROM sessions WHERE id = ?", (str(preferred_session),)).fetchone()
            if hit:
                print("state.db: session %s named by the gateway index for chat %s"
                      % (preferred_session, chat_id))
                turns, err = _turns_for(conn, str(preferred_session), since_ts, max_turns, max_chars)
                return str(preferred_session), turns, err
            print("state.db: the gateway index names session %s for chat %s but this store has no "
                  "such session" % (preferred_session, chat_id))
        needle = str(chat_id)
        cols = [r[1] for r in conn.execute("PRAGMA table_info(sessions)").fetchall()]
        # Only the columns this database actually has: the schema has changed over time, and a
        # query naming a column that is not there would fail closed for the wrong reason.
        name_cols = [c for c in ("chat_id", "session_key", "display_name") if c in cols]
        if not name_cols:
            return None, [], "sessions table names no chat column in %s" % db_path
        where = " OR ".join("%s = ? OR %s LIKE ?" % (c, c) for c in name_cols)
        params = []
        for _ in name_cols:
            params.extend([needle, "%" + needle + "%"])
        order = "COALESCE(last_activity_at, started_at)" if "last_activity_at" in cols else "started_at"
        rows = conn.execute(
            "SELECT id%s FROM sessions WHERE %s ORDER BY %s DESC LIMIT 3"
            % ("".join(", " + c for c in name_cols), where, order), params).fetchall()
        if not rows:
            return None, [], "no session for chat %s in %s" % (chat_id, db_path)
        row = rows[0]
        sid = row["id"]
        print("state.db: %d session(s) name chat %s; newest=%s by %s"
              % (len(rows), chat_id, sid,
                 " ".join("%s=%r" % (c, row[c]) for c in name_cols)))
        turns, err = _turns_for(conn, sid, since_ts, max_turns, max_chars, quiet=True)
        if err is None:
            return sid, turns, None
        if not turns:
            # Say where the turns actually are, so a wrong session is diagnosable from the log
            # instead of by guesswork. Ids, counts and timestamps only - never message text.
            try:
                total = conn.execute(
                    "SELECT COUNT(*) FROM messages WHERE timestamp >= ? AND role IN ('user','assistant')",
                    (float(since_ts or 0),)).fetchone()[0]
                recent = conn.execute(
                    "SELECT s.id, s.chat_id, COUNT(m.id) AS n FROM sessions s "
                    "LEFT JOIN messages m ON m.session_id = s.id AND m.timestamp >= ? "
                    "GROUP BY s.id ORDER BY COALESCE(s.last_activity_at, s.started_at) DESC LIMIT 3",
                    (float(since_ts or 0),)).fetchall()
                print("state.db: %d message(s) newer than the watermark across all sessions" % total)
                for r in recent:
                    print("state.db: newest session %s chat_id=%r turns_after_watermark=%d"
                          % (r["id"], r["chat_id"], r["n"]))
            except Exception as exc:
                print("state.db: diagnostic failed: %s" % type(exc).__name__)
            return sid, [], "session %s has no turn newer than %s: refusing" % (sid, since_ts)
        return sid, turns, None
    except Exception as exc:
        return None, [], "state.db read failed: %s" % type(exc).__name__
    finally:
        try:
            conn.close()
        except Exception:
            pass


def newest_dump(sessions_dir):
    files = glob.glob(os.path.join(sessions_dir, "request_dump_*.json"))
    if not files:
        return None
    return max(files, key=os.path.getmtime)


def turns_from_dump(path, limit=6):
    """The last few real turns from a request dump.

    Only request.body.messages is read. The dump also carries request headers, and those can
    contain provider credentials - nothing outside the messages array is touched, and nothing
    read here is ever printed.
    """
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    msgs = (((data.get("request") or {}).get("body") or {}).get("messages")) or []
    turns = []
    for m in msgs:
        if not isinstance(m, dict) or m.get("role") not in ("user", "assistant"):
            continue
        c = m.get("content")
        if isinstance(c, str) and c.strip():
            turns.append({"role": m["role"], "text": c.strip()})
        elif isinstance(c, list):
            parts = [x.get("text") for x in c if isinstance(x, dict) and isinstance(x.get("text"), str)]
            if parts:
                turns.append({"role": m["role"], "text": " ".join(parts).strip()})
    return turns[-limit:]


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("--chat")
    ap.add_argument("--watermark", type=int)
    ap.add_argument("--from-sent-index", action="store_true",
                    help="take chat and watermark from state/rich_sent_index.json (the bot's own last outgoing id)")
    ap.add_argument("--sent-index", default="state/rich_sent_index.json")
    ap.add_argument("--sessions-index", default="sessions/sessions.json")
    ap.add_argument("--enable-write", action="store_true",
                    help="required: the writer is off by default so a boot cannot switch it on")
    ap.add_argument("--summary-file")
    ap.add_argument("--turns-file")
    ap.add_argument("--url", default=DEFAULT_URL)
    ap.add_argument("--from-dumps", action="store_true",
                    help="take the last turns from the newest request dump in --sessions-dir")
    ap.add_argument("--sessions-dir", default="sessions")
    ap.add_argument("--from-state-db", action="store_true",
                    help="take the turns from the gateway's state.db instead of request dumps")
    ap.add_argument("--state-db", default="auto",
                    help="path to state.db, or 'auto' to measure every candidate and pick the "
                         "one holding the live turns")
    ap.add_argument("--max-turns", type=int, default=8)
    a = ap.parse_args(argv[1:])

    secret = os.environ.get("TELEGRAM_TOKEN") or os.environ.get("TG_TOKEN") or ""
    if not secret:
        print("no secret in the environment (TELEGRAM_TOKEN/TG_TOKEN): refusing to send")
        return 2

    # Off by default. A session boot cannot enable this by accident: it takes the explicit
    # flag, and the save loop only passes it when EDGE_SNAPSHOT_WRITE=1 is set in the env.
    if not a.enable_write or os.environ.get("EDGE_SNAPSHOT_WRITE") != "1":
        print("writer disabled: pass --enable-write with EDGE_SNAPSHOT_WRITE=1 (off by default)")
        return 4

    chat, watermark = a.chat, a.watermark
    wm_ts = None
    if a.from_sent_index:
        chat, watermark, wm_ts = watermark_from_sent_index(a.sent_index)
        if chat is None:
            print("sent index empty or unreadable at %s: refusing to send" % a.sent_index)
            return 3
        print("watermark from sent index: chat=%s id=%s ts=%s" % (chat, watermark, wm_ts))
    if not chat or watermark is None:
        print("need --chat and --watermark, or --from-sent-index")
        return 2

    summary = ""
    if a.summary_file:
        with open(a.summary_file, encoding="utf-8") as fh:
            summary = fh.read()[:4000]
    turns = []
    if a.from_state_db:
        db_path = a.state_db
        if db_path == "auto":
            db_path, _ = choose_state_db(chat, since_ts=wm_ts or 0.0)
            if not db_path:
                print("no state.db candidate exists: refusing")
                return 5
            print("state.db chosen: %s" % db_path)
        named = session_for_chat(a.sessions_index, chat) if a.sessions_index else None
        if named:
            print("gateway index names session %s for chat %s" % (named, chat))
        sid, turns, err = turns_from_state_db(db_path, chat, since_ts=wm_ts or 0.0,
                                              max_turns=a.max_turns, preferred_session=named,
                                              outgoing_msg_id=watermark)
        if err:
            print(err + ": refusing to send an empty or unproven snapshot")
            return 5
        print("provenance ok: state.db session=%s chat=%s turns=%d" % (sid, chat, len(turns)))
    if a.from_dumps:
        path = newest_dump(a.sessions_dir)
        if not path:
            print("no request dump found in %s: refusing to send an empty snapshot" % a.sessions_dir)
            return 3
        a._dump_path = path
        turns = turns_from_dump(path)
        print("dump read: %s (%d turns)" % (os.path.basename(path), len(turns)))
    if a.turns_file:
        with open(a.turns_file, encoding="utf-8") as fh:
            data = json.load(fh)
        turns = data if isinstance(data, list) else data.get("turns", [])

    # Provenance, fail closed. The watermark came from the sent index; the turns came from a
    # dump. Unless the dump names the same session the gateway records for THIS chat, and was
    # written at or after the outgoing message the watermark came from, those turns are not
    # provably this conversation and nothing is written. A missing snapshot costs a hand-off;
    # a wrong one costs another conversation's content on the edge.
    if a.from_dumps:
        sid, ts = dump_meta(a._dump_path)
        want = session_for_chat(a.sessions_index, chat)
        if not want:
            print("no session recorded for chat %s in %s: refusing (cannot prove provenance)"
                  % (chat, a.sessions_index))
            return 5
        if not sid or str(sid) != str(want):
            print("dump session %r does not match session %r for chat %s: refusing"
                  % (sid, want, chat))
            return 5
        dep = _dump_epoch(ts)
        if wm_ts and dep and dep + 1 < float(wm_ts):
            print("dump is older (%s) than the outgoing message (%s): refusing" % (ts, wm_ts))
            return 5
        print("provenance ok: dump session=%s matches chat=%s" % (sid, chat))

    turns = [{"role": t["role"], "text": redact(t["text"])} for t in turns]
    summary = redact(summary)

    if not turns and not summary:
        print("no turns and no summary: refusing to send an empty snapshot (pass --from-dumps)")
        return 3
    snap = {"chat_id": int(chat), "last_inbound_msg_id": int(watermark),
            "summary": summary, "turns": turns}
    status, body = push(snap, derived_token(secret), a.url)
    print("snapshot push: HTTP %s %s" % (status, body))
    return 0 if status == 200 else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
