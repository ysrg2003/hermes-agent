"""Watches: a goal with several URLs, and the three answers it may record."""
import http.server
import json
import os
import sys
import tempfile
import threading
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import goals as G  # noqa: E402


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        if self.path == "/ok":
            body, code = b"<html>up</html>", 200
        elif self.path == "/gone":
            body, code = b"gone", 404
        else:
            body, code = b"?", 200
        self.send_response(code)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


class WatchTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        cls.port = cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def url(self, path):
        return "http://127.0.0.1:%d%s" % (self.port, path)

    def goal(self, *paths, watch="http_ok"):
        d = {"goals": []}
        return G.add(d, "watch", watch=watch, urls=[self.url(p) for p in paths])

    def test_every_page_up_is_ok(self):
        g = self.goal("/ok", "/ok")
        res, detail = G.run_watch(g)
        self.assertEqual(res, "ok")
        self.assertIn("ok (HTTP 200)", detail)

    def test_one_page_down_fails_the_whole_goal(self):
        g = self.goal("/ok", "/gone")
        res, detail = G.run_watch(g)
        self.assertEqual(res, "failed")
        self.assertIn("HTTP 404", detail)

    def test_a_page_that_cannot_be_reached_is_unknown_not_ok(self):
        g = {"watch": "http_ok", "urls": ["http://127.0.0.1:1/nothing"], "expect": None}
        res, detail = G.run_watch(g, timeout=2)
        self.assertEqual(res, "unknown")
        self.assertIn("unreachable", detail)

    def test_failure_beats_unknown(self):
        g = {"watch": "http_ok", "expect": None,
             "urls": ["http://127.0.0.1:1/x", self.url("/gone")]}
        res, _ = G.run_watch(g, timeout=2)
        self.assertEqual(res, "failed")

    def test_check_all_records_the_change_and_stays_quiet_when_nothing_moves(self):
        d = {"goals": []}
        g = G.add(d, "two pages", watch="http_ok",
                  urls=[self.url("/ok"), self.url("/gone")])
        changed = G.check_all(d)
        self.assertEqual([(c[0]["id"], c[1], c[2]) for c in changed], [(g["id"], None, "failed")])
        self.assertEqual(G.check_all(d), [])  # same result twice: no change, no noise
        self.assertIn("failed", G.report(d))

    def test_a_single_url_goal_still_works(self):
        g = self.goal("/ok")
        self.assertEqual(g["urls"], [self.url("/ok")])
        self.assertEqual(G.run_watch(g)[0], "ok")


class EdgeTest(unittest.TestCase):
    def setUp(self):
        self._p, self._w = G._probe, G._watch_one
    def tearDown(self):
        G._probe, G._watch_one = self._p, self._w

    def test_edge_ok_records_status_and_title(self):
        G._probe = lambda u, t: ((200, "XuNBp - Payhip"), "ok")
        G._watch_one = lambda *a: self.fail("direct path must not run when the edge answers")
        res, detail = G._classify("http_ok", "https://payhip.com/b/XuNBp", None, 5)
        self.assertEqual(res, "ok")
        self.assertIn("edge HTTP 200", detail)
        self.assertIn("Payhip", detail)

    def test_edge_non_200_is_failed(self):
        G._probe = lambda u, t: ((404, "Not Found"), "ok")
        G._watch_one = lambda *a: self.fail("direct path must not run")
        res, detail = G._classify("http_ok", "https://payhip.com/b/x", None, 5)
        self.assertEqual(res, "failed")
        self.assertIn("edge HTTP 404", detail)

    def test_edge_failure_falls_back_and_says_why(self):
        G._probe = lambda u, t: (None, "worker HTTP 404")
        G._watch_one = lambda *a: ("unknown", "blocked HTTP 403")
        res, detail = G._classify("http_ok", "https://payhip.com/b/x", None, 5)
        self.assertEqual(res, "unknown")
        self.assertIn("blocked HTTP 403", detail)
        self.assertIn("edge: worker HTTP 404", detail)

    def test_edge_challenge_is_unknown_not_failed(self):
        # Live 2026-12-15: Payhip answered the edge with 403 and the title "Just a moment...",
        # its bot challenge, while the page was up. That must read unknown, never failed.
        G._probe = lambda u, t: ((403, "Just a moment..."), "ok")
        G._watch_one = lambda *a: self.fail("direct path must not run")
        res, detail = G._classify("http_ok", "https://payhip.com/b/XuNBp", None, 5)
        self.assertEqual(res, "unknown")
        self.assertIn("Just a moment", detail)

    def test_edge_disabled_uses_direct_path(self):
        os.environ["HERMES_PROBE_VIA_EDGE"] = "0"
        try:
            G._probe = lambda u, t: self.fail("probe must not run when disabled")
            G._watch_one = lambda *a: ("ok", "HTTP 200")
            res, detail = G._classify("http_ok", "https://payhip.com/b/x", None, 5)
            self.assertEqual(res, "ok")
            self.assertIn("edge: edge disabled", detail)
        finally:
            os.environ.pop("HERMES_PROBE_VIA_EDGE", None)


if __name__ == "__main__":
    unittest.main(verbosity=2)
