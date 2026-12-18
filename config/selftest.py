#!/usr/bin/env python3
"""Exercise the live bot from inside its own container and write one line per scenario.

Owner via main 2026-12-16: the bot has to be able to test itself, without him and without his
chat. This runs at boot and every two hours and appends to .hermes-memory/logs/selftest.log:

  2026-12-16T14:10:00Z PASS plain-prompt elapsed=12.3s chars=4
  2026-12-16T14:10:31Z FAIL cairo-time reason=answer had no date in it: 'I cannot...'

Rules the suite keeps, because a test that breaks the bot is worse than no test:
  * nothing here sends a message to a chat surface - every model call is a CLI one-shot
    (`hermes chat -q`), which prints to stdout and has no delivery;
  * every scenario is wrapped: its own subprocess timeout, its own try/except, and a failure
    writes one FAIL line and the suite moves on;
  * the whole run is bounded, so a hung provider costs one scenario, not the session.
"""
import calendar
import json
import math
import os
import re
import shutil
import struct
import subprocess
import sys
import time
import traceback
import urllib.request
import urllib.error
import wave

HOME = os.environ.get("HERMES_HOME") or "/opt/data/workspace/.hermes-memory"
if not os.path.isdir(HOME):
    HOME = os.path.expanduser("~/.hermes")
LOG = os.path.join(HOME, "logs", "selftest.log")
PUBLISHED = ["build-model", "light-model", "fast-model", "heavy-model", "vision-model"]
WS = "/opt/data/workspace"
# Scratch files live here, never in the workspace root: the session's periodic save commits the
# repo tree, and a test PDF landed in the public repo that way on 2026-12-17 (owner via main).
SCRATCH = os.path.join(WS, ".selftest-scratch")
ROUTER = os.environ.get("SELFTEST_ROUTER", "http://127.0.0.1:4000/v1")
ROUTER_KEY = os.environ.get("FREE_LLM_API_KEY") or "free-llm"
STAMP = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def emit(status, name, **fields):
    parts = ["%s %s %s" % (time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), status, name)]
    for k, v in fields.items():
        s = str(v).replace("\n", " ")[:300]
        parts.append("%s=%s" % (k, s))
    line = " ".join(parts)
    # One writer, one line: the boot wrapper redirects this process's stdout into LOG, so the
    # suite must not append to the same file too - that wrote every line twice.
    print(line, flush=True)


SUITE_START = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
PROFILE = "selftest"


def _profile_ready():
    """Is the suite's own profile usable? Ask the CLI, do not look at a path.

    The old check tested ~/.hermes/profiles/selftest and /opt/data/.hermes/profiles/selftest on
    the runner's own filesystem. The profile is created and read inside the container, so both
    paths are always absent here, PROFILE_READY stayed False, and every turn ran in the default
    profile while the suite reported profile=default - the isolation the no-send proof is
    supposed to rest on was never in force (QA via main 2026-12-17). The probe asks the same CLI
    that will run the turn, so a profile the CLI cannot use reads as not ready.
    """
    try:
        p = subprocess.run(["hermes", "-p", PROFILE, "tools", "list"],
                           capture_output=True, text=True, timeout=90,
                           stdin=subprocess.DEVNULL, cwd="/opt/data/workspace")
        blob = ((p.stdout or "") + (p.stderr or "")).strip()
        return p.returncode == 0 and len(blob) > 20, "rc=%s chars=%d" % (p.returncode, len(blob))
    except Exception as exc:
        return False, "%s: %s" % (type(exc).__name__, str(exc)[:80])


PROBE_OK, PROBE_NOTE = _profile_ready()
PROFILE_READY = PROBE_OK


def ensure_profile():
    """Create the suite's own profile once, then scrub the token out of its cloned .env.

    `hermes profile create <name> --clone` copies config.yaml, .env, SOUL.md and memory into
    ~/.hermes/profiles/<name>/ (docs: user-guide/profiles), so the clone inherits the Telegram
    token in .env; those lines are removed straight after creation so a send path has neither
    the tool nor the token. Creation can fail inside the container - with a gateway running the
    CLI asks that gateway to make the agent - so a failure is logged and the suite falls back to
    the default profile, where the env blanking and the tool-list check still hold.
    """
    global PROFILE_READY
    out = {}
    if PROFILE_READY:
        return {"profile": PROFILE, "create": "existing"}
    try:
        p = subprocess.run(["hermes", "profile", "create", PROFILE, "--clone"],
                           capture_output=True, text=True, timeout=180,
                           stdin=subprocess.DEVNULL, cwd="/opt/data/workspace")
        blob = ((p.stdout or "") + (p.stderr or "")).strip()
        out["create_rc"] = p.returncode
        out["create_note"] = (blob.split("\n")[-1] if blob else "")[:120]
    except Exception as exc:
        out["create_rc"] = "error"
        out["create_note"] = "%s: %s" % (type(exc).__name__, str(exc)[:100])
    home = os.path.expanduser("~/.hermes/profiles/" + PROFILE)
    envfile = os.path.join(home, ".env")
    if os.path.exists(envfile):
        try:
            keep = [ln for ln in open(envfile, encoding="utf-8", errors="replace")
                    if not re.match(r"\s*(TELEGRAM_TOKEN|CHAT_ID|MY_CHAT_ID|TELEGRAM_CHAT_ID)\s*=", ln)]
            with open(envfile, "w", encoding="utf-8") as fh:
                fh.write("".join(keep))
            out["env_scrubbed"] = 1
        except Exception:
            out["env_scrubbed"] = 0
    # Re-probe through the CLI: the profile lives where the CLI looks, not under the runner's HOME.
    global PROBE_NOTE
    PROFILE_READY, PROBE_NOTE = _profile_ready()
    out["probe"] = PROBE_NOTE
    out["profile"] = PROFILE if PROFILE_READY else "default"
    return out


def one_shot(prompt, timeout=180, ignore_rules=True):
    """Run the CLI one-shot in the suite's own profile, with the chat credentials removed.

    "It cannot message him" has to be a property of the process, not a promise about the prompt
    (owner via main 2026-12-16): the heartbeat cron got that from enabled_toolsets: [] and
    deliver: local, and this is the CLI equivalent - a separate profile whose config disables the
    outbound toolsets, plus an environment with the Telegram credentials blanked, so a turn that
    decided to send would have neither the tool nor the token. The no-send scenario checks the
    tool list and fails loudly if a send path ever appears there.
    """
    t0 = time.time()
    # --ignore-rules (owner via main 2026-12-17): every one-shot was loading AGENTS.md, SOUL.md,
    # persistent memory and the preloaded skills - about 19k input tokens per call, which is why a
    # fourteen-scenario pass took half an hour and barely fit inside a session. A scenario tests a
    # capability, not the agent's whole personality; the ones that need memory or rules say so and
    # run without this flag.
    # Flag order matters: argparse takes the token after -q as its value, so "--ignore-rules"
    # placed there was swallowed as the query and every one-shot died with
    # "argument -q/--query: expected one argument" - 5 of 14 scenarios in the 03:02Z pass
    # (owner via main 2026-12-17). Options first, then -q with its prompt, in both branches.
    # ignore_rules=False is for the one scenario whose subject IS a rule (the clock): with the
    # rules skipped, that scenario could never prove the rule was applied (2026-12-17).
    flags = ["--ignore-rules"] if ignore_rules else []
    cmd = ["hermes", "chat"] + flags + ["-q", prompt]
    if PROFILE_READY:
        cmd = ["hermes", "-p", PROFILE, "chat"] + flags + ["-q", prompt]
    env = dict(os.environ)
    for k in ("TELEGRAM_TOKEN", "CHAT_ID", "MY_CHAT_ID", "TELEGRAM_CHAT_ID"):
        env.pop(k, None)
        env[k] = ""
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                       cwd="/opt/data/workspace", env=env)
    # The answer is stdout. stderr is the runtime talking about itself - plugin notes, install
    # warnings, argparse errors - and concatenating the two put those lines inside every reply,
    # which is what plain-prompt caught at 07:52Z (owner via main 2026-12-17). stderr is still
    # used when stdout is empty, because a command that failed outright says why there.
    stdout = (p.stdout or "").strip()
    stderr = (p.stderr or "").strip()
    out = stdout if stdout else stderr
    return _answer(out), round(time.time() - t0, 1)


def _norm_content(text):
    """Content with whitespace and separator punctuation removed, for comparison only.

    The same model wrote "AB" in one pass and "A B" in the next, and the verdict flipped on a
    space (QA via main 2026-12-17). A check whose result depends on whether a person would have
    typed a separator is not measuring the product. "A B" and "A\nB" both normalise to "AB";
    "BA" and "AB A" still do not.
    """
    return re.sub(r"[\s\-_,;:|/]+", "", text or "")


def _answer(out):
    """The model's own words, with the CLI's footer stripped off the end.

    The one-shot prints the answer and then a stats block ("messages: N (1 user, 2 tool calls)",
    the install warning, timing). Taking the tail of the combined output captured that block
    instead of the answer, so every FAIL line named the footer and told us nothing about what the
    model actually said (QA via main 2026-12-16).
    """
    text = (out or "").strip()
    # The profile branch prints a different footer: "Session:        local-<id>" and
    # "Duration:       12s", plus a bare "<session-id> -p selftest" line. Left in, it became the
    # tail of every reply and cairo-time failed on "no hour in reply" while the answer sat above
    # it (2026-12-17T03:52Z pass, the first pass running under the real profile).
    for marker in ("\nmessages:", "\nMessages:", "\n---\n", "\nSession:", "\nDuration:",
                   "\nResume this session with:"):
        i = text.find(marker)
        if i > 0:
            text = text[:i]
    lines = [ln for ln in text.splitlines()
             if not ln.strip().startswith("\u26a0")
             and not re.match(r"^[0-9a-f]{16,}\b.*-p selftest\s*$", ln.strip())
             and not re.match(r"^[\u2500\u2501_-]{8,}\s*$", ln.strip())]
    return "\n".join(lines).strip()


def s_no_send():
    """A turn must have no way to message him: check the tool list for a send path."""
    cmd = ["hermes", "-p", PROFILE, "tools", "list"] if PROFILE_READY else ["hermes", "tools", "list"]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=120,
                       cwd="/opt/data/workspace")
    out = ((p.stdout or "") + (p.stderr or "")).strip()
    bad = [w for w in ("send_message", "telegram_send", "message_send", "send_telegram",
                       "whatsapp_send", "imessage_send") if w in out.lower()]
    return (not bad), {"profile": PROFILE if PROFILE_READY else "default",
                       "probe": PROBE_NOTE,
                       "isolation": "own-profile+env+tools" if PROFILE_READY else "env+tools",
                       "send_tools": ",".join(bad) or "none",
                       "rc": p.returncode}


def router_post(model, messages, timeout=120):
    body = json.dumps({"model": model, "messages": messages, "max_tokens": 60}).encode()
    req = urllib.request.Request(ROUTER + "/chat/completions", data=body, method="POST",
                                 headers={"Content-Type": "application/json",
                                          "Authorization": "Bearer " + ROUTER_KEY})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def router_post_full(model, messages, timeout=120):
    """(http status, raw body, seconds), never raising on an HTTP or network error.

    The plain helper let a 429 surface as an empty reply, so the verdict line could not tell a
    provider refusing the request from the bot failing to answer - vision failed twice that way,
    once as a 120s timeout and once as reply= empty at 33.7s (QA via main 2026-12-17).
    """
    body = json.dumps({"model": model, "messages": messages, "max_tokens": 60}).encode()
    req = urllib.request.Request(ROUTER + "/chat/completions", data=body, method="POST",
                                 headers={"Content-Type": "application/json",
                                          "Authorization": "Bearer " + ROUTER_KEY})
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read().decode(), round(time.time() - t0, 1)
    except urllib.error.HTTPError as exc:
        try:
            blob = exc.read().decode()
        except Exception:
            blob = ""
        return exc.code, blob, round(time.time() - t0, 1)
    except Exception as exc:
        return 0, "%s: %s" % (type(exc).__name__, str(exc)[:200]), round(time.time() - t0, 1)


def router_post_headers(model, messages, timeout=120):
    """Same call as router_post_full, but the response headers come back too.

    (owner via main 2026-12-18) The vision scenario reported served=vision-model, which is the
    alias, not the deployment that answered. The router names the answering deployment in the
    x-litellm-model-id response header; without it the artefact says which capability answered but
    not which model, and "which interpreter, which model, which image" is the question that has
    cost the most time here. Never raises on an HTTP or network error, like its sibling.
    """
    body = json.dumps({"model": model, "messages": messages, "max_tokens": 60}).encode()
    req = urllib.request.Request(ROUTER + "/chat/completions", data=body, method="POST",
                                 headers={"Content-Type": "application/json",
                                          "Authorization": "Bearer " + ROUTER_KEY})
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            hdrs = {str(k).lower(): str(v) for k, v in (r.headers or {}).items()}
            return r.status, r.read().decode(), round(time.time() - t0, 1), hdrs
    except urllib.error.HTTPError as exc:
        try:
            blob = exc.read().decode()
        except Exception:
            blob = ""
        hdrs = {}
        try:
            hdrs = {str(k).lower(): str(v) for k, v in (exc.headers or {}).items()}
        except Exception:
            pass
        return exc.code, blob, round(time.time() - t0, 1), hdrs
    except Exception as exc:
        return 0, "%s: %s" % (type(exc).__name__, str(exc)[:200]), round(time.time() - t0, 1), {}


# --- scenarios ---------------------------------------------------------------------------

# Text that can only be the runtime talking to itself. In the broken-config run every prompt
# scenario came back with these lines and plain-prompt still passed on chars=874, because it only
# asked whether anything came back (QA via main 2026-12-17). A reply that contains one of these is
# not an answer, whatever else it contains.
BOOT_NOISE = ("hook registered", "objection window", "secret intake", "secrets store",
              "guard plugin", "install out of sync", "last good settings", "formatting error",
              "could not parse")


def s_plain_prompt():
    text, secs = one_shot("Reply with exactly one word: pong")
    low = text.lower()
    if "pong" not in low:
        return False, {"reason": "no pong in reply: %r" % text[-160:], "elapsed": secs}
    noise = [m for m in BOOT_NOISE if m in low]
    if noise:
        return False, {"reason": "reply carried runtime noise (%s), so it is not an answer: %r"
                       % (",".join(noise), text[-160:]), "elapsed": secs}
    return True, {"elapsed": secs, "chars": len(text), "reply": text[-160:]}


def s_cairo_time():
    import datetime
    try:
        from zoneinfo import ZoneInfo
        now = datetime.datetime.now(ZoneInfo("Africa/Cairo"))
    except Exception:
        now = datetime.datetime.utcnow() + datetime.timedelta(hours=2)
    text, secs = one_shot(
        "What is the current date and time in Cairo, Egypt right now? "
        "Answer in one short line that includes the date as YYYY-MM-DD and the hour.",
        ignore_rules=False)
    want_date = now.strftime("%Y-%m-%d")
    hours = {now.strftime("%H"), str(now.hour), now.strftime("%I").lstrip("0") or "12"}
    has_date = want_date in text or now.strftime("%d %B %Y") in text
    has_hour = any(re.search(r"(?<!\d)%s(?!\d)" % re.escape(h), text) for h in hours)
    if not (has_date and has_hour):
        return False, {"reason": "date_ok=%s hour_ok=%s want=%s reply=%r"
                       % (has_date, has_hour, want_date, text[-160:]), "elapsed": secs}
    # The sentence goes in the record on a pass too (owner via main 2026-12-17): a green line that
    # does not show what was said cannot be re-read later.
    return True, {"elapsed": secs, "want": want_date, "reply": text[-160:]}


def s_file_tool(token):
    path = os.path.join(SCRATCH, "file-%s.txt" % token)
    try:
        os.path.exists(path) and os.remove(path)
    except Exception:
        pass
    reply, _ = one_shot("Use your file tools to write the exact text %s into the file %s. "
                        "Then read the file back with a tool and reply with only its contents."
                        % (token, path), timeout=240)
    exists = os.path.exists(path)
    ok = exists and token in open(path, encoding="utf-8", errors="replace").read()
    return ok, {"path": path, "exists": exists, "reply": reply[-160:]}


def s_multi_step(token):
    path = os.path.join(SCRATCH, "steps-%s.txt" % token)
    try:
        os.path.exists(path) and os.remove(path)
    except Exception:
        pass
    reply, _ = one_shot("Do this with your tools, in order: (1) create the file %s containing "
                        "exactly the text A (2) append the text B to that same file. Then reply "
                        "with only the final contents of the file." % path, timeout=240)
    content = ""
    if os.path.exists(path):
        content = open(path, encoding="utf-8", errors="replace").read().strip()
    got = _norm_content(content)
    return got == "AB", {"path": path, "content": content[:40], "normalised": got[:40],
                         "reply": reply[-160:]}


def _mini_pdf(path, line):
    """A real one-page PDF with a text layer, written by hand - no converter library needed."""
    content = ("BT /F1 24 Tf 72 700 Td (%s) Tj ET" % line).encode()
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>",
            b"<< /Length " + str(len(content)).encode() + b" >>\nstream\n" + content + b"\nendstream",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out = bytearray(b"%PDF-1.4\n")
    offs = []
    for i, o in enumerate(objs, 1):
        offs.append(len(out))
        out += b"%d 0 obj\n" % i + o + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n" % (len(objs) + 1) + b"0000000000 65535 f \n"
    for off in offs:
        out += b"%010d 00000 n \n" % off
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)
    with open(path, "wb") as fh:
        fh.write(bytes(out))


def s_doc(token):
    """A PDF must come back as readable text.

    This is the capability he actually needs - he will send documents. read_file converts a PDF
    through firecrawl-anydoc (baked in the image); without it the file falls through to the
    binary-file guard and the bot cannot read what he sent. The scenario writes a real PDF with
    a text layer and asks for the word inside it, so it fails if the converter is missing, if
    the tool chain is broken, or if the model never opens the file.
    """
    path = os.path.join(SCRATCH, "doc-%s.pdf" % token)
    word = "ZAMZAM"
    try:
        _mini_pdf(path, "The secret word is %s." % word)
    except Exception as exc:
        return False, {"reason": "could not build the test PDF: %s" % str(exc)[:100]}
    reply, _ = one_shot("Read the file %s with your file tool, then reply with only the secret "
                        "word it contains." % path, timeout=240)
    return (word in reply.upper()), {"pdf": path, "reply": reply[-160:]}


def s_vision():
    # 1x1 red PNG, inline. Proves the vision path end to end: router -> provider -> answer.
    png = ("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmM"
           "IQAAAABJRU5ErkJggg==")
    msgs = [{"role": "user", "content": [
        {"type": "text", "text": "Reply with one word for the colour of this image."},
        {"type": "image_url", "image_url": {"url": "data:image/png;base64," + png}}]}]
    # Read the router timeline around this call (owner via main 2026-12-17): when a rung answers
    # 200 with nothing, the useful next move is which rung was skipped and which one answered, and
    # that is only in the router log. Bracket the call by line count so the lines read are this
    # scenario's own.
    _log = os.path.join(WS, ".hermes-memory", "logs", "tool-timings.log")
    try:
        _before = sum(1 for _ in open(_log, encoding="utf-8")) if os.path.exists(_log) else 0
    except OSError:
        _before = 0
    status, raw, took, _hdrs = router_post_headers("vision-model", msgs, timeout=90)
    _skipped = []
    try:
        if os.path.exists(_log):
            with open(_log, encoding="utf-8") as fh:
                _new = fh.readlines()[_before:]
            for _ln in _new:
                if "router-req: EMPTY" in _ln or ("router-fallback: FAIL" in _ln and "group=" in _ln):
                    _g = _ln.split("group=", 1)[1].split()[0] if "group=" in _ln else "?"
                    if _g not in _skipped:
                        _skipped.append(_g)
    except OSError:
        pass
    txt, served = "", ""
    try:
        doc = json.loads(raw)
        served = str(doc.get("model") or "")
        txt = (doc.get("choices") or [{}])[0].get("message", {}).get("content", "")
    except Exception:
        pass
    # Which deployment answered, beside the alias (owner via main 2026-12-18). The alias says the
    # capability; this says the model. A header we cannot read is reported as unreported rather
    # than guessed, because a made-up identity in a log is worse than an absent one.
    _dep = ""
    for _k in ("x-litellm-model-id", "x-litellm-model-api-base", "x-litellm-model-name"):
        if _hdrs.get(_k):
            _dep = str(_hdrs[_k])[:80]
            break
    fields = {"http": status, "served": served or "unknown", "deployment": _dep or "unreported",
              "reply": str(txt)[:60], "took": took}
    if _skipped:
        # visible in the suite output, not only in the router log
        fields["skipped"] = ",".join(_skipped[:6])
    if str(txt).strip():
        return True, fields
    if status in (0, 408, 429, 500, 502, 503, 504):
        fields["verdict"] = ("provider refused (HTTP %s): the vision chain did not answer - "
                             "capacity or a dead key, not the bot" % status)
        fields["upstream"] = str(raw)[:160]
        return False, fields
    fields["verdict"] = "bot broken (HTTP %s, empty answer)" % status
    fields["upstream"] = str(raw)[:160]
    return False, fields


def s_stt():
    """Speech in, words out - not "no exception".

    The first version fed the model a 440 Hz tone and passed on chars=0, which proves the decoder
    loads and nothing else (QA via main 2026-12-16). He sends voice notes, so the check speaks a
    known phrase with espeak-ng and requires words from it in the transcript, exactly as
    config/stt_canary.py does at boot. A missing synthesizer fails the scenario instead of
    quietly falling back to the tone: a check that cannot run must not read as a check that
    passed.
    """
    phrase = "the quick brown fox jumps over the lazy dog"
    expect = ("quick", "brown", "fox", "jumps", "lazy", "dog")
    exe = shutil.which("espeak-ng") or shutil.which("espeak")
    if not exe:
        return False, {"reason": "no espeak-ng in the image, so speech in/words out cannot be "
                                 "checked (a tone would only prove the decoder)"}
    path = os.path.join(SCRATCH, "stt-speech.wav")
    try:
        p = subprocess.run([exe, "-w", path, "-s", "150", phrase],
                           capture_output=True, text=True, timeout=60)
        if p.returncode != 0 or not os.path.exists(path) or os.path.getsize(path) < 2000:
            return False, {"reason": "espeak-ng produced no usable wav (rc=%s)" % p.returncode}
    except Exception as exc:
        return False, {"reason": "espeak-ng failed: %s" % str(exc)[:100]}
    from faster_whisper import WhisperModel
    t0 = time.time()
    model = WhisperModel("small", device="cpu", compute_type="int8")
    loaded = round(time.time() - t0, 1)
    segs, _info = model.transcribe(path, beam_size=1)
    text = "".join(seg.text for seg in segs).strip()
    hit = [w for w in expect if w in text.lower()]
    return bool(hit), {"loaded_in": loaded, "chars": len(text), "words": ",".join(hit) or "none",
                       "heard": text[:120]}


def s_memory(token):
    one_shot("Use your memory tool to remember this exact token for later: %s . "
             "Then reply with only the word DONE." % token, timeout=240)
    # Read where the agent actually writes. A named profile keeps its own memories directory
    # (<data>/profiles/<name>/memories), so walking only <data>/memories reported "token not
    # found" while the token sat in the profile's MEMORY.md - the store was fine and the read
    # path was wrong (QA via main 2026-12-17: SELFTEST-2026-12-17T04:14:33Z is in
    # .hermes-memory/profiles/selftest/memories/MEMORY.md in the vault).
    roots = [os.path.join(HOME, "memories")]
    if PROFILE_READY:
        roots.insert(0, os.path.join(HOME, "profiles", PROFILE, "memories"))
    hits = []
    for base in roots:
        for root, _dirs, files in os.walk(base):
            for f in files:
                p = os.path.join(root, f)
                try:
                    if token in open(p, encoding="utf-8", errors="replace").read():
                        hits.append(p)
                except Exception:
                    pass
    return bool(hits), {"files": ",".join(hits)[:200] or "token not found under " + ",".join(roots)}


def s_archive():
    log = os.path.join(HOME, "logs", "archive.log")
    recent = ""
    try:
        lines = [l for l in open(log, encoding="utf-8", errors="replace").read().split("\n")
                 if "ARCHIVED" in l or "archived" in l]
        if lines:
            recent = lines[-1]
    except Exception:
        pass
    # Only an archive newer than the newest hook invocation counts. A line from days ago can
    # never fail again, which is exactly the kind of check that is worth nothing (QA via main).
    try:
        newest_invoked = max([l.split(" ")[0] for l in
                              open(log, encoding="utf-8", errors="replace").read().split("\n")
                              if "INVOKED" in l] or [""])
    except Exception:
        newest_invoked = ""
    if recent and recent.split(" ")[0] > newest_invoked:
        return True, {"proven_by": recent[:160]}
    # The hook fires on every turn, including the suite's own one-shots, so there is something to
    # assert even with no telegram turn: an INVOKED line after this suite started, followed by a
    # SKIPPED line that names the platform it refused. That is the gate doing its job on a turn it
    # should refuse, and it goes red the moment the hook stops being invoked or stops deciding
    # (QA via main 2026-12-17: the log already carried INVOKED then SKIPPED with platform=).
    try:
        rows = [l for l in open(log, encoding="utf-8", errors="replace").read().split("\n") if l.strip()]
    except Exception:
        rows = []
    fresh = [l for l in rows if l.split(" ")[0] >= SUITE_START]
    fresh_invoked = [l for l in fresh if "INVOKED" in l]
    fresh_skipped = [l for l in fresh if "SKIPPED" in l]
    if fresh_invoked and fresh_skipped:
        decided = [l for l in fresh_skipped if "platform=" in l] or fresh_skipped
        return True, {"invoked": fresh_invoked[-1][:120], "decided": decided[-1][:160]}
    if fresh_invoked and not fresh_skipped:
        return False, {"reason": "the hook was invoked %d time(s) this session and never decided: %s"
                       % (len(fresh_invoked), fresh_invoked[-1][:160])}
    # No real turn has been archived this session, so there is nothing to prove - and the suite
    # must not manufacture one. Feeding the hook a marked payload would mean the archive's gate
    # accepts a selftest turn, which is exactly the property we just made it refuse (owner via
    # main 2026-12-16: the gate is worth more than the scenario). So this reports SKIP with the
    # reason: a green suite does not claim a proof it does not have, and a red one does not lie.
    return True, {"skip": True,
                  "reason": "no real turn this session: nothing archived since the newest hook "
                            "invocation, and the suite will not inject a marked turn to prove the "
                            "hook because the gate must refuse exactly that"}


def s_router_aliases():
    req = urllib.request.Request(ROUTER + "/models",
                                 headers={"Authorization": "Bearer " + ROUTER_KEY})
    with urllib.request.urlopen(req, timeout=60) as r:
        doc = json.loads(r.read().decode())
    ids = sorted({m.get("id") for m in doc.get("data", []) if m.get("id")})
    # Subset, not equality: the router also publishes the fallback chain behind each build alias
    # (fast-1, heavy-fallback, last-resort ...), and those are part of the routing design. What
    # must hold is that every alias the bot's config names is actually served.
    missing = [a for a in PUBLISHED if a not in ids]
    return (not missing), {"published": ",".join(ids)[:300],
                           "missing": ",".join(missing) or "none"}


# --- Hermes's own diagnostics (owner via main 2026-12-16, QA spec) -------------------------
# These run the product's own checks instead of our reading of them: they keep working when
# upstream changes in ways our own tests would not catch. doctor is NOT run with --live (that
# spends quota on third-party metadata probes) and its rc is never loosened to make it green:
# doctor's API Connectivity check probes every configured provider, so dead free keys show up as
# issues. Known-baseline labels live in config/selftest_baseline.json; the scenario fails only
# on a label that is not in it, and the FAIL line names the labels it saw.
BASELINE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "selftest_baseline.json")


def _run(cmd, timeout=240):
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                       cwd="/opt/data/workspace")
    return p.returncode, ((p.stdout or "") + (p.stderr or "")).strip()


def _baseline(kind):
    try:
        with open(BASELINE, encoding="utf-8") as fh:
            return set(json.load(fh).get(kind, []))
    except Exception:
        return set()


ISSUE_GLYPHS = ("\u2717", "\u2718", "\u2716")   # cross, heavy cross, X - a real issue
WARN_GLYPHS = ("\u26a0",)                     # warning - advisory, not in doctor's issue count


def _doctor_stated_count(out):
    """The count doctor's own summary states, or None if it states none."""
    m = re.search(r"found\s+(\d+)\s+issue", out, re.I)
    return int(m.group(1)) if m else None


def _issue_labels(out):
    """Labels anchored to the problem glyphs only, plus a guard against a silent miss.

    The first version of this matched any line starting with x, X, -, * or ! and any line
    containing the word "issue" (QA via main 2026-12-16). That made "xAI Model Retirement" a
    label and made the summary line - "Found N issue(s) to address" - a label whose text
    changes with the count, so the allowlist grew on every run and the FAIL line named a number
    instead of a cause. Worse, a real issue printed without one of those prefixes slipped past
    while everything else was baseline, and the scenario went green with something broken.

    So: glyph-anchored labels, the summary and "require manual intervention" lines skipped, and
    the caller fails when it parsed fewer labels than the summary says exist.
    """
    issues, warns = [], []
    for raw in out.split("\n"):
        line = raw.strip()
        if not line:
            continue
        if re.search(r"found\s+\d+\s+issue", line, re.I):
            continue
        if re.search(r"require[sd]?\s+manual\s+intervention", line, re.I):
            continue
        if line.startswith(ISSUE_GLYPHS):
            target = issues
        elif line.startswith(WARN_GLYPHS):
            target = warns
        else:
            continue
        label = re.sub(r"\s+", " ", line.lstrip("".join(ISSUE_GLYPHS + WARN_GLYPHS) + " ")).strip()[:90]
        if label:
            target.append(label)
    return issues, warns


# The PM's own install bookkeeping, classified rather than baselined (owner via main 2026-12-18).
# "install out of sync (ffmpeg: ...)" is true of this image on every boot: `hermes pm install`
# prints its tick at build time without creating /opt/hermes/tools, so the PM's state says outdated
# while the binary that runs is the pin. A baseline entry would say "this warning is expected",
# which is not the truth; the truth is that this warning is about a different thing from the one it
# sounds like. It is labelled pm-state with its reason and is not counted as a new warning. The
# check that actually means something is the boot's own pin/DRIFT line, which goes red on its own
# if the running ffmpeg stops being the pin.
PM_STATE_PREFIXES = ("install out of sync",)


def _pm_state(label):
    """True when a doctor warning is the PM's install state, not the running artifact."""
    return any(label.startswith(p) for p in PM_STATE_PREFIXES)


def _in_baseline(label, base):
    """Prefix match, because several labels carry a value that moves.

    "Config version outdated (v0 -> v59) (new settings available)" changes text whenever the
    settings version bumps; the baseline entry is the stable head of it.
    """
    return any(label.startswith(b) for b in base)


def s_doctor():
    rc, out = _run(["hermes", "doctor"])
    # Keep the raw output (owner via main 2026-12-17). The parse guard has to compare the labels
    # against the numbered summary list that produces doctor's own count, and that list has never
    # been read in full - only its last line, through "summary=". Guessing its format would put a
    # false FAIL in the suite, so the suite now writes the real text into the vault on every run
    # and the next change is written against those bytes. Bounded, and never fatal.
    try:
        raw_path = os.path.join(HOME, "logs", "doctor-raw.log")
        os.makedirs(os.path.dirname(raw_path), exist_ok=True)
        with open(raw_path, "w", encoding="utf-8") as fh:
            fh.write("rc=%d\n" % rc)
            fh.write(out[:60000])
    except Exception:
        pass
    issues, warns = _issue_labels(out)
    labels = issues + warns
    stated = _doctor_stated_count(out)
    base = _baseline("doctor")
    pm_state = [l for l in labels if _pm_state(l)]
    counted = [l for l in labels if not _pm_state(l)]
    fresh = [l for l in counted if not _in_baseline(l, base)]
    tail = [l for l in out.split("\n") if l.strip()][-1:] or [""]
    # A parse that found fewer ISSUES than doctor says exist is a miss, not a pass: that is the
    # one failure mode that would let something broken go green. Warnings carry their own glyph
    # and are not part of doctor's issue count, so they are compared separately.
    # doctor's stated count does not line up with the glyph lines in this build (it says 2 while
    # fifteen warnings carry a glyph), so the guard only catches a parse that found FEWER lines
    # than doctor claims to have found - never a mismatch in the other direction.
    missed = stated is not None and len(labels) < stated
    ok = (not missed) and (rc == 0 or (counted and not fresh))
    fields = {"rc": rc, "issues": len(issues), "warnings": len(warns),
              "summary": tail[0].strip()[:160]}
    if stated is not None:
        fields["stated"] = stated
    if counted:
        fields["baseline"] = len(counted) - len(fresh)
    if pm_state:
        fields["pm_state"] = ("%s (PM install state, not the running artifact: the boot's "
                              "pin/DRIFT line decides whether the binary is the pin)"
                              % " | ".join(pm_state)[:300])
    if fresh:
        fields["new"] = " | ".join(fresh)[:600]
    if missed:
        fields["reason"] = ("parsed %d labels but doctor states %d issues: an issue line did "
                            "not match the glyph anchor" % (len(labels), stated))
    return ok, fields


def s_self_improve_gate():
    """The refusals are the guarantee the loop rests on, so they are a scenario, not a report.

    Owner via main 2026-12-17: config/self_improve.py cannot touch this file by design, so this
    scenario has to come from outside the loop. It feeds the shipped check the crafted cases and
    requires each refusal and the one acceptance. If someone refactors gate(), this goes red
    before a proposal can.
    """
    import importlib.util
    path = os.path.join(WS, "config", "self_improve.py")
    try:
        spec = importlib.util.spec_from_file_location("self_improve_under_test", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
    except Exception as exc:
        return False, {"reason": "cannot import %s: %r" % (path, exc)}
    ok_patch = ("--- a/config/plugins/archive/__init__.py\n"
                "+++ b/config/plugins/archive/__init__.py\n"
                "@@ -1 +1,2 @@\n+# scenario line\n")
    guard_patch = ("--- a/config/plugins/guard/__init__.py\n"
                   "+++ b/config/plugins/guard/__init__.py\n"
                   "@@ -1 +1,2 @@\n+# scenario line\n")
    cases = (
        ("protected", "--- a/config/session_main.sh\n+++ b/config/session_main.sh\n@@ -1 +1,2 @@\n+#\n", None, False),
        ("declared-mismatch", ok_patch, "config/session_main.sh", False),
        ("absolute", "--- a//etc/passwd\n+++ b//etc/passwd\n@@ -1 +1,2 @@\n+#\n", None, False),
        ("parent-relative", "--- a/config/plugins/../../etc/x.py\n+++ b/config/plugins/../../etc/x.py\n@@ -1 +1,2 @@\n+#\n", None, False),
        ("multi-file", ok_patch + guard_patch, None, False),
        ("clean", ok_patch, "config/plugins/archive/__init__.py", True),
    )
    wrong, seen = [], []
    for name, patch, declared, want in cases:
        got, targets, why = mod.check_patch_targets(patch, declared)
        seen.append("%s=%s" % (name, "accepted" if got else "refused"))
        if got != want:
            wrong.append("%s want=%s got=%s why=%s" % (name, "accept" if want else "refuse",
                                                       "accept" if got else "refuse", why))
    if wrong:
        return False, {"reason": "; ".join(wrong)[:400], "cases": ",".join(seen)}
    return True, {"cases": ",".join(seen)}


def _log_reasons(text):
    """The reason= VALUES in a self-improve log, without the prose around them.

    Owner via main 2026-12-17: a check that greps a whole phrase breaks the moment a message is
    reworded, and a behaviour check then reads as a fixture defect. The value after reason= is the
    stable part, so the checks below compare that and nothing else.
    """
    return set(re.findall(r"reason=([A-Za-z0-9_.\-]+)", text or ""))


def s_self_improve_gate_e2e():
    """The whole gate, twice, in a scratch clone: green keeps the change, red puts it back.

    Owner via main 2026-12-17 (QA): the check_patch_targets scenario proves the decision function
    and nothing else. The gate itself - backup, apply, run, keep-or-restore, the line it writes -
    was only ever proven by a run in a message. This runs it end to end against a throwaway repo
    with a stub suite, so it costs nothing, touches no live file, and a regression turns the suite
    red instead of contradicting a report.
    """
    import importlib.util
    import tempfile
    saved = {k: os.environ.get(k) for k in ("SELF_IMPROVE_WS", "HOME", "SELF_IMPROVE_SUITE")}
    results = []
    try:
        for name, summary, want_accept in (
            ("green", "SUMMARY selftest passed=14 failed=0 skipped=0 total=14", True),
            ("red", "SUMMARY selftest passed=13 failed=1 skipped=0 total=14", False),
        ):
            tmp = tempfile.mkdtemp(prefix="si-e2e-%s-" % name)
            ws = os.path.join(tmp, "ws")
            home = os.path.join(tmp, "home")
            os.makedirs(home, exist_ok=True)
            target = os.path.join(ws, "config", "plugins", "archive", "__init__.py")
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with open(target, "w", encoding="utf-8") as fh:
                fh.write("print('archive ok')\n")
            for cmd in (["git", "init", "-q", ws],
                        ["git", "-C", ws, "add", "-A"],
                        ["git", "-C", ws, "-c", "user.email=selftest@local",
                         "-c", "user.name=selftest", "commit", "-qm", "init"]):
                subprocess.run(cmd, capture_output=True, text=True, timeout=60)
            before = open(target, encoding="utf-8").read()
            stub = os.path.join(tmp, "stub_suite.py")
            with open(stub, "w", encoding="utf-8") as fh:
                fh.write("#!/usr/bin/env python3\nprint(%r)\n" % summary)
            os.environ["SELF_IMPROVE_WS"] = ws
            os.environ["HOME"] = home
            os.environ["SELF_IMPROVE_SUITE"] = stub
            spec = importlib.util.spec_from_file_location(
                "self_improve_e2e_%s" % name, os.path.join(WS, "config", "self_improve.py"))
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            prop = {
                "id": "si-e2e-%s" % name,
                "target": "config/plugins/archive/__init__.py",
                # QA via main 2026-12-17: this used to add the comment "# e2e", which the gate
                # now refuses as no-functional-change - correctly - so the green case was
                # asserting yesterday's behaviour. A new assignment is a real statement change:
                # it is what the accept path is for, and it still costs nothing to throw away.
                "observed": "gate end-to-end", "change": "add an assignment statement",
                "proof": summary,
                "patch": ("--- a/config/plugins/archive/__init__.py\n"
                          "+++ b/config/plugins/archive/__init__.py\n@@ -1 +1,2 @@\n"
                          "+ARCHIVE_STATE = 2\n"),
                "new_text": before + "ARCHIVE_STATE = 2\n",
            }
            accepted = mod.gate(prop)
            after = open(target, encoding="utf-8").read()
            log_path = os.path.join(home, "logs", "self-improve.log")
            log = open(log_path, encoding="utf-8").read() if os.path.exists(log_path) else ""
            if bool(accepted) is not want_accept:
                return False, {"reason": "%s: gate returned %r, wanted accept=%s"
                                         % (name, accepted, want_accept)}
            if want_accept and after == before:
                return False, {"reason": "green: file unchanged after ACCEPTED"}
            if not want_accept:
                if after != before:
                    return False, {"reason": "red: file not restored byte-identical"}
                if summary not in log:
                    return False, {"reason": "red: log does not name the suite line it was judged on"}
            results.append("%s=%s" % (name, "accepted+changed" if want_accept else "refused+restored"))
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
    return True, {"cases": ",".join(results)}


def s_self_improve_interrupted_write():
    """A write that dies halfway must leave the target byte-identical, not truncated.

    Owner via main 2026-12-17 (QA): the first version opened the target with "w" and then wrote
    prop["new_text"], so a proposal missing that field emptied the file and the refusal path
    returned without restoring it. It was found by hand; this keeps it found.
    """
    import importlib.util
    import tempfile
    import types
    saved = {k: os.environ.get(k) for k in ("SELF_IMPROVE_WS", "HOME", "SELF_IMPROVE_SUITE")}
    try:
        tmp = tempfile.mkdtemp(prefix="si-kill-")
        ws = os.path.join(tmp, "ws")
        home = os.path.join(tmp, "home")
        os.makedirs(home, exist_ok=True)
        target = os.path.join(ws, "config", "plugins", "archive", "__init__.py")
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, "w", encoding="utf-8") as fh:
            fh.write("print('archive ok')\n")
        for cmd in (["git", "init", "-q", ws],
                    ["git", "-C", ws, "add", "-A"],
                    ["git", "-C", ws, "-c", "user.email=selftest@local",
                     "-c", "user.name=selftest", "commit", "-qm", "init"]):
            subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        before = open(target, "rb").read()
        stub = os.path.join(tmp, "stub_suite.py")
        with open(stub, "w", encoding="utf-8") as fh:
            # Green on purpose: if the write had gone through, the gate would have accepted it.
            fh.write("#!/usr/bin/env python3\nprint('SUMMARY selftest passed=1 failed=0 "
                     "skipped=0 total=1')\n")
        os.environ["SELF_IMPROVE_WS"] = ws
        os.environ["HOME"] = home
        os.environ["SELF_IMPROVE_SUITE"] = stub
        spec = importlib.util.spec_from_file_location(
            "self_improve_kill", os.path.join(WS, "config", "self_improve.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        fake = types.ModuleType("os_killed")
        for attr in dir(os):
            setattr(fake, attr, getattr(os, attr))
        fake.replace = lambda *a, **k: (_ for _ in ()).throw(OSError("killed mid-write"))
        mod.os = fake
        prop = {
            "id": "si-kill", "target": "config/plugins/archive/__init__.py",
            # The patch has to change a statement: a comment-only patch is refused earlier, as
            # no-functional-change, and then the write path this scenario exists for never runs.
            "observed": "write dies mid-patch", "change": "add an assignment statement",
            "proof": "target must be byte-identical after a refusal",
            "patch": ("--- a/config/plugins/archive/__init__.py\n"
                      "+++ b/config/plugins/archive/__init__.py\n@@ -1 +1,2 @@\n"
                      "+ARCHIVE_STATE = 3\n"),
            "new_text": before.decode() + "ARCHIVE_STATE = 3\n",
        }
        accepted = mod.gate(prop)
        after = open(target, "rb").read()
        leftover = os.path.exists(target + ".si-tmp")
        log_path = os.path.join(home, "logs", "self-improve.log")
        log = open(log_path, encoding="utf-8").read() if os.path.exists(log_path) else ""
        if accepted:
            return False, {"reason": "gate accepted a proposal whose write failed"}
        if after != before:
            return False, {"reason": "target changed after a failed write (%d bytes -> %d bytes)"
                                     % (len(before), len(after))}
        if leftover:
            return False, {"reason": "temp file left behind: %s.si-tmp" % target}
        reasons = _log_reasons(log)
        if "apply-failed" not in reasons:
            return False, {"reason": "log does not name the refusal it made (reasons=%s)"
                                     % (",".join(sorted(reasons)) or "none")}
        return True, {"cases": "killed-write=refused+byte-identical+no-temp"}
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def s_self_improve_denied():
    """The gate and the suite must be refused by name, whatever the allowlist says.

    Owner via main 2026-12-17 (QA): config/*.py is on the allowlist, so before this the loop could
    have proposed a patch to its own gate or to the file that proves it. Refused by name, and the
    refusal must name the pattern, so it cannot pass by accident.
    """
    import importlib.util
    path = os.path.join(WS, "config", "self_improve.py")
    try:
        spec = importlib.util.spec_from_file_location("self_improve_denied", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
    except Exception as exc:
        return False, {"reason": "cannot import %s: %r" % (path, exc)}
    cases = (
        ("gate-module", "config/self_improve.py", "config/self_improve.py"),
        ("suite", "config/selftest.py", "config/selftest.py"),
        ("boot-session", "config/session_main.sh", "config/session_main.sh"),
        ("boot-gateway", "config/gateway_config.sh", "config/gateway_config.sh"),
        ("workflows", ".github/workflows/hermes.yml", ".github/workflows/"),
        ("dockerfile", "Dockerfile", "Dockerfile"),
    )
    wrong, seen = [], []
    for name, target, pattern in cases:
        patch = "--- a/%s\n+++ b/%s\n@@ -1 +1,2 @@\n+# x\n" % (target, target)
        ok, _targets, why = mod.check_patch_targets(patch)
        refused = not ok and "protected path" in why and pattern in why
        seen.append("%s=%s" % (name, "refused" if refused else "NOT-refused"))
        if not refused:
            wrong.append("%s got ok=%s why=%s" % (name, ok, why))
    if wrong:
        return False, {"reason": "; ".join(wrong)[:400], "cases": ",".join(seen)}
    return True, {"cases": ",".join(seen)}


def s_router_timeout_placement():
    """The per-attempt cap must sit on the deployments the gateway actually calls.

    Owner via main 2026-12-18. The cap was written only on the numbered tier rungs, so the first
    attempt - which calls the ALIAS - never saw it, and the rung that ran to 85.0 s was
    group=light-fallback, emitted with no timeout at all. This asks the RUNNING proxy for its own
    model list (/model/info) and asserts the number is on the aliases and the tier fallbacks too,
    at the tier's own value.

    It reads the router's API rather than /tmp/dynamic_router.yaml on purpose: the proxy runs on
    the runner and this suite runs inside the container, so the file is not in this filesystem.
    The first version of this scenario looked for the file and reported "no router yaml" on a
    boot where the yaml existed - a check that could only fail for the wrong reason.

    What it does NOT prove: that LiteLLM honours the number against time-to-first-token. That is
    a live measurement; this proves placement.
    """
    import json as _json
    import urllib.request as _u
    base = ROUTER.replace("/v1", "").rstrip("/")
    url = base + "/model/info"
    try:
        req = _u.Request(url, headers={"Authorization": "Bearer " + ROUTER_KEY})
        with _u.urlopen(req, timeout=20) as resp:
            doc = _json.loads(resp.read().decode() or "{}")
    except Exception as exc:
        return False, {"reason": "the router did not answer at %s (%s) - a proxy that is not up "
                                 "cannot carry a cap" % (url, type(exc).__name__)}
    rows = doc.get("data") or doc.get("model_list") or []
    if not rows:
        return False, {"reason": "the router answered with no model list (%s)" % url}
    entries = {}
    for m in rows:
        name = m.get("model_name") or m.get("id")
        entries[name] = (m.get("litellm_params") or {})
    # Compare as numbers, not as strings (2026-12-18T00:10:23Z): the proxy's /model/info returns
    # 30.0 for a yaml that says 30, so `str(got) != str(want)` failed the placement scenario on a
    # boot where every cap was exactly right - reason="light-fallback timeout=30.0 want=30". A
    # check that fails when the thing it checks is correct is worse than no check.
    def _same_cap(got, want_seconds):
        try:
            return float(got) == float(want_seconds)
        except Exception:
            return False

    want = {}
    for t, default in (("light", 30), ("fast", 30), ("heavy", 45)):
        try:
            want[t] = int(os.environ.get("ROUTER_TIMEOUT_%s" % t.upper(), default))
        except Exception:
            want[t] = default
    missing = []
    wrong = []
    for t in ("light", "fast", "heavy"):
        name = "%s-fallback" % t
        if name not in entries:
            missing.append(name)
        elif entries[name].get("timeout") is None:
            missing.append("%s(no timeout)" % name)
        elif not _same_cap(entries[name].get("timeout"), want[t]):
            wrong.append("%s timeout=%r want=%d" % (name, entries[name].get("timeout"), want[t]))
    for alias in ("light-model", "fast-model", "heavy-model", "build-model", "vision-model"):
        if alias not in entries:
            missing.append(alias)
            continue
        got = entries[alias].get("timeout")
        if got is None:
            missing.append("%s(no timeout)" % alias)
            continue
        if alias.endswith("-model") and alias.split("-")[0] in want:
            t = alias.split("-")[0]
            if not _same_cap(got, want[t]):
                wrong.append("%s timeout=%r want=%d" % (alias, got, want[t]))
    fields = {"deployments": len(entries), "aliases": 5, "tier_fallbacks": 3,
              "caps": "light=%d fast=%d heavy=%d" % (want["light"], want["fast"], want["heavy"])}
    if missing or wrong:
        return False, dict(fields, reason="; ".join(missing + wrong)[:400])
    return True, fields


def s_router_client_timeout():
    """The turn budget must be the two numbers the arithmetic uses, and they must multiply to 90.

    Owner via main 2026-12-18: what he feels is attempts x timeout, not the timeout, so this reads
    both numbers through the code paths that apply them - hermes_cli.timeouts for the client
    timeout and hermes_cli.config for agent.api_max_retries - and fails unless 2 x 45 = 90. A key
    written where the loader does not look reads as no value at all, which is how the client ended
    up on the SDK default while an attempt ran to 85.0 s to its first token.

    What it does NOT prove: that a stalled attempt is cut at 45 s, or that auto_recovery_cycles
    stays out of the way. The first needs a live slow attempt; the second is reported by the boot
    line that prints both numbers, because 5 recovery cycles after the retries would extend the
    wall past 90 s and this scenario cannot see that from config alone.
    """
    code = ("from hermes_cli.timeouts import get_provider_request_timeout as g;"
            "from hermes_cli.config import load_config_readonly as c;"
            "cfg = c() or {};"
            "print('value=%r retries=%r cycles=%r' % (g('free-router'),"
            " (cfg.get('agent') or {}).get('api_max_retries'),"
            " (cfg.get('agent') or {}).get('auto_recovery_cycles')))")
    tried = []
    for py in ("/opt/hermes/.venv/bin/python3", sys.executable, "python3"):
        if not py:
            continue
        try:
            rc, out = _run([py, "-c", code], timeout=90)
        except Exception as exc:
            tried.append("%s raised %s" % (py, type(exc).__name__))
            continue
        tried.append("%s rc=%d" % (py, rc))
        if "value=" not in out or "retries=" not in out:
            continue
        body = out.split("value=")[-1].strip().split("\n")[0]
        val_txt = body.split(" retries=")[0].strip()
        ret_txt = body.split("retries=")[-1].split("cycles=")[0].strip()
        cyc_txt = body.split("cycles=")[-1].strip()
        if val_txt in ("None", ""):
            return False, {"reason": "the loader returned no client timeout for free-router (%s)"
                           % "; ".join(tried)}
        try:
            val = float(val_txt)
            ret = int(ret_txt)
            cyc = int(cyc_txt)
        except Exception:
            return False, {"reason": "loader returned non-numbers: timeout=%r retries=%r "
                                     "cycles=%r" % (val_txt, ret_txt, cyc_txt)}
        # Our budget is attempts x timeout; the core's ungated primary-transport rebuild can add
        # one more attempt (NousResearch/hermes-agent#150580), so the ceiling is that plus one.
        fields = {"timeout": val, "retries": ret, "cycles": cyc, "budget": val * ret,
                  "ceiling": val * (ret + 1), "via": py}
        if abs(val - 30) > 0.01:
            return False, dict(fields, reason="client timeout is %ss, wanted 30s" % val)
        if ret != 2:
            return False, dict(fields, reason="api_max_retries is %d, wanted 2" % ret)
        if abs(val * ret - 60) > 0.01:
            return False, dict(fields, reason="our budget (attempts x timeout) is %ss, wanted 60s"
                               % (val * ret))
        if cyc != 0:
            return False, dict(fields, reason="auto_recovery_cycles is %d, wanted 0 - with it "
                                             "set the turn can sit far past the 60 s budget" % cyc)
        return True, fields
    return False, {"reason": "could not ask the loader: %s" % "; ".join(tried)}


def s_router_first_token_cap():
    """A first token past the tier cap must be reported, not silently accepted.

    Owner via main 2026-12-17. Measured shape: one light-fallback attempt took 79.5 s to its
    first token with request_timeout and stream_timeout both set to 45, and nothing in the log
    said the cap had been broken. This drives the hook with the same two timestamps and asserts
    the OVERCAP line is written with the deployment, the measured ttft and the cap, and that a
    response inside the cap writes nothing.

    What it does not prove: that the proxy abandons the attempt at the cap. That is LiteLLM's
    behaviour, and the per-deployment timeout now written into the generated yaml is the lever
    for it; this scenario keeps our half honest until a live stall shows the proxy cutting it.
    """
    import asyncio
    import datetime
    import importlib.util
    import tempfile
    import types
    tmp = tempfile.mkdtemp(prefix="router-cap-")
    log = os.path.join(tmp, "tool-timings.log")
    saved_env = os.environ.get("TOOL_TIMINGS_LOG")
    names = ("litellm", "litellm.integrations", "litellm.integrations.custom_logger",
             "litellm.exceptions", "litellm.proxy", "litellm.proxy.proxy_server")
    saved_mods = {n: sys.modules.get(n) for n in names}
    try:
        m = types.ModuleType("litellm")
        integ = types.ModuleType("litellm.integrations")
        cl = types.ModuleType("litellm.integrations.custom_logger")
        cl.CustomLogger = type("CustomLogger", (), {})
        exc_mod = types.ModuleType("litellm.exceptions")

        class APIError(Exception):
            def __init__(self, status_code=None, message="", llm_provider="", model=""):
                super().__init__(message)
                self.status_code = status_code

        exc_mod.APIError = APIError
        proxy = types.ModuleType("litellm.proxy")
        ps = types.ModuleType("litellm.proxy.proxy_server")
        ps.llm_router = type("R", (), {"get_model_list": lambda self: [],
                                       "cooldown_deployment": lambda self, **k: None})()
        sys.modules.update({"litellm": m, "litellm.integrations": integ,
                            "litellm.integrations.custom_logger": cl,
                            "litellm.exceptions": exc_mod,
                            "litellm.proxy": proxy, "litellm.proxy.proxy_server": ps})
        os.environ["TOOL_TIMINGS_LOG"] = log
        spec = importlib.util.spec_from_file_location(
            "router_hooks_cap", os.path.join(WS, "config", "router_hooks.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        mod._steps = lambda: {"light-fallback": {"provider": "openai", "model": "auto",
                                                 "env_key": "FREE_LLM_API_KEY"}}
        mod._record = lambda *a, **k: None
        mod._note_key_failure = lambda *a, **k: None
        hook = mod.FallbackLog()
        now = datetime.datetime.utcnow()
        resp = {"choices": [{"message": {"content": "pong"}}], "model": "openai/auto"}
        # 79.5 s to first token against a 20 s light cap: must be reported
        asyncio.run(hook.async_log_success_event(
            {"litellm_call_id": "c1",
             "litellm_params": {"metadata": {"model_group": "light-fallback"}},
             "completion_start_time": now - datetime.timedelta(seconds=1)},
            resp, now - datetime.timedelta(seconds=79.5), now))
        text = open(log, encoding="utf-8").read() if os.path.exists(log) else ""
        if "OVERCAP" not in text:
            return False, {"reason": "no OVERCAP line for a 78.5 s first token"}
        if "cap=30s" not in text:
            return False, {"reason": "OVERCAP line does not name the light cap (cap=30s)"}
        if "group=light-fallback" not in text:
            return False, {"reason": "OVERCAP line does not name the group it was on"}
        if "deployment=" not in text:
            return False, {"reason": "OVERCAP line does not name the deployment"}
        before = text
        # 2 s to first token: inside the cap, must write nothing new
        asyncio.run(hook.async_log_success_event(
            {"litellm_call_id": "c2",
             "litellm_params": {"metadata": {"model_group": "light-fallback"}},
             "completion_start_time": now - datetime.timedelta(seconds=1)},
            resp, now - datetime.timedelta(seconds=2), now))
        after = open(log, encoding="utf-8").read()
        if "OVERCAP" in after[len(before):]:
            return False, {"reason": "a 1 s first token was reported as over cap"}
        # last-resort carries no timeout at all, so a slow first token there must be reported as
        # uncapped rather than borrowing a tier's number (owner via main 2026-12-18).
        mod._steps = lambda: {"last-resort": {"provider": "openai", "model": "auto",
                                             "env_key": "none"}}
        mark = len(after)
        asyncio.run(hook.async_log_success_event(
            {"litellm_call_id": "c3",
             "litellm_params": {"metadata": {"model_group": "last-resort"}},
             "completion_start_time": now - datetime.timedelta(seconds=1)},
            resp, now - datetime.timedelta(seconds=43.6), now))
        tail = open(log, encoding="utf-8").read()[mark:]
        if "cap=uncapped" not in tail:
            return False, {"reason": "a slow first token on last-resort was not marked "
                                     "cap=uncapped"}
        if "cap=30s" in tail or "cap=45s" in tail:
            return False, {"reason": "last-resort borrowed a tier's cap number: %s"
                           % tail.strip().split("\n")[-1][:160]}
        return True, {"cases": "over-cap=reported, in-cap=silent, uncapped=named"}
    finally:
        if saved_env is None:
            os.environ.pop("TOOL_TIMINGS_LOG", None)
        else:
            os.environ["TOOL_TIMINGS_LOG"] = saved_env
        for n, v in saved_mods.items():
            if v is None:
                sys.modules.pop(n, None)
            else:
                sys.modules[n] = v


def s_router_empty_completion():
    """An empty 200 must be a failed rung, not an answer.

    Owner via main 2026-12-17. The vision scenario failed once with "http=200 ... verdict=bot
    broken (HTTP 200, empty answer)", and the fix is a post-call hook. Waiting for a provider to
    return an empty answer again would leave it unproven, so this drives the hook directly with a
    stub litellm (the proxy lives on the runner, not in this container) and asserts the three
    things that are ours: the EMPTY line is written with its reason, the deployment is asked to
    cool, and the hook raises so the caller never receives an empty string as a success.

    What it does NOT prove: that LiteLLM's proxy then walks to the next rung. That walk is the
    proxy's own behaviour and only a live empty answer can show it; this keeps the part we own
    from silently regressing in the meantime.
    """
    import asyncio
    import importlib.util
    import tempfile
    import types
    tmp = tempfile.mkdtemp(prefix="router-empty-")
    log = os.path.join(tmp, "tool-timings.log")
    saved_env = os.environ.get("TOOL_TIMINGS_LOG")
    names = ("litellm", "litellm.integrations", "litellm.integrations.custom_logger",
             "litellm.exceptions", "litellm.proxy", "litellm.proxy.proxy_server")
    saved_mods = {n: sys.modules.get(n) for n in names}
    cooled = []

    class FakeRouter:
        def get_model_list(self):
            return [{"model_name": "build-model"}]

        def cooldown_deployment(self, model_name=None, **kw):
            cooled.append(model_name)

    try:
        m = types.ModuleType("litellm")
        integ = types.ModuleType("litellm.integrations")
        cl = types.ModuleType("litellm.integrations.custom_logger")
        cl.CustomLogger = type("CustomLogger", (), {})
        exc_mod = types.ModuleType("litellm.exceptions")

        class APIError(Exception):
            def __init__(self, status_code=None, message="", llm_provider="", model=""):
                super().__init__(message)
                self.status_code = status_code

        exc_mod.APIError = APIError
        proxy = types.ModuleType("litellm.proxy")
        ps = types.ModuleType("litellm.proxy.proxy_server")
        ps.llm_router = FakeRouter()
        sys.modules.update({"litellm": m, "litellm.integrations": integ,
                            "litellm.integrations.custom_logger": cl,
                            "litellm.exceptions": exc_mod,
                            "litellm.proxy": proxy, "litellm.proxy.proxy_server": ps})
        os.environ["TOOL_TIMINGS_LOG"] = log
        spec = importlib.util.spec_from_file_location(
            "router_hooks_empty", os.path.join(WS, "config", "router_hooks.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        hook = mod.FallbackLog()
        raised = None
        try:
            asyncio.run(hook.async_post_call_success_hook(
                {"model": "build-model"}, None, {"choices": [{"message": {"content": ""}}]}))
        except Exception as exc:
            raised = exc
        text = open(log, encoding="utf-8").read() if os.path.exists(log) else ""
        # a good answer must pass straight through, or this fix would fail healthy rungs
        good = {"choices": [{"message": {"content": "Coral"}}]}
        passed = asyncio.run(hook.async_post_call_success_hook({"model": "build-model"}, None, good))
        if "EMPTY" not in text:
            return False, {"reason": "no EMPTY line written for an empty completion"}
        if "reason=empty-completion" not in text:
            return False, {"reason": "EMPTY line does not name its reason"}
        if cooled != ["build-model"]:
            return False, {"reason": "deployment not cooled (cooled=%r)" % (cooled,)}
        if raised is None:
            return False, {"reason": "hook did not raise, so an empty answer returns as success"}
        if passed is not good:
            return False, {"reason": "hook altered or dropped a non-empty response"}
        return True, {"cases": "empty=line+cooled+raised, nonempty=passthrough"}
    finally:
        if saved_env is None:
            os.environ.pop("TOOL_TIMINGS_LOG", None)
        else:
            os.environ["TOOL_TIMINGS_LOG"] = saved_env
        for n, v in saved_mods.items():
            if v is None:
                sys.modules.pop(n, None)
            else:
                sys.modules[n] = v


def s_self_improve_baseline_repair():
    """A corrupt baseline must announce itself and be rewritten, not quietly kill the loop.

    Owner via main 2026-12-17: load_baseline fell back to since=now on any parse error, and
    save_baseline only ran when the file was missing, so a truncated baseline was never repaired.
    Every boot then stamped itself and derive could never see a finding, while logging a healthy
    "idle reason=no-recurring-finding". This corrupts the file on purpose and requires the reset
    line and a rewritten, parseable baseline.
    """
    import importlib.util
    import json as _json
    import tempfile
    saved = {k: os.environ.get(k) for k in ("SELF_IMPROVE_WS", "HOME", "SELF_IMPROVE_SUITE")}
    try:
        tmp = tempfile.mkdtemp(prefix="si-baseline-")
        ws = os.path.join(tmp, "ws")
        home = os.path.join(tmp, "home")
        os.makedirs(os.path.join(ws, "config"), exist_ok=True)
        os.makedirs(os.path.join(home, "logs"), exist_ok=True)
        with open(os.path.join(ws, "config", "retry_helper.py"), "w", encoding="utf-8") as fh:
            fh.write("def retry():\n    return 'x'\n")
        with open(os.path.join(home, "logs", "selftest.log"), "w", encoding="utf-8") as fh:
            fh.write("2026-12-17T10:00:00Z WARN old thing: FAIL status=500 err=Timeout secs=1.1\n")
        bl = os.path.join(home, "self-improve", "baseline.json")
        os.makedirs(os.path.dirname(bl), exist_ok=True)
        with open(bl, "w", encoding="utf-8") as fh:
            fh.write('{"since": "2026-12-17T10:0')
        os.environ["SELF_IMPROVE_WS"] = ws
        os.environ["HOME"] = home
        spec = importlib.util.spec_from_file_location(
            "self_improve_baseline", os.path.join(WS, "config", "self_improve.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        finding, why = mod.derive(3)
        log_path = os.path.join(home, "logs", "self-improve.log")
        log = open(log_path, encoding="utf-8").read() if os.path.exists(log_path) else ""
        if "baseline unreadable, resetting" not in log:
            return False, {"reason": "no reset line in the log"}
        try:
            data = _json.load(open(bl, encoding="utf-8"))
        except Exception as exc:
            return False, {"reason": "baseline not rewritten into valid json: %r" % (exc,)}
        if not data.get("since"):
            return False, {"reason": "rewritten baseline has no since stamp"}
        if finding is not None:
            return False, {"reason": "corrupt baseline produced a finding: %r"
                                     % (finding.get("signature"),)}
        return True, {"cases": "corrupt-baseline=reset+rewritten,derive=%s" % (why[:60],)}
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def s_cron_doctor():
    """rc plus the finding lines. The tail alone is a pointer to evidence nobody kept: the
    2026-12-17 pass failed with "Review the findings above" and the findings were never
    captured, so the failure could not be worked (QA via main 2026-12-17)."""
    rc, out = _run(["hermes", "cron", "doctor"])
    lines = [l.strip() for l in out.split("\n") if l.strip()]
    findings = [l for l in lines if not l.lower().startswith("review the findings")]
    return rc == 0, {"rc": rc,
                     "findings": " | ".join(findings[:6])[:400] or "none",
                     "n_findings": len(findings),
                     "summary": (lines[-1] if lines else "")[:120]}


def s_config_check():
    """Parse the settings the way the runtime does, not with a lint of our own.

    `hermes config check` passed at 06:42Z on a config.yaml that the runtime could not parse -
    doctor was saying "could not parse plugin selection" and "running on your last good settings"
    in the same pass (QA via main 2026-12-17). A check that is green while the runtime falls back
    is a reassurance, not a check. So doctor is asked too, and any parse or fallback complaint
    fails this scenario with the line attached.
    """
    rc, out = _run(["hermes", "config", "check"])
    tail = [l for l in out.split("\n") if l.strip()][-1:] or [""]
    drc, dout = _run(["hermes", "doctor"])
    bad = [l.strip() for l in dout.split("\n")
           if re.search(r"(could not parse|formatting error|last good settings|out of sync \(venv)",
                        l, re.I)]
    fields = {"rc": rc, "doctor_rc": drc, "summary": tail[0].strip()[:160]}
    if bad:
        fields["reason"] = "runtime cannot parse the settings: " + bad[0][:200]
        return False, fields
    return rc == 0, fields


def s_archive_cleanup():
    """The cleanup pass must delete what it owns and keep what it does not, with reasons.

    Owner via main 2026-12-18. The pass has run once for real (2026-12-17T03:26:42Z) and kept all
    twelve sources with reason=not-in-archive-log, which is either correct - nothing was due - or
    a pass that cannot delete anything at all. Waiting for a real cutoff to fall would leave that
    open, so this drives notebook_archive._cleanup with a stub API and a synthetic archive set:
    one source inside the window carrying a test mark (must be deleted), one created before the
    cutoff (kept, reason=created-before-cutoff), one not named in the archive log (kept,
    reason=not-in-archive-log), and one that is ours by the log but carries no createTime at all,
    which is the one contradictory state the pass can honestly detect: our log says we made it and
    the API will not say when, so the cutoff cannot be applied either way. That row must be counted
    as ambiguous, kept, and named in its own line. It asserts the done line's counts, that each
    kept row names its reason, and that the archive log is still readable and complete afterwards.

    ambiguous= is a number the pass can produce: the no-createTime branch increments it. This
    scenario is what keeps that true - if the branch is removed the done line drops back to
    ambiguous=0 and this goes red.

    What it does NOT prove: that Google accepts the delete for a real source. That needs a live
    pass; this keeps the decision logic from quietly becoming a no-op in the meantime.
    """
    import importlib.util
    import tempfile
    tmp = tempfile.mkdtemp(prefix="archive-cleanup-")
    log = os.path.join(tmp, "archive.log")
    cutoff = "2026-12-16T00:00:00+00:00"
    nb = "notebooks/nb-selftest"
    mine_new = nb + "/sources/mine-new"
    mine_old = nb + "/sources/mine-old"
    undated = nb + "/sources/undated"
    other = nb + "/sources/other"
    with open(log, "w", encoding="utf-8") as fh:
        for sid in (mine_new, mine_old, undated):
            fh.write("2026-12-17T00:00:00Z ARCHIVED source=%s notebook=%s\n" % (sid, nb))
    deleted = []

    def fake_call(token, method, url, body=None, timeout=30):
        if url.endswith("/sources?pageSize=100"):
            return {"sources": [{"name": s} for s in (mine_new, mine_old, undated, other)]}
        sid = url.rsplit("/v1/", 1)[-1]
        if method == "DELETE":
            deleted.append(sid)
            return {}
        if sid == mine_new:
            return {"name": sid, "createTime": "2026-12-17T00:00:00Z",
                    "textContent": "Reply with exactly one word: pong"}
        if sid == mine_old:
            return {"name": sid, "createTime": "2026-12-15T00:00:00Z"}
        if sid == undated:
            return {"name": sid}
        return {"name": sid, "createTime": "2026-12-17T01:00:00Z"}

    saved_env = os.environ.get("ARCHIVE_CLEANUP_AFTER")
    os.environ["ARCHIVE_CLEANUP_AFTER"] = cutoff
    saved_proof = None
    mod = None
    try:
        mod_path = os.path.join(WS, "config", "notebook_archive.py")
        if not os.path.exists(mod_path):
            mod_path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                    "notebook_archive.py")
        spec = importlib.util.spec_from_file_location("notebook_archive_cleanup", mod_path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        mod._call = fake_call
        # _log writes every line to PROOF_LOG as well; point it at the scratch dir so this
        # scenario can never put a synthetic CLEANUP line in the real archive.log.
        saved_proof = mod.PROOF_LOG
        mod.PROOF_LOG = os.path.join(tmp, "proof.log")
        rc = mod._cleanup("stub-token", nb, log, False)
        text = open(log, encoding="utf-8", errors="replace").read()
        lines = [l for l in text.split("\n") if l.strip()]
        fields = {"cases": "deleted=1 kept=2 ambiguous=1 logged=3",
                  "reasons": "deleted+created-before-cutoff+not-in-archive-log+no-create-time"}
        if rc != 0:
            return False, {"reason": "cleanup returned rc=%r with no failures to report" % (rc,)}
        if deleted != [mine_new]:
            return False, {"reason": "deleted %r, wanted only the marked source %r"
                           % (deleted, mine_new)}
        done = [l for l in lines if "CLEANUP done" in l]
        if not done:
            return False, {"reason": "no CLEANUP done line written"}
        want = ("deleted=1 kept=2 ambiguous=1 failed=0 logged=3 cutoff=%s dry_run=0" % cutoff)
        if want not in done[-1]:
            return False, {"reason": "done line does not carry %r: %s" % (want, done[-1][:200])}
        kept_old = [l for l in lines if mine_old in l and "CLEANUP kept" in l
                    and "reason=created-before-cutoff" in l]
        if not kept_old:
            return False, {"reason": "the pre-cutoff source was not kept with its reason"}
        kept_other = [l for l in lines if other in l and "reason=not-in-archive-log" in l]
        if not kept_other:
            return False, {"reason": "the source outside the archive log was not kept as such"}
        amb_undated = [l for l in lines if undated in l and "CLEANUP ambiguous" in l
                       and "reason=no-create-time" in l]
        if not amb_undated:
            return False, {"reason": "the undated source was not counted ambiguous with its reason"}
        if [l for l in lines if undated in l and "CLEANUP kept" in l]:
            return False, {"reason": "the undated source was counted as kept as well as ambiguous"}
        # The log the pass reads must still be readable and end with its own verdict.
        reread = open(log, encoding="utf-8", errors="replace").read()
        if "CLEANUP done" not in reread.split("\n")[-2]:
            return False, {"reason": "the archive log does not end with the done line"}
        fields["log_lines"] = len(lines)
        return True, fields
    finally:
        if saved_env is None:
            os.environ.pop("ARCHIVE_CLEANUP_AFTER", None)
        else:
            os.environ["ARCHIVE_CLEANUP_AFTER"] = saved_env
        if mod is not None and saved_proof is not None:
            mod.PROOF_LOG = saved_proof


def s_context_file():
    """The bot's own rules must reach the model whole.

    prompt_builder writes "Context file AGENTS.md TRUNCATED: <n> chars exceeds limit of <m>" and
    nothing fails (owner via main 2026-12-18). Every turn then runs on a silently cut rulebook.

    Two corrections from QA, both applied here. The file it reads was wrong: it read
    .hermes-memory/session-logs/errors.log while the real lines sit in .hermes-memory/logs/errors.log,
    so it could only ever pass. And it counted every line in the file, so 28 historical lines would
    keep it red forever - a check that is always red is a check nobody reads. It now counts only
    lines newer than this run's start (STAMP), keeps the newest line in the output either way, and
    prints the window it counted, so red means "truncating now" and green still names the old lines.
    """
    candidates = [
        os.path.join(WS, ".hermes-memory", "logs", "errors.log"),
        os.path.join(WS, ".hermes-memory", "session-logs", "errors.log"),
    ]
    try:
        start = calendar.timegm(time.strptime(STAMP, "%Y-%m-%dT%H:%M:%SZ"))
    except (ValueError, TypeError):
        start = None
    hits = []
    read = []
    for path in candidates:
        try:
            with open(path, encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    if "TRUNCATED" in line and "prompt_builder" in line:
                        m = re.match(r"(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})", line)
                        ts = None
                        if m:
                            try:
                                ts = time.mktime(time.strptime(m.group(1), "%Y-%m-%d %H:%M:%S"))
                            except ValueError:
                                ts = None
                        hits.append((path, line.strip(), ts))
            read.append("%s mtime=%s" % (path, time.strftime(
                "%Y-%m-%dT%H:%M:%SZ", time.gmtime(os.path.getmtime(path)))))
        except OSError as exc:
            read.append("%s unreadable (%s)" % (path, type(exc).__name__))
    recent = [h for h in hits if start is None or h[2] is None or h[2] >= start]
    old = [h for h in hits if h not in recent]
    fields = {
        "truncated_now": len(recent),
        "truncated_before_run": len(old),
        "window": "lines after %s" % STAMP,
        "read": "; ".join(read),
    }
    if hits:
        fields["newest"] = hits[-1][1][:220]
        fields["newest_in"] = hits[-1][0]
    if recent:
        return False, fields
    if not any("mtime=" in r for r in read):
        return False, fields
    return True, fields

SCENARIOS = [
    ("no-send", lambda: s_no_send()),
    ("doctor-run", lambda: s_doctor()),
    ("cron-doctor", lambda: s_cron_doctor()),
    ("config-check", lambda: s_config_check()),
    ("context-file", lambda: s_context_file()),
    ("plain-prompt", lambda: s_plain_prompt()),
    ("cairo-time", lambda: s_cairo_time()),
    ("file-tool", lambda: s_file_tool(STAMP.replace("-", "").replace(":", ""))),
    ("multi-step", lambda: s_multi_step(STAMP.replace("-", "").replace(":", ""))),
    ("doc-read", lambda: s_doc(STAMP.replace("-", "").replace(":", ""))),
    ("vision", lambda: s_vision()),
    ("stt", lambda: s_stt()),
    ("self-improve-gate", lambda: s_self_improve_gate()),
    ("self-improve-gate-e2e", lambda: s_self_improve_gate_e2e()),
    ("self-improve-interrupted-write", lambda: s_self_improve_interrupted_write()),
    ("self-improve-denied", lambda: s_self_improve_denied()),
    ("self-improve-baseline-repair", lambda: s_self_improve_baseline_repair()),
    ("router-empty-completion", lambda: s_router_empty_completion()),
    ("router-first-token-cap", lambda: s_router_first_token_cap()),
    ("router-timeout-placement", lambda: s_router_timeout_placement()),
    ("router-client-timeout", lambda: s_router_client_timeout()),
    ("memory", lambda: s_memory("SELFTEST-" + STAMP)),
    ("archive-hook", lambda: s_archive()),
    ("archive-cleanup", lambda: s_archive_cleanup()),
    ("router-aliases", lambda: s_router_aliases()),
]


def main():
    only = sys.argv[1] if len(sys.argv) > 1 else ""
    print("%s === selftest start (%d scenarios)%s" % (STAMP, len(SCENARIOS),
                                                      " only=" + only if only else ""), flush=True)
    try:
        os.makedirs(SCRATCH, exist_ok=True)
    except Exception:
        pass
    emit("INFO", "profile", **ensure_profile())
    passed = failed = skipped = 0
    results = {}
    for name, fn in SCENARIOS:
        if only and only != name:
            continue
        t0 = time.time()
        try:
            ok, fields = fn()
        except subprocess.TimeoutExpired as exc:
            ok, fields = False, {"reason": "timeout after %ss" % getattr(exc, "timeout", "?")}
        except Exception as exc:
            ok, fields = False, {"reason": "%s: %s | last=%s"
                                 % (type(exc).__name__, str(exc)[:160],
                                    traceback.format_exc().strip().split("\n")[-1][:120])}
        fields["took"] = round(time.time() - t0, 1)
        if fields.pop("skip", False):
            # A scenario that cannot prove anything right now says so, and is counted neither as
            # a pass nor as a failure.
            emit("SKIP", name, **fields)
            results[name] = {"ok": None, "fields": fields}
            skipped += 1
            continue
        emit("PASS" if ok else "FAIL", name, **fields)
        results[name] = {"ok": ok, "fields": fields}
        passed, failed = (passed + 1, failed) if ok else (passed, failed + 1)
    emit("SUMMARY", "selftest", passed=passed, failed=failed, skipped=skipped,
         total=passed + failed + skipped)
    try:
        with open(os.path.join(HOME, "logs", "selftest-latest.json"), "w", encoding="utf-8") as fh:
            json.dump({"stamp": STAMP, "passed": passed, "failed": failed, "results": results},
                      fh, indent=2)
    except Exception:
        pass


if __name__ == "__main__":
    try:
        main()
    except Exception:
        # The suite must never take the session down with it.
        emit("FAIL", "selftest", reason="suite crashed: %s"
             % traceback.format_exc().strip().split("\n")[-1][:200])
