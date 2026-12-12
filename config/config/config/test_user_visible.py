#!/usr/bin/env python3
"""What the owner would actually see when things fail.

Owner via main, 2026-12-12: he asked a real question and got a raw router dump
back. Rule: retry across the chain, and if everything fails reply with one short
human sentence in his language. No model names, no provider names, no HTTP
codes, no JSON, no stack traces - and never silence.

Run: python3 config/test_user_visible.py
Every case prints the exact text he would have received.
"""
import sys

sys.path.insert(0, 'config')
from outbound_guard import clean_outbound, FALLBACK_SENTENCE, is_provider_noise  # noqa: E402

# The message he actually got on 2026-12-12 (gateway console, run #105).
INCIDENT = (
    "⚠️ Model fallback: light-20 via free-router could not respond (rate limit: "
    "HTTP 429: litellm.RateLimitError: AnthropicError - vertex_ai_beta ...); "
    "using build-model via free-router. Primary retry eligible in ~60s; "
    "recovery is not guaranteed."
)

CASES = [
    ("real incident dump", INCIDENT),
    ("429 from the router",
     "litellm.RateLimitError: No deployments available for selected model, Try again in 120 seconds. "
     "All deployments for selected model are in cooldown. Passed model=build-model."),
    ("missing key",
     "openai.AuthenticationError: Error code: 401 - {'error': {'message': 'Incorrect API key provided: sk-...'}}"),
    ("timeout",
     "httpx.ReadTimeout: timed out; provider=free-router model=heavy-1 error_type=Timeout"),
    ("empty completion", ""),
    ("empty completion (whitespace)", "   \n  "),
    ("tool error",
     "Tool error: bash exited 1; Traceback (most recent call last): File \"/opt/hermes/x.py\", line 3, in <module>"),
    ("raw json blob",
     '{"error": {"message": "quota exceeded for metric generate_content_free_tier_requests", "code": 429}}'),
    ("stack trace only", "Traceback (most recent call last):\n  File \"a.py\", line 1\nValueError: boom"),
]

# A real reply must never be touched.
PASSTHROUGH = [
    ("arabic reply", "تمام، الصفحة اتنشرت وبقت شغالة."),
    ("english reply", "Done - the page is live at the same link."),
]

TECHNICAL = ("free-router", "litellm", "vertex", "429", "401", "Traceback",
             "provider=", "model=", "build-model", "light-20", "cooldown", "{", "}")


def main():
    fails = 0
    print("FALLBACK SENTENCE: %s" % FALLBACK_SENTENCE)
    print()
    for label, src in CASES:
        out = clean_outbound(src)
        leaked = [t for t in TECHNICAL if t.lower() in out.lower()]
        ok = (out == FALLBACK_SENTENCE) and not leaked
        if not ok:
            fails += 1
        print("%-30s %s" % (label, "PASS" if ok else "FAIL"))
        print("   USER-VISIBLE: %s" % out)
        if leaked:
            print("   LEAKED: %s" % leaked)
    print()
    for label, src in PASSTHROUGH:
        out = clean_outbound(src)
        ok = out == src
        if not ok:
            fails += 1
        print("%-30s %s" % (label, "PASS" if ok else "FAIL"))
        print("   USER-VISIBLE: %s" % out)
    print()
    print("USER-VISIBLE SUMMARY: %d checks, %d failed" % (len(CASES) + len(PASSTHROUGH), fails))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
