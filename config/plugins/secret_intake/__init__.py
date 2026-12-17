"""secret_intake plugin: one-shot secret capture in the chat.

The logic lives in config/secret_intake.py so it can be tested on its own; this
file only finds it and registers the hook. Hermes loads plugins from
$HERMES_HOME/plugins, which the boot script owns, so this is the extension point
that actually runs.
"""
import os
import sys

REPO = os.environ.get("REPO_DIR") or "/opt/data/workspace"


def _load():
    for cand in (os.path.join(REPO, "config"), "/opt/data/workspace/config",
                 os.path.join(os.getcwd(), "config")):
        if os.path.isfile(os.path.join(cand, "secret_intake.py")):
            if cand not in sys.path:
                sys.path.insert(0, cand)
            break
    import secret_intake
    return secret_intake


_MOD = None
try:
    _MOD = _load()
except Exception as exc:  # never break boot because of this plugin
    print("secret_intake plugin: import failed: %r" % (exc,), file=sys.stderr, flush=True)


def register(ctx):
    if _MOD is None:
        return
    ctx.register_hook("pre_gateway_dispatch", lambda event=None, **kw: _MOD.handle(event))
    print("secret_intake plugin: hook registered", file=sys.stderr, flush=True)
