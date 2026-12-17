#!/usr/bin/env python3
"""Archive one finished turn into a Gemini Notebook as a markdown source.

Runs as a Hermes shell hook on `post_llm_call`: the hook payload (user_message,
assistant_response, session_id, turn_id, model, platform, ...) arrives on stdin as
JSON, and this script's exit code and output are ignored by the turn.

Why REST and not the Notebook MCP server: an MCP client resolves headers at connect
time and never re-auths, so a one-hour token expires inside a long session and every
later archive fails quietly. Here the token is minted per call, so there is no session
to keep alive.

Config, from the first readable candidate (never hardcoded):
  .hermes-memory/config.yaml
  notebook_archive:
    enabled: true
    notebook_name: "Hermes Archive"
    log: ".hermes-memory/logs/archive.log"

Every outcome is one line in the log. Nothing else is printed, no secret is ever
written, and the process always exits 0 so it can never affect a reply.
"""
import json
import os
import re
import sys
import time
import urllib.error
import traceback
import urllib.parse
import urllib.request

TOKEN_URL = "https://oauth2.googleapis.com/token"
API = "https://notebook.googleapis.com/v1"
# First words of the self-test heartbeat's prompt (config/session_main.sh). Used to keep the
# self-test's own turns out of the archive.
HEARTBEAT_MARK = "Reply with exactly one short sentence"
STATE_FILE = ".hermes-memory/archive-state.json"
# Absolute, because a hook subprocess runs with the gateway's cwd and this path is the one
# place a line proves the hook ran at all (the vault checkout, same tree as boot.log).
# One path variable instead of a literal (owner via main 2026-12-16): REPO_DIR is what the
# container exports, HOME is /opt/data inside the image, and the last fallback is the image's
# own layout, so this resolves the same way whether or not the hook inherited that env.
WORKSPACE_DIR = (os.environ.get("REPO_DIR") or os.environ.get("HERMES_WORKSPACE")
                 or os.path.join(os.environ.get("HOME") or "/opt/data", "workspace"))
PROOF_LOG = os.path.join(WORKSPACE_DIR, ".hermes-memory", "logs", "archive.log")
MAX_TEXT = 200000


def _config_candidates():
    """Every place the session's config has been seen, cwd last.

    A hook subprocess does not inherit the repo as its working directory, so a cwd-only
    lookup silently found nothing and the archive did nothing at all on the first turn.
    """
    home = os.path.expanduser("~")
    cands = [
        "/opt/data/config.yaml",
        "/opt/data/.hermes-memory/config.yaml",
        "/opt/data/workspace/.hermes-memory/config.yaml",
        "/opt/data/hermes-vault/.hermes-memory/config.yaml",
        os.path.join(home, ".hermes-memory", "config.yaml"),
        os.path.join(home, "config.yaml"),
        os.path.join(os.getcwd(), ".hermes-memory", "config.yaml"),
    ]
    out = []
    for c in cands:
        if c and c not in out:
            out.append(c)
    return out


def _fallback_log():
    """Where to write when no config was found, so a silent no-op cannot happen again."""
    for d in ("/opt/data/workspace/.hermes-memory/logs",
              "/opt/data/hermes-vault/.hermes-memory/logs",
              "/opt/data/.hermes-memory/logs",
              os.path.join(os.getcwd(), ".hermes-memory", "logs")):
        try:
            os.makedirs(d, exist_ok=True)
            return os.path.join(d, "archive.log")
        except Exception:
            continue
    return ""


def _load_archive_config():
    """Return (enabled, notebook_name, log_path) from the first config that has the block."""
    for path in _config_candidates():
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as fh:
                text = fh.read()
        except OSError:
            continue
        if "notebook_archive:" not in text:
            continue
        block = {}
        in_block = False
        for line in text.splitlines():
            stripped = line.split("#", 1)[0].rstrip()
            if not stripped:
                continue
            if not stripped.startswith((" ", "\t")):
                in_block = stripped.strip() == "notebook_archive:"
                continue
            if in_block:
                key, _, val = stripped.strip().partition(":")
                block[key.strip()] = val.strip().strip("\"'")
        enabled = str(block.get("enabled", "true")).lower() not in ("false", "no", "0", "off")
        log_path = block.get("log", "")
        # Anchor a relative log path to the repo the config lives in, not to the hook
        # subprocess's working directory: a hook does not run in the checkout, so a
        # relative path wrote the line somewhere nobody would ever read it.
        if log_path and not os.path.isabs(log_path):
            root = os.path.dirname(os.path.dirname(os.path.abspath(path)))
            log_path = os.path.join(root, log_path)
        return enabled, block.get("notebook_name", ""), log_path
    return False, "", ""


def _log(path, line):
    """Append one line, and never lose it silently (owner via main 2026-12-16).

    A relative configured path used to be written relative to the hook's cwd, so the outcome
    landed somewhere nobody reads while the absolute proof log showed only INVOKED. A failure
    to write now falls back to PROOF_LOG, so "invoked with no outcome" can no longer happen.
    """
    line = line.rstrip("\n") + "\n"
    for target in (path, PROOF_LOG):
        if not target:
            continue
        try:
            os.makedirs(os.path.dirname(target) or ".", exist_ok=True)
            with open(target, "a", encoding="utf-8") as fh:
                fh.write(line)
            return
        except Exception:
            continue


def _mint():
    cid = os.environ.get("NOTEBOOKLM_CLIENT_ID", "")
    secret = os.environ.get("NOTEBOOKLM_CLIENT_SECRET", "")
    refresh = os.environ.get("NOTEBOOKLM_REFRESH_TOKEN", "")
    if not (cid and secret and refresh):
        return None, "credential absent"
    data = urllib.parse.urlencode({
        "client_id": cid, "client_secret": secret,
        "refresh_token": refresh, "grant_type": "refresh_token",
    }).encode()
    req = urllib.request.Request(
        TOKEN_URL, data=data,
        headers={"Content-Type": "application/x-www-form-urlencoded"})
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            doc = json.loads(resp.read().decode() or "{}")
    except Exception as exc:
        return None, "token refresh failed (%s)" % type(exc).__name__
    token = doc.get("access_token")
    if not token:
        return None, "token refresh returned no access_token"
    return token, ""


def _call(token, method, url, body=None, timeout=30):
    project = os.environ.get("NOTEBOOKLM_PROJECT_ID", "")
    headers = {"Authorization": "Bearer " + token}
    if project:
        headers["x-goog-user-project"] = project
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode() or "{}"
    return json.loads(raw) if raw.strip().startswith("{") else {}


def _resolve_notebook(token, name):
    """Find the notebook id by display name, caching the hit so the common path is one GET."""
    state = {}
    try:
        with open(STATE_FILE, "r", encoding="utf-8") as fh:
            state = json.load(fh) or {}
    except Exception:
        state = {}
    if state.get("name") == name and state.get("id"):
        return state["id"], ""
    page_token = ""
    names = []
    for _ in range(5):
        url = API + "/notebooks?pageSize=100"
        if page_token:
            url += "&pageToken=" + urllib.parse.quote(page_token)
        doc = _call(token, "GET", url)
        for nb in doc.get("notebooks", []) or []:
            display = (nb.get("displayName") or "").strip()
            names.append(display)
            if display == name:
                nid = nb.get("name", "")
                try:
                    state.update({"name": name, "id": nid, "ts": int(time.time())})
                    with open(STATE_FILE, "w", encoding="utf-8") as fh:
                        json.dump(state, fh)
                except Exception:
                    pass
                return nid, ""
        page_token = doc.get("nextPageToken") or ""
        if not page_token:
            break
    # Not there yet: create it rather than fail (owner via main 2026-12-16). The hook now reads
    # its payload correctly and the only thing missing was the target notebook, so this is the
    # configured feature completing itself, not a new decision: the name comes from the owner's
    # own config, the notebook is in his own account, it starts empty, and he can delete it. The
    # creation is logged either way, and the id is cached so the common path stays one GET.
    try:
        # display_name, not title: the repository's own working probe
        # (.github/workflows/notebook-api-probe.yml) creates a notebook with
        # {"display_name": ...} and gets 200, so that is the body this API accepts. A wrong key
        # here is a 400 that reads like a permissions problem.
        created = _call(token, "POST", API + "/notebooks", {"display_name": name})
    except Exception as exc:
        detail = ""
        try:
            detail = (exc.read().decode("utf-8", "replace")[:160]
                      if hasattr(exc, "read") else "")
        except Exception:
            detail = ""
        # Two lines, not one: the visible-name list already eats most of the 600-char log
        # budget, and the first version of this cut the HTTP body off exactly where it mattered
        # (archive.log 2026-12-16T17:05Z ends at "creating it failed: HTTPError {"). The body is
        # what names the real obstacle - scope, permission or body shape - so it gets its own.
        _log(PROOF_LOG, "%s FAILED create notebook %r %s: %s"
             % (time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), name,
                type(exc).__name__, detail[:400]))
        return "", ("no notebook named %r (visible: %s) and creating it failed (%s, body logged "
                    "on the line above)" % (name, ", ".join(sorted(set(names))[:12]),
                                            type(exc).__name__))
    nid = (created or {}).get("name", "")
    if not nid:
        return "", "no notebook named %r and the create call returned no id" % name
    try:
        with open(STATE_FILE, "w", encoding="utf-8") as fh:
            json.dump({"name": name, "id": nid, "ts": int(time.time())}, fh)
    except Exception:
        pass
    _log(PROOF_LOG, "%s CREATED notebook %r id=%s"
         % (time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), name, nid))
    return nid, ""


# --- what may be archived -----------------------------------------------------------------
# What goes into this notebook is his own conversation with the bot, and nothing else (owner via
# main 2026-12-16). The rule is fail-closed: every check below has to pass on metadata the hook
# actually received, and anything the hook cannot establish - an event it does not recognise, a
# missing platform or chat identity, an unconfigured owner id - is a skip, never a guess. The
# earlier version decided by matching text in the prompt, which is how the heartbeat's 19:39 and
# 20:09 turns and every selftest scenario ended up in the notebook: a prompt can be reworded, a
# scheduled turn carries no chat at all, and text matching cannot tell the two apart.
ALLOWED_EVENTS = ("post_llm_call",)
# CHAT_ID may hold several comma-separated Telegram chat ids (config/session_main.sh), so it is
# split rather than compared whole.
OWNER_CHAT_IDS = tuple(x.strip() for x in ",".join(
    os.environ.get(k, "") for k in ("CHAT_ID", "MY_CHAT_ID", "TELEGRAM_CHAT_ID")
).split(",") if x.strip())
SECRET_PATTERNS = (
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----",
    r"\b(sk-[A-Za-z0-9]{20,}|ghp_[A-Za-z0-9]{20,}|gho_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})",
    r"\bAIza[0-9A-Za-z_\-]{30,}",
    r"\bxox[baprs]-[A-Za-z0-9-]{10,}",
    r"\b\d{8,10}:[A-Za-z0-9_-]{30,}\b",
    r"(?i)\b(password|passwd|passphrase|secret|api[_-]?key|access[_-]?token|client[_-]?secret)\b"
    r"\s*[:=]\s*\S{6,}",
)
# Text a file or voice note leaves in the prompt. Attachment contents are not his words and do
# not belong in a notebook; the same goes for Hermes's own extraction banner.
ATTACH_MARKS = ("[document:", "[image]", "[voice note]", "[EXTRACTION COVERAGE WARNING")
# One turn is a conversation turn, not a transcript: anything this large is a paste or a dump.
ARCHIVE_MAX_CHARS = 20000
# Prompt text that can only have come from our own tests or from a scheduled job. The cleanup
# deletes a source only when one of these is present in the source's own text, so a real turn -
# his words, whatever they were - is never matched by accident. Each entry is a whole phrase from
# a prompt that exists in config/selftest.py or config/session_main.sh, not a word.
TEST_MARKS = (
    "You are running as a scheduled cron job",
    "Reply with exactly one short sentence",
    "observe without tools",
    "Reply with exactly one word: pong",
    "What is the current date and time in Cairo",
    "Use your file tools to write the exact text",
    "Do this with your tools, in order",
    "Use your memory tool to remember this exact token",
    "[selftest]",
    "reply with only the secret word",
)
# Skip lines are deduplicated per session so one wrong field name cannot fill the log.
SKIP_STATE = ".hermes-memory/archive-skip.json"


def _gate(payload, extra, user_msg, reply):
    """(ok, reason, detail) for one hook payload. ok=False means: do not archive."""
    def pick(*names):
        for n in names:
            for src in (extra, payload):
                v = src.get(n)
                if isinstance(v, (str, int)) and str(v).strip():
                    return str(v).strip()
        return ""

    event = pick("hook_event_name", "event")
    platform = pick("platform").lower()
    chat = pick("chat_id", "chatId", "sender_id", "user_id", "from_id")
    task = pick("task_id", "job_id", "cron_job_id")
    parent = pick("parent_session_id", "parent_turn_id", "subagent_id")
    shape = "event=%s platform=%s keys=%s extra_keys=%s" % (
        event or "?", platform or "?", ",".join(sorted(payload))[:140],
        ",".join(sorted(extra))[:200])

    if event not in ALLOWED_EVENTS:
        return False, "not-a-finalized-turn", shape
    if not platform:
        return False, "no-platform-metadata", shape
    if platform != "telegram":
        return False, "platform-" + platform, shape
    if not chat:
        return False, "no-chat-identity", shape
    if not OWNER_CHAT_IDS:
        return False, "no-owner-chat-id-configured", shape
    if chat not in OWNER_CHAT_IDS:
        return False, "not-owner-chat", "chat=%s" % chat[:24]
    if task:
        return False, "scheduled-or-task-turn", "task_id=%s" % task[:24]
    if parent:
        return False, "subagent-turn", "parent=%s" % parent[:24]
    blob = user_msg + "\n" + reply
    for pat in SECRET_PATTERNS:
        if re.search(pat, blob):
            # The pattern is named, never the match: the log must not become the leak.
            return False, "secret-shaped-content", "pattern=%s" % pat[:28]
    for mark in ATTACH_MARKS:
        if mark in blob:
            return False, "attachment-content", "mark=%s" % mark[:24]
    if len(blob) > ARCHIVE_MAX_CHARS:
        return False, "too-long", "chars=%d" % len(blob)
    return True, "", ""


def _skip_log(path, reason, detail, session_id):
    """Write a skip line at most once per session per reason (once per hour with no session).

    A gate that fails closed will fail closed on every turn until the payload carries the field
    it needs, and one identical line per turn is how a real signal gets lost. The first skip for
    a session is the evidence; the repeats are noise.
    """
    now = time.time()
    key = "%s|%s" % (session_id or "no-session", reason)
    state = {}
    try:
        with open(SKIP_STATE, "r", encoding="utf-8") as fh:
            state = json.load(fh) or {}
    except Exception:
        state = {}
    last = float(state.get(key, 0) or 0)
    window = 3600 if not session_id else 86400
    if now - last < window:
        return
    state[key] = now
    try:
        os.makedirs(os.path.dirname(SKIP_STATE) or ".", exist_ok=True)
        with open(SKIP_STATE, "w", encoding="utf-8") as fh:
            json.dump(state, fh)
    except Exception:
        pass
    _log(path, "%s SKIPPED %s %s" % (
        time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), reason, detail))


def _source_text(doc):
    """The source's own text, or "" when the API does not return it (then we leave it alone)."""
    for key in ("textContent", "content", "text", "extractedText"):
        v = doc.get(key)
        if isinstance(v, dict):
            v = v.get("content") or v.get("text") or ""
        if isinstance(v, str) and v.strip():
            return v
    return ""


def _cleanup(token, notebook, log_path, dry_run):
    """Delete only sources this hook created that are ours by evidence; log every decision."""
    # Sources named by the hook's own ARCHIVED lines, and the cutoff main set: he last messaged the
    # bot at 11:06 on 2026-12-16, so every source created after that is the hook's test output.
    logged_ids = set()
    try:
        for line in open(log_path, encoding="utf-8", errors="replace"):
            for part in line.split():
                if part.startswith("source=notebooks/"):
                    logged_ids.add(part[len("source="):])
    except Exception:
        pass
    cutoff = os.environ.get("ARCHIVE_CLEANUP_AFTER", "2026-12-16T11:06:00+02:00")
    deleted = kept = ambiguous = failed = 0
    page_token = ""
    for _ in range(10):
        url = API + "/" + notebook + "/sources?pageSize=100"
        if page_token:
            url += "&pageToken=" + urllib.parse.quote(page_token)
        doc = _call(token, "GET", url)
        for src in doc.get("sources", []) or []:
            sid = src.get("name", "")
            if not sid:
                continue
            try:
                full = _call(token, "GET", API + "/" + sid)
            except Exception:
                full = {}
            text = _source_text(full) or _source_text(src)
            mark = next((m for m in TEST_MARKS if m in text), "") if text else ""
            if not text:
                # The Notebook API does not return a source's text (proven on 2026-12-16: twelve
                # sources, all "no-text-returned"), so the fallback is two facts we do have: the
                # hook's own log names every source it created, and the source carries a
                # createTime. A source is ours when it is in that log AND it was created after the
                # cutoff - the moment he last messaged the bot - because anything the hook wrote
                # after that is ours by definition (owner via main 2026-12-16).
                mine = sid in logged_ids
                created = (full.get("createTime") or src.get("createTime") or "")
                if not mine:
                    kept += 1
                    _log(log_path, "%s CLEANUP kept %s reason=not-in-archive-log" % (
                        time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), sid))
                    continue
                if not created:
                    # Our own log says the hook created this source and the API will not say
                    # when. The cutoff is what separates test output from his own turn, so with
                    # no createTime neither answer is safe: keep it, count it, and name it. This
                    # is the branch that makes ambiguous= a number the pass can actually produce
                    # (owner via main 2026-12-18: a counter no branch increments tells a reader
                    # something untrue about the system's own state).
                    ambiguous += 1
                    _log(log_path, "%s CLEANUP ambiguous %s reason=no-create-time logged=yes" % (
                        time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), sid))
                    continue
                if created < cutoff:
                    kept += 1
                    _log(log_path, "%s CLEANUP kept %s reason=created-before-cutoff created=%s" % (
                        time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), sid, created))
                    continue
                mark = "archive-log+created>=%s" % cutoff
            elif not mark:
                kept += 1
                continue
            first = next((ln.strip() for ln in text.splitlines()
                          if ln.strip() and ln.strip() not in ("**Owner**", "**Hermes**")), "")[:80]
            if not first:
                first = (full.get("displayName") or src.get("displayName") or "")[:80]
            if dry_run:
                deleted += 1
                _log(log_path, "%s CLEANUP would-delete %s match=%r first=%r" % (
                    time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), sid, mark, first))
                continue
            try:
                try:
                    _call(token, "DELETE", API + "/" + sid)
                except urllib.error.HTTPError as exc:
                    if exc.code != 400:
                        raise
                    _call(token, "DELETE", API + "/" + sid + "?force=true")
                deleted += 1
                _log(log_path, "%s CLEANUP deleted %s match=%r first=%r" % (
                    time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), sid, mark, first))
            except Exception as exc:
                failed += 1
                _log(log_path, "%s CLEANUP failed %s (%s)" % (
                    time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), sid, type(exc).__name__))
        page_token = doc.get("nextPageToken") or ""
        if not page_token:
            break
    _log(log_path, "%s CLEANUP done deleted=%d kept=%d ambiguous=%d failed=%d logged=%d "
                  "cutoff=%s dry_run=%d" % (
        time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), deleted, kept, ambiguous, failed,
        len(logged_ids), cutoff, 1 if dry_run else 0))
    # A delete that errored keeps the pass unfinished so the next boot tries again.
    return 0 if not failed else 4


def main():
    # First line, unconditional: if the hook fires at all this lands before any config or
    # token step can fail, so "no archive.log" can only mean the hook never ran.
    _log(PROOF_LOG, "%s INVOKED cwd=%s pid=%d" % (
        time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), os.getcwd(), os.getpid()))
    enabled, name, log_path = _load_archive_config()
    if not log_path:
        log_path = _fallback_log()
        _log(log_path, "%s invoked but no config with a notebook_archive block was found "
                       "(looked in %s)" % (time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                                           ", ".join(_config_candidates())))
        return 0
    if not enabled:
        _log(log_path, "%s invoked, archive disabled in config" %
             time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
        return 0
    if not name:
        _log(log_path, "%s FAILED notebook_archive.notebook_name is empty" %
             time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
        return 0
    if "--cleanup" in sys.argv:
        # A non-zero exit is the signal the boot script uses to decide whether to mark the pass as
        # done: a cleanup that could not authenticate or find the notebook must be retried, not
        # recorded as finished.
        token, err = _mint()
        if err:
            _log(log_path, "%s FAILED cleanup %s" % (
                time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), err))
            return 3
        notebook, err = _resolve_notebook(token, name)
        if err:
            _log(log_path, "%s FAILED cleanup %s" % (
                time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), err))
            return 3
        return _cleanup(token, notebook, log_path, "--dry-run" in sys.argv)
    try:
        payload = json.load(sys.stdin)
    except Exception:
        _log(log_path, "%s FAILED hook payload was not JSON" %
             time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
        return 0
    # The shell-hook wire protocol nests every event-specific field under "extra": the stdin
    # payload is {hook_event_name, tool_name, tool_input, session_id, cwd, profile, extra}, and
    # extra carries user_message / assistant_response / conversation_history (Hermes docs, "JSON
    # wire protocol"). Reading the top level alone is why this hook wrote INVOKED and nothing else
    # for days: the keys were there, one level down. Top level is still read first for the
    # in-process call path, then extra.
    extra = payload.get("extra") if isinstance(payload.get("extra"), dict) else {}
    user_msg = (payload.get("user_message") or extra.get("user_message") or "").strip()
    reply = (payload.get("assistant_response") or extra.get("assistant_response") or "").strip()
    session_id = str(payload.get("session_id") or extra.get("session_id") or "")
    gate_ok, gate_reason, gate_detail = _gate(payload, extra, user_msg, reply)
    if not gate_ok:
        _skip_log(log_path, gate_reason, gate_detail, session_id)
        return 0
    # The 30-minute heartbeat exists to exercise this hook, not to fill his notebook with test
    # turns (owner via main 2026-12-16): once the hook was proven, every fire would archive one
    # more "Reply with exactly one short sentence" turn - 48 a day of noise in a notebook he
    # reads. Heartbeat turns are skipped by their own marker and the skip is logged, so the
    # silence is evidence rather than an assumption.
    # The first version of this matched only the prompt's opening words, and the 20:37 fire on
    # 2ea0839 still archived a heartbeat turn: whatever Hermes puts in user_message for a cron
    # turn is not that string at position 0. So the match is widened to the phrase that survives
    # any prefix, and the line carries a fingerprint of what actually arrived - the next fire
    # then says whether the skip is right rather than leaving it to a guess.
    if HEARTBEAT_MARK in user_msg[:400] or "observe without tools" in user_msg[:400]:
        _log(log_path, "%s SKIPPED heartbeat turn um=%r" % (
            time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), user_msg[:60]))
        return 0
    if not reply:
        # A silent return here is indistinguishable from a crash from outside (owner via main
        # 2026-12-16: two turns after the crash logger went in still wrote INVOKED and nothing
        # else). Name the shape instead: if the hook payload carries the reply under another
        # key, this line says which keys it did carry.
        _log(log_path, "%s SKIPPED no assistant_response (event=%s keys=%s extra_keys=%s)" % (
            time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            payload.get("hook_event_name") or "?", ", ".join(sorted(payload))[:200],
            ", ".join(sorted(extra))[:200]))
        return 0
    stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    display = "%s turn" % time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime())
    body_text = "**Owner**\n\n%s\n\n**Hermes**\n\n%s" % (user_msg, reply)
    token, err = _mint()
    if err:
        _log(log_path, "%s FAILED %s" % (stamp, err))
        return 0
    try:
        notebook, err = _resolve_notebook(token, name)
    except Exception as exc:
        _log(log_path, "%s FAILED notebook lookup (%s)" % (stamp, type(exc).__name__))
        return 0
    if err:
        _log(log_path, "%s FAILED %s" % (stamp, err))
        return 0
    try:
        doc = _call(token, "POST", API + "/" + notebook + "/sources", {
            "displayName": display[:400],
            "mimeType": "text/markdown",
            "textContent": {"content": body_text[:MAX_TEXT]},
        })
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read().decode()[:160].replace("\n", " ")
        except Exception:
            pass
        _log(log_path, "%s FAILED create_source HTTP %s %s" % (stamp, exc.code, detail))
        return 0
    except Exception as exc:
        _log(log_path, "%s FAILED create_source (%s)" % (stamp, type(exc).__name__))
        return 0
    # The create call only says the source was accepted. It is not stored until its state leaves
    # PROCESSING, and "turn=... state=PROCESSING" is not a marker anything should call archived
    # (owner via main 2026-12-16, QA): the suite needs a line that appears only when the note
    # really landed. Poll a bounded number of times - the hook has a 90 s timeout and must never
    # hang on a stuck source - then write exactly one outcome line either way.
    src_name = doc.get("name", "")
    state = (doc.get("state") or "").upper()
    attempts = 0
    while src_name and state in ("", "PROCESSING") and attempts < 6:
        time.sleep(3)
        attempts += 1
        try:
            cur = _call(token, "GET", API + "/" + src_name)
            state = (cur.get("state") or state).upper()
        except Exception:
            break
    if state and state != "PROCESSING":
        _log(log_path, "%s ARCHIVED source=%s state=%s chars=%d polls=%d um=%r" % (
            stamp, src_name, state, len(body_text), attempts, user_msg[:60]))
    else:
        _log(log_path, "%s FAILED source %s still %s after %d polls" % (
            stamp, src_name or "?", state or "unknown", attempts))
    return 0


if __name__ == "__main__":
    # A hook must never raise into the turn, and it must never go quiet either (owner via main
    # 2026-12-16): five INVOKED lines with no outcome is what a bare `except: exit(0)` looks
    # like from outside. Anything that escapes main() is written to the proof log with its type,
    # its message and the last line of the traceback, then the process still exits 0.
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except BaseException as _exc:
        _last = ""
        try:
            _lines = traceback.format_exc().strip().splitlines()
            _last = _lines[-1][:200] if _lines else ""
        except Exception:
            pass
        _log(PROOF_LOG, "%s CRASHED %s: %s | last=%s" % (
            time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            type(_exc).__name__, str(_exc)[:300], _last))
        sys.exit(0)
