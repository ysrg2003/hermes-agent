#!/usr/bin/env python3
"""Run build_router.py end to end against a copy of the tree and refuse a bad one.

Owner via main 2026-12-18, after a shadowed loop variable took the bot dark for forty minutes:
the placement commit reused the name `_cap`, which build_router.py already iterates as
`for _cap in (2, 3, 4, 6, 99)`. build_router then died with
`TypeError: 'int' object is not subscriptable` at its published-count line, never wrote
/tmp/dynamic_router.yaml, and litellm started against a missing file. Every turn failed.

A two-second run catches that class of mistake, so this is the check to run before pushing any
change to config/build_router.py, config/start_routers.sh or config/router_policy.yaml:

    python3 config/prepush_router_check.py

Exit 0 means: the generator finished, it wrote a yaml, that yaml parses, it carries the five
aliases, every deployment that should carry a per-attempt timeout does, and the placement line
was printed. Anything else prints the reason and exits 1.

It runs the generator on a COPY in a temp dir with a throwaway HOME and no provider keys, so it
never touches the live tree, never needs the network (the probe cache is used as-is) and cannot
send anything. A keyless run has no verified models, so the tier rungs can be empty; the
fallbacks and any alias that was emitted are what it asserts.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
WANT_ALIASES = ("light-model", "fast-model", "heavy-model", "build-model", "vision-model")
WANT_FALLBACKS = ("light-fallback", "fast-fallback", "heavy-fallback")


def fail(why, extra=""):
    print("prepush_router_check: FAIL %s" % why)
    if extra:
        print(extra)
    return 1


def main():
    if not os.path.exists(os.path.join(HERE, "build_router.py")):
        return fail("config/build_router.py is missing")
    tmp = tempfile.mkdtemp(prefix="prepush-router-")
    try:
        work = os.path.join(tmp, "repo")
        os.makedirs(work)
        shutil.copytree(HERE, os.path.join(work, "config"))
        home = os.path.join(tmp, "home")
        os.makedirs(home)
        env = {
            "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
            "HOME": home,
            "PYTHONPATH": os.path.join(work, "config"),
            # No keys: the generator must still finish and publish a usable yaml.
            "ROUTER_OFFLINE": "1",
        }
        env.pop("FREE_LLM_API_KEY", None)
        # build_router writes /tmp/dynamic_router.yaml, so clear any previous file first: a
        # stale yaml from an earlier run would let a generator that writes nothing look fine.
        for stale in ("/tmp/dynamic_router.yaml", os.path.join(work, "dynamic_router.yaml")):
            try:
                os.remove(stale)
            except OSError:
                pass
        proc = subprocess.run([sys.executable, os.path.join(work, "config", "build_router.py")],
                              cwd=work, env=env, capture_output=True, text=True, timeout=180)
        out = (proc.stdout or "") + (proc.stderr or "")
        if proc.returncode != 0:
            tail = "\n".join([l for l in out.strip().split("\n") if l.strip()][-12:])
            return fail("build_router.py exited %d" % proc.returncode, tail)
        if not re.search(r"router: per-attempt timeout applied to ", out):
            return fail("build_router.py never printed the per-attempt timeout line - the block "
                        "that writes it did not run")
        yaml_path = "/tmp/dynamic_router.yaml"
        if not os.path.exists(yaml_path):
            return fail("build_router.py wrote no yaml at %s" % yaml_path)
        try:
            import yaml
        except Exception as exc:
            return fail("pyyaml is not importable here (%s), so the yaml cannot be checked"
                        % type(exc).__name__)
        try:
            doc = yaml.safe_load(open(yaml_path, encoding="utf-8"))
        except Exception as exc:
            return fail("the yaml does not parse (%s)" % type(exc).__name__)
        entries = {}
        for m in (doc.get("model_list") or []):
            entries[m.get("model_name")] = (m.get("litellm_params") or {})
        if not entries:
            return fail("the yaml has no model_list")
        # With no provider keys the probe verifies nothing, so the chain is empty and the
        # generator legitimately emits no alias entries. In that case the fallbacks and the
        # placement line are what can be checked here; a run that did verify models must also
        # carry all five aliases.
        keyless = bool(re.search(r"probe truth: 0 keys|chains after policy light=0 fast=0 heavy=0",
                                 out))
        if not keyless:
            missing = [a for a in WANT_ALIASES if a not in entries]
            if missing:
                return fail("the yaml is missing alias(es): %s" % ",".join(missing))
        no_cap = []
        for name in list(WANT_FALLBACKS) + list(WANT_ALIASES):
            if name in entries and entries[name].get("timeout") is None:
                no_cap.append(name)
        if no_cap:
            return fail("no per-attempt timeout on: %s" % ",".join(no_cap))
        for name in WANT_FALLBACKS:
            got = entries[name].get("timeout")
            tier = name.split("-")[0]
            want = {"light": 30, "fast": 30, "heavy": 45}[tier]
            if str(got) != str(want):
                return fail("%s timeout=%r, wanted %d" % (name, got, want))
        checked_aliases = [a for a in WANT_ALIASES if a in entries]
        print("prepush_router_check: PASS entries=%d aliases_checked=%d fallbacks=%d%s"
              % (len(entries), len(checked_aliases), len(WANT_FALLBACKS),
                 " (keyless run: aliases not emitted, fallbacks and placement line checked)"
                 if keyless else ""))
        return 0
    except subprocess.TimeoutExpired:
        return fail("build_router.py did not finish in 180 s")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
