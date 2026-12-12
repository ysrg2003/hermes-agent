#!/usr/bin/env python3
"""One-shot answer for an ordinary chat message, without booting the big image.

The worker holds the Telegram webhook while no session is live, so a message it
receives is already consumed: a polling job started afterwards would never see
it. So the text is passed in, answered here, and sent back with the Bot API
directly. That is the whole thin path: python, the agent config, the key pool,
one model call, one HTTP send.

Exit codes are the contract with the workflow and with the worker:
  0  answered
  3  hand this message to the full session (needs a capability that lives only there)
  4  failed; the caller may retry once and then fall back to the full session

Nothing here prints a key, and nothing here sends a self-test message: with
DRY_RUN=1 the reply is printed and never delivered.
"""
import json
import os
import sys
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__))))

import key_pool  # noqa: E402

TG_TOKEN = os.environ.get("TG_TOKEN", "")
CHAT_ID = os.environ.get("CHAT_ID", "")
TEXT = (os.environ.get("MESSAGE_TEXT") or "").strip()
DRY_RUN = (os.environ.get("DRY_RUN") or "").strip().lower() in ("1", "true", "yes")
PAT = os.environ.get("MY_GITHUB_PAT", "")
REPO = os.environ.get("GITHUB_REPOSITORY", "")

VERIFIED_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "verified_models.json")


def verified_models():
    """{provider: model} for providers this probe run actually got an answer from.

    The rule for this path: never answer with a model the probe did not verify. If
    the file is missing or empty, nothing is allowed and the message is handed to
    the full session instead of guessed at.
    """
    try:
        with open(VERIFIED_PATH) as fh:
            data = json.load(fh)
    except Exception as exc:  # noqa: BLE001
        print("verified_models unreadable: %s" % exc, flush=True)
        return {}
    verified = data.get("verified") or {}
    out = {}
    for provider, models in verified.items():
        if isinstance(models, list) and models:
            out[provider] = models[0]
    return out


SYSTEM = (
    "أنت هيرميس، مساعد يوسف على تيليجرام. رد بالعربي المصري، بجملة أو جملتين، "
    "بلا مقدمات ولا اعتذار ولا إيموجي. لو الرسالة محتاجة متصفح أو صورة أو فيديو أو "
    "صوت أو ملفات أو مشروع، متحاولش وتقول إن ده محتاج الجلسة الكاملة."
)

# A message that needs something only the full session carries. Cheap, explicit,
# and deliberately narrow: when in doubt this answers rather than hands off.
HEAVY_WORDS = (
    "صورة", "فيديو", "فويس", "صوت", "ملف", "مشروع", "ديبلوي", "انشر", "ارسم",
    "صمم", "ادخل", "سجل", "لينك", "رابط", "احجز", "اطلب", "ابحث في",
    "image", "video", "voice", "file", "project", "deploy", "browse", "screenshot",
)


def handoff(reason):
    """Give the message to the full session instead of dropping it."""
    print("HANDOFF=%s" % reason, flush=True)
    if DRY_RUN or not (PAT and REPO):
        print("handoff not dispatched (dry run or no token)", flush=True)
        return 3
    try:
        body = json.dumps({"event_type": "wake_hermes",
                           "client_payload": {"from": "thin", "reason": reason}}).encode()
        req = urllib.request.Request(
            "https://api.github.com/repos/%s/dispatches" % REPO, data=body, method="POST",
            headers={"Authorization": "Bearer %s" % PAT,
                     "Accept": "application/vnd.github+json",
                     "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=25) as resp:
            print("handoff dispatched status=%s" % resp.status, flush=True)
    except Exception as exc:  # noqa: BLE001 - a failed handoff must be visible, not fatal
        print("handoff dispatch failed: %s" % exc, flush=True)
        return 4
    return 3


def send(text):
    data = urllib.parse.urlencode({"chat_id": CHAT_ID, "text": text}).encode()
    req = urllib.request.Request(
        "https://api.telegram.org/bot%s/sendMessage" % TG_TOKEN, data=data, method="POST")
    with urllib.request.urlopen(req, timeout=20) as resp:
        return resp.status


def main():
    if not TEXT:
        print("no message text", flush=True)
        return 4
    if TEXT.startswith("/"):
        return handoff("command")
    low = TEXT.lower()
    for word in HEAVY_WORDS:
        if word in low:
            return handoff("needs:" + word)
    allowed = verified_models()
    st = key_pool.status()
    have = {p for p in st if not st[p].get("keyless")}
    use = {p: m for p, m in allowed.items() if p in have}
    print("verified_providers=%s usable=%s" % (",".join(sorted(allowed)) or "none",
                                               ",".join(sorted(use)) or "none"), flush=True)
    if not use:
        # Nothing verified has a key here. Do not guess and do not retry into a
        # wall: hand the message to the full session, which is slower but correct.
        return handoff("no verified provider")
    try:
        reply = key_pool.complete(
            [{"role": "system", "content": SYSTEM},
             {"role": "user", "content": TEXT}],
            timeout=45, models=use, only=set(use))
    except key_pool.PoolExhausted as exc:
        print("pool exhausted detail=%s" % getattr(exc, "detail", ""), flush=True)
        return handoff("every verified provider is cooling")
    reply = (reply or "").strip()
    if not reply:
        print("empty reply", flush=True)
        return 4
    print("reply_chars=%d" % len(reply), flush=True)
    if DRY_RUN:
        print("DRY_RUN reply=%s" % reply, flush=True)
        return 0
    status = send(reply)
    print("sent status=%s" % status, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
