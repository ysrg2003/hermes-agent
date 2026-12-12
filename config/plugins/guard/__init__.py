"""guard plugin: install config/outbound_guard.py inside the live gateway.

Why a plugin: sitecustomize needs a writable site-packages (root-owned here) or
an enabled user site (venvs ignore it), so the guard never loaded. Hermes loads
plugins from $HERMES_HOME/plugins, which the boot script owns, so this is the
extension point that actually runs.

Proof: one line in session-logs/guard-boot.log per boot, with the report from
outbound_guard.install(). If the line is missing, the guard is not live.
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
    print("guard plugin: %s" % line, flush=True)


def _install():
    for cand in (os.path.join(REPO, "config"), "/opt/data/workspace/config",
                 os.path.join(os.getcwd(), "config")):
        if os.path.isfile(os.path.join(cand, "outbound_guard.py")):
            if cand not in sys.path:
                sys.path.insert(0, cand)
            break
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


_INSTALLED = _install()


def register(ctx):
    """Hermes calls this once per plugin at load. The install above already ran
    at import time (before any message can be sent); this hook keeps the plugin
    visible in the loader's log and re-asserts the install."""
    global _INSTALLED
    if not _INSTALLED:
        _INSTALLED = _install()
    try:
        ctx.register_hook("pre_gateway_dispatch", _noop)
    except Exception:
        pass


def _noop(event=None, **kwargs):
    return None
