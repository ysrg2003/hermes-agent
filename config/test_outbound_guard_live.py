#!/usr/bin/env python3
"""Live proof that the outbound guard is actually on the send path.

Run this INSIDE the hermes container (the same image the chat session uses):

    python3 config/test_outbound_guard_live.py

Why this exists: config/outbound_guard.py has a test for clean(), but a cleaner
that nobody calls is not a guard (learning log 14). This harness proves three
things in one run, and prints a single JSON line:

  target_found  - the real outbound send function was located by scanning the
                  installed hermes package for the code that posts to
                  api.telegram.org/sendMessage. Its module.attr is reported.
  guard_active  - outbound_guard.install() returned True and patched something.
  clean         - a message carrying injected foreign characters was passed
                  through that send function with a stubbed transport, and the
                  text that reached the transport came out clean.

Nothing leaves the container: the transport is stubbed before the call.
Exit code 0 only when all three are true.
"""
import importlib
import inspect
import json
import os
import pkgutil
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


DIAG = []


def hermes_python():
    """Return an interpreter that can import hermes, or None.

    The container's plain `python3` is pm's managed python and does NOT have
    the hermes package (proved by run 47317301403, 2026-12-04). Hermes itself
    runs from a project venv, so the guard can only ever be live in that
    interpreter - and this harness must run there too, or it proves nothing.
    """
    import glob
    import shutil
    import subprocess

    DIAG.append("sys.executable=%s" % sys.executable)
    hermes_bin = shutil.which("hermes")
    DIAG.append("which hermes=%s" % hermes_bin)
    if hermes_bin:
        try:
            with open(hermes_bin, "rb") as fh:
                head = fh.read(200).decode("utf-8", "replace").splitlines()[:2]
            DIAG.append("hermes head=%s" % head)
        except Exception as exc:
            DIAG.append("hermes head unreadable: %s" % exc)
    candidates = []
    try:
        from pm import project_venv_dir  # type: ignore
        pv = str(project_venv_dir())
        DIAG.append("pm.project_venv_dir=%s" % pv)
        candidates.append(os.path.join(pv, "bin", "python3"))
        candidates.append(pv)
    except Exception as exc:
        DIAG.append("pm import failed: %s" % exc)
    for pat in ("/opt/hermes/.venv/bin/python3", "/opt/hermes/venv/bin/python3",
                "/opt/hermes/*/bin/python3", "/opt/hermes/*/.venv/bin/python3",
                "/opt/hermes/venv/*/bin/python3",
                os.path.expanduser("~/.hermes/venv/bin/python3"),
                os.path.expanduser("~/.hermes/*/bin/python3"),
                os.path.expanduser("~/.local/share/uv/tools/*/bin/python3")):
        candidates.extend(sorted(glob.glob(pat)))
    DIAG.append("candidates=%s" % candidates[:12])
    for py in candidates:
        if not os.path.exists(py):
            continue
        try:
            ok = subprocess.run([py, "-c", "import hermes"], capture_output=True,
                                timeout=60)
        except Exception as exc:
            DIAG.append("candidate %s error %s" % (py, exc))
            continue
        if ok.returncode == 0:
            DIAG.append("candidate %s imports hermes" % py)
            return py
        DIAG.append("candidate %s: %s" % (py, (ok.stderr or b"").decode("utf-8", "replace")[-120:].replace("\n", " ")))
    return None


def reexec_in_hermes_python():
    """Re-run this file under the interpreter that actually has hermes."""
    if os.environ.get("OUTBOUND_GUARD_REEXEC") == "1":
        return False
    try:
        import hermes  # noqa: F401
        return False  # already in the right interpreter
    except Exception:
        pass
    py = hermes_python()
    if not py:
        return False
    os.environ["OUTBOUND_GUARD_REEXEC"] = "1"
    os.execv(py, [py, os.path.abspath(__file__)] + sys.argv[1:])
    return True


def find_send_target():
    """Return (module, attr, fn) for the function that sends Telegram text."""
    found = []
    try:
        import hermes  # noqa: F401
    except Exception as exc:
        return None, None, None, f"hermes package not importable: {exc}"

    root = os.path.dirname(importlib.import_module("hermes").__file__)
    for mod_info in pkgutil.walk_packages([root], prefix="hermes."):
        name = mod_info.name
        try:
            mod = importlib.import_module(name)
        except Exception:
            continue
        for attr, obj in vars(mod).items():
            fn = obj
            if inspect.ismethod(fn) or inspect.isfunction(fn):
                try:
                    src = inspect.getsource(fn)
                except Exception:
                    continue
                if "sendMessage" in src:
                    found.append((mod, attr, fn, src))
    # Prefer the shortest wrapper: it is the one the gateway calls.
    found.sort(key=lambda t: len(t[3]))
    if not found:
        return None, None, None, "no function posting to sendMessage was found"
    mod, attr, fn, _ = found[0]
    others = [f"{m.__name__}.{a}" for m, a, _, _ in found[1:4]]
    return mod, attr, fn, f"candidates: {[f'{mod.__name__}.{attr}'] + others}"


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
    result["target"] = f"{mod.__name__}.{attr}"

    import outbound_guard
    result["guard_active"] = bool(outbound_guard.install())
    result["install_report"] = getattr(outbound_guard, "LAST_REPORT", None)
    fn = getattr(mod, attr)  # install() may have replaced the module attribute

    captured = []
    stub_transport(captured)

    # Call the real send function with the injected text. Chat id is a dummy:
    # the transport is stubbed, so nothing is delivered anywhere.
    try:
        try:
            fn("0", INJECTED)
        except TypeError:
            try:
                fn(chat_id="0", text=INJECTED)
            except TypeError:
                fn(text=INJECTED)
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
    # Hermes runs from a project venv, not from the container's python3. Hop
    # into that interpreter before doing anything else, or every result below
    # is meaningless (run 47317301403).
    reexec_in_hermes_python()
    # One process per mode: install() mutates modules, so the attribute patch
    # from one scenario would hide the other.
    if "--mode" in sys.argv:
        sys.exit(main(sys.argv[sys.argv.index("--mode") + 1]))

    import subprocess
    scenarios = {}
    for m in ("both", "attr", "http"):
        proc = subprocess.run([sys.executable, os.path.abspath(__file__),
                               "--mode", m], capture_output=True, text=True)
        line = (proc.stdout or "").strip().splitlines()
        try:
            scenarios[m] = json.loads(line[-1]) if line else {"error": proc.stderr[-400:]}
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
