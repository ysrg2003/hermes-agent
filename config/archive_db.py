#!/usr/bin/env python3
"""Archive sessions older than 60 days from state.db into monthly Markdown
files under knowledge/archive/, then VACUUM. Nothing is lost: old sessions
become searchable git-committed history instead of deleted rows."""
import os, sqlite3, datetime

DB_PATH = ".hermes-memory/state.db"
ARCHIVE_DIR = "knowledge/archive"


def archive_old_sessions():
    if not os.path.exists(DB_PATH):
        return

    os.makedirs(ARCHIVE_DIR, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()

    try:
        tables = [r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
        if "sessions" not in tables or "messages" not in tables:
            conn.close()
            return

        cutoff = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=60)).isoformat()
        old_sessions = cur.execute("SELECT id, title, created_at FROM sessions WHERE created_at < ?", (cutoff,)).fetchall()

        if not old_sessions:
            cur.execute("VACUUM")
            conn.close()
            return

        for sid, title, created_at in old_sessions:
            month_tag = str(created_at)[:7] if created_at else "older"
            archive_file = os.path.join(ARCHIVE_DIR, f"sessions-{month_tag}.md")

            msgs = cur.execute("SELECT role, content, timestamp FROM messages WHERE session_id = ? ORDER BY id ASC", (sid,)).fetchall()
            with open(archive_file, "a", encoding="utf-8") as f:
                f.write(f"\n## Session: {title or sid} ({created_at})\n\n")
                for role, content, ts in msgs:
                    f.write(f"**{role}** [{ts}]:\n{content}\n\n---\n")

            cur.execute("DELETE FROM messages WHERE session_id = ?", (sid,))
            cur.execute("DELETE FROM sessions WHERE id = ?", (sid,))

        conn.commit()
        cur.execute("VACUUM")
    except Exception:
        pass
    finally:
        conn.close()


if __name__ == "__main__":
    archive_old_sessions()
