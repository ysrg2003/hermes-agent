#!/usr/bin/env python3
"""One-time secret intake for the chat.

Why this exists: a key pasted into a normal message stays in the transcript, in
the model's context and in every log that copies it. This module gives the bot a
one-shot intake instead:

  1. he sends /secret NAME (or "خزّن مفتاح NAME")
  2. the bot asks for the value and arms a five-minute window for that chat
  3. the next message is the value: it is written to disk, the Telegram message
     is deleted, and the value is never dispatched to the model, never logged
     and never echoed back
  4. the bot confirms with the NAME only

Storage: $HERMES_HOME/secrets/<NAME> at mode 0600, plus index.json holding the
name, a hash prefix and the time - never the value. $HERMES_HOME is the profile
directory that the vault sync mirrors to the private repo, so a restart keeps
the value. Nothing here prints a value.

This file is pure logic plus two thin network calls (_send/_delete) that the
selftest replaces, so the whole flow is testable without Telegram.
"""
import json
import os
import re
import time
import urllib.parse
import urllib.request

HOME = os.environ.get("HERMES_HOME") or os.path.join(os.path.expanduser("~"), ".hermes")
SECRETS_DIR = os.path.join(HOME, "secrets")
INDEX_PATH = os.path.join(SECRETS_DIR, "index.json")
LOG_PATH = os.path.join(HOME, "session-logs", "secret-intake.log")

WINDOW_SECONDS = 300

ASK = "تمام. ابعت القيمة في الرسالة الجاية، وهحذفها على طول ومش هتتسجل في المحادثة."
CANCEL_TEXT = "تم الإلغاء. مفيش حاجة اتخزنت."
CONFIRM = "تم تخزين %s. القيمة محفوظة ومش هتظهر تاني."

EXPIRED_TEXT = ("انتهت مهلة الاستلام. الرسالة دي مش اتخزنت ومش اتبعتت للموديل. "
                "ابعت /secret NAME تاني لو عايز تخزنها.")
FAIL_CLOSED_TEXT = ("مش قادر أقرأ حالة الاستلام، فمش هبعت الرسالة دي للموديل. "
                    "ابعت /cancel وبعدها /secret NAME.")

# (platform, chat_id, user_id) -> {"name": str, "ts": float}
_ARMED = {}

# The armed window lives on disk as well as in memory: a restart, a session
# handover or a fresh container must not turn the next message - which may be a
# key - into ordinary chat that reaches the model and the logs. Nothing secret is
# written here, only the name and the time.
ARMED_PATH = os.path.join(HOME, "secret-armed.json")
_FAIL_CLOSED = False


def _key_str(key):
    return "|".join(str(part) for part in key)


def _save_armed():
    try:
        os.makedirs(HOME, exist_ok=True)
        tmp = ARMED_PATH + ".tmp"
        with open(tmp, "w") as fh:
            json.dump({_key_str(k): v for k, v in _ARMED.items()}, fh)
        os.replace(tmp, ARMED_PATH)
        try:
            os.chmod(ARMED_PATH, 0o600)
        except OSError:
            pass
    except OSError as exc:
        _note("armed state not saved: %s" % exc)


def _load_armed():
    """Read the armed windows back at import. Unreadable means fail closed."""
    global _FAIL_CLOSED
    if not os.path.exists(ARMED_PATH):
        return
    try:
        with open(ARMED_PATH) as fh:
            raw = json.load(fh)
        if not isinstance(raw, dict):
            raise ValueError("armed state is not a mapping")
        for key_str, val in raw.items():
            parts = key_str.split("|")
            if len(parts) != 3 or not isinstance(val, dict):
                raise ValueError("armed entry is malformed")
            _ARMED[tuple(parts)] = {"name": str(val["name"]), "ts": float(val["ts"])}
    except Exception as exc:  # noqa: BLE001 - any failure here must fail closed
        _ARMED.clear()
        _FAIL_CLOSED = True
        _note("armed state unreadable, failing closed: %s" % exc)


def _clear_fail_closed():
    global _FAIL_CLOSED
    _FAIL_CLOSED = False
    try:
        os.remove(ARMED_PATH)
    except OSError:
        pass

CMD_RE = re.compile(r"^/(?:secret|key|مفتاح)\s+([A-Za-z0-9][A-Za-z0-9_.\-]{1,63})$", re.I)
AR_RE = re.compile(r"^(?:خزّن|خزن|سجل|احفظ)\s+(?:مفتاح|توكن|باسورد|كلمة\s*سر)?\s*"
                   r"([A-Za-z0-9][A-Za-z0-9_.\-]{1,63})$")
CANCEL_RE = re.compile(r"^/(?:cancel|الغاء|إلغاء)$", re.I)


def _note(line):
    """One line per event, names only. Never call this with a value."""
    try:
        os.makedirs(os.path.dirname(LOG_PATH), exist_ok=True)
        with open(LOG_PATH, "a", encoding="utf-8") as fh:
            fh.write("%s %s\n" % (time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), line))
    except Exception:
        pass


def _key(event):
    src = getattr(event, "source", None)
    platform = getattr(getattr(src, "platform", None), "value", None) or "unknown"
    return (platform, str(getattr(src, "chat_id", "") or ""), str(getattr(src, "user_id", "") or ""))


def _token():
    tok = os.environ.get("TELEGRAM_BOT_TOKEN")
    if tok:
        return tok.strip()
    for path in (os.path.join(HOME, ".env"), os.path.join(os.path.dirname(HOME), ".env")):
        try:
            with open(path, encoding="utf-8") as fh:
                for line in fh:
                    if line.startswith("TELEGRAM_BOT_TOKEN="):
                        return line.split("=", 1)[1].strip().strip('"').strip("'")
        except Exception:
            continue
    return ""


def _post(method, fields):
    tok = _token()
    if not tok:
        _note("no token, cannot call %s" % method)
        return False
    data = urllib.parse.urlencode(fields).encode()
    try:
        req = urllib.request.Request("https://api.telegram.org/bot%s/%s" % (tok, method), data=data)
        with urllib.request.urlopen(req, timeout=15) as r:
            return bool(json.loads(r.read().decode()).get("ok"))
    except Exception as exc:
        _note("%s failed: %s" % (method, type(exc).__name__))
        return False


def _send(chat_id, text):
    """Thin network call. The selftest replaces this."""
    return _post("sendMessage", {"chat_id": chat_id, "text": text})


def _delete(chat_id, message_id):
    """Thin network call. The selftest replaces this."""
    if message_id is None:
        return False
    return _post("deleteMessage", {"chat_id": chat_id, "message_id": str(message_id)})


def store(name, value):
    """Write the value at 0600 and record the name only. Returns the path."""
    name = re.sub(r"[^A-Za-z0-9_.\-]", "_", name).upper()
    os.makedirs(SECRETS_DIR, mode=0o700, exist_ok=True)
    path = os.path.join(SECRETS_DIR, name)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(value.strip() + "\n")
    try:
        os.chmod(path, 0o600)
    except Exception:
        pass
    index = read_index()
    import hashlib
    index[name] = {
        "sha256_12": hashlib.sha256(value.strip().encode()).hexdigest()[:12],
        "added_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "path": os.path.basename(path),
    }
    tmp = INDEX_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(index, fh, indent=2, sort_keys=True)
    os.replace(tmp, INDEX_PATH)
    try:
        os.chmod(INDEX_PATH, 0o600)
    except Exception:
        pass
    return path


def read_index():
    try:
        with open(INDEX_PATH, encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def get(name):
    """Read a stored value by name, or None."""
    path = os.path.join(SECRETS_DIR, re.sub(r"[^A-Za-z0-9_.\-]", "_", name).upper())
    try:
        with open(path, encoding="utf-8") as fh:
            return fh.read().strip()
    except Exception:
        return None


def handle(event):
    """The whole flow. Returns a hook action dict, or None to dispatch normally."""
    text = (getattr(event, "text", "") or "").strip()
    if not text:
        return None
    key = _key(event)
    chat = key[1]

    # The cancel works always, including when the armed state could not be read,
    # so there is never a state he cannot get out of from the chat.
    if CANCEL_RE.match(text):
        _ARMED.pop(key, None)
        _save_armed()
        _clear_fail_closed()
        _send(chat, CANCEL_TEXT)
        _note("cancelled chat=%s" % chat)
        return {"action": "skip", "reason": "secret intake cancelled"}

    if _FAIL_CLOSED:
        _send(chat, FAIL_CLOSED_TEXT)
        _note("fail-closed: refused a message chat=%s" % chat)
        return {"action": "skip", "reason": "secret intake state unreadable: failing closed"}

    m = CMD_RE.match(text) or AR_RE.match(text)
    if m:
        name = m.group(1).upper()
        _ARMED[key] = {"name": name, "ts": time.time()}
        _save_armed()
        _send(chat, ASK)
        _note("armed name=%s chat=%s" % (name, chat))
        return {"action": "skip", "reason": "secret intake armed: " + name}

    armed = _ARMED.get(key)
    if armed and (time.time() - armed["ts"]) <= WINDOW_SECONDS and not text.startswith("/"):
        name = armed["name"]
        _ARMED.pop(key, None)
        _save_armed()
        store(name, text)
        _delete(chat, getattr(event, "message_id", None))
        _send(chat, CONFIRM % name)
        _note("stored name=%s chat=%s chars=%d deleted=%s"
              % (name, chat, len(text), bool(getattr(event, "message_id", None))))
        return {"action": "skip", "reason": "secret captured: " + name}

    if armed and not text.startswith("/"):
        # The window ran out. Say so and dispatch nothing: the message that
        # arrives after an expiry is exactly the one that might be the value.
        _ARMED.pop(key, None)
        _save_armed()
        _send(chat, EXPIRED_TEXT)
        _note("expired name=%s chat=%s, nothing stored, nothing dispatched" % (armed["name"], chat))
        return {"action": "skip", "reason": "secret intake window expired: not stored, not dispatched"}

    return None


_load_armed()


def register(ctx):
    """Hermes plugin entry point."""
    ctx.register_hook("pre_gateway_dispatch", lambda event=None, **kw: handle(event))
