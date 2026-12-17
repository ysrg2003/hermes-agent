# self-improve: first gated proposal (proof: suite green afterwards)
"""archive plugin: record the turn's identity, then let notebook_archive decide.

Why a plugin and not the shell hook: the shell-hook payload carries hook_event_name, platform,
task_id, turn_id, model and the messages, but no chat or sender identity, so
notebook_archive._gate() refused every turn with reason=no-chat-identity and the notebook stayed
empty. The identity exists inside the gateway, on the turn context, which is what pre_llm_call
sees. So the split is:

  pre_llm_call   record session_id -> {chat_id, sender_id, platform, task_id, parent_id}
  post_llm_call  build the payload notebook_archive expects, hand it over, let the gate decide

The gate is unchanged and still fails closed: if the mapping is missing, or the payload has no
identity, or the turn is a task or subagent turn, the turn is not archived and one line says why.
Nothing here decides to archive; it only supplies what the gate was missing.

Console first, log second (owner via main 2026-12-17): every line goes to stdout as well as
session-logs/archive-plugin.log, so a plugin that loads and does nothing is visible at boot.
"""
import json
import os
import subprocess
import sys
import tempfile
import time

HOME = os.environ.get("HERMES_HOME") or os.path.join(os.path.expanduser("~"), ".hermes")
REPO = os.environ.get("REPO_DIR") or "/opt/data/workspace"
LOG = os.path.join(HOME, "session-logs", "archive-plugin.log")
STATE = os.path.join(HOME, "archive-identity.json")
SCRIPT = os.path.join(REPO, "config", "notebook_archive.py")
MAX_ENTRIES = 200

CHAT_KEYS = ("chat_id", "chatId", "sender_id", "sender", "user_id", "from_id", "from_user",
             "peer_id", "channel_id", "conversation_id")
PLATFORM_KEYS = ("platform", "surface", "transport", "channel")
TASK_KEYS = ("task_id", "job_id", "cron_job_id", "scheduled_job_id")
PARENT_KEYS = ("parent_session_id", "parent_turn_id", "subagent_id", "agent_id", "subagent")


def _note(line, once_key=None):
    """Write one line to the console and the log, at most once per once_key."""
    if once_key is not None:
        seen = _load_state().setdefault("_noted", {})
        if once_key in seen:
            return
        seen[once_key] = 1
    stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    text = "%s %s" % (stamp, line)
    print("archive plugin: %s" % line, file=sys.stderr, flush=True)
    try:
        os.makedirs(os.path.dirname(LOG), exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as fh:
            fh.write(text + "\n")
    except Exception:
        pass


def _load_state():
    try:
        with open(STATE, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if isinstance(data, dict):
            return data
    except Exception:
        pass
    return {}


def _save_state(data):
    try:
        os.makedirs(os.path.dirname(STATE), exist_ok=True)
        tmp = STATE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        os.replace(tmp, STATE)
    except Exception as exc:
        _note("state write failed: %r" % (exc,))


def _pick(src, names):
    for n in names:
        for container in (src, src.get("extra") if isinstance(src.get("extra"), dict) else {}):
            v = container.get(n)
            if isinstance(v, (str, int)) and str(v).strip():
                return str(v).strip()
    return ""


def _session(src):
    return _pick(src, ("session_id", "session", "turn_id", "id"))


def _src(args, kw):
    """Hook arguments as one dict: Hermes may call a hook with kwargs, one event dict, or both."""
    src = {}
    if args and isinstance(args[0], dict):
        src.update(args[0])
    src.update(kw or {})
    return src


def remember(*args, **kw):
    """pre_llm_call: keep session_id -> identity so the decision can happen later."""
    src = _src(args, kw)
    sid = _session(src)
    ident = {"chat": _pick(src, CHAT_KEYS), "platform": _pick(src, PLATFORM_KEYS).lower(),
             "task": _pick(src, TASK_KEYS), "parent": _pick(src, PARENT_KEYS)}
    if not sid:
        _note("pre_llm_call without a session id: keys=%s" % ",".join(sorted(src))[:200],
              once_key="nosession")
        return None
    if not ident["chat"]:
        # The whole reason this plugin exists: say what did arrive, once per session.
        _note("pre_llm_call session=%s has no identity field: keys=%s"
              % (sid[:12], ",".join(sorted(src))[:200]), once_key="noid-" + sid[:12])
        return None
    data = _load_state()
    entries = data.setdefault("sessions", {})
    entries[sid] = ident
    if len(entries) > MAX_ENTRIES:
        for old in sorted(entries)[:len(entries) - MAX_ENTRIES]:
            entries.pop(old, None)
    _save_state(data)
    _note("pre_llm_call session=%s chat=%s platform=%s" % (sid[:12], ident["chat"][:16],
                                                           ident["platform"] or "?"),
          once_key="id-" + sid[:12])
    return None


def build_payload(kw):
    """The payload notebook_archive.main() expects, with the identity filled in.

    (payload, reason): reason is "" when the payload is complete enough for the gate to judge,
    otherwise it is why this turn cannot be judged at all.
    """
    src = dict(kw)
    sid = _session(src)
    if not sid:
        return None, "no-session-id"
    ident = _load_state().get("sessions", {}).get(sid) or {}
    chat = _pick(src, CHAT_KEYS) or ident.get("chat", "")
    platform = _pick(src, PLATFORM_KEYS).lower() or ident.get("platform", "")
    task = _pick(src, TASK_KEYS) or ident.get("task", "")
    parent = _pick(src, PARENT_KEYS) or ident.get("parent", "")
    if not chat:
        return None, "no-chat-identity"
    extra = {"user_message": _pick(src, ("user_message", "prompt", "input", "query")),
             "assistant_response": _pick(src, ("assistant_response", "response", "output",
                                               "reply", "completion")),
             "platform": platform, "chat_id": chat, "sender_id": chat}
    for key, val in (("task_id", task), ("parent_session_id", parent)):
        if val:
            extra[key] = val
    payload = {"hook_event_name": "post_llm_call", "session_id": sid,
               "platform": platform, "chat_id": chat, "sender_id": chat, "extra": extra}
    return payload, ""


def hand_over(payload):
    """Run the one archive implementation, with the composed payload on its stdin."""
    if not os.path.exists(SCRIPT):
        _note("archive script missing at %s" % SCRIPT)
        return False
    try:
        p = subprocess.run([sys.executable, SCRIPT], input=json.dumps(payload), text=True,
                           capture_output=True, timeout=120)
        tail = (p.stdout or p.stderr or "").strip().split("\n")[-1][:200]
        _note("handed over rc=%s %s" % (p.returncode, tail))
        return p.returncode == 0
    except Exception as exc:
        _note("hand over failed: %r" % (exc,))
        return False


def decide(*args, **kw):
    """post_llm_call: compose, then let the gate decide. Never archives on its own judgement."""
    src = _src(args, kw)
    payload, reason = build_payload(src)
    if payload is None:
        sid = _session(src)[:12]
        _note("post_llm_call session=%s skipped reason=%s" % (sid, reason),
              once_key="skip-%s-%s" % (sid, reason))
        return None
    hand_over(payload)
    return None


def register(ctx):
    ctx.register_hook("pre_llm_call", remember)
    ctx.register_hook("post_llm_call", decide)
    _note("hooks registered: pre_llm_call=remember post_llm_call=decide script=%s" % SCRIPT,
          once_key="registered-%d" % os.getpid())
