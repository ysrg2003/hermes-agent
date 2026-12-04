#!/usr/bin/env python3
"""Live proof that the outbound guard is actually on the send path.

Run this INSIDE the hermes container (the same image the chat session uses):

    python3 config/test_outbound_guard_live.py

Why this exists: config/outbound_guard.py has a test for clean(), but a cleaner
that nobody calls is not a guard (learning log 14). This harness proves three
things in one run, and prints a single JSON line per scenario:

  target_found  - the real outbound send function was located by scanning the
                  installed hermes code for what posts to
                  api.telegram.org/sendMessage. Its module.attr is reported.
  guard_active  - outbound_guard.install() returned True and patched something.
  clean         - a message carrying injected foreign characters was passed
                  through that send function with a stubbed transport, and the
                  text that reached the transport came out clean.

Scenarios (one process each, because install() mutates modules):
  both - attribute patch + HTTP net (the production setting)
  http - HTTP net alone, attribute patch off: proves the net alone catches a leak
  attr - attribute patch alone: informational, says whether it found the path

Nothing leaves the container: the transport is stubbed before the call.
Exit code 0 only when `both` and `http` both come out clean.
"""
import importlib
import inspect
import json
import os
import sys
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.getcwd())

# A message an Arabic reply must never carry: CJK, Cyrillic, Hangul and a
# lowercase Norwegian word glued into Arabic - the exact drift the owner saw.
INJECTED = "تم الإرسال 需要 к теперь gjennom المشروع"
MUST_KEEP = "تم الإرسال"
MUST_DROP = ["需", "要", "к", "теперь", "gjennom"]

# The container's hermes lives here (measured: run 47326844383). The `hermes`
# wrapper puts the repo root and the venv's site-packages on PYTHONPATH; a bare
# venv interpreter does not have them, so we set the same pair ourselves.
HERMES_HOME = "/opt/hermes"

DIAG = []


def _hermes_env():
    """Env that makes the hermes code importable, like the `hermes` wrapper."""
    import glob

    env = dict(os.environ)
    parts = [HERMES_HOME]
    parts.extend(sorted(glob.glob(os.path.join(HERMES_HOME, ".venv", "lib",
                                               "python*", "site-packages"))))
    old = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = ":".join(parts + ([old] if old else []))
    return env


def hermes_python():
    """Return an interpreter that can import the hermes code, or None."""
    import glob
    import shutil
    import subprocess

    probe = (
        "import importlib,pkgutil,sys\n"
        "names=[m.name for m in pkgutil.iter_modules() if 'hermes' in m.name.lower()]\n"
        "ok=[]\n"
        "for n in names:\n"
        "    try:\n"
        "        importlib.import_module(n); ok.append(n)\n"
        "    except Exception: pass\n"
        "print(ok)"
    )
    DIAG.append("sys.executable=%s" % sys.executable)
    hermes_bin = shutil.which("hermes")
    DIAG.append("which hermes=%s" % hermes_bin)
    candidates = [os.path.join(HERMES_HOME, ".venv", "bin", "python3"),
                  os.path.join(HERMES_HOME, ".venv", "bin", "python")]
    for pat in ("/opt/hermes/*/bin/python3", "/opt/hermes/*/.venv/bin/python3"):
        candidates.extend(sorted(glob.glob(pat)))
    DIAG.append("candidates=%s" % candidates[:8])
    for py in candidates:
        if not os.path.exists(py):
            continue
        try:
            res = subprocess.run([py, "-c", probe], capture_output=True, timeout=90,
                                 env=_hermes_env())
        except Exception as exc:
            DIAG.append("candidate %s error %s" % (py, exc))
            continue
        out = (res.stdout or b"").decode("utf-8", "replace").strip()
        if res.returncode == 0 and out and out != "[]":
            DIAG.append("candidate %s imports %s" % (py, out[:300]))
            return py
        DIAG.append("candidate %s: %s" % (
            py, (out or (res.stderr or b"").decode("utf-8", "replace"))[-150:].replace("\n", " ")))
    return None


def reexec_in_hermes_python():
    """Re-run this file under the interpreter that actually has hermes."""
    if os.environ.get("OUTBOUND_GUARD_REEXEC") == "1":
        return False
    import pkgutil
    if any("hermes" in m.name.lower() for m in pkgutil.iter_modules()):
        return False  # already in the right interpreter
    py = hermes_python()
    if not py:
        return False
    env = _hermes_env()
    env["OUTBOUND_GUARD_REEXEC"] = "1"
    os.execve(py, [py, os.path.abspath(__file__)] + sys.argv[1:], env)
    return True


def find_send_target():
    """Return (module, attr, fn, note) for the function that sends TG text."""
    import outbound_guard

    discovered = outbound_guard._discover_send_targets()
    DIAG.append("discovered=%s" % (discovered[:6],))
    if not discovered:
        return None, None, None, "no code posting to sendMessage was found"
    mod_name, attr = discovered[0]
    try:
        mod = importlib.import_module(mod_name)
    except Exception as exc:
        return None, None, None, "discovered %s but import failed: %s" % (mod_name, exc)
    fn = getattr(mod, attr, None)
    if fn is None:
        return None, None, None, "discovered %s.%s but it is gone" % (mod_name, attr)
    others = ["%s.%s" % pair for pair in discovered[1:4]]
    return mod, attr, fn, "target %s.%s; others %s" % (mod_name, attr, others)


def stub_transport(captured):
    """Capture outbound HTTP without sending it anywhere."""
    def make_capture(label):
        def post(url, *a, **kw):
            captured.append({"via": label, "url": str(url)[:120],
                             "data": kw.get("data"), "json": kw.get("json")})

            class R:
                status_code = 200
                text = '{"ok":true}'

                def json(self):
                    return {"ok": True}
            return R()
        return post

    try:
        import requests
        requests.post = make_capture("requests.post")
        requests.Session.post = lambda self, url, *a, **kw: make_capture("requests.Session.post")(url, *a, **kw)
    except Exception:
        pass
    try:
        import httpx
        httpx.post = make_capture("httpx.post")
        httpx.Client.post = lambda self, url, *a, **kw: make_capture("httpx.Client.post")(url, *a, **kw)
    except Exception:
        pass
    try:
        import aiohttp

        async def aio_capture(self, url, *a, **kw):
            return make_capture("aiohttp.ClientSession.post")(url, *a, **kw)
        aiohttp.ClientSession.post = aio_capture
    except Exception:
        pass


def text_of(payload):
    """Pull the message text out of whatever shape the send used."""
    if not payload:
        return ""
    d = payload.get("data") or payload.get("json") or {}
    if isinstance(d, str):
        return d
    for key in ("text", "message", "text_body"):
        if isinstance(d, dict) and d.get(key):
            return str(d[key])
    return json.dumps(d, ensure_ascii=False)


def _call_send(fn):
    """Call the send function with the injected text, awaiting if it is async."""
    import asyncio

    attempts = (
        lambda: fn("0", INJECTED),
        lambda: fn(chat_id="0", text=INJECTED),
        lambda: fn(text=INJECTED),
    )
    last = None
    for attempt in attempts:
        try:
            out = attempt()
        except TypeError as exc:
            last = exc
            continue
        if inspect.isawaitable(out):
            return asyncio.run(out)
        return out
    if last:
        raise last
    return None


def main(mode):
    os.environ["OUTBOUND_GUARD_MODE"] = mode
    result = {"mode": mode, "target_found": False, "target": None,
              "guard_active": False, "clean": False, "delivered": None,
              "diag": DIAG, "notes": []}

    mod, attr, fn, note = find_send_target()
    result["notes"].append(note)
    if mod is None:
        print(json.dumps(result, ensure_ascii=False))
        return 1
    result["target_found"] = True
    result["target"] = "%s.%s" % (mod.__name__, attr)

    import outbound_guard
    result["guard_active"] = bool(outbound_guard.install())
    result["install_report"] = getattr(outbound_guard, "LAST_REPORT", None)
    fn = getattr(mod, attr)  # install() may have replaced the module attribute

    captured = []
    stub_transport(captured)

    # Call the real send function with the injected text. Chat id is a dummy:
    # the transport is stubbed, so nothing is delivered anywhere.
    try:
        _call_send(fn)
    except Exception:
        result["notes"].append("send call raised: " + traceback.format_exc(limit=2).splitlines()[-1])

    if not captured:
        result["notes"].append("nothing reached the stubbed transport")
        print(json.dumps(result, ensure_ascii=False))
        return 1

    delivered = text_of(captured[0])
    result["delivered"] = delivered
    result["clean"] = bool(delivered) and MUST_KEEP in delivered and not any(
        bad in delivered for bad in MUST_DROP)
    print(json.dumps(result, ensure_ascii=False))
    return 0 if (result["target_found"] and result["guard_active"] and result["clean"]) else 1


if __name__ == "__main__":
    # Hermes runs from its own interpreter, not from the container's python3.
    # Hop into that interpreter before doing anything else, or every result
    # below is meaningless (run 47317301403).
    reexec_in_hermes_python()
    # One process per mode: install() mutates modules, so the attribute patch
    # from one scenario would hide the other.
    if "--mode" in sys.argv:
        sys.exit(main(sys.argv[sys.argv.index("--mode") + 1]))

    import subprocess
    scenarios = {}
    for m in ("both", "http", "attr"):
        proc = subprocess.run([sys.executable, os.path.abspath(__file__),
                               "--mode", m], capture_output=True, text=True)
        lines = (proc.stdout or "").strip().splitlines()
        try:
            scenarios[m] = json.loads(lines[-1]) if lines else {"error": proc.stderr[-400:]}
        except Exception:
            scenarios[m] = {"error": (proc.stdout or proc.stderr)[-400:]}

    # The proof the owner needs: the HTTP net alone must clean the text when the
    # attribute patch is off, and the full install must clean it too. The
    # attribute-only run is informational - it says whether the precise patch
    # actually found the real send path in this image.
    ok = bool(scenarios.get("both", {}).get("clean")) and bool(
        scenarios.get("http", {}).get("clean"))
    print(json.dumps({"scenarios": scenarios, "pass": ok}, ensure_ascii=False))
    sys.exit(0 if ok else 1)
