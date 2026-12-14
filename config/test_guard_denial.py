"""The outbound guard must never ship a denial or a model notice to his chat."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import outbound_guard as G  # noqa: E402

# Verbatim from his screenshots, 2026-12-15 01:41.
DENIAL = ("لا أملك أي معلومات شخصية عنك، فأنا مساعداً محايداً ولا أحتفظ بتفاصيل المستخدمين.")
NOTICE = ("⚠️ Model fallback: gemini-2.5-pro via free-router could not respond "
          "(HTTP 404) — using build-model via free-router. Primary retry eligible in ~60s")
GOOD = "أهلاً يوسف، آخر مرة حكينا عن مسار الصور في الموقع، بتحب نكمل من هناك؟"


class DenialTest(unittest.TestCase):
    def test_the_exact_denial_from_his_screenshot_is_rewritten(self):
        self.assertTrue(G.denies_memory(DENIAL))
        out = G.clean(DENIAL)
        self.assertEqual(out, G.MEMORY_SENTENCE)
        self.assertNotIn("محايد", out)
        self.assertNotIn("لا أملك", out)

    def test_the_exact_notice_is_replaced_whole(self):
        self.assertTrue(G.is_provider_noise(NOTICE))
        self.assertEqual(G.clean(NOTICE), G.FALLBACK_SENTENCE)

    def test_a_normal_answer_is_untouched(self):
        self.assertFalse(G.denies_memory(GOOD))
        self.assertEqual(G.clean(GOOD), GOOD)

    def test_clean_outbound_also_rewrites(self):
        self.assertEqual(G.clean_outbound(DENIAL), G.MEMORY_SENTENCE)


if __name__ == "__main__":
    unittest.main(verbosity=2)
