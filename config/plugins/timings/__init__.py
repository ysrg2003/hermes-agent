"""timings plugin: name the tool a hung turn stopped in.

Owner via main 2026-12-17: a turn stopped answering and errors.log carried no
timeout, no 429 and no provider error between 17:00Z and 17:45Z, so there was
nothing to read. The agent core is not our repository, but its plugin hooks are,
so the observation belongs here.

Two hooks, both additive:
  pre_tool_call   remembers the start time and the tool name for that call
  post_tool_call  writes "TOOL name=<tool> dur=<seconds>s result=<ok|error>"

Lines go to .hermes-memory/logs/tool-timings.log, which the session pushes to
the vault, so the trace is readable from outside the container. A hook that
raises writes one line saying it raised and returns None: a diagnostic must
never be the reason a turn fails.
"""
import os
import sys
import threading
import time

REPO = os.environ.get("REPO_DIR") or "/opt/data/workspace"
LOG = os.environ.get("TOOL_TIMINGS_LOG") or os.path.join(
    REPO, ".hermes-memory", "logs", "tool-timings.log")

_lock = threading.Lock()
_started = {}
_order = []


def _stamp():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _write(line):
    """Append one line. Never raises: this is a probe, not a feature."""
    try:
        os.makedirs(os.path.dirname(LOG), exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as fh:
            fh.write(line.rstrip("\n") + "\n")
    except Exception as exc:
        print("timings plugin: cannot write %s: %r" % (LOG, exc), file=sys.stderr, flush=True)
    # STDERR, never stdout: stdout is the answer channel, and a plugin that prints there
    # puts its own text in front of the model's reply (learned on the guard plugin).
    print("timings plugin: %s" % line, file=sys.stderr, flush=True)


def _name(kw):
    for key in ("tool_name", "function_name", "name", "tool"):
        val = kw.get(key)
        if isinstance(val, str) and val:
            return val
    return "?"


def _call_id(kw):
    for key in ("tool_call_id", "call_id", "id", "tool_use_id"):
        val = kw.get(key)
        if val:
            return str(val)
    # No id in this hook version: fall back to the tool name plus a counter, so two calls to
    # the same tool still pair up in order instead of overwriting each other.
    with _lock:
        n = len(_order)
        _order.append(n)
    return "%s#%d" % (_name(kw), n)


def pre_tool_call(**kw):
    try:
        cid = _call_id(kw)
        with _lock:
            _started[cid] = (time.time(), _name(kw))
        return None
    except Exception as exc:
        _write("%s HOOK-ERROR pre_tool_call err=%r" % (_stamp(), exc))
        return None


def post_tool_call(**kw):
    try:
        cid = _call_id(kw)
        with _lock:
            entry = _started.pop(cid, None)
        now = time.time()
        started, name = entry if entry else (now, _name(kw))
        result = kw.get("result")
        if result is None:
            result = kw.get("tool_result")
        if kw.get("error") or kw.get("exception"):
            outcome = "error"
        elif isinstance(result, dict) and result.get("error"):
            outcome = "error"
        else:
            outcome = "ok"
        _write("%s TOOL name=%s dur=%.1fs result=%s call=%s"
               % (_stamp(), name, now - started, outcome, cid))
        return None
    except Exception as exc:
        _write("%s HOOK-ERROR post_tool_call err=%r" % (_stamp(), exc))
        return None


def register(ctx):
    try:
        ctx.register_hook("pre_tool_call", pre_tool_call)
        ctx.register_hook("post_tool_call", post_tool_call)
        _write("%s timings plugin: registered pre_tool_call and post_tool_call, log=%s"
               % (_stamp(), LOG))
    except Exception as exc:
        _write("%s HOOK-ERROR register err=%r" % (_stamp(), exc))
