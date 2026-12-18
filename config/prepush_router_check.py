#!/usr/bin/env python3
"""Run build_router.py end to end against canned probe truth and refuse a bad yaml.

Owner via main 2026-12-18, after a shadowed loop variable took the bot dark for forty minutes:
the placement commit reused the name `_cap`, which build_router.py already iterates as
`for _cap in (2, 3, 4, 6, 99)`. build_router then died with
`TypeError: 'int' object is not subscriptable` at its published-count line, never wrote
/tmp/dynamic_router.yaml, and litellm started against a missing file. Every turn failed.

Run it before pushing any change to config/build_router.py, config/start_routers.sh or
config/router_policy.yaml:

    python3 config/prepush_router_check.py

A keyless run was the first version of this gate and it was too weak (auditor finding, via main
2026-12-18): with no verified model the generator emits no alias block at all, so both alias
defects of that night - the missing drop_params and then the missing per-attempt timeout - would
have passed it green. The gate now feeds the generator canned probe truth instead of relying on
real keys: a fixture cache in knowledge/model_cache.json plus dummy key values, which is a cache
hit, so it seats a deterministic ladder without touching the network. Two fixtures run, one with
an nvidia rung and one without, so the nvidia-only drop_params branch is exercised in both
directions.

What a PASS asserts, per fixture:
  - the generator exited zero, printed its placement line, and wrote a yaml that parses;
  - all five aliases exist (light/fast/heavy/build/vision);
  - every alias carries a per-attempt timeout, and light/fast are 30 s, heavy is 45 s;
  - every tier fallback carries its own tier's number;
  - last-resort carries no timeout at all (uncapped by design);
  - with an nvidia rung present: the heavy alias resolves onto nvidia and every nvidia entry
    carries drop_params: true; without one: no entry carries drop_params.

A PASS means the generator runs and the ladder it built is sound. It is not a statement about
live provider health, which only a real boot measures.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
WANT_ALIASES = ("light-model", "fast-model", "heavy-model", "build-model", "vision-model")
ALIAS_TIMEOUT = {"light-model": "30", "fast-model": "30", "heavy-model": "45"}
FALLBACK_TIMEOUT = {"light-fallback": "30", "fast-fallback": "30", "heavy-fallback": "45"}

FIXTURES = {
    "with-nvidia": {
        "env": {"GEMINI_API_KEY": "fixture-gemini-key", "NVIDIA_API_KEY": "fixture-nvidia-key"},
        "valid": [["gemini", "gemini-3.5-flash-lite", "GEMINI_API_KEY"],
                  ["gemini", "gemini-3.5-flash", "GEMINI_API_KEY"],
                  ["nvidia", "nvidia/nemotron-3-ultra-550b", "NVIDIA_API_KEY"]],
        "nvidia": True,
    },
    "no-nvidia": {
        "env": {"GEMINI_API_KEY": "fixture-gemini-key", "GROQ_API_KEY": "fixture-groq-key"},
        "valid": [["gemini", "gemini-3.5-flash-lite", "GEMINI_API_KEY"],
                  ["gemini", "gemini-3.5-flash", "GEMINI_API_KEY"],
                  ["groq", "openai/gpt-oss-120b", "GROQ_API_KEY"]],
        "nvidia": False,
    },
}


def fail(why, extra=""):
    print("prepush_router_check: FAIL %s" % why)
    if extra:
        print(extra)
    return 1


def run_fixture(name, spec):
    """Run the generator once under canned probe truth. Returns (ok, detail)."""
    tmp = tempfile.mkdtemp(prefix="prepush-router-")
    work = os.path.join(tmp, "repo")
    os.makedirs(work)
    shutil.copytree(HERE, os.path.join(work, "config"))
    os.makedirs(os.path.join(work, "knowledge"))
    os.makedirs(os.path.join(work, ".hermes-memory", "logs"))
    home = os.path.join(tmp, "home")
    os.makedirs(home)
    with open(os.path.join(work, "knowledge", "model_cache.json"), "w") as f:
        json.dump({"ts": time.time(), "valid": spec["valid"], "tool_ok": []}, f)
    env = {
        "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
        "HOME": home,
        "PYTHONPATH": os.path.join(work, "config"),
    }
    env.update(spec["env"])
    for stale in ("/tmp/dynamic_router.yaml", os.path.join(work, "dynamic_router.yaml")):
        try:
            os.remove(stale)
        except OSError:
            pass
    try:
        proc = subprocess.run([sys.executable, os.path.join(work, "config", "build_router.py")],
                              cwd=work, env=env, capture_output=True, text=True, timeout=180)
        out = (proc.stdout or "") + (proc.stderr or "")
        if proc.returncode != 0:
            tail = "\n".join([l for l in out.strip().split("\n") if l.strip()][-12:])
            return False, "fixture %s: build_router.py exited %d\n%s" % (name, proc.returncode, tail)
        m = re.search(r"per-attempt timeout applied to (\d+) tier rung\(s\), (\d+) tier "
                      r"fallback\(s\), (\d+) alias\(es\)", out)
        if not m:
            return False, ("fixture %s: the per-attempt timeout line was never printed - the "
                           "block that writes it did not run" % name)
        yaml_path = "/tmp/dynamic_router.yaml"
        if not os.path.exists(yaml_path):
            return False, "fixture %s: build_router.py wrote no yaml at %s" % (name, yaml_path)
        try:
            import yaml
        except Exception as exc:
            return False, ("pyyaml is not importable here (%s), so the yaml cannot be checked"
                           % type(exc).__name__)
        try:
            doc = yaml.safe_load(open(yaml_path, encoding="utf-8"))
        except Exception as exc:
            return False, "fixture %s: the yaml does not parse (%s)" % (name, type(exc).__name__)
        entries = {}
        for e in (doc.get("model_list") or []):
            entries[e.get("model_name")] = (e.get("litellm_params") or {})
        if not entries:
            return False, "fixture %s: the yaml has no model_list" % name
        emitted_aliases = [a for a in WANT_ALIASES if a in entries]
        if not emitted_aliases:
            return False, ("fixture %s: aliases not emitted in this run - alias assertions NOT "
                           "covered (the fixture seated no chain, so this gate proves nothing "
                           "about the alias block)" % name)
        missing = [a for a in WANT_ALIASES if a not in entries]
        if missing:
            return False, "fixture %s: the yaml is missing alias(es): %s" % (name, ",".join(missing))
        if int(m.group(3)) != len(WANT_ALIASES):
            return False, ("fixture %s: the placement line claims %s aliases, the yaml has %d"
                           % (name, m.group(3), len(emitted_aliases)))
        for alias, want in ALIAS_TIMEOUT.items():
            got = entries[alias].get("timeout")
            if str(got) != want:
                return False, "fixture %s: %s timeout=%r, wanted %s s" % (name, alias, got, want)
        for alias in ("build-model", "vision-model"):
            got = entries[alias].get("timeout")
            if got is None:
                return False, ("fixture %s: %s carries no per-attempt timeout, so the gateway's "
                               "first call to it is uncapped" % (name, alias))
            if str(got) not in ("30", "45"):
                return False, "fixture %s: %s timeout=%r, wanted 30 or 45" % (name, alias, got)
        for fb, want in FALLBACK_TIMEOUT.items():
            got = entries[fb].get("timeout")
            if str(got) != want:
                return False, "fixture %s: %s timeout=%r, wanted %s s" % (name, fb, got, want)
        if "last-resort" not in entries:
            return False, "fixture %s: no last-resort deployment" % name
        if "timeout" in entries["last-resort"]:
            return False, ("fixture %s: last-resort carries timeout=%r, it is meant to be uncapped"
                           % (name, entries["last-resort"].get("timeout")))
        nvidia = [n for n, p in entries.items() if "nvidia_nim/" in str(p.get("model", ""))]
        with_drop = [n for n, p in entries.items() if p.get("drop_params")]
        if spec["nvidia"]:
            if not nvidia:
                return False, ("fixture %s: the fixture put an nvidia rung in the cache but no "
                               "nvidia deployment reached the yaml" % name)
            lacking = [n for n in nvidia if not entries[n].get("drop_params")]
            if lacking:
                return False, ("fixture %s: nvidia entries without drop_params: %s"
                               % (name, ",".join(lacking)))
            if "nvidia_nim/" not in str(entries["heavy-model"].get("model", "")):
                return False, ("fixture %s: heavy-model resolves to %r, not the nvidia rung, so "
                               "the alias drop_params branch was never exercised"
                               % (name, entries["heavy-model"].get("model")))
        else:
            if with_drop:
                return False, ("fixture %s: drop_params on %s but the fixture had no nvidia rung"
                               % (name, ",".join(with_drop)))
        detail = ("fixture %s: entries=%d aliases=%d nvidia=%d drop_params=%d "
                  "last-resort=uncapped" % (name, len(entries), len(emitted_aliases),
                                            len(nvidia), len(with_drop)))
        return True, detail
    except subprocess.TimeoutExpired:
        return False, "fixture %s: build_router.py did not finish in 180 s" % name
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main():
    if not os.path.exists(os.path.join(HERE, "build_router.py")):
        return fail("config/build_router.py is missing")
    lines = []
    for name in ("with-nvidia", "no-nvidia"):
        ok, detail = run_fixture(name, FIXTURES[name])
        print("prepush_router_check: %s" % detail)
        if not ok:
            return fail("fixture %s did not pass" % name)
        lines.append(detail)
    print("prepush_router_check: PASS %d fixtures, %d aliases asserted each (%s)"
          % (len(lines), len(WANT_ALIASES), ", ".join(l.split(":")[0] for l in lines)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
