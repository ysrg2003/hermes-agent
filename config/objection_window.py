#!/usr/bin/env python3
"""Five-minute objection window for irreversible actions.

Owner via main 2026-12-12: no approve buttons. For any action that cannot be
taken back - send, publish, pay, delete, deploy, mass edit - the bot says exactly
what it is about to do, states that it has five minutes, and then does it.

Rules, in order:
  1. The notice names the real thing: recipient, amount, target, what disappears.
  2. The notice states the window plainly.
  3. Any reply inside the window is steering: a material change restarts the
     window, an explicit cancel word stops the action and says so.
  4. After the window with no reply, it executes and reports with evidence.
  5. The countdown starts only once the notice was actually delivered. A failed
     notice never executes and never counts silence as consent.
  6. Buttons stay available as a setting, default off.
  7. Every window is logged: what was proposed, when it opened, what he said,
     what ran.

Money and permanent deletion do not run on silence by default: they are capped
by HERMES_AUTORUN_PAYMENT_MAX and HERMES_AUTORUN_DELETE_MAX (both default 0, so
silence never pays and never deletes). Raise a cap to allow silent auto-run up to
that amount; above it the action waits for an explicit yes.

State lives in $HERMES_HOME/objection/windows.json so a restart does not forget
an open window, and the log is $HERMES_HOME/session-logs/objection-windows.log.
"""
import json
import os
import re
import time
import uuid

HOME = os.environ.get("HERMES_HOME") or os.path.join(os.path.expanduser("~"), ".hermes")
STATE_DIR = os.path.join(HOME, "objection")
STATE_PATH = os.path.join(STATE_DIR, "windows.json")
LOG_PATH = os.path.join(HOME, "session-logs", "objection-windows.log")

WINDOW_SECONDS = int(os.environ.get("HERMES_OBJECTION_WINDOW_SECONDS", "300"))
PAYMENT_MAX = float(os.environ.get("HERMES_AUTORUN_PAYMENT_MAX", "0"))
DELETE_MAX = int(os.environ.get("HERMES_AUTORUN_DELETE_MAX", "0"))
BUTTONS = os.environ.get("HERMES_CONFIRM_BUTTONS", "off").strip().lower() == "on"

CANCEL_WORDS = ("الغاء", "إلغاء", "الغي", "ألغي", "استنى", "استني", "بلاش",
                "cancel", "stop", "abort", "hold on")
# a reply with these words is steering rather than a cancel
STEER_HINTS = ("غير", "بدل", "خليها", "خلي", "بدلاً", "بدلا", "instead", "change",
               "make it", "use ", "مش ده", "لا، ", "لا ")

KINDS = ("send", "publish", "pay", "delete", "deploy", "mass_edit")


def _note(line):
    try:
        os.makedirs(os.path.dirname(LOG_PATH), exist_ok=True)
        with open(LOG_PATH, "a", encoding="utf-8") as fh:
            fh.write("%s %s\n" % (time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), line))
    except Exception:
        pass


def _load():
    try:
        with open(STATE_PATH, encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save(state):
    os.makedirs(STATE_DIR, exist_ok=True)
    tmp = STATE_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(state, fh, indent=2, sort_keys=True)
    os.replace(tmp, STATE_PATH)


def notice_text(description, window_seconds=None):
    """The one message he sees. Names the thing, then states the window."""
    secs = window_seconds if window_seconds is not None else WINDOW_SECONDS
    minutes = secs / 60.0
    span = ("%d دقايق" % int(minutes)) if minutes >= 1 else ("%d ثانية" % secs)
    return ("هعمل كده: %s\nعندك %s تعترض أو تغيّر. لو مردتش، هنفّذ وأقولك النتيجة."
            % (description.strip(), span))


def _auto_allowed(kind, amount, permanent):
    """Whether silence may execute this action at all."""
    if kind == "pay":
        if amount is None:
            return False, "payment with no stated amount"
        if PAYMENT_MAX <= 0:
            return False, "silent payment disabled (cap 0)"
        if amount > PAYMENT_MAX:
            return False, "amount %.2f above the silent cap %.2f" % (amount, PAYMENT_MAX)
        return True, "within the silent payment cap"
    if kind == "delete" or permanent:
        if DELETE_MAX <= 0:
            return False, "silent permanent delete disabled (cap 0)"
        return True, "within the silent delete cap"
    return True, "plain five-minute rule"


def propose(chat_id, kind, description, action, send, *, amount=None, permanent=False,
            window_seconds=None, now=None):
    """Open a window. `send` delivers the notice and returns True only if it landed.

    Returns the window dict, or None when the notice could not be delivered (in
    which case nothing is opened and nothing will run).
    """
    kind = kind if kind in KINDS else "send"
    text = notice_text(description, window_seconds)
    delivered = False
    try:
        delivered = bool(send(chat_id, text))
    except Exception as exc:
        _note("notice failed: %s" % type(exc).__name__)
    if not delivered:
        _note("window NOT opened chat=%s kind=%s reason=notice-not-delivered" % (chat_id, kind))
        return None

    now = now if now is not None else time.time()
    secs = window_seconds if window_seconds is not None else WINDOW_SECONDS
    allowed, why = _auto_allowed(kind, amount, permanent)
    win = {
        "id": uuid.uuid4().hex[:12],
        "chat_id": str(chat_id),
        "kind": kind,
        "description": description,
        "action": action,
        "amount": amount,
        "permanent": bool(permanent),
        "opened_at": now,
        "deadline": now + secs,
        "state": "open",
        "auto_allowed": allowed,
        "auto_reason": why,
        "replies": [],
    }
    state = _load()
    state[win["id"]] = win
    _save(state)
    _note("opened id=%s chat=%s kind=%s auto=%s (%s) deadline=%s desc=%s"
          % (win["id"], chat_id, kind, allowed, why,
             time.strftime("%H:%M:%SZ", time.gmtime(win["deadline"])), description[:120]))
    return win


def _is_cancel(text):
    low = (text or "").strip().lower()
    return any(w in low for w in CANCEL_WORDS)


def _is_steer(text):
    low = (text or "").strip().lower()
    return any(w in low for w in STEER_HINTS)


def handle_reply(chat_id, text, now=None):
    """Route a reply to the newest open window for this chat.

    Returns (outcome, window) where outcome is "cancelled", "steered",
    "restarted" or None when no window is open for the chat.
    """
    state = _load()
    open_wins = [w for w in state.values()
                 if w["chat_id"] == str(chat_id) and w["state"] == "open"]
    if not open_wins:
        return None, None
    win = max(open_wins, key=lambda w: w["opened_at"])
    now = now if now is not None else time.time()
    win["replies"].append({"at": now, "text": (text or "")[:500]})

    if _is_cancel(text):
        win["state"] = "cancelled"
        state[win["id"]] = win
        _save(state)
        _note("cancelled id=%s by reply" % win["id"])
        return "cancelled", win

    if _is_steer(text):
        material = True
        win["description"] = "%s (بعد التعديل: %s)" % (win["description"], (text or "")[:200])
        if material:
            secs = win["deadline"] - win["opened_at"]
            win["deadline"] = now + secs
            win["state"] = "open"
            state[win["id"]] = win
            _save(state)
            _note("restarted id=%s after steering" % win["id"])
            return "restarted", win

    state[win["id"]] = win
    _save(state)
    return "steered", win


def due(chat_id=None, now=None):
    """Windows whose deadline has passed and are still open."""
    now = now if now is not None else time.time()
    state = _load()
    return [w for w in state.values()
            if w["state"] == "open" and w["deadline"] <= now
            and (chat_id is None or w["chat_id"] == str(chat_id))]


def execute(win, run, report=None, now=None):
    """Run a due window's action if silence may execute it. Returns the outcome."""
    now = now if now is not None else time.time()
    state = _load()
    live = state.get(win["id"])
    if live is None or live["state"] != "open":
        return "not-open"
    if live["deadline"] > now:
        return "not-due"
    if not live["auto_allowed"]:
        live["state"] = "blocked"
        state[live["id"]] = live
        _save(state)
        _note("blocked id=%s reason=%s" % (live["id"], live["auto_reason"]))
        return "blocked"

    live["state"] = "running"
    state[live["id"]] = live
    _save(state)
    try:
        evidence = run(live["action"])
        live["state"] = "done"
        live["evidence"] = str(evidence)[:500]
        _note("ran id=%s kind=%s evidence=%s" % (live["id"], live["kind"], live["evidence"][:160]))
        if report:
            report(live["chat_id"], "تم. %s" % live["description"])
        return "done"
    except Exception as exc:
        live["state"] = "failed"
        live["evidence"] = "%s: %s" % (type(exc).__name__, str(exc)[:200])
        _note("failed id=%s error=%s" % (live["id"], live["evidence"]))
        if report:
            report(live["chat_id"], "مش قادر أنفّذ دلوقتي، جرّب تاني بعد دقيقة.")
        return "failed"
    finally:
        state[live["id"]] = live
        _save(state)


def sweep(run_for, report=None, now=None):
    """Execute every due window. `run_for(window)` returns the evidence string."""
    out = []
    for win in due(now=now):
        out.append((win["id"], execute(win, lambda action, w=win: run_for(w), report, now)))
    return out


# ---------------------------------------------------------------- tool wiring
# A rule with no call site is not a rule. This is the call site: Hermes fires
# pre_tool_call before every tool, and a plugin may return
# {"action": "block", "message": ...} to stop it. So an irreversible tool call
# cannot happen without a window.
TOOL_KINDS = (
    ("pay", ("pay", "purchase", "checkout", "book_")),
    ("delete", ("delete", "remove_", "rm_", "unlink", "truncate", "destroy")),
    ("deploy", ("deploy", "git_push", "release", "publish", "merge_pr")),
    ("send", ("send_email", "send_message", "send_telegram", "telegram_send",
              "post_message", "send_sms", "send_whatsapp", "reply_email")),
)


def classify(tool_name, args=None):
    """Return the action kind for a tool call, or None when it is reversible."""
    name = (tool_name or "").lower()
    if not name:
        return None
    for kind, needles in TOOL_KINDS:
        if any(n in name for n in needles):
            return kind
    return None


def _send_notice(chat_id, text):
    """Thin network call to the bot's own chat. Replaced in tests."""
    import urllib.parse
    import urllib.request
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    if not token or not chat_id:
        return False
    data = urllib.parse.urlencode({"chat_id": chat_id, "text": text}).encode()
    try:
        req = urllib.request.Request("https://api.telegram.org/bot%s/sendMessage" % token, data=data)
        with urllib.request.urlopen(req, timeout=15) as r:
            return bool(json.loads(r.read().decode()).get("ok"))
    except Exception:
        return False


def action_key(tool_name, args):
    """One key per exact call, so a finished window cannot cover a later call."""
    import hashlib
    blob = "%s|%s" % (tool_name, json.dumps(args or {}, sort_keys=True, default=str))
    return hashlib.sha256(blob.encode()).hexdigest()[:16]


def describe(tool_name, args):
    """The notice has to name the real thing, so use the call's own arguments."""
    args = args if isinstance(args, dict) else {}
    bits = []
    for key in ("to", "recipient", "chat_id", "email", "path", "target", "url",
                "repo", "branch", "amount", "amount_usd", "query"):
        if key in args and args[key] not in (None, ""):
            bits.append("%s=%s" % (key, str(args[key])[:80]))
    detail = ", ".join(bits) if bits else "بدون تفاصيل"
    return "%s (%s)" % (tool_name, detail)


def guard_tool_call(tool_name, args=None, chat_id=None, now=None):
    """pre_tool_call hook body. Returns a block directive, or None to allow."""
    kind = classify(tool_name, args)
    if kind is None:
        return None
    now = now if now is not None else time.time()
    chat = str(chat_id or os.environ.get("CHAT_ID") or "")

    akey = action_key(tool_name, args)
    state = _load()
    mine = [w for w in state.values()
            if w["chat_id"] == chat and w.get("action_key") == akey and w["state"] in ("open", "running")]
    cancelled = [w for w in state.values()
                 if w["chat_id"] == chat and w.get("action_key") == akey and w["state"] == "cancelled"]
    if not mine and cancelled:
        return {"action": "block", "message": "المستخدم لغى الإجراء ده. متعملوش."}
    if not mine:
        amount = None
        if isinstance(args, dict):
            for key in ("amount", "amount_usd", "price", "total"):
                try:
                    amount = float(args[key])
                    break
                except Exception:
                    continue
        win = propose(chat, kind, describe(tool_name, args),
                      {"tool": tool_name, "args": args}, _send_notice,
                      amount=amount, permanent=(kind == "delete"), now=now)
        if win is not None:
            win["action_key"] = akey
            st = _load(); st[win["id"]] = win; _save(st)
        if win is None:
            return {"action": "block",
                    "message": "مش قادر أبعت إشعار الموافقة دلوقتي، فمش هنفّذ حاجة. جرّب تاني بعد شوية."}
        return {"action": "block",
                "message": "الإجراء ده مش رجعي، فبعته للمستخدم كإشعار بخمس دقايق. متكررش المحاولة غير بعد ما يقول تمام أو بعد انتهاء المدة."}

    win = max(mine, key=lambda w: w["opened_at"])
    if win["state"] == "cancelled":
        return {"action": "block", "message": "المستخدم لغى الإجراء ده. متعملوش."}
    if win["state"] in ("done", "running"):
        return None
    if win["deadline"] > now:
        return {"action": "block",
                "message": "لسه في مدة الاعتراض (%d ثانية فاضلة). استنى." % int(win["deadline"] - now)}
    if not win["auto_allowed"]:
        return {"action": "block",
                "message": "الإجراء ده محتاج موافقة صريحة (%s). متعملوش من غير رد." % win["auto_reason"]}
    win["state"] = "done"
    state[win["id"]] = win
    _save(state)
    _note("tool allowed id=%s tool=%s" % (win["id"], tool_name))
    return None


def selfcheck(window_seconds=4):
    """Exercise all three paths with real time and a local sink.

    This is the bot checking itself: no chat, no user, no phone. It runs the
    clock for real (a few seconds instead of five minutes) so the timing code is
    exercised rather than mocked, and it uses the same send/execute calls the
    live path uses.
    """
    import sys
    ok = True
    sink, ran = [], []

    def send(chat, text):
        sink.append((chat, text))
        return True

    def run(action):
        ran.append(action)
        return "evidence: local write"

    def check(label, cond):
        nonlocal ok
        print(("PASS " if cond else "FAIL ") + label)
        ok = ok and bool(cond)

    w = propose("selfcheck", "send", "اختبار: هكتب سطر في ملف مؤقت", {"path": "selfcheck.txt"},
                send, window_seconds=window_seconds)
    check("notice sent", bool(sink))
    check("not due before the window", not due(chat_id="selfcheck"))
    time.sleep(window_seconds + 0.4)
    check("due after the window", bool(due(chat_id="selfcheck")))
    check("silence executes", execute(w, run) == "done" and ran)
    check("log has the run", "ran id=%s" % w["id"] in open(LOG_PATH, encoding="utf-8").read())

    w2 = propose("selfcheck", "send", "اختبار: هبعت رسالة", {}, send, window_seconds=window_seconds)
    out, _ = handle_reply("selfcheck", "الغاء")
    check("cancel stops it", out == "cancelled" and execute(w2, run) == "not-open")

    w3 = propose("selfcheck", "send", "اختبار: هبعت لأحمد", {}, send, window_seconds=window_seconds)
    out3, win3 = handle_reply("selfcheck", "غير، ابعت لسارة")
    check("steering restarts it", out3 == "restarted" and win3["deadline"] > w3["deadline"])

    print("SELFCHECK " + ("PASS" if ok else "FAILED"))
    return 0 if ok else 1


def status():
    """Open windows only, with no action payload."""
    return [{"id": w["id"], "chat_id": w["chat_id"], "kind": w["kind"],
             "deadline": w["deadline"], "auto_allowed": w["auto_allowed"],
             "description": w["description"][:120]}
            for w in _load().values() if w["state"] == "open"]


if __name__ == "__main__":
    import sys
    if "--selfcheck" in sys.argv:
        sys.exit(selfcheck())
    print("usage: objection_window.py --selfcheck")
