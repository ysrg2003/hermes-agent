"""The net's catalog filter: dead ids dropped, fallback still filtered, config pinned."""
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import free_llm_catalog as C  # noqa: E402


def fixture():
    return {"providers": [
        {"slug": "gemini", "models": [{"id": "gemini-2.5-pro"}, {"id": "gemini-2.5-flash"},
                                      {"id": "gemini-3-pro-preview"}]},
        {"slug": "example-provider", "models": [{"id": "example-model-1"}]},
    ]}


class FilterTest(unittest.TestCase):
    def test_dead_ids_are_dropped_and_the_rest_survives(self):
        out, removed = C.filter_catalog(fixture(), {("gemini", "gemini-2.5-pro"),
                                                    ("gemini", "gemini-2.5-flash")})
        self.assertEqual(sorted(removed), ["gemini/gemini-2.5-flash", "gemini/gemini-2.5-pro"])
        ids = [m["id"] for p in out["providers"] for m in p["models"]]
        self.assertEqual(ids, ["gemini-3-pro-preview", "example-model-1"])

    def test_dead_id_under_another_provider_slug_is_dropped(self):
        # gemini-2.5-pro sits under `vertex-ai-express` in the real catalog, not under `gemini`,
        # which is why the first boot removed nothing.
        raw = {"providers": [{"slug": "vertex-ai-express",
                              "models": [{"id": "gemini-2.5-pro"}, {"id": "gemini-3-pro-preview"}]}]}
        out, removed = C.filter_catalog(raw, C.dead_ids())
        self.assertEqual(removed, ["vertex-ai-express/gemini-2.5-pro"])
        self.assertEqual([m["id"] for m in out["providers"][0]["models"]], ["gemini-3-pro-preview"])

    def test_prefixed_ids_match_on_the_bare_name(self):
        raw = {"providers": [{"slug": "openrouter", "models": [{"id": "google/gemini-2.5-pro"}]}]}
        _out, removed = C.filter_catalog(raw, {("openrouter", "gemini-2.5-pro")})
        self.assertEqual(removed, ["openrouter/google/gemini-2.5-pro"])

    def test_registry_seed_dead_list_is_included(self):
        pairs = C.dead_ids()
        self.assertIn(("gemini", "gemini-2.5-pro"), pairs)


class MainTest(unittest.TestCase):
    def run_main(self, fetch_impl, snapshot_path=None):
        home = tempfile.mkdtemp()
        old_fetch, old_snap = C.fetch, C.bundled_snapshot
        C.fetch = fetch_impl
        if snapshot_path:
            C.bundled_snapshot = lambda: snapshot_path
        else:
            C.bundled_snapshot = lambda: None
        buf = io.StringIO()
        try:
            with redirect_stdout(buf):
                rc = C.main(["--home", home, "--no-serve"])
        finally:
            C.fetch, C.bundled_snapshot = old_fetch, old_snap
        return rc, buf.getvalue(), home

    def test_live_catalog_is_filtered_cached_and_pinned(self):
        rc, out, home = self.run_main(lambda url, timeout=20: fixture())
        self.assertEqual(rc, 0)
        self.assertIn("models_removed=2", out)
        self.assertIn("source=live", out)
        cache = json.load(open(os.path.join(home, "catalog.json")))
        ids = [m["id"] for p in cache["providers"] for m in p["models"]]
        self.assertNotIn("gemini-2.5-pro", ids)
        cfg = json.load(open(os.path.join(home, "config.json")))
        self.assertEqual(cfg["catalog"]["refresh_hours"], 168)
        self.assertTrue(cfg["catalog"]["url"].startswith("http://127.0.0.1:"))

    def test_failed_fetch_still_filters_the_bundled_snapshot(self):
        snap = os.path.join(tempfile.mkdtemp(), "catalog.snapshot.json")
        json.dump(fixture(), open(snap, "w"))

        def boom(url, timeout=20):
            raise OSError("network down")

        rc, out, home = self.run_main(boom, snapshot_path=snap)
        self.assertEqual(rc, 0)
        self.assertIn("source=bundled", out)
        self.assertIn("models_removed=2", out)
        cache = json.load(open(os.path.join(home, "catalog.json")))
        ids = [m["id"] for p in cache["providers"] for m in p["models"]]
        self.assertNotIn("gemini-2.5-flash", ids)

    def test_mirror_is_used_when_the_live_catalog_fails(self):
        calls = []

        def two_sources(url, timeout=20):
            calls.append(url)
            if url == C.LIVE_URL:
                raise OSError("HTTP Error 403: Forbidden")
            return fixture()

        rc, out, home = self.run_main(two_sources)
        self.assertEqual(rc, 0)
        self.assertIn("models_removed=2", out)
        self.assertIn(C.MIRROR_URL, out)
        self.assertEqual(calls, [C.LIVE_URL, C.MIRROR_URL])

    def test_no_source_at_all_says_so_and_writes_nothing(self):
        def boom(url, timeout=20):
            raise OSError("network down")

        rc, out, home = self.run_main(boom, snapshot_path=None)
        self.assertEqual(rc, 0)
        self.assertIn("NOT FILTERED", out)
        self.assertFalse(os.path.exists(os.path.join(home, "catalog.json")))


if __name__ == "__main__":
    unittest.main(verbosity=2)
