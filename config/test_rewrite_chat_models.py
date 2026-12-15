"""A stored per-chat model naming a withdrawn id is rewritten, and the second run says so."""
import io
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from contextlib import redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import rewrite_chat_models as W  # noqa: E402


def run(root):
    buf = io.StringIO()
    with redirect_stdout(buf):
        rc = W.main(["--root", root])
    return rc, buf.getvalue()


class RewriteTest(unittest.TestCase):
    def test_json_preference_is_rewritten_then_nothing_left(self):
        root = tempfile.mkdtemp()
        os.makedirs(os.path.join(root, "state"))
        path = os.path.join(root, "state", "chats.json")
        json.dump({"chats": {"9250975826": {"model": "gemini-2.5-pro"}}}, open(path, "w"))
        rc, out = run(root)
        self.assertEqual(rc, 0)
        self.assertIn("1 stored model(s) replaced -> build-model", out)
        self.assertIn("gemini-2.5-pro", out)
        data = json.load(open(path))
        self.assertEqual(data["chats"]["9250975826"]["model"], "build-model")
        rc, out2 = run(root)
        self.assertIn("none found", out2)

    def test_sqlite_preference_is_rewritten(self):
        root = tempfile.mkdtemp()
        db = os.path.join(root, "state.db")
        con = sqlite3.connect(db)
        con.execute("CREATE TABLE chat_settings (chat_id TEXT, model TEXT)")
        con.execute("INSERT INTO chat_settings VALUES ('9250975826','gemini-2.5-flash')")
        con.commit()
        con.close()
        rc, out = run(root)
        self.assertIn("1 stored model(s) replaced", out)
        con = sqlite3.connect(db)
        val = con.execute("SELECT model FROM chat_settings").fetchone()[0]
        con.close()
        self.assertEqual(val, "build-model")

    def test_a_fake_db_file_does_not_kill_the_scan(self):
        # The container has .db files that are not SQLite; the first boot that ran this
        # crashed on one and printed a traceback instead of its line.
        root = tempfile.mkdtemp()
        with open(os.path.join(root, "not-a-db.db"), "wb") as f:
            f.write(b"this is not sqlite")
        path = os.path.join(root, "chats.json")
        json.dump({"chats": {"1": {"model": "gemini-2.5-pro"}}}, open(path, "w"))
        rc, out = run(root)
        self.assertEqual(rc, 0)
        self.assertIn("1 stored model(s) replaced", out)
        self.assertEqual(json.load(open(path))["chats"]["1"]["model"], "build-model")

    def test_a_live_model_is_untouched(self):
        root = tempfile.mkdtemp()
        path = os.path.join(root, "chats.json")
        json.dump({"chats": {"1": {"model": "light-20"}}}, open(path, "w"))
        rc, out = run(root)
        self.assertIn("none found", out)
        self.assertEqual(json.load(open(path))["chats"]["1"]["model"], "light-20")


if __name__ == "__main__":
    unittest.main(verbosity=2)
