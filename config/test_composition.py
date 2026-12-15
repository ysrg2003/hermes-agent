"""The prompt-composition line: counts only, never content, never fatal.

Owner via main 2026-12-15: the model request carried ~15,222 tokens and nobody could say
what they were made of. These cases pin the reporter's contract: right numbers, a boot tag
for the first request and a turn tag after, no message text in the line, and no exception
path that could take a turn down with it.
"""
import contextlib
import io
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import outbound_guard as G


class CompositionTest(unittest.TestCase):
    def run_line(self, url, args=(), kwargs=None):
        kwargs = kwargs or {}
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            line = G.report_composition(url, args, kwargs)
        return line, buf.getvalue()

    def setUp(self):
        G._COMPOSITION["seen"] = 0

    def test_counts_and_boot_then_turn(self):
        body = {
            "model": "m",
            "messages": [
                {"role": "system", "content": "x" * 100},
                {"role": "user", "content": "hello there"},
                {"role": "assistant", "content": "hi"},
            ],
            "tools": [{"type": "function", "function": {"name": "a", "description": "d" * 50}}],
        }
        line, out = self.run_line("http://127.0.0.1:4000/v1/chat/completions", kwargs={"json": body})
        self.assertIn("prompt-composition boot", line)
        self.assertIn("tools=1", line)
        self.assertIn("messages=2", line)
        self.assertIn("system_chars=100", line)
        self.assertIn("history_chars=13", line)
        self.assertNotIn("hello there", out)
        line2, _ = self.run_line("https://api.example/v1/chat/completions", kwargs={"json": body})
        self.assertIn("prompt-composition turn", line2)

    def test_other_urls_are_ignored(self):
        line, out = self.run_line("https://api.telegram.org/bot1/sendMessage", kwargs={"json": {"text": "hi"}})
        self.assertIsNone(line)
        self.assertEqual(out, "")

    def test_bad_body_never_raises(self):
        line, _ = self.run_line("https://x/v1/chat/completions", kwargs={"data": "not json"})
        self.assertIsNone(line)
        line, _ = self.run_line("https://x/v1/chat/completions", ("u", b'{"messages":"oops"}'))
        self.assertTrue(line is None or "messages=" in line)

    def test_content_parts_are_summed(self):
        body = {"messages": [{"role": "user", "content": [{"type": "text", "text": "abcdef"}]}], "tools": []}
        line, _ = self.run_line("https://x/v1/chat/completions", kwargs={"json": body})
        self.assertIn("history_chars=6", line)


if __name__ == "__main__":
    unittest.main(verbosity=2)
