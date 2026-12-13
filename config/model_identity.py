#!/usr/bin/env python3
"""The honest answer to "which model are you on" - one function, one file, no network.

It reads runtime/last_served.json, which the router writes on every served response, and
returns the sentence a person should get. It never reads configuration: the configured default
is not evidence of what answered, and saying it is was the falsehood this exists to stop.

Usage: python3 config/model_identity.py [--json]
"""
import json
import os
import sys
import time

STALE_AFTER_HOURS = 12


def runtime_dir():
    env = os.environ.get("HERMES_RUNTIME_DIR")
    if env and os.path.isdir(env):
        return env
    for base in ("/opt/data", os.environ.get("HERMES_HOME") or "", os.getcwd()):
        if not base:
            continue
        for cand in (os.path.join(base, "runtime"), os.path.join(base, ".hermes-memory", "runtime")):
            if os.path.isdir(cand):
                return cand
    return "/tmp"


def load(rdir=None):
    rdir = rdir or runtime_dir()
    try:
        with open(os.path.join(rdir, "last_served.json"), encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return {}


def answer(rec=None, now=None, stale_after_hours=STALE_AFTER_HOURS):
    """Return (text, fields). text is what a person should read; fields are for callers."""
    rec = load() if rec is None else rec
    now = time.time() if now is None else now
    if not rec or not rec.get("model"):
        return ("I cannot tell which model served the last answer: the router has not recorded "
                "a served response yet. The configured default is not evidence, so I will not name it.",
                {"known": False})
    model = rec.get("model")
    prov = rec.get("provider") or "unknown provider"
    key = rec.get("key") or "unknown key"
    group = rec.get("group") or "?"
    fb = rec.get("fallback_from")
    ts = rec.get("ts") or 0
    when = time.strftime("%Y-%m-%d %H:%M:%SZ", time.gmtime(ts)) if ts else "unknown time"
    age_h = (now - ts) / 3600.0 if ts else None

    if fb:
        text = ("The last answer was served by %s on %s, using key %s (router rung %s), at %s. "
                "That was a fallback: the configured head %s did not serve it."
                % (model, prov, key, group, when, fb))
        ar = ("آخر رد اتقدّم من %s على %s بمفتاح %s، الساعة %s. "
              "وده كان fallback: الموديل الافتراضي %s هو اللي كان المفروض يرد ومردّش."
              % (model, prov, key, when, fb))
    else:
        text = ("The last answer was served by %s on %s, using key %s (router rung %s), at %s - "
                "that is the configured head, so there was no fallback."
                % (model, prov, key, group, when))
        ar = ("آخر رد اتقدّم من %s على %s بمفتاح %s، الساعة %s، ومفيش fallback."
              % (model, prov, key, when))

    if age_h is not None and age_h > stale_after_hours:
        text += (" Careful: that record is %.0f hours old, so it may not be from this session."
                 % age_h)
        ar += " خد بالك: السجل ده قديم (%d ساعة)، فيمكن ميكونش من الجلسة الحالية." % int(age_h)

    fields = {"known": True, "model": model, "provider": prov, "key": key, "group": group,
              "fallback_from": fb, "ts": ts, "age_hours": age_h, "text": text, "arabic": ar}
    return text, fields


def main(argv):
    text, fields = answer()
    if "--json" in argv:
        print(json.dumps(fields, ensure_ascii=False))
        return 0
    print(text)
    if fields.get("arabic"):
        print(fields["arabic"])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
