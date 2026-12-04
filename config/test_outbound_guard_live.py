#!/usr/bin/env python3
"""Live proof that the outbound guard is actually on the send path.

Run this INSIDE the hermes container (the same image the chat session uses):

    python3 config/test_outbound_guard_live.py

Why this exists: config/outbound_guard.py has a test for clean(), but a cleaner
that nobody calls is not a guard (learning log 14). This harness runs in the
gateway's own interpreter, installs the guard, and then sends a message that
carries injected foreign characters through a real send path with the transport
stubbed. Nothing leaves the container.

It proves, per scenario:
  guard_active - outbound_guard.install() patched something.
  clean        - a payload carrying the injected text reached the stubbed
                 transport with the drift removed and the Arabic intact.

Scenarios (one process each, because install() mutates modules):
  both - attribute patch + HTTP net (the production setting)
  http - HTTP net alone: proves the net alone catches a leak
  attr - attribute patch alone: informational

Two send paths are exercised in each scenario:
  hermes - the discovered hermes send function, when one is found
  direct - a direct POST to api.telegram.org/sendMessage through whichever
           HTTP library the image has (httpx / requests / aiohttp). This is the
           path every Telegram client library ends up using, so it proves the
           net where the gateway actually sends.

Exit code 0 only when `both` and `http` each show a clean payload.
"""
import importlib
import importlib.util
import inspect
import json
import os
import sys
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.getcwd())

INJECTED = "تم الإرسال 需要 к теперь gjennom المشروع"
MUST_KEEP = "تم الإرسال"
MUST_DROP = ["需", "要", "к", "теперь", "gjennom"]
TG_URL = "https://api.telegram.org/bot0:TESTTOKEN/sendMessage"

HERMES_HOME = "/opt/hermes"
DIAG = []


def _site_packages():
    import glob
    return sorted(glob.glob(os.path.join(HERMES_HOME, ".venv", "lib", "python*",
                                         "site-packages")))


def _hermes_env():
    env = dict(os.environ)
    parts = [HERMES_HOME] + _site_packages()
    old = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = ":".join(parts + ([old] if old else []))
    return env


def gateway_python():
    """The interpreter the gateway itself runs under."""
    for py in (os.path.join(HERMES_HOME, ".venv", "bin", "python3"),
               os.path.join(HERMES_HOME, ".venv", "bin", "python")):
        if os.path.exists(py):
            return py
    return None


def reexec_in_gateway_python():
    if os.environ.get("OUTBOUND_GUARD_REEXEC") == "1":
        return False
    py = gateway_python()
    if not py or os.path.realpath(py) == os.path.realpath(sys.executable):
        return False
    env = _hermes_env()
    env["OUTBOUND_GUARD_REEXEC"] = "1"
    os.execve(py, [py, os.path.abspath(__file__)] + sys.argv[1:], env)
    return True


def _py_files(root, prune=(), limit=4000):
    n = 0
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames
                       if d not in prune and not d.startswith(".")]
        for fn in filenames:
            if fn.endswith(".py"):
                n += 1
                if n > limit:
                    return
                yield os.path.join(dirpath, fn)


def scan_for_sends():
    """Find the files that talk to the Telegram send API, and say what we saw."""
    markers = ("sendMessage", "api.telegram.org", "send_message")
    hits = []
    scanned = 0
    roots = [HERMES_HOME] + _site_packages()
    for root in roots:
        if not os.path.isdir(root):
            continue
        for path in _py_files(root, prune=("tools", "node_modules", "__pycache__", ".git")):
            scanned += 1
            try:
                if os.path.getsize(path) > 2000000:
                    continue
                with open(path, "r", encoding="utf-8", errors="ignore") as fh:
                    text = fh.read()
            except Exception:
                continue
            found = [m for m in markers if m in text]
            if found:
                hits.append({"path": path, "markers": found})
    DIAG.append("scanned_py_files=%d roots=%s" % (scanned, roots))
    DIAG.append("send_hits=%d" % len(hits))
    for h in hits[:12]:
        DIAG.append("hit %s %s" % (h["path"], h["markers"]))
    return hits


def module_for(path):
    """Import the module that owns a file, if its directory is importable."""
    for base in [HERMES_HOME] + _site_packages() + [p for p in sys.path if p]:
        if not base or not path.startswith(base.rstrip("/") + "/"):
            continue
        rel = path[len(base.rstrip("/")) + 1:]
        if rel.endswith(".py"):
            rel = rel[:-3]
        parts = [p for p in rel.split("/") if p]
        if parts and parts[-1] == "__init__":
            parts = parts[:-1]
        if not parts:
            continue
        name = ".".join(parts)
        try:
            if base not in sys.path:
                sys.path.insert(0, base)
            return importlib.import_module(name)
        except Exception as exc:
            DIAG.append("import %s failed: %s" % (name, str(exc)[:120]))
            return None
    return None


def hermes_send_callables(hits):
    """Callables in the hermes code that send Telegram text, shortest first."""
    out = []
    seen = set()
    for hit in hits:
        path = hit["path"]
        if "/.venv/" in path and "hermes" not in path.lower():
            continue  # a third-party library, not hermes code
        mod = module_for(path)
        if mod is None or mod.__name__ in seen:
            continue
        seen.add(mod.__name__)
        for attr, obj in list(vars(mod).items()):
            if not (inspect.isfunction(obj) or inspect.ismethod(obj)):
                continue
            try:
                src = inspect.getsource(obj)
            except Exception:
                continue
            if "sendMessage" in src or "api.telegram.org" in src or "send_message" in src:
                out.append((mod.__name__, attr, len(src)))
    out.sort(key=lambda t: t[2])
    return [(m, a) for m, a, _ in out]


def stub_transport(captured):
    """Capture outbound HTTP without sending it anywhere."""
    def make_capture(label):
        def post(url, *a, **kw):
            captured.append({"via": label, "url": str(url)[:120],
                             "data": kw.get("data"), "json": kw.get("json")})

            class R:
                status_code = 200
                text = '{"ok":true,"result":{}}'

                def json(self):
                    return {"ok": True, "result": {}}
            return R()
        return post

    def wrap(label, mod, attr):
        if mod is None:
            return
        try:
            setattr(mod, attr, make_capture(label))
        except Exception:
            pass

    try:
        import httpx
        wrap("httpx.post", httpx, "post")
        wrap("httpx.Client.post", httpx.Client, "post")
        wrap("httpx.AsyncClient.post", httpx.AsyncClient, "post")
    except Exception:
        pass
    try:
        import requests
        wrap("requests.post", requests, "post")
        wrap("requests.Session.post", requests.Session, "post")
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
    if not payload:
        return ""
    d = payload.get("data") or payload.get("json") or {}
    if isinstance(d, str):
        return d
    for key in ("text", "message", "text_body"):
        if isinstance(d, dict) and d.get(key):
            return str(d[key])
    return json.dumps(d, ensure_ascii=False)


def _is_clean(delivered):
    return bool(delivered) and MUST_KEEP in delivered and not any(
        bad in delivered for bad in MUST_DROP)


def direct_send(captured):
    """POST to the real telegram endpoint through the image's HTTP libraries."""
    tried = []
    for libname in ("httpx", "requests"):
        if importlib.util.find_spec(libname) is None:
            continue
        mod = importlib.import_module(libname)
        before = len(captured)
        try:
            mod.post(TG_URL, data={"chat_id": "0", "text": INJECTED})
        except Exception as exc:
            DIAG.append("%s.post raised: %s" % (libname, str(exc)[:120]))
        tried.append("%s:%d" % (libname, len(captured) - before))
    return tried


def call_hermes_send(mod_name, attr, captured):
    mod = importlib.import_module(mod_name)
    fn = getattr(mod, attr)
    before = len(captured)
    attempts = (
        lambda: fn("0", INJECTED),
        lambda: fn(chat_id="0", text=INJECTED),
        lambda: fn(text=INJECTED),
    )
    for attempt in attempts:
        try:
            out = attempt()
        except TypeError:
            continue
        if inspect.isawaitable(out):
            import asyncio
            try:
                asyncio.run(out)
            except Exception as exc:
                DIAG.append("await raised: %s" % str(exc)[:120])
        break
    return len(captured) - before


def main(mode):
    os.environ["OUTBOUND_GUARD_MODE"] = mode
    result = {"mode": mode, "python": sys.executable, "guard_active": False,
              "paths": {}, "clean": False, "diag": DIAG, "notes": []}

    hits = scan_for_sends()
    targets = hermes_send_callables(hits)
    result["hermes_targets"] = ["%s.%s" % t for t in targets[:5]]
    DIAG.append("hermes_targets=%s" % (result["hermes_targets"],))

    # Stub the transport FIRST, then install the guard, so the guard's wrappers
    # sit on top of the capture and we see exactly what would have left the
    # process. (Stubbing after install() replaces the guard and hides a leak:
    # proved locally 2026-12-04.)
    captured = []
    stub_transport(captured)

    import outbound_guard
    result["guard_active"] = bool(outbound_guard.install())
    result["install_report"] = getattr(outbound_guard, "LAST_REPORT", None)

    result["paths"]["direct"] = direct_send(captured)
    if targets:
        mod_name, attr = targets[0]
        try:
            n = call_hermes_send(mod_name, attr, captured)
            result["paths"]["hermes"] = "%s.%s:%d" % (mod_name, attr, n)
        except Exception:
            result["notes"].append("hermes send raised: " +
                                   traceback.format_exc(limit=2).splitlines()[-1])

    delivered = [text_of(c) for c in captured]
    result["delivered"] = delivered[:4]
    result["clean"] = any(_is_clean(d) for d in delivered)
    result["dirty"] = [d for d in delivered if d and not _is_clean(d)][:2]
    if not captured:
        result["notes"].append("nothing reached the stubbed transport")
    print(json.dumps(result, ensure_ascii=False))
    return 0 if (result["guard_active"] and result["clean"]) else 1


if __name__ == "__main__":
    reexec_in_gateway_python()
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

    ok = bool(scenarios.get("both", {}).get("clean")) and bool(
        scenarios.get("http", {}).get("clean"))
    print(json.dumps({"scenarios": scenarios, "pass": ok}, ensure_ascii=False))
    sys.exit(0 if ok else 1)
