#!/usr/bin/env python3
"""Offline proofs for the state publisher.

The case that matters is the shape production actually carries: MY_CHAT_ID is a
comma-separated list ("2079350536,9250975826"), and the first version of this script crashed
every tick with ValueError on int() because it assumed one id.
Run: python3 config/test_edge_state.py
"""
import json
import os
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import edge_state  # noqa: E402


class ChatIds(unittest.TestCase):
    def test_two_ids(self):
        self.assertEqual(edge_state.chat_ids("2079350536,9250975826"), ["2079350536", "9250975826"])

    def test_single_id(self):
        self.assertEqual(edge_state.chat_ids("9250975826"), ["9250975826"])

    def test_spaces_and_duplicates(self):
        self.assertEqual(edge_state.chat_ids(" 111 , 222 ,111"), ["111", "222"])

    def test_junk_is_ignored(self):
        self.assertEqual(edge_state.chat_ids("abc,333"), ["333"])

    def test_empty_falls_back_to_the_known_chat(self):
        self.assertEqual(edge_state.chat_ids(""), [edge_state.DEFAULT_CHAT])
        self.assertEqual(edge_state.chat_ids(None), [edge_state.DEFAULT_CHAT])


class Payload(unittest.TestCase):
    def test_payload_names_the_chat_it_is_for(self):
        body = edge_state.payload("111", {"model": "m1", "provider": "p1"}, None)
        self.assertEqual(body["chat_id"], 111)
        self.assertEqual(body["last_served"]["model"], "m1")
        self.assertEqual(body["ledger"]["total"], 0)

    def test_missing_served_file_is_tolerated(self):
        body = edge_state.payload("111", None, None)
        self.assertEqual(body["last_served"], {})


class Publishes(unittest.TestCase):
    def setUp(self):
        self._post = edge_state.post
        self.posted = []
        edge_state.post = lambda url, tok, body, timeout: self.posted.append(body)
        self._env = os.environ.get("TELEGRAM_TOKEN")
        os.environ["TELEGRAM_TOKEN"] = "test-token-not-real"

    def tearDown(self):
        edge_state.post = self._post
        if self._env is None:
            os.environ.pop("TELEGRAM_TOKEN", None)
        else:
            os.environ["TELEGRAM_TOKEN"] = self._env

    def _state_dir(self, d):
        with open(os.path.join(d, "last_served.json"), "w", encoding="utf-8") as f:
            json.dump({"model": "gpt-oss-120b", "provider": "groq", "fallback_from": "gemini"}, f)
        with open(os.path.join(d, "usage-%s.jsonl" % time.strftime("%Y-%m-%d")), "w", encoding="utf-8") as f:
            f.write(json.dumps({"kind": "turn", "model": "gpt-oss-120b"}) + "\n")
            f.write(json.dumps({"kind": "turn", "model": "gemini-2.0-flash"}) + "\n")

    def test_two_chat_ids_publish_two_payloads(self):
        with tempfile.TemporaryDirectory() as d:
            self._state_dir(d)
            rc = edge_state.main(["--state-dir", d, "--chat-id", "2079350536,9250975826"])
        self.assertEqual(rc, 0)
        self.assertEqual([p["chat_id"] for p in self.posted], [2079350536, 9250975826])
        self.assertEqual(len(self.posted), 2)
        for p in self.posted:
            self.assertEqual(p["last_served"]["model"], "gpt-oss-120b")
            self.assertEqual(p["ledger"]["total"], 2)

    def test_one_chat_id_publishes_one_payload(self):
        with tempfile.TemporaryDirectory() as d:
            self._state_dir(d)
            rc = edge_state.main(["--state-dir", d, "--chat-id", "9250975826"])
        self.assertEqual(rc, 0)
        self.assertEqual(len(self.posted), 1)
        self.assertEqual(self.posted[0]["chat_id"], 9250975826)

    def test_dry_run_posts_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            self._state_dir(d)
            rc = edge_state.main(["--state-dir", d, "--chat-id", "111,222", "--dry-run"])
        self.assertEqual(rc, 0)
        self.assertEqual(self.posted, [])

    def test_nothing_to_publish_posts_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            rc = edge_state.main(["--state-dir", d, "--chat-id", "111,222"])
        self.assertEqual(rc, 0)
        self.assertEqual(self.posted, [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
