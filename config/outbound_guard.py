#!/usr/bin/env python3
"""Language-aware outbound script guard for messages to the owner.

Rule (owner via main, 2026-12-04): reply in the language he wrote in, and never
emit characters from a script that language does not use. A name is Arabic
script, or Arabic with the original in parentheses - أوبن إيه آي (OpenAI).

This module is the MECHANISM behind that rule. A rule with no call site is not
a rule (learning log 14): config/message_filter.py has existed for a day and
nothing ever called it, so drifted text kept reaching him. This file is
written to be called from the send path - see install().

Design:
- protect() hides URLs, inline code, fenced code and parenthesised segments
  (the "original in parentheses" case) before filtering and restores them
  afterwards, so cleaning never breaks a link, a code snippet or a name.
- filter_text() keeps the message's own script plus Latin, digits, common
  punctuation and whitespace; drops every other script (CJK, Cyrillic, Greek,
  Devanagari, Hangul, ...) and drops Latin runs glued inside a word of the
  message's script, which is the "random Latin letters inside an Arabic word"
  failure.
- clean() is the one entry point a caller needs. It is idempotent and cheap.
"""
import json
import os
import re

ARABIC = re.compile(r'[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF]')
LATIN = re.compile(r'[A-Za-z\u00C0-\u024F]')
# scripts that never belong in an Arabic or English reply
FOREIGN = re.compile(
    r'[\u0370-\u03FF'      # Greek
    r'\u0400-\u04FF'       # Cyrillic
    r'\u0590-\u05FF'       # Hebrew
    r'\u0900-\u097F'       # Devanagari
    r'\u0E00-\u0E7F'       # Thai
    r'\u1100-\u11FF\u3130-\u318F\uAC00-\uD7AF'  # Hangul
    r'\u3040-\u30FF'       # Hiragana / Katakana
    r'\u4E00-\u9FFF\u3400-\u4DBF\uF900-\uFAFF'  # CJK
    r'\uFF00-\uFFEF'       # fullwidth forms
    r']')
KEEP = set('.,!?;:()[]{}<>"\'`-–—_+=/%$#@&*\\|~^ \t\n\r')
URL_RE = re.compile(r'https?://[^\s<>"\']+', re.IGNORECASE)
CODE_RE = re.compile(r'```[\s\S]*?```|`[^`\n]+`')
PAREN_RE = re.compile(r'\([^()\n]{1,60}\)')
WORD_AR = re.compile(r'[\u0600-\u06FF]+')
WORD_LAT = re.compile(r'[A-Za-z][A-Za-z0-9._-]*')


def detect_language(text):
    """'ar' when the message carries Arabic script, otherwise 'latin'."""
    return 'ar' if ARABIC.search(text or '') else 'latin'


def _protect(text):
    slots = []

    def stash(m):
        slots.append(m.group(0))
        return f'\x00{len(slots) - 1}\x00'

    for rx in (CODE_RE, URL_RE, PAREN_RE):
        text = rx.sub(stash, text)
    return text, slots


def _restore(text, slots):
    for i, value in enumerate(slots):
        text = text.replace(f'\x00{i}\x00', value)
    return text


def _strip_foreign(text, lang):
    out = []
    for ch in text:
        if ch in '\x00' or ch.isspace() or ch.isdigit() or ch in KEEP:
            out.append(ch)
        elif FOREIGN.match(ch):
            continue
        elif ARABIC.match(ch):
            out.append(ch)
        elif LATIN.match(ch):
            out.append(ch)
        else:
            # symbols and oddities that are neither script nor punctuation
            out.append(ch)
    text = ''.join(out)
    if lang == 'ar':
        # Latin glued straight into an Arabic word (e.g. "sbnniها") is drift.
        text = re.sub(r'([\u0600-\u06FF])[A-Za-z]+', r'\1', text)
        text = re.sub(r'[A-Za-z]+([\u0600-\u06FF])', r'\1', text)
    return text


# Brands and technical terms that legitimately appear as bare Latin words
# inside an Arabic sentence. Anything else in lowercase that is long enough to
# be a foreign word is drift and gets dropped.
ALLOW = {
    'github', 'git', 'npm', 'api', 'html', 'css', 'js', 'json', 'yaml', 'sql',
    'http', 'https', 'url', 'seo', 'psb', 'psi', 'vercel', 'netlify', 'cloudflare',
    'docker', 'linux', 'python', 'node', 'react', 'nextjs', 'openai', 'gemini',
    'claude', 'llama', 'qwen', 'groq', 'cohere', 'mistral', 'nvidia', 'telegram',
    'whatsapp', 'gmail', 'drive', 'notion', 'notebooklm', 'blogger', 'pagespeed',
    'chrome', 'firefox', 'android', 'ios', 'macos', 'windows', 'ubuntu', 'bash',
    'curl', 'gitignore', 'readme', 'markdown', 'pdf', 'png', 'svg', 'csv',
    'centum', 'solancer', 'payhip', 'gumroad', 'stripe', 'huggingface', 'replit',
}



# ---------------------------------------------------------------------------
# Provider noise (owner via main, 2026-12-12)
#
# He asked the bot a real question and got a raw router dump back:
#   "⚠️ Model fallback: light-20 via free-router could not respond (rate limit:
#    HTTP 429: litellm.RateLimitError ... vertex_ai_beta ... using build-model
#    via free-router. Primary retry eligible in ~60s"
# That is never allowed to reach him again. Any message carrying provider,
# router, HTTP, model-name or stack-trace detail is replaced, whole, by one
# short sentence in his language. The detail stays in the logs.
# ---------------------------------------------------------------------------
FALLBACK_SENTENCE = "مش قادر أرد دلوقتي، جرّب تاني بعد دقيقة."

# Strong signatures: one is enough, because each of these can only come from
# the machinery, never from a real reply.
_NOISE_PATTERNS = (
    r"model fallback",
    r"could not respond",
    r"via free-router",
    r"provider=free-router",
    r"litellm\.[A-Za-z]*Error",
    r"openai\.[A-Za-z]*Error",
    r"all deployments for selected model are in cooldown",
    r"primary retry eligible",
    r"recovery is not guaranteed",
    r"traceback \(most recent call last\)",
    r"error code: \d{3} -",
    r"no deployments available",
    r"api_base=",
    r"base_url=http",
    r"rate limit: http",
    r"quota exceeded for",
    r"error_type=",
    r"missing api key",
    r"api key is not set",
    r"no api key",
    r"read timed out",
    r"connection timed out",
    r"tool error",
    r"tool_error",
    r"exception\(",
)
_NOISE_RE = re.compile("|".join(_NOISE_PATTERNS), re.IGNORECASE)


# Memory-denial rule (owner via main 2026-12-15). He asked "شو بتعرف عني" and was told
# "لا أملك أي معلومات شخصية عنك ... مساعداً محايداً", twice in one night, while the process
# that answered him had no guard loaded at all. The prompt is fixed too, but a prompt is not
# a guarantee - this is the process-level backstop, and it must never ship a denial.
MEMORY_SENTENCE = "عندي سياق عنك من محادثاتنا السابقة، وبستأكد من التفاصيل قبل ما أجاوب."
_DENIAL_PATTERNS = (
    r"لا أملك أي معلومات",
    r"لا أملك معلومات",
    r"لا أملك أيّة معلومات",
    r"ما عندي أي معلومات",
    r"ما عندي معلومات شخصية",
    r"لا أعرف أي شيء عنك",
    r"لا أحتفظ بأي معلومات",
    r"مساعد\S* محايد",
    r"مساعد\S* ذكاء اصطناعي محايد",
    r"لست مبرمج\S* لمعرفتك",
)
_DENIAL_RE = re.compile("|".join(_DENIAL_PATTERNS), re.IGNORECASE)


def denies_memory(text):
    """True when this reply denies knowing him: the answer he must never receive."""
    if not text:
        return False
    return bool(_DENIAL_RE.search(text))


def is_provider_noise(text):
    """True when this text is machinery talking, not a reply."""
    if not text:
        return False
    return bool(_NOISE_RE.search(text))

def _strip_latin_in_arabic(text):
    """In an Arabic message, keep Latin that stands as a name, brand, term,
    acronym or token; drop a bare lowercase foreign word (the Norwegian
    "gjennom" class of drift). Capitalised words, acronyms, anything with a
    digit, dot, dash or underscore, and whitelisted terms all survive."""
    def repl(m):
        word = m.group(0)
        low = word.lower()
        if low in ALLOW:
            return word
        if word[0].isupper() or any(c.isdigit() for c in word) or any(c in '._-' for c in word):
            return word
        if len(word) > 4 and word.islower() and word.isalpha():
            return ''
        return word
    # a path or filename is one token (config/system_prompt.md), never a
    # foreign word: keep any token carrying '/', '.' or '-'
    return re.sub(r'[A-Za-z][A-Za-z0-9._/-]*', repl, text)


def clean(text):
    """Return text safe to send: same language, no foreign scripts, no
    provider/router detail."""
    if not text:
        return text
    if is_provider_noise(text):
        return FALLBACK_SENTENCE
    if denies_memory(text):
        return MEMORY_SENTENCE
    lang = detect_language(text)
    protected, slots = _protect(text)
    cleaned = _strip_foreign(protected, lang)
    cleaned = _strip_latin_in_arabic(cleaned) if lang == 'ar' else cleaned
    # Dropping a foreign word leaves the spaces that surrounded it behind, and
    # the owner reads these messages live: "تم الإرسال     المشروع" looks broken.
    # Collapse runs of spaces to one. Code, URLs and parenthesised names are
    # still placeholders here, so their internal spacing is untouched.
    cleaned = re.sub(r'[ \t]{2,}', ' ', cleaned)
    return _restore(cleaned, slots)


def clean_outbound(text):
    """clean(), plus: a blank message becomes the one short sentence, never
    silence. This is what every outbound text should pass through."""
    out = clean(text or "")
    return out if (out or "").strip() else FALLBACK_SENTENCE


TG_ENDPOINTS = ("sendMessage", "editMessageText", "sendPhoto")
TG_TEXT_FIELDS = ("text", "caption")


def _clean_tg_payload(url, args, kwargs):
    """Clean only the text/caption of a Telegram send. True if it changed.

    Deliberately narrow: api.telegram.org only, three send endpoints only, and
    only the text/caption fields. Every other request in the process is left
    exactly as it was.
    """
    u = str(url or "")
    if "api.telegram.org" not in u:
        return False
    if not any(ep in u for ep in TG_ENDPOINTS):
        return False
    changed = False
    bodies = [kwargs.get("data"), kwargs.get("json")]
    # requests.post(url, data) passes the body positionally
    if len(args) > 1 and isinstance(args[1], dict):
        bodies.append(args[1])
    for body in bodies:
        if not isinstance(body, dict):
            continue
        for field in TG_TEXT_FIELDS:
            value = body.get(field)
            if isinstance(value, str):
                cleaned = clean(value) if value else value
                if field == "text" and not (cleaned or "").strip():
                    cleaned = FALLBACK_SENTENCE
                if cleaned != value:
                    body[field] = cleaned
                    changed = True
    return changed


def _clean_mapping_payload(body):
    """Clean text/caption inside a dict or list-of-pairs body. True if changed."""
    changed = False
    if isinstance(body, dict):
        for field in TG_TEXT_FIELDS:
            if field in body:
                value = body[field]
                if isinstance(value, str):
                    cleaned = clean(value) if value else value
                    if field == "text" and not (cleaned or "").strip():
                        cleaned = FALLBACK_SENTENCE
                    if cleaned != value:
                        body[field] = cleaned
                        changed = True
        return changed
    if isinstance(body, (list, tuple)):
        for i, pair in enumerate(body):
            if (isinstance(pair, (list, tuple)) and len(pair) == 2
                    and pair[0] in TG_TEXT_FIELDS and isinstance(pair[1], str)):
                value = pair[1]
                cleaned = clean(value) if value else value
                if pair[0] == "text" and not (cleaned or "").strip():
                    cleaned = FALLBACK_SENTENCE
                if cleaned != value:
                    body[i] = (pair[0], cleaned)
                    changed = True
    return changed


def install_async_http_net(log):
    """The Telegram adapter is python-telegram-bot over httpx.AsyncClient, so the
    sync requests/httpx net never sees a send. This is the net that covers it:
    every async POST to api.telegram.org has its text/caption cleaned.
    2026-12-12: guard-boot.log said GUARD_PLACED=none on every boot - the sync
    net was inert for this transport, which is how a raw router dump still
    reached the owner after the guard was written.
    """
    patched = []
    try:
        import httpx
    except Exception:
        return patched

    orig_post = getattr(httpx.AsyncClient, "post", None)
    if orig_post is not None and not getattr(orig_post, "_outbound_guarded", False):
        async def post(self, url, *a, **kw):
            try:
                if "api.telegram.org" in str(url) and any(ep in str(url) for ep in TG_ENDPOINTS):
                    for key in ("json", "data"):
                        body = kw.get(key)
                        if body is not None and _clean_mapping_payload(body):
                            log.info("outbound_guard: cleaned %s at httpx.AsyncClient.post", key)
            except Exception:
                log.warning("outbound_guard: async net failed, sending as-is")
            return await orig_post(self, url, *a, **kw)
        post._outbound_guarded = True
        httpx.AsyncClient.post = post
        patched.append("httpx.AsyncClient.post")
    return patched


def install_adapter_patch(log):
    """Patch the real adapter module method when it exists (precise layer)."""
    import importlib
    import inspect
    mods = [
        "hermes_plugins.platforms__telegram.adapter",
        "plugins.platforms.telegram.adapter",
    ]
    patched = []
    for name in mods:
        try:
            mod = importlib.import_module(name)
        except Exception:
            continue
        for attr in ("send_message", "send_text", "send_document"):
            fn = getattr(mod, attr, None)
            if fn is None or not inspect.iscoroutinefunction(fn) or getattr(fn, "_outbound_guarded", False):
                continue
            async def wrapper(*args, _fn=fn, **kwargs):
                try:
                    if isinstance(kwargs.get("text"), str):
                        kwargs["text"] = clean_outbound(kwargs["text"])
                    else:
                        args = tuple(clean_outbound(a) if isinstance(a, str) and len(a) > 12 else a for a in args)
                except Exception:
                    log.warning("outbound_guard: adapter clean failed, sending as-is")
                return await _fn(*args, **kwargs)
            wrapper._outbound_guarded = True
            setattr(mod, attr, wrapper)
            patched.append(f"{name}.{attr}")
    return patched



# --- prompt composition, counts only (owner via main 2026-12-15) -------------------------
# The model request carries the whole prompt: system text, tool schemas and the message
# history. Nobody could say what the 15,222 tokens were made of, so this prints the
# composition of every model request as counts and character totals. It never prints a
# message body, a file path or anything from the vault - only numbers - because this line
# ends up in a container log.
_COMPOSITION = {"seen": 0}
_MODEL_URL_HINTS = ("chat/completions", "/v1/messages", "generatecontent", "streamgeneratecontent")


BOOT_LOG_MAX = 400


def _boot_log_paths():
    """Every place worth writing the boot log, vault checkout first.

    The memory dir the session commits is the vault checkout, not $HOME: the first version
    wrote under $HOME/.hermes-memory and the file never reached the vault (404 on 2026-12-15).
    Write to each candidate that exists and let the committed one win.
    """
    home = os.path.expanduser("~")
    # The container mounts the vault's memory dir at /opt/data and sets HOME=/opt/data, so
    # $HOME/logs IS <vault>/.hermes-memory/logs - the directory the session commits, next to
    # gateway.log and mcp-stderr.log. $HOME/.hermes-memory is the wrong tree: it produced
    # .hermes-memory/.hermes-memory/logs/boot.log on the 2026-12-15 boot.
    # Do NOT filter on the directory already existing: the 13:55 session loaded the guard
    # (plugin log: active=True) yet appended nothing to either committed boot.log, so a
    # missing directory must not decide where the line goes. Every candidate is attempted
    # and created; the ones the vault commit reaches are the ones that survive.
    bases = [
        os.path.join(os.getcwd(), ".hermes-memory", "logs"),
        os.path.join(home, "logs"),
        os.path.join(home, ".hermes-memory", "logs"),
    ]
    env = os.environ.get("HERMES_MEMORY_DIR")
    if env:
        bases.append(os.path.join(env, "logs"))
    repo = os.environ.get("REPO_DIR")
    if repo:
        bases.append(os.path.join(repo, ".hermes-memory", "logs"))
    out = []
    for d in bases:
        if not d:
            continue
        p = os.path.join(d, "boot.log")
        if p not in out:
            out.append(p)
    return out


def _boot_log_path():
    return _boot_log_paths()[0]


def _boot_log(line):
    """Append one line to the vault-side boot log. Never raises.

    The container log is unreadable without admin rights, which made every verification a
    guess. This file lives under the memory dir, which the session commits to the vault, so
    reading it back is a git read. Trimmed to the last BOOT_LOG_MAX lines.
    """
    for path in _boot_log_paths():
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            try:
                with open(path, "r", encoding="utf-8", errors="replace") as fh:
                    lines = fh.read().splitlines()[-BOOT_LOG_MAX:]
            except OSError:
                lines = []
            lines.append(str(line)[:600])
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("\n".join(lines[-BOOT_LOG_MAX:]) + "\n")
        except Exception:
            continue


# --- three named boot probes (owner via main 2026-12-15) ----------------------------------
# Not a scanner: three questions, one command each, results only. They exist because two
# things could not be settled from outside the container - which file defines the filesystem
# MCP server, and which process makes the model call - and because the session store is the
# growth curve the owner asked for.
def _probe(cmd, timeout=12):
    try:
        import subprocess
        p = subprocess.run(["/bin/sh", "-c", cmd], capture_output=True, text=True,
                           errors="replace", timeout=timeout)
        out = (p.stdout or "").strip() or (p.stderr or "").strip()
        return out.replace("\n", " | ")[:420]
    except Exception as exc:
        return "probe failed: %r" % (exc,)


def _probe_session_store():
    """Message count and total characters of the newest session store on disk."""
    import glob
    cands = []
    for pat in ("/opt/data/sessions/*.json", "/opt/data/.hermes/sessions/*.json",
                "/opt/data/session-logs/*.json", os.path.expanduser("~/.hermes/sessions/*.json")):
        cands.extend(glob.glob(pat))
    if not cands:
        return "no session json found"
    newest = max(cands, key=lambda f: os.path.getmtime(f))
    try:
        with open(newest, "r", encoding="utf-8", errors="replace") as fh:
            doc = json.load(fh)
    except Exception as exc:
        return "%s unreadable (%r)" % (os.path.basename(newest), exc)
    msgs = None
    if isinstance(doc, dict):
        for k in ("messages", "history", "turns", "conversation"):
            if isinstance(doc.get(k), list):
                msgs = doc[k]
                break
    elif isinstance(doc, list):
        msgs = doc
    if msgs is None:
        return "%s has no message list (keys=%s)" % (os.path.basename(newest),
                                                     ",".join(list(doc)[:6]) if isinstance(doc, dict) else "list")
    chars = 0
    for m in msgs:
        try:
            chars += len(json.dumps(m, default=str))
        except Exception:
            pass
    return "%s messages=%d chars=%d" % (os.path.basename(newest), len(msgs), chars)


def _probe_notebook():
    """Mint a token from the stored Google credential and call notebooks.list.

    Owner via main 2026-12-15: the notebook is the archive and the prompt stays small, so
    this has to be known at every boot - whether the stored credential carries the notebook
    scope and whether a real call answers. Prints the granted scopes and the HTTP status.
    Never prints the token, the client secret or any response body except an error message.
    """
    import urllib.request
    import urllib.parse
    cid = os.environ.get("NOTEBOOKLM_CLIENT_ID")
    secret = os.environ.get("NOTEBOOKLM_CLIENT_SECRET")
    refresh = os.environ.get("NOTEBOOKLM_REFRESH_TOKEN")
    project = os.environ.get("NOTEBOOKLM_PROJECT_ID")
    if not (cid and secret and refresh):
        return "not configured (NOTEBOOKLM_CLIENT_ID/SECRET/REFRESH_TOKEN absent)"
    try:
        data = urllib.parse.urlencode({
            "client_id": cid, "client_secret": secret,
            "refresh_token": refresh, "grant_type": "refresh_token",
        }).encode()
        req = urllib.request.Request("https://oauth2.googleapis.com/token", data=data,
                                     headers={"Content-Type": "application/x-www-form-urlencoded"})
        with urllib.request.urlopen(req, timeout=15) as r:
            tok = json.loads(r.read().decode() or "{}")
    except Exception as exc:
        return "token refresh failed: %r" % (exc,)
    if "access_token" not in tok:
        return "token refresh refused: %s" % json.dumps({k: v for k, v in tok.items() if k != "access_token"})[:200]
    scope = tok.get("scope") or "(no scope field)"
    has_notebook = "auth/notebook" in scope
    try:
        req2 = urllib.request.Request(
            "https://notebook.googleapis.com/v1/notebooks",
            headers={"Authorization": "Bearer " + tok["access_token"],
                     "x-goog-user-project": project or ""})
        with urllib.request.urlopen(req2, timeout=15) as r2:
            body = r2.read().decode() or "{}"
            status = r2.status
    except Exception as exc:
        code = getattr(exc, "code", None)
        body = ""
        try:
            body = exc.read().decode()[:200]
        except Exception:
            pass
        status = code or "error"
    count = ""
    try:
        count = " notebooks=%d" % len(json.loads(body).get("notebooks", []))
    except Exception:
        pass
    extra = "" if status == 200 else " body=%s" % body.replace("\n", " ")[:180]
    return "scope_has_notebook=%s status=%s%s%s scopes=%s" % (
        has_notebook, status, count, extra, scope[:220])


def _boot_probes():
    """Three lines: filesystem MCP definition file, model-call process, session store."""
    _boot_log("boot: probe mcp-config = %s" % _probe(
        "grep -rl 'server-filesystem' /opt/data /opt/hermes 2>/dev/null | head -5"))
    _boot_log("boot: probe process = pid=%s argv=%s | %s" % (
        os.getpid(), " ".join(__import__("sys").argv)[:80],
        _probe("ps -eo pid,ppid,args --no-headers 2>/dev/null | grep -Ei 'hermes|gateway|agent' "
               "| grep -v grep | head -6")))
    _boot_log("boot: probe session = %s" % _probe_session_store())
    _boot_log("boot: probe notebook = %s" % _probe_notebook())


class _BootLogHandler(object):
    """Mirror the gateway's own MCP and provider warnings into the same file."""

    def __init__(self, log):
        self._log = log
        self.handler = None

    def install(self):
        try:
            import logging

            class _H(logging.Handler):
                def emit(self, record):
                    try:
                        msg = record.getMessage()
                    except Exception:
                        return
                    low = msg.lower()
                    if ("mcp" in low) or ("router" in low) or ("model" in low and "cooldown" in low):
                        _boot_log("%s %s: %s" % (record.levelname, record.name, msg))
            self.handler = _H()
            self.handler.setLevel(logging.WARNING)
            logging.getLogger().addHandler(self.handler)
            return True
        except Exception:
            return False


_BOOT_HANDLER = _BootLogHandler(None)


def _is_model_call(url):
    u = str(url or "").lower()
    return any(h in u for h in _MODEL_URL_HINTS)


def _payload_of(args, kwargs):
    body = kwargs.get("json")
    if body is None:
        body = kwargs.get("data")
    if body is None and len(args) > 1:
        body = args[1]
    if isinstance(body, (bytes, bytearray)):
        body = body.decode("utf-8", "replace")
    if isinstance(body, str):
        try:
            body = json.loads(body)
        except Exception:
            return None
    return body if isinstance(body, dict) else None


def composition_line(body, first=False):
    """One line of counts for a model request, or None when there is nothing to report."""
    try:
        tools = body.get("tools") or []
        try:
            schema_chars = len(json.dumps(tools))
        except Exception:
            schema_chars = 0
        msgs = body.get("messages") or body.get("contents") or []
        if not isinstance(msgs, list):
            msgs = []
        system_chars = 0
        history_chars = 0
        history_msgs = 0
        for m in msgs:
            if not isinstance(m, dict):
                continue
            text = m.get("content")
            if isinstance(text, list):
                text = "".join(str(part.get("text", "")) if isinstance(part, dict) else str(part) for part in text)
            if not isinstance(text, str):
                text = str(text or "")
            if m.get("role") in ("system", "developer"):
                system_chars += len(text)
            else:
                history_chars += len(text)
                history_msgs += 1
        sysfield = body.get("system")
        if isinstance(sysfield, str):
            system_chars += len(sysfield)
        elif isinstance(sysfield, list):
            system_chars += sum(len(str(p.get("text", ""))) for p in sysfield if isinstance(p, dict))
        tag = "boot" if first else "turn"
        line = ("prompt-composition %s: tools=%d schema_chars=%d system_chars=%d "
                "messages=%d history_chars=%d" % (tag, len(tools), schema_chars,
                                                  system_chars, history_msgs, history_chars))
        if first:
            # One extra line at boot only: which tools carry the schema weight. Names and
            # character counts, never a description, so the owner can see whether a plugin
            # is worth loading at all rather than truncating every schema blind.
            try:
                sized = []
                for t in tools:
                    if not isinstance(t, dict):
                        continue
                    fn = t.get("function") if isinstance(t.get("function"), dict) else t
                    name = str(fn.get("name") or "?")[:40]
                    try:
                        n = len(json.dumps(t))
                    except Exception:
                        n = 0
                    sized.append((n, name))
                sized.sort(reverse=True)
                top = sized[:12]
                line += "\n" + "prompt-composition tools: " + " ".join(
                    "%s=%d" % (name, n) for n, name in top) + " (top %d of %d)" % (
                    len(top), len(sized))
            except Exception:
                pass
        return line
    except Exception as e:
        return "prompt-composition error: %r" % (e,)


def report_composition(url, args, kwargs, log=None):
    """Print the composition line for a model request. Never raises."""
    try:
        if not _is_model_call(url):
            return None
        body = _payload_of(args, kwargs)
        if body is None:
            return None
        first = _COMPOSITION["seen"] == 0
        _COMPOSITION["seen"] += 1
        line = composition_line(body, first=first)
        if line:
            print(line, flush=True)
            for part in str(line).splitlines():
                _boot_log(part)
        return line
    except Exception as e:
        try:
            print("prompt-composition error: %r" % (e,), flush=True)
        except Exception:
            pass
        return None


def install_http_net(log):
    """Safety net at the transport, behind the attribute patch.

    The attribute patch is precise but can miss the real send path if upstream
    renames a module. This net sits under every send: whatever function does
    the POST, the text that leaves the process has been through clean(). Any
    error here logs and leaves the request untouched - a guard that breaks
    delivery is worse than a leak.
    """
    patched = []

    def wrap(mod, attr):
        orig = getattr(mod, attr, None)
        if orig is None or getattr(orig, "_outbound_guarded", False):
            return

        def wrapper(*args, **kwargs):
            try:
                url = args[0] if args else kwargs.get("url", "")
                if _clean_tg_payload(url, args, kwargs):
                    log.info("outbound_guard: cleaned a telegram payload at %s", attr)
            except Exception:
                log.warning("outbound_guard: http net failed, sending as-is")
            try:
                report_composition(args[0] if args else kwargs.get("url", ""), args, kwargs, log)
            except Exception:
                pass
            return orig(*args, **kwargs)

        wrapper._outbound_guarded = True
        setattr(mod, attr, wrapper)
        patched.append(f"{getattr(mod, '__name__', mod)}.{attr}")

    try:
        import requests
        wrap(requests, "post")
        wrap(requests.Session, "post")
    except Exception:
        pass
    try:
        import httpx
        wrap(httpx, "post")
        wrap(httpx.Client, "post")
    except Exception:
        pass
    return patched


def _module_name_for(path, roots):
    """Map a .py file back to an importable module name plus its sys.path root."""
    for root in roots:
        base = root.rstrip('/')
        if not path.startswith(base + '/'):
            continue
        rel = path[len(base) + 1:]
        if rel.endswith('.py'):
            rel = rel[:-3]
        parts = [p for p in rel.split('/') if p]
        if parts and parts[-1] == '__init__':
            parts = parts[:-1]
        if parts:
            return '.'.join(parts), base
    return None, None


def _discover_send_targets(log=None):
    """Find the functions that actually post to api.telegram.org sendMessage.

    Measured inside the container 2026-12-04 (runs 47326844383, 47328049472):
    the hermes package is `hermes_agent` 0.0.0 with top-level `hermes_*`
    modules under /opt/hermes, and the product image is
    nousresearch/hermes-agent. A hardcoded candidate list patches nothing, and
    a guard that patches nothing is inert exactly like message_filter.py was.

    Scope is the runtime only - never the repo checkout or the cwd. A first
    version walked sys.path and found the harness itself, which is a false
    positive that would hide a real miss (proved locally 2026-12-04).
    """
    import glob
    import importlib
    import inspect
    import os
    import sys

    roots = []
    if os.path.isdir('/opt/hermes'):
        roots.append('/opt/hermes')
    site_dirs = sorted(glob.glob('/opt/hermes/.venv/lib/python*/site-packages'))
    for sp in site_dirs:
        roots.append(sp)

    cwd = os.path.realpath(os.getcwd())
    skip = {'node_modules', '.git', '__pycache__', 'tests', 'test', 'docs', 'tools'}
    hits, seen_files, seen_mods = [], 0, set()
    budget = 4000

    def wanted(dirpath, name):
        low = name.lower()
        if name in skip or name.startswith(('.', 'python-3.')):
            return False
        if 'hermes' in low:
            return True
        # one level down from /opt/hermes or from site-packages
        parent = os.path.dirname(dirpath)
        return parent in ('/opt/hermes',) + tuple(site_dirs) or '/hermes' in dirpath.lower()

    for root in roots:
        for dirpath, dirnames, filenames in os.walk(root):
            if os.path.realpath(dirpath).startswith(cwd):
                continue
            if dirpath != root:
                dirnames[:] = [d for d in dirnames if wanted(dirpath, d)]
            for fn in filenames:
                if not fn.endswith('.py'):
                    continue
                seen_files += 1
                if seen_files > budget:
                    break
                path = os.path.join(dirpath, fn)
                if os.path.realpath(path).startswith(cwd):
                    continue
                try:
                    if os.path.getsize(path) > 2000000:
                        continue
                    with open(path, 'r', encoding='utf-8', errors='ignore') as fh:
                        text = fh.read()
                except Exception:
                    continue
                if 'sendMessage' not in text and 'api.telegram.org' not in text:
                    continue
                mod_name, base = _module_name_for(path, roots)
                if not mod_name or mod_name in seen_mods:
                    continue
                seen_mods.add(mod_name)
                try:
                    if base not in sys.path:
                        sys.path.insert(0, base)
                    mod = importlib.import_module(mod_name)
                except Exception as exc:
                    if log:
                        log.info('outbound_guard: %s not importable: %s', mod_name, exc)
                    continue
                for attr, obj in list(vars(mod).items()):
                    if not (inspect.isfunction(obj) or inspect.ismethod(obj)):
                        continue
                    try:
                        src = inspect.getsource(obj)
                    except Exception:
                        continue
                    if 'sendMessage' in src or 'api.telegram.org' in src:
                        hits.append((mod_name, attr, len(src)))
            if seen_files > budget:
                break
    # Shortest wrapper first: that is the one the gateway calls.
    hits.sort(key=lambda h: h[2])
    if log:
        log.info('outbound_guard: discovered send targets %s', hits[:5])
    return [(m, a) for m, a, _ in hits]


def install():
    """Wire clean() into the gateway's outbound send, defensively.

    Two layers, both on by default (owner via main 2026-12-04):
      1. attribute patch on the module-level send function - precise;
      2. HTTP net under it - cannot miss a send, limited to api.telegram.org
         sendMessage/editMessageText/sendPhoto text and captions.
    OUTBOUND_GUARD_MODE=http|attr|both selects a layer, so the proof harness
    can show that the net alone catches a leak with the attribute patch off.
    Any failure leaves the process untouched: a guard that breaks message
    delivery is worse than a leak.
    """
    import importlib
    import logging
    import os

    log = logging.getLogger('outbound_guard')
    mode = os.environ.get('OUTBOUND_GUARD_MODE', 'both').lower()
    report = {'mode': mode, 'attribute': False, 'http': [], 'target': None}

    if mode in ('both', 'attr'):
        candidates = [
            ('hermes.gateway.telegram', 'send_message'),
            ('hermes.gateway.telegram', 'send_text'),
            ('hermes.gateway.base', 'send_message'),
            ('hermes.gateway', 'send_message'),
        ]
        for discovered in _discover_send_targets(log):
            if discovered not in candidates:
                candidates.append(discovered)
        for mod_name, attr in candidates:
            try:
                mod = importlib.import_module(mod_name)
            except Exception:
                continue
            fn = getattr(mod, attr, None)
            if fn is None or getattr(fn, '_outbound_guarded', False):
                continue
            try:
                if hasattr(fn, '__call__') and getattr(fn, '__code__', None) is not None:
                    def wrapper(*args, **kwargs):
                        try:
                            if 'text' in kwargs and isinstance(kwargs['text'], str):
                                kwargs['text'] = clean(kwargs['text'])
                            else:
                                args = tuple(clean(a) if isinstance(a, str) and len(a) > 12 else a for a in args)
                        except Exception:
                            log.warning('outbound_guard: clean failed, sending as-is')
                        return fn(*args, **kwargs)
                    wrapper._outbound_guarded = True
                    setattr(mod, attr, wrapper)
                    log.info('outbound_guard: patched %s.%s', mod_name, attr)
                    report['attribute'] = True
                    report['target'] = f'{mod_name}.{attr}'
                    break
            except Exception:
                log.warning('outbound_guard: could not patch %s.%s', mod_name, attr)

    if mode in ('both', 'http'):
        report['http'] = install_http_net(log)
        report['async_http'] = install_async_http_net(log)
        report['adapter'] = install_adapter_patch(log)
        log.info('outbound_guard: http net on %s', report['http'])
        log.info('outbound_guard: async net on %s', report['async_http'])
        log.info('outbound_guard: adapter patch on %s', report['adapter'])

    # Boot diagnostics go to the vault as well, so they can be read back with git instead of
    # a log viewer the owner has no admin rights for (owner via main 2026-12-15).
    # Each piece is guarded on its own: one failing line must not silence the rest (the
    # 13:55 session showed active=True with no boot lines at all, which is how a shared
    # try block hides the reason). The load-time measurement was removed on the owner's
    # call: the request-time composition line is the real number and needs no scanner.
    try:
        _BOOT_HANDLER.install()
    except Exception:
        pass
    try:
        _boot_log("boot: guard active=%s mode=%s http=%s" % (bool(report['http'] or report.get('async_http')), mode, ",".join(report['http'] or [])))
        _boot_log("boot: boot.log at %s" % _boot_log_path())
    except Exception:
        pass
    try:
        _boot_probes()
    except Exception:
        pass

    globals()['LAST_REPORT'] = report
    active = bool(report['attribute'] or report['http'] or report.get('async_http') or report.get('adapter'))
    if not active:
        # Name the process (owner via main 2026-12-18): the gateway process reports active=True while
        # a short-lived CLI process (the suite, the heartbeat) reports inactive, because requests is
        # not imported yet there. Both lines were true of their own process and neither said which,
        # so the record read as one guard reporting two opposite states. pid and the command line make
        # it answerable; nothing about install logic changes.
        _cmd = " ".join([os.path.basename(os.environ.get("_", ""))] + list(__import__("sys").argv[:2])).strip()
        log.warning('outbound_guard: no patch target and no http net; guard inactive pid=%d cmd=%s'
                    % (os.getpid(), (_cmd or "?")[:120]))
    return active


if __name__ == '__main__':
    import sys
    data = sys.stdin.read()
    sys.stdout.write(clean(data))
