#!/usr/bin/env python3
"""Offline proofs for config/model_registry.py - no network, no keys, no sleeps.

Run: python3 config/test_model_registry.py
Every case below is a failure that has actually happened on this bot, or the exact
condition that made it happen.
"""
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import model_registry as R  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    if cond:
        print("PASS %s" % name)
    else:
        FAILS.append(name)
        print("FAIL %s %s" % (name, detail))


def fresh():
    return {"providers": {}, "dead": {}, "transient": {}}


# 1. The seed never contains a model the provider has withdrawn, and the head of the gemini
#    chain is the one the owner named. (gemini-2.5-pro as the configured head is the bug.)
seed_gemini = R.SEED["gemini"]["models"]
check("seed head is gemini-4-hydrogen", seed_gemini[0] == "gemini-4-hydrogen", seed_gemini)
check("seed has gemini-3.8-flash second", seed_gemini[1] == "gemini-3.8-flash", seed_gemini)
check("no dead model in any seed pool",
      all(not (set(v["models"]) & set(v["dead"])) for v in R.SEED.values()),
      {k: sorted(set(v["models"]) & set(v["dead"])) for k, v in R.SEED.items()})

# 2. A 404 retires the model, and the very next candidate list routes past it.
d = fresh()
d["providers"]["gemini"] = {"models": ["gemini-2.5-pro", "gemini-4-hydrogen"], "discovered_at": time.time()}
verdict = R.record_failure(d, "gemini", "gemini-2.5-pro", 404, "models/gemini-2.5-pro is not found")
check("404 retires", verdict == "retired", verdict)
cands = R.candidates(d, "gemini")
check("next message routes past the dead model", cands == ["gemini-4-hydrogen"], cands)
check("skip note names the dead model and its replacement",
      "gemini-2.5-pro" in R.skip_note(d, "gemini", "gemini-2.5-pro", cands[0])
      and "gemini-4-hydrogen" in R.skip_note(d, "gemini", "gemini-2.5-pro", cands[0]))

# 3. A decommissioned body with a 400 status still retires (Gemini answers some retirements
#    with 400 + model_decommissioned, not 404).
d = fresh()
check("model_decommissioned retires", R.record_failure(d, "gemini", "gemini-2.0-flash", 400,
      "Model gemini-2.0-flash is decommissioned") == "retired")

# 4. A 429 or a 5xx must NOT retire anything: a rate-limited model is still a working model,
#    and removing it would shrink the pool at exactly the moment it is most needed.
d = fresh()
d["providers"]["groq"] = {"models": ["openai/gpt-oss-120b", "openai/gpt-oss-20b"], "discovered_at": time.time()}
check("429 is transient", R.record_failure(d, "groq", "openai/gpt-oss-120b", 429, "rate limit") == "transient")
check("429 keeps the model in rotation",
      R.candidates(d, "groq") == ["openai/gpt-oss-120b", "openai/gpt-oss-20b"], R.candidates(d, "groq"))
d2 = fresh()
d2["providers"]["groq"] = {"models": ["openai/gpt-oss-120b"], "discovered_at": time.time()}
check("503 is transient", R.record_failure(d2, "groq", "openai/gpt-oss-120b", 503, "upstream") == "transient")
check("503 keeps the model in rotation", R.candidates(d2, "groq") == ["openai/gpt-oss-120b"])

# 5. Retirement is not permanent: after the TTL the model gets one more chance.
d = fresh()
now = 1_800_000_000.0
R.record_failure(d, "gemini", "gemini-2.5-pro", 404, "not found", now=now)
check("dead now", R.is_dead(d, "gemini", "gemini-2.5-pro", now=now))
check("still dead before TTL", R.is_dead(d, "gemini", "gemini-2.5-pro", now=now + R.DEAD_TTL - 60))
check("retried after TTL", not R.is_dead(d, "gemini", "gemini-2.5-pro", now=now + R.DEAD_TTL + 60))

# 6. The one that matters most: discovery must not resurrect a model the provider still lists.
#    This is how gemini-2.5-pro survived a daily discovery pass while 404ing every message.
d = fresh()
R.record_failure(d, "gemini", "gemini-2.5-pro", 404, "not found")
R.apply_discovery(d, "gemini", ["gemini-2.5-pro", "gemini-4-hydrogen", "gemini-3.8-flash"])
check("still listed but 404ing stays retired",
      R.candidates(d, "gemini") == ["gemini-4-hydrogen", "gemini-3.8-flash"], R.candidates(d, "gemini"))
R.apply_discovery(d, "gemini", ["gemini-4-hydrogen", "gemini-3.8-flash"])
check("dropped from the listing clears the dead entry",
      not R.is_dead(d, "gemini", "gemini-2.5-pro"))

# 7. Discovery cadence: once a day per provider, and a 404 does not wait for the next pass.
d = fresh()
now = 1_800_000_000.0
R.apply_discovery(d, "gemini", ["gemini-4-hydrogen"], now=now)
check("no re-discovery right after one", not R.should_discover(d, "gemini", now=now + 60))
check("re-discovery after a day", R.should_discover(d, "gemini", now=now + R.DAY + 1))
check("a provider never discovered is due", R.should_discover(d, "groq", now=now))
d3 = fresh()
R.record_failure(d3, "gemini", "gemini-4-hydrogen", 404, "not found")
check("a 404 leaves the provider due for a targeted re-check",
      R.should_discover(d3, "gemini", now=time.time(), interval=0))

# 8. Save and load survive a round trip, and a corrupt file never takes the router down.
with tempfile.TemporaryDirectory() as tmp:
    path = os.path.join(tmp, "registry.json")
    d = fresh()
    R.record_failure(d, "gemini", "gemini-2.5-pro", 404, "not found")
    R.save(d, path)
    back = R.load(path)
    check("round trip keeps the dead entry", R.is_dead(back, "gemini", "gemini-2.5-pro"))
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("{not json")
    safe = R.load(path)
    check("corrupt registry degrades to empty, not a crash", isinstance(safe, dict) and "dead" in safe)

# 9. The build-time filter: what the router actually calls before it seats a model.
check("filter drops a seed-dead model the provider still lists",
      R.filter_listed("gemini", ["gemini-2.5-pro", "gemini-4-hydrogen", "gemini-2.0-flash-lite"])
      == ["gemini-4-hydrogen"],
      R.filter_listed("gemini", ["gemini-2.5-pro", "gemini-4-hydrogen"]))
check("filter drops a runtime-retired model",
      R.filter_listed("groq", ["llama-3.3-70b-versatile", "openai/gpt-oss-120b"])
      == ["openai/gpt-oss-120b"])
check("filter never empties the pool", R.filter_listed("gemini", ["gemini-2.5-pro"]) == ["gemini-2.5-pro"])
check("filter passes an unknown provider through", R.filter_listed("nope", ["a", "b"]) == ["a", "b"])

print()
if FAILS:
    print("%d FAILED: %s" % (len(FAILS), ", ".join(FAILS)))
    sys.exit(1)
print("all cases pass")
