#!/usr/bin/env python3
"""One-shot answer for an ordinary chat message, without booting the big image.

The worker holds the Telegram webhook while no session is live, so a message it
receives is already consumed: a polling job started afterwards would never see
it. So the text is passed in, answered here, and sent back with the Bot API
directly. That is the whole thin path: python, the agent config, the key pool,
one model call, one HTTP send.

Exit codes are the contract with the workflow and with the worker:
  0  answered
  3  hand this message to the full session (needs a capability that lives only there)
  4  failed; the caller may retry once and then fall back to the full session

Nothing here prints a key, and nothing here sends a self-test message: with
DRY_RUN=1 the reply is printed and never delivered.
"""
import json
import os
import base64
import sqlite3
import time
import subprocess
import sys
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__))))

import key_pool  # noqa: E402

TG_TOKEN = os.environ.get("TG_TOKEN", "")
CHAT_ID = os.environ.get("CHAT_ID", "")
TEXT = (os.environ.get("MESSAGE_TEXT") or "").strip()
DRY_RUN = (os.environ.get("DRY_RUN") or "").strip().lower() in ("1", "true", "yes")
PAT = os.environ.get("MY_GITHUB_PAT", "")
REPO = os.environ.get("GITHUB_REPOSITORY", "")
MESSAGE_ID = (os.environ.get("MESSAGE_ID") or "").strip()
VAULT_CONTENTS = "https://api.github.com/repos/ysrg2003/hermes-agent-vault/contents/"
PENDING_DIR = ".hermes-memory/pending/"

VERIFIED_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "verified_models.json")

# Providers the live session uses that the shared pool's table does not carry yet.
# Kept here so this path stays self-contained; the pool still supplies the base
# URLs it already knows.
EXTRA_BASES = {
    "gemini": "https://generativelanguage.googleapis.com/v1beta/openai",
    "cohere": "https://api.cohere.ai/compatibility/v1",
}
ENV_NAMES = {
    "gemini": "GEMINI_API_KEY",
    "cohere": "COHERE_API_KEY",
    "nvidia": "NVIDIA_API_KEY",
    "groq": "GROQ_API_KEY",
    "cerebras": "CEREBRAS_API_KEY",
    "mistral": "MISTRAL_API_KEY",
    "sambanova": "SAMBANOVA_API_KEY",
    "openrouter": "OPENROUTER_API_KEY",
}


def verified_models():
    """{provider: model} for providers this probe run actually got an answer from.

    The rule for this path: never answer with a model the probe did not verify. If
    the file is missing or empty, nothing is allowed and the message is handed to
    the full session instead of guessed at.
    """
    try:
        with open(VERIFIED_PATH) as fh:
            data = json.load(fh)
    except Exception as exc:  # noqa: BLE001
        print("verified_models unreadable: %s" % exc, flush=True)
        return {}
    verified = data.get("verified") or {}
    out = {}
    for provider, models in verified.items():
        if isinstance(models, list) and models:
            out[provider] = models[0]
    return out


# --- pending-message ledger ------------------------------------------------
# The worker consumes the Telegram update before it dispatches this job, so a job
# that never runs would lose the message silently. The worker writes an entry and
# its cron hands unanswered entries to the full session. This job claims the entry
# as its first act: if it is gone or already claimed, somebody else owns the
# message and this job exits without answering.
def _vault_headers():
    pat = os.environ.get("HERMES_VAULT_PAT", "").strip()
    if not pat:
        return None
    return {"Authorization": "Bearer " + pat, "Accept": "application/vnd.github+json",
            "User-Agent": "hermes-thin", "Content-Type": "application/json"}


def _pending_path():
    return PENDING_DIR + "%s_%s.json" % (CHAT_ID, MESSAGE_ID)


def _read_entry(headers):
    req = urllib.request.Request(VAULT_CONTENTS + _pending_path(), headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read().decode())
        raw = base64.b64decode((data.get("content") or "").replace("\n", "")).decode()
        return json.loads(raw or "{}"), data.get("sha")
    except Exception:  # noqa: BLE001
        return None, None


def _write_entry(headers, entry, sha):
    body = {"message": "ledger: " + entry.get("state", "update"),
            "content": base64.b64encode(json.dumps(entry).encode()).decode()}
    if sha:
        body["sha"] = sha
    req = urllib.request.Request(VAULT_CONTENTS + _pending_path(), data=json.dumps(body).encode(),
                                 method="PUT", headers=headers)
    with urllib.request.urlopen(req, timeout=20) as resp:
        return resp.status in (200, 201)


def _claim(headers):
    entry, sha = _read_entry(headers)
    if not entry or entry.get("state") != "pending":
        return None
    entry["state"] = "claimed"
    entry["claimed_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    try:
        _write_entry(headers, entry, sha)
    except Exception:  # noqa: BLE001
        return None
    return entry


def _mark(headers, state):
    entry, sha = _read_entry(headers)
    if not entry:
        return
    entry["state"] = state
    entry["answered_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    try:
        _write_entry(headers, entry, sha)
    except Exception:  # noqa: BLE001
        pass


def _clear(headers):
    entry, sha = _read_entry(headers)
    if not sha:
        return
    req = urllib.request.Request(VAULT_CONTENTS + _pending_path(), method="DELETE", headers=headers,
                                 data=json.dumps({"message": "ledger: answered", "sha": sha}).encode())
    try:
        urllib.request.urlopen(req, timeout=20)
    except Exception:  # noqa: BLE001
        pass


class ContextUnavailable(Exception):
    """Raised when the thin job cannot read what the bot knows about him."""


VAULT_REPO = "https://github.com/ysrg2003/hermes-agent-vault.git"
VAULT_DIR = "/tmp/thin-vault"
# The vault's own layout, learned from a run on 2026-12-12: SOUL.md is the
# persona and rules, memories/ holds topic memory, state.db holds conversations.
# The credentials registry and anything named like a secret is never read here.
MEMORY_CANDIDATES = (
    ".hermes-memory/SOUL.md", ".hermes-memory/memory.md", ".hermes-memory/MEMORY.md",
    ".hermes-memory/AGENTS.md", "AGENTS.md", "memory.md",
)
MEMORY_DIR = ".hermes-memory/memories"
NEVER_READ = ("credential", "secret", "token", "password", "auth", ".env")


def _clone_vault():
    pat = os.environ.get("HERMES_VAULT_PAT", "").strip()
    if not pat:
        raise ContextUnavailable("no vault token")
    url = VAULT_REPO.replace("https://", "https://x-access-token:%s@" % pat)
    subprocess.run(["rm", "-rf", VAULT_DIR], check=False)
    res = subprocess.run(["git", "clone", "--depth", "1", "-q", url, VAULT_DIR],
                         capture_output=True, text=True, timeout=120)
    if res.returncode != 0:
        raise ContextUnavailable("vault clone failed")


def _safe_to_read(path):
    low = path.lower()
    return not any(bad in low for bad in NEVER_READ)


def _memory_text():
    parts = []
    for rel in MEMORY_CANDIDATES:
        path = os.path.join(VAULT_DIR, rel)
        if os.path.isfile(path) and _safe_to_read(path):
            try:
                with open(path, encoding="utf-8", errors="replace") as fh:
                    text = fh.read().strip()
            except OSError:
                continue
            if text:
                parts.append(text[:4000])
    memories = os.path.join(VAULT_DIR, MEMORY_DIR)
    if os.path.isdir(memories):
        for name in sorted(os.listdir(memories))[:8]:
            path = os.path.join(memories, name)
            if os.path.isfile(path) and name.endswith(".md") and _safe_to_read(path):
                try:
                    with open(path, encoding="utf-8", errors="replace") as fh:
                        text = fh.read().strip()
                except OSError:
                    continue
                if text:
                    parts.append("## %s\n%s" % (name, text[:800]))
    if parts:
        return "\n\n".join(parts)[:6000]
    # Names only, never content: enough to fix the path, nothing private.
    names = []
    for root, _dirs, files in os.walk(VAULT_DIR):
        for name in files:
            if name.endswith((".md", ".db")) and len(names) < 12:
                names.append(os.path.relpath(os.path.join(root, name), VAULT_DIR))
        if len(names) >= 12:
            break
    raise ContextUnavailable("no memory file in the vault; saw=%s" % ",".join(sorted(names)))


def _recent_turns(limit=8):
    """The last few turns from the same state.db the full session keeps."""
    db = None
    for root, _dirs, files in os.walk(VAULT_DIR):
        for name in files:
            if name.endswith(".db"):
                db = os.path.join(root, name)
                break
        if db:
            break
    if not db:
        raise ContextUnavailable("no state.db in the vault")
    try:
        con = sqlite3.connect("file:%s?mode=ro" % db, uri=True)
        cur = con.cursor()
        tables = [r[0] for r in cur.execute(
            "SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
        # Prefer a table that is obviously the conversation; fall back to any table
        # with a text column, and say which one was used (a name, never content).
        preferred = ("message", "conversation", "chat", "history", "turn", "dialog")
        scored = []
        for table in tables:
            cols = [r[1] for r in cur.execute('PRAGMA table_info("%s")' % table).fetchall()]
            text_cols = [c for c in cols if any(k in c.lower() for k in ("content", "text", "message", "body"))]
            if not text_cols:
                continue
            rank = 0 if any(k in table.lower() for k in preferred) else 1
            scored.append((rank, table, text_cols[0], cols))
        scored.sort()
        best = (scored[0][1], scored[0][2], scored[0][3]) if scored else None
        if not best:
            raise ContextUnavailable("state.db has no message table")
        table, text_col, cols = best
        role_col = next((c for c in cols if "role" in c.lower() or "author" in c.lower() or "sender" in c.lower()), None)
        sel = 'SELECT %s, %s FROM "%s" ORDER BY rowid DESC LIMIT %d' % (
            role_col or "'?'", text_col, table, limit)
        rows = cur.execute(sel).fetchall()
        con.close()
        print("state_table=%s text_col=%s role_col=%s" % (table, text_col, role_col or "none"), flush=True)
    except ContextUnavailable:
        raise
    except Exception as exc:  # noqa: BLE001
        raise ContextUnavailable("state.db unreadable: %s" % exc)
    if not rows:
        raise ContextUnavailable("state.db has no turns yet")
    turns = []
    for role, text in reversed(rows):
        if text:
            turns.append({"role": "user" if str(role).lower().startswith("u") else "assistant",
                          "content": str(text)[:1500]})
    if not turns:
        raise ContextUnavailable("state.db turns are empty")
    return turns


def load_context():
    """Memory plus recent turns, or ContextUnavailable. Never answer blind."""
    _clone_vault()
    memory = _memory_text()
    turns = _recent_turns()
    print("context memory_chars=%d turns=%d" % (len(memory), len(turns)), flush=True)
    return memory, turns


SYSTEM = (
    "أنت هيرميس، مساعد يوسف على تيليجرام. رد بالعربي المصري، بجملة أو جملتين، "
    "بلا مقدمات ولا اعتذار ولا إيموجي. لو الرسالة محتاجة متصفح أو صورة أو فيديو أو "
    "صوت أو ملفات أو مشروع، متحاولش وتقول إن ده محتاج الجلسة الكاملة."
)

# The public repo's run logs are public, so nothing private is ever printed here:
# counts and lengths only, never the reply, never the memory, never his words.


# A message that needs something only the full session carries. Cheap, explicit,
# and deliberately narrow: when in doubt this answers rather than hands off.
HEAVY_WORDS = (
    "صورة", "فيديو", "فويس", "صوت", "ملف", "مشروع", "ديبلوي", "انشر", "ارسم",
    "صمم", "ادخل", "سجل", "لينك", "رابط", "احجز", "اطلب", "ابحث في",
    "image", "video", "voice", "file", "project", "deploy", "browse", "screenshot",
)


def handoff(reason):
    """Give the message to the full session instead of dropping it."""
    print("HANDOFF=%s" % reason, flush=True)
    if DRY_RUN or not (PAT and REPO):
        print("handoff not dispatched (dry run or no token)", flush=True)
        h = _vault_headers()
        if h and MESSAGE_ID and CHAT_ID:
            _clear(h)
        return 3
    try:
        body = json.dumps({"event_type": "wake_hermes",
                           "client_payload": {"from": "thin", "reason": reason}}).encode()
        req = urllib.request.Request(
            "https://api.github.com/repos/%s/dispatches" % REPO, data=body, method="POST",
            headers={"Authorization": "Bearer %s" % PAT,
                     "Accept": "application/vnd.github+json",
                     "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=25) as resp:
            print("handoff dispatched status=%s" % resp.status, flush=True)
    except Exception as exc:  # noqa: BLE001 - a failed handoff must be visible, not fatal
        print("handoff dispatch failed: %s" % exc, flush=True)
        return 4
    return 3


def send(text):
    data = urllib.parse.urlencode({"chat_id": CHAT_ID, "text": text}).encode()
    req = urllib.request.Request(
        "https://api.telegram.org/bot%s/sendMessage" % TG_TOKEN, data=data, method="POST")
    with urllib.request.urlopen(req, timeout=20) as resp:
        return resp.status


def main():
    headers = _vault_headers()
    ledger_used = bool(headers and MESSAGE_ID and CHAT_ID)
    if ledger_used:
        if _claim(headers) is None:
            # Gone or already claimed: someone else owns this message. Stay silent.
            print("ledger: not claimed, exiting without answering", flush=True)
            return 0
        print("ledger: claimed msg=%s" % MESSAGE_ID, flush=True)
    if not TEXT:
        print("no message text", flush=True)
        if ledger_used:
            _clear(headers)
        return 4
    if TEXT.startswith("/"):
        return handoff("command")
    low = TEXT.lower()
    for word in HEAVY_WORDS:
        if word in low:
            return handoff("needs:" + word)
    try:
        memory, turns = load_context()
    except ContextUnavailable as exc:
        print("context unavailable: %s" % exc, flush=True)
        return handoff("no context")

    allowed = verified_models()
    use = {p: m for p, m in allowed.items() if os.environ.get(ENV_NAMES.get(p, ""), "").strip()}
    print("verified_providers=%s usable=%s" % (",".join(sorted(allowed)) or "none",
                                               ",".join(sorted(use)) or "none"), flush=True)
    if not use:
        # Nothing verified has a key here. Do not guess and do not retry into a
        # wall: hand the message to the full session, which is slower but correct.
        return handoff("no verified provider")
    tried = []
    reply = ""
    for provider in sorted(use):
        model = use[provider]
        base = EXTRA_BASES.get(provider) or key_pool.KNOWN_BASE.get(provider, "")
        if not base:
            tried.append("%s: no base" % provider)
            continue
        payload = {"model": model,
                   "messages": ([{"role": "system", "content": SYSTEM + "\n\nما تعرفه عنه:\n" + memory}]
                                + turns + [{"role": "user", "content": TEXT}]),
                   "max_tokens": 512}
        headers = {"Authorization": "Bearer " + os.environ[ENV_NAMES[provider]],
                   "Content-Type": "application/json"}
        status, body = key_pool._post(base.rstrip("/") + "/chat/completions", payload, headers, 45)
        if status == 200:
            try:
                text = (json.loads(body).get("choices") or [{}])[0].get("message", {}).get("content", "")
            except Exception:
                text = ""
            if text.strip():
                reply = text
                print("answered_by=%s model=%s" % (provider, model), flush=True)
                break
            tried.append("%s: unreadable body" % provider)
        else:
            tried.append("%s: %s" % (provider, status))
    if not reply:
        print("no provider answered: %s" % "; ".join(tried), flush=True)
        return handoff("every verified provider is cooling")
    reply = (reply or "").strip()
    if not reply:
        print("empty reply", flush=True)
        return 4
    print("reply_chars=%d" % len(reply), flush=True)
    if DRY_RUN:
        # Length only: these logs are public.
        print("DRY_RUN reply_chars=%d first_word_len=%d" % (len(reply), len(reply.split()[0]) if reply.split() else 0), flush=True)
        return 0
    if ledger_used:
        # Marked before the send, not after: a fallback must never speak over a
        # reply that is already on its way. The sub-second window where this could
        # lose a message is smaller than the window a duplicate would open.
        _mark(headers, "answered")
    status = send(reply)
    print("sent status=%s" % status, flush=True)
    if ledger_used:
        if status == 200:
            _clear(headers)
        else:
            _mark(headers, "claimed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
