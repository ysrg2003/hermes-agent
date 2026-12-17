"""timings plugin: name the tool a hung turn stopped in.

Owner via main 2026-12-17: a turn stopped answering and errors.log carried no
timeout, no 429 and no provider error between 17:00Z and 17:45Z, so there was
nothing to read.

The hook contract is read from the core itself (github.com/NousResearch/hermes-agent),
not guessed:
  tools/calls.py::_emit_post_tool_call_hook invokes "post_tool_call" with
  tool_name, args, result, tool_call_id, session_id, turn_id, api_request_id,
  conversation_id, duration_ms, status ("ok"/"error"), error_type, error_message.
  It is gated on has_hook("post_tool_call"), so the hook only fires once a plugin
  has registered it.
  hermes_cli/plugins.py::_dispatch_pre_tool_call_hooks invokes "pre_tool_call"
  with tool_name, args and the same call ids.

Because the core already measures duration_ms and derives status, this plugin
uses those when they are present and only falls back to its own clock. If a call
never reaches post_tool_call - the hang case - the next pre_tool_call writes an
"open" line for it so the tool name and the second it started are still recorded.

The turn side rides on pre_llm_call and post_llm_call (agent/turn_context.py and
agent/turn_finalizer.py), which pass session_id, task_id, turn_id, user_message,
model, platform and, on the way out, assistant_response.

How to read a turn in this file (owner via main 2026-12-17). A missing TURN end on its
own proves nothing: a one-shot turn finishes without post_llm_call, so the first live
probe turn completed normally and still left a start with no end. So every turn now
closes on every exit path, and it also ticks while it is live:

  TURN start  -> the turn began
  TURN alive  -> still running, written every HEARTBEAT_SECONDS while a turn is open
  TURN end    -> finished and produced a final assistant message
  TURN close  -> finished on another exit path (one-shot, interrupted, error); the
                 reason= field says which

A completed turn always pairs: start then end, or start then close. A turn that died
mid-flight has neither, and its alive lines stop - the last one bounds the death. So
the stall is a start whose alive lines stop with no end and no close, never a missing
end by itself.

One more lesson, learned from the probe (owner via main 2026-12-17): an environment
variable set for one process does not reach the gateway process that actually runs a
turn. HERMES_PROBE was set on the probe's own hermes chat process and its register
line proved the plugin loaded there, yet the TURN and TOOL lines came back unstamped
because the turn ran in the already-running gateway. Anything that must be marked has
to be marked by the process that writes the line - or, as the probe now does, by
stamping the log window it caused. Same shape as a status line living only in the log
it failed to push.

Everything is additive. A hook that raises writes one HOOK-ERROR line and
returns None: a diagnostic must never be the reason a turn fails.
"""
import os
import sys
import threading
import time

REPO = os.environ.get("REPO_DIR") or "/opt/data/workspace"
LOG = os.environ.get("TOOL_TIMINGS_LOG") or os.path.join(
    REPO, ".hermes-memory", "logs", "tool-timings.log")

OPEN_WARN_SECONDS = 60.0

HEARTBEAT_SECONDS = float(os.environ.get("TIMINGS_HEARTBEAT_SECONDS") or 20)

_lock = threading.Lock()
_started = {}
_turns = {}
_heartbeat_thread = [None]
_counter = [0]


def _stamp():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


PROBE = bool(os.environ.get("HERMES_PROBE"))


def _write(line):
    """Append one line. Never raises: this is a probe, not a feature.

    A probe turn (config/probe_turn.sh) sets HERMES_PROBE=1 so every line it causes is stamped
    probe=1 (owner via main 2026-12-17). A probe line must never be mistaken for his activity:
    without the stamp, a synthetic turn looks exactly like a real one in this file.
    """
    if PROBE and " probe=1" not in line:
        line = line.rstrip("\n") + " probe=1"
    try:
        os.makedirs(os.path.dirname(LOG), exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as fh:
            fh.write(line.rstrip("\n") + "\n")
    except Exception as exc:
        print("timings plugin: cannot write %s: %r" % (LOG, exc), file=sys.stderr, flush=True)
    # STDERR, never stdout: stdout is the answer channel, and a plugin that prints there puts
    # its own text in front of the model's reply (learned on the guard plugin).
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
    with _lock:
        _counter[0] += 1
        return "%s#%d" % (_name(kw), _counter[0])


def pre_tool_call(**kw):
    try:
        now = time.time()
        with _lock:
            # A call that never came back: record it now, keep the entry so a late post_tool_call
            # still writes the real duration. This is the hang case the plugin exists for.
            for cid, (started, name) in list(_started.items()):
                if now - started >= OPEN_WARN_SECONDS:
                    _started[cid] = (started, name)      # keep, so a late post still pairs
                    stale = (cid, name, now - started)
                    break
            else:
                stale = None
            _started[_call_id(kw)] = (now, _name(kw))
        if stale:
            # No duration here on purpose (auditor, via main 2026-12-17): a call that has not
            # returned has no measured time, and a number next to it would be read as one. This
            # line says only what is known - the tool, and the second it started.
            _write("%s TOOL-OPEN name=%s started=%s call=%s"
                   % (_stamp(), stale[1], time.strftime("%H:%M:%SZ", time.gmtime(stale[0])), stale[0]))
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
        if entry:
            started, name = entry
            secs = now - started
        else:
            started, name, secs = now, _name(kw), None
        # The core measures this itself and passes it; prefer its number over ours.
        if isinstance(kw.get("duration_ms"), (int, float)):
            secs = float(kw["duration_ms"]) / 1000.0
        status = kw.get("status")
        if status not in ("ok", "error"):
            if kw.get("error") or kw.get("exception") or kw.get("error_type"):
                status = "error"
            elif isinstance(kw.get("result"), dict) and kw["result"].get("error"):
                status = "error"
            else:
                status = "ok"
        if secs is None:
            _write("%s TOOL name=%s dur=? result=%s call=%s" % (_stamp(), name, status, cid))
        else:
            _write("%s TOOL name=%s dur=%.1fs result=%s call=%s"
                   % (_stamp(), name, secs, status, cid))
        return None
    except Exception as exc:
        _write("%s HOOK-ERROR post_tool_call err=%r" % (_stamp(), exc))
        return None


def _turn_id(kw):
    return str(kw.get("turn_id") or kw.get("task_id") or kw.get("session_id") or "?")


def _heartbeat():
    """Tick every open turn, so a missing end can be told from a dead turn.

    Owner via main 2026-12-17: a one-shot turn completes without post_llm_call, so "no TURN end"
    was ambiguous and would have been read as a stall. A live turn now ticks; the ticks stopping
    with no end and no close is the stall.
    """
    while True:
        time.sleep(HEARTBEAT_SECONDS)
        try:
            with _lock:
                open_turns = [(tid, dict(info)) for tid, info in _turns.items()]
            now = time.time()
            for tid, info in open_turns:
                _write("%s TURN alive turn=%s elapsed=%ds"
                       % (_stamp(), tid, int(now - info.get("start", now))))
        except Exception:
            pass


def _start_heartbeat():
    try:
        with _lock:
            if _heartbeat_thread[0] is not None:
                return
            thread = threading.Thread(target=_heartbeat, name="timings-heartbeat", daemon=True)
            _heartbeat_thread[0] = thread
        thread.start()
    except Exception as exc:
        _write("%s HOOK-ERROR heartbeat-start err=%r" % (_stamp(), exc))


def pre_llm_call(**kw):
    """The request leaving. Always paired now: post_llm_call, or on_session_end."""
    try:
        tid = _turn_id(kw)
        msg = kw.get("user_message") or ""
        with _lock:
            _turns[tid] = {"start": time.time(), "session": str(kw.get("session_id") or ""),
                           "model": kw.get("model") or "?"}
        _write("%s TURN start turn=%s model=%s chars=%d"
               % (_stamp(), tid, kw.get("model") or "?", len(msg) if isinstance(msg, str) else 0))
        _start_heartbeat()
        return None
    except Exception as exc:
        _write("%s HOOK-ERROR pre_llm_call err=%r" % (_stamp(), exc))
        return None


def post_llm_call(**kw):
    """The reply landing. Its absence is the signal, so this line matters less than the gap."""
    try:
        tid = _turn_id(kw)
        with _lock:
            info = _turns.pop(tid, None)
        started = (info or {}).get("start")
        now = time.time()
        reply = kw.get("assistant_response") or ""
        dur = "%.1f" % (now - started) if started else "?"
        _write("%s TURN end turn=%s dur=%ss reply_chars=%d"
               % (_stamp(), tid, dur, len(reply) if isinstance(reply, str) else 0))
        return None
    except Exception as exc:
        _write("%s HOOK-ERROR post_llm_call err=%r" % (_stamp(), exc))
        return None


def on_session_end(**kw):
    """Close every turn this session left open, so a start always pairs with a line.

    This is the exit path post_llm_call never reaches: a one-shot run, an interrupt, a shutdown.
    reason= names which, so "ended without a final message" and "died mid-flight" cannot be
    confused in the file.
    """
    try:
        sid = str(kw.get("session_id") or "")
        interrupted = kw.get("interrupted")
        reason = kw.get("reason") or ("interrupted" if interrupted else "session-end")
        completed = kw.get("completed")
        now = time.time()
        with _lock:
            closed = [(tid, dict(info)) for tid, info in list(_turns.items())
                      if (not sid or sid in tid)]
            for tid, _ in closed:
                _turns.pop(tid, None)
        for tid, info in closed:
            _write("%s TURN close turn=%s reason=%s elapsed=%ds completed=%s"
                   % (_stamp(), tid, reason, int(now - info.get("start", now)), completed))
        return None
    except Exception as exc:
        _write("%s HOOK-ERROR on_session_end err=%r" % (_stamp(), exc))
        return None


def register(ctx):
    bound = []
    try:
        ctx.register_hook("pre_tool_call", pre_tool_call)
        bound.append("pre_tool_call")
    except Exception as exc:
        _write("%s HOOK-ERROR register pre_tool_call err=%r" % (_stamp(), exc))
    try:
        ctx.register_hook("post_tool_call", post_tool_call)
        bound.append("post_tool_call")
    except Exception as exc:
        _write("%s HOOK-ERROR register post_tool_call err=%r" % (_stamp(), exc))
    for name, fn in (("pre_llm_call", pre_llm_call), ("post_llm_call", post_llm_call),
                     ("on_session_end", on_session_end)):
        try:
            ctx.register_hook(name, fn)
            bound.append(name)
        except Exception as exc:
            _write("%s HOOK-ERROR register %s err=%r" % (_stamp(), name, exc))
    _write("%s timings plugin: bound hooks=%s log=%s" % (_stamp(), ",".join(bound) or "none", LOG))
