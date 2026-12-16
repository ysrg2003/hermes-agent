"""Quota-aware chain ordering: the rule, and the build that applies it.

Two layers are covered because the bug lived between them: the ordering helper was correct-ish
but the build referenced it wrongly and then threw the result away, so a passing unit test on
the helper alone would have proved nothing. The wiring cases run the real build_router.py in a
temp directory with a stub probe cache and a stub registry, and assert on the chain it prints.
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import model_registry as R  # noqa: E402

NOW = 1_800_000_000.0


def row(provider, model, key):
    return (provider, model, key, "key-value")


def registry(sidelined=()):
    keys = {}
    for provider, key, until in sidelined:
        keys["%s|%s" % (provider, key)] = {"until": until, "evidence": "429 daily"}
    return {"providers": {}, "dead": {}, "transient": {}, "keys": keys}


class OrderChainTest(unittest.TestCase):
    def test_sidelined_key_moves_to_tail(self):
        groups = [[row("gemini", "g-strong", "GEMINI_KEY_1")],
                  [row("cohere", "c-weak", "COHERE_KEY_1")]]
        out = R.order_chain(groups, registry([("gemini", "GEMINI_KEY_1", NOW + 3600)]), NOW)
        self.assertEqual([c[1] for c in out], ["c-weak", "g-strong"])

    def test_nothing_sidelined_leaves_order_unchanged(self):
        groups = [[row("gemini", "g-strong", "GEMINI_KEY_1")],
                  [row("cohere", "c-weak", "COHERE_KEY_1")]]
        out = R.order_chain(groups, registry(), NOW)
        self.assertEqual([c[1] for c in out], ["g-strong", "c-weak"])

    def test_usable_key_of_a_sidelined_model_leads_its_model(self):
        groups = [[row("gemini", "g", "GEMINI_KEY_1"), row("gemini", "g", "GEMINI_KEY_2")]]
        out = R.order_chain(groups, registry([("gemini", "GEMINI_KEY_1", NOW + 60)]), NOW)
        self.assertEqual([c[2] for c in out], ["GEMINI_KEY_2", "GEMINI_KEY_1"])

    def test_expired_sidelining_is_ignored(self):
        groups = [[row("gemini", "g-strong", "GEMINI_KEY_1")],
                  [row("cohere", "c-weak", "COHERE_KEY_1")]]
        out = R.order_chain(groups, registry([("gemini", "GEMINI_KEY_1", NOW - 5)]), NOW)
        self.assertEqual([c[1] for c in out], ["g-strong", "c-weak"])


class BuildWiringTest(unittest.TestCase):
    """The real build must apply the rule, and must say so on the line the boot log shows."""

    def run_build(self, sidelined):
        tmp = tempfile.mkdtemp()
        os.makedirs(os.path.join(tmp, "knowledge"))
        os.makedirs(os.path.join(tmp, "mem"))
        cache = {"ts": time.time() - 60, "tool_ok": [],
                 "valid": [["gemini", "gemini-3-pro-preview", "GEMINI_KEY_1"],
                           ["cohere", "command-a-03-2025", "COHERE_KEY_1"]]}
        with open(os.path.join(tmp, "knowledge", "model_cache.json"), "w") as f:
            json.dump(cache, f)
        reg = registry([("gemini", "GEMINI_KEY_1", time.time() + 3600)] if sidelined else [])
        with open(os.path.join(tmp, "mem", "model_registry.json"), "w") as f:
            json.dump(reg, f)
        env = dict(os.environ)
        env.update({"GEMINI_KEY_1": "x", "COHERE_KEY_1": "y",
                    "HERMES_MEMORY_DIR": os.path.join(tmp, "mem"),
                    "PYTHONPATH": HERE, "FORCE_MODEL_VERIFY": "0"})
        out = subprocess.run([sys.executable, os.path.join(HERE, "build_router.py")],
                             cwd=tmp, env=env, capture_output=True, text=True, timeout=180)
        text = out.stdout + out.stderr
        head = re.search(r"router chain \(build-model\): (\S+)", text)
        return text, (head.group(1) if head else "")

    def test_build_says_ordering_ran_not_skipped(self):
        for sidelined in (True, False):
            text, _ = self.run_build(sidelined)
            self.assertNotIn("quota ordering skipped", text)
            self.assertIn("router: quota order -", text)

    def test_sidelined_gemini_key_does_not_head_the_build_chain(self):
        text, head = self.run_build(True)
        self.assertIn("quota order - 1 rung(s)", text)
        self.assertIn("starting on the heavy tier", text)
        # The rule is "a sidelined key does not head the chain", not "cohere wins". Which
        # provider heads it depends on what the registry still lists, and this test inherits
        # the runner environment where the other providers' keys are present: on 2026-12-16
        # the head was nvidia while this assertion still named cohere, so the test failed on a
        # chain that was doing the right thing. Assert the rule and let the name vary.
        self.assertTrue(head.startswith("1:heavy-1="), (head, text[-400:]))
        self.assertNotIn("=gemini/", head, (head, text[-400:]))

    def test_healthy_gemini_key_still_heads_the_build_chain(self):
        text, head = self.run_build(False)
        self.assertIn("no sidelined keys, chain order unchanged", text)
        # Same rule-not-name correction as the sidelined case: with every provider key present
        # in the inherited runner environment, cohere, nvidia and cloudflare sit ahead of
        # gemini, so a hardcoded heavy-2 failed on a correct chain (it was heavy-4 on
        # 2026-12-16). What the rule says is that a healthy key keeps its place in the heavy
        # tier, ahead of the heavy fallback rung.
        m = re.search(r"(\d+):heavy-\d+=gemini/", head)
        fb = re.search(r"(\d+):heavy-fallback", text)
        self.assertIsNotNone(m, (head, text[-400:]))
        self.assertIsNotNone(fb, (head, text[-400:]))
        self.assertLess(int(m.group(1)), int(fb.group(1)), (head, text[-400:]))


if __name__ == "__main__":
    unittest.main(verbosity=2)
