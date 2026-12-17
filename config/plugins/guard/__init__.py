"""guard plugin: install config/outbound_guard.py inside the live gateway, and
register the secret-intake hook from config/secret_intake.py.

Why a plugin: sitecustomize needs a writable site-packages (root-owned here) or
an enabled user site (venvs ignore it), so the guard never loaded. Hermes loads
plugins from $HERMES_HOME/plugins, which the boot script owns, so this is the
extension point that actually runs.

The secret intake rides on this plugin because the boot script stages exactly
this directory (plugin.yaml + __init__.py) and enabling a second plugin would
mean editing the boot path. The logic stays in config/secret_intake.py, so it is
tested on its own; this file only finds it and registers the hook.

Proof: one line in session-logs/guard-boot.log per boot, with the report from
outbound_guard.install() and whether the intake hook registered. If the line is
missing, neither is live.
"""
import os
import sys
import logging

log = logging.getLogger("guard_plugin")

HOME = os.environ.get("HERMES_HOME") or os.path.join(os.path.expanduser("~"), ".hermes")
LOG = os.path.join(HOME, "session-logs", "guard-boot.log")
REPO = os.environ.get("REPO_DIR") or "/opt/data/workspace"


def _note(line):
    try:
        os.makedirs(os.path.dirname(LOG), exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as fh:
            fh.write(line.rstrip() + "\n")
    except Exception:
        pass
    # STDERR, never stdout (owner via main 2026-12-17). A plugin's stdout is the CLI's answer
    # channel: on the 07:52Z pass every one-shot reply carried "hook registered", "objection
    # window", "secret intake" and "guard plugin" lines ahead of the actual answer, and
    # plain-prompt failed on them. The note still reaches the console, because stderr does - it
    # just stops sitting inside the text the model is supposed to have produced.
    print("guard plugin: %s" % line, file=sys.stderr, flush=True)


def _config_dir():
    for cand in (os.path.join(REPO, "config"), "/opt/data/workspace/config",
                 os.path.join(os.getcwd(), "config")):
        if os.path.isdir(cand):
            if cand not in sys.path:
                sys.path.insert(0, cand)
            return cand
    return None


def _install():
    _config_dir()
    try:
        import outbound_guard
    except Exception as exc:
        _note("guard plugin: import failed: %r (tried %s)" % (exc, REPO + "/config"))
        return False
    try:
        active = outbound_guard.install()
        report = getattr(outbound_guard, "LAST_REPORT", {})
        _note("guard plugin: active=%s report=%s" % (active, report))
        return active
    except Exception as exc:
        _note("guard plugin: install failed: %r" % (exc,))
        return False


def _load_intake():
    try:
        import secret_intake
        return secret_intake
    except Exception as exc:
        _note("secret intake: import failed: %r" % (exc,))
        return None


def _load_window():
    try:
        import objection_window
        return objection_window
    except Exception as exc:
        _note("objection window: import failed: %r" % (exc,))
        return None


def _ow_pre_tool_call(**kw):
    """Adapter: pick the tool name and args whatever the hook calls them."""
    if _WINDOW is None:
        return None
    name = kw.get("tool_name") or kw.get("function_name") or kw.get("name") or ""
    args = kw.get("args") or kw.get("function_args") or kw.get("tool_args") or {}
    return _WINDOW.guard_tool_call(name, args)


_INSTALLED = _install()
_INTAKE = _load_intake()
_WINDOW = _load_window()
if _WINDOW is not None:
    _note("objection window: loaded (window=%ss, payment cap=%s, delete cap=%s)"
          % (getattr(_WINDOW, "WINDOW_SECONDS", "?"), getattr(_WINDOW, "PAYMENT_MAX", "?"),
             getattr(_WINDOW, "DELETE_MAX", "?")))
if _INTAKE is not None:
    _note("secret intake: loaded (store=%s)" % getattr(_INTAKE, "SECRETS_DIR", "?"))


def register(ctx):
    """Hermes calls this once per plugin at load. The install above already ran
    at import time (before any message can be sent); this hook keeps the plugin
    visible in the loader's log and re-asserts the install."""
    global _INSTALLED, _INTAKE
    if not _INSTALLED:
        _INSTALLED = _install()
    if _INTAKE is None:
        _INTAKE = _load_intake()
    if _WINDOW is not None:
        ctx.register_hook("pre_tool_call", _ow_pre_tool_call)
        _note("objection window: pre_tool_call hook registered")
    if _INTAKE is not None:
        ctx.register_hook("pre_gateway_dispatch",
                          lambda event=None, **kw: _INTAKE.handle(event))
        _note("secret intake: hook registered")
    else:
        try:
            ctx.register_hook("pre_gateway_dispatch", _noop)
        except Exception:
            pass
    _report_ctx(ctx)


def _noop(event=None, **kwargs):
    return None


def _report_ctx(ctx):
    """One line: what the plugin context actually exposes.

    The boot measurement in outbound_guard guessed at the tool registry by scanning
    sys.modules and got nothing, so this records the real attribute names at load. That is
    the anchor for counting tools per server instead of guessing at them again.
    """
    try:
        import outbound_guard
        put = outbound_guard._boot_log
    except Exception:
        return
    try:
        names = sorted(a for a in dir(ctx) if not a.startswith("_"))
        put("boot: plugin ctx attrs=%s" % ",".join(names)[:520])
    except Exception:
        pass
    for attr in ("tools", "tool_registry", "registry", "toolsets", "toolset", "config"):
        try:
            obj = getattr(ctx, attr, None)
        except Exception:
            continue
        if obj is None:
            continue
        try:
            n = len(obj)
        except Exception:
            n = "?"
        try:
            put("boot: plugin ctx %s type=%s len=%s" % (attr, type(obj).__name__, n))
        except Exception:
            pass
