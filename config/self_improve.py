#!/usr/bin/env python3
"""The bot proposes a change to its own repo, and nothing lands unless the suite proves it.

Owner via main 2026-12-17. The shape is the one everything else here uses: a mechanism that
prints its own outcome, or it did not happen.

A proposal is a patch plus a written rationale: what was observed, what changes, and how the
change will be proven. The gate is fixed and not negotiable by the proposal:

  1. the tree must be clean, and the patch may only touch files the allowlist names;
  2. a backup of every touched file is written before anything is applied;
  3. the patch is applied, then the suite is run;
  4. green (failed=0 and skipped is not hiding a scenario) keeps the change; anything else
     restores the backup and the proposal is refused;
  5. one line goes to .hermes-memory/logs/self-improve.log either way: id, target, rationale,
     the proof it claims, the decision, and the reason.

Hard limits live here, in code, not in judgment: the approval and guard rules, the secrets
handling, and the boot path are refused before a patch is ever applied. Those are the three
ways this mechanism could take the bot away from him.

Usage:
  python3 self_improve.py --plan          # print what it would do, change nothing
  python3 self_improve.py --run           # propose (if the queue is empty) and gate
  python3 self_improve.py --run --patch F --rationale "..." --proof "..."
"""
import argparse
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time

HOME = os.path.expanduser("~")
WS = os.environ.get("SELF_IMPROVE_WS", "/opt/data/workspace")
LOG = os.path.join(HOME, "logs", "self-improve.log")
QUEUE = os.path.join(HOME, "self-improve", "pending.json")
BACKUPS = os.path.join(HOME, "backups", "self-improve")
SUITE = os.environ.get("SELF_IMPROVE_SUITE", os.path.join(WS, "config", "selftest.py"))
SUITE_TIMEOUT = int(os.environ.get("SELF_IMPROVE_SUITE_TIMEOUT", "1800"))

# Files a proposal may touch. Anything not named here is refused.
ALLOW = (
    "config/plugins/",
    "config/*.py",
    "knowledge/",
    "docs/",
)
# Never, whatever the allowlist says. These are the three ways the bot can be taken away.
DENY = (
    "config/session_main.sh",      # boot path
    "config/gateway_config.sh",    # boot path
    ".github/workflows/",          # boot path
    "Dockerfile",                  # boot path
    "config/plugins/guard/",       # the guard rules
    "config/plugins/secret_intake/",
    "config/selftest.py",          # the prover cannot be edited by the thing it proves
    "config/self_improve.py",      # and the gate cannot rewrite itself
    "config/approval",             # approval rules
    "config/*secret*",
    "config/*token*",
)


def _stamp():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def note(line):
    """One line, console first and log second - the order every other mechanism here uses."""
    text = "self-improve: " + line
    try:
        print(text, file=sys.stderr, flush=True)
    except Exception:
        pass
    try:
        os.makedirs(os.path.dirname(LOG), exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as fh:
            fh.write("%s %s\n" % (_stamp(), line))
    except Exception:
        pass


def _git(*args, **kw):
    p = subprocess.run(["git", "-C", WS] + list(args), capture_output=True, text=True, **kw)
    return p.returncode, (p.stdout or "").strip(), (p.stderr or "").strip()


def _denied(path):
    for pat in DENY:
        rx = "^" + re.escape(pat).replace("\\*", "[^/]*") + ("" if pat.endswith("/") else ".*$")
        if re.match(rx, path):
            return pat
    return None


def _allowed(path):
    for pat in ALLOW:
        rx = "^" + re.escape(pat).replace("\\*", "[^/]*") + (".*$" if pat.endswith("/") or "*" in pat else "$")
        if re.match(rx, path):
            return True
    return False


def _inside_ws(rel):
    """A path check a join can escape is not a path check (auditor, via main 2026-12-17)."""
    if not rel or rel.startswith("/") or ".." in rel.split("/"):
        return False, "absolute or parent-relative path %r" % (rel,)
    root = os.path.realpath(WS)
    final = os.path.realpath(os.path.join(root, rel))
    if final != os.path.join(root, rel) or not final.startswith(root + os.sep):
        return False, "path escapes the workspace: %r -> %r" % (rel, final)
    return True, ""


def check_patch_targets(patch_text, declared=None):
    """Every file the patch touches must pass the allowlist and survive the denylist.

    The write path is the patch header, never a separate field (auditor, via main 2026-12-17): the
    first version checked the header and then wrote to prop["target"], so a proposal could name an
    allowed file in the patch and overwrite the boot path through the target field. One source of
    truth for what gets written, and a declared target that disagrees is refused outright.
    """
    targets = []
    for line in patch_text.split("\n"):
        m = re.match(r"^\+\+\+ b/(.+)$", line) or re.match(r"^--- a/(.+)$", line)
        if m:
            t = m.group(1).strip()
            if t and t != "/dev/null" and t not in targets:
                targets.append(t)
    if not targets:
        return False, [], "patch names no file"
    if len(targets) > 1:
        return False, targets, "one file per proposal, patch names %d" % len(targets)
    t = targets[0]
    if declared and declared != t:
        return False, targets, "declared target %r does not match the patch header %r" % (declared, t)
    for cand in ([t] + ([declared] if declared else [])):
        # Containment first, so an escape is refused as an escape and not merely as an
        # off-list path: a prefix like config/plugins/../../etc/x passes the allowlist.
        ok, why = _inside_ws(cand)
        if not ok:
            return False, targets, why
        hit = _denied(cand)
        if hit:
            return False, targets, "protected path %s (matches %s)" % (cand, hit)
        if not _allowed(cand):
            return False, targets, "path %s is not on the allowlist" % cand
    return True, targets, ""


def first_proposal():
    """The smallest real proposal: one comment line, on a file the allowlist names.

    It is deliberately trivial. The point of the first run is to prove the loop - propose, gate,
    prove, record - not to improve anything yet. A change that cannot be told apart from a
    no-op is the safest possible first customer for a mechanism that edits the repo.
    """
    target = "config/plugins/archive/__init__.py"
    path = os.path.join(WS, target)
    try:
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
    except OSError as exc:
        return None, "cannot read %s: %r" % (target, exc)
    marker = "# self-improve: first gated proposal"
    if marker in text:
        return None, "already applied"
    # Put the line after the module docstring's closing quotes, or at the very top.
    lines = text.split("\n")
    insert_at = 0
    if lines and lines[0].startswith("#!"):
        insert_at = 1
    new = lines[:insert_at] + [marker + " (proof: suite green afterwards)"] + lines[insert_at:]
    body = "\n".join(new)
    patch = (
        "--- a/%s\n+++ b/%s\n@@ -%d,0 +%d,1 @@\n+%s\n"
        % (target, target, insert_at + 1, insert_at + 1, marker + " (proof: suite green afterwards)")
    )
    return {
        "id": "si-%s" % time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()),
        "target": target,
        "observed": "the self-improvement loop has never run a proposal through its own gate",
        "change": "add one comment line to %s recording that this is the first gated proposal" % target,
        "proof": "the suite must report failed=0 after the patch, or the patch is reverted",
        "patch": patch,
        "new_text": body,
    }, ""


MAX_PENDING = int(os.environ.get("SELF_IMPROVE_MAX_PENDING", "3"))


GATE_LOCK = os.path.join(HOME, "self-improve", "gate.lock")


def _strip_docstrings(tree):
    """Remove docstrings so a docstring-only edit is not mistaken for a change."""
    import ast
    for node in ast.walk(tree):
        body = getattr(node, "body", None)
        if not isinstance(body, list) or not body:
            continue
        first = body[0]
        if (isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant)
                and isinstance(first.value.value, str)):
            node.body = body[1:] or [ast.Pass()]
    return tree


def functional_change(original, new_text, target):
    """True only if the proposal changes something that can alter behaviour.

    Owner via main 2026-12-17: the derive path's template inserted a comment recording a finding,
    the gate accepted it because the bytes differed, and a "self-improvement" that changed no
    behaviour landed on config/build_router_next.py as a memory-save commit. Bytes differing is
    not evidence of an improvement. Comments, docstrings, blank lines and trailing spaces do not
    count; a syntax error in the result counts as no functional change, because the gate cannot
    prove otherwise.
    """
    if target.endswith(".py"):
        import ast
        try:
            before = ast.dump(_strip_docstrings(ast.parse(original)))
            after = ast.dump(_strip_docstrings(ast.parse(new_text)))
        except SyntaxError:
            return False
        return before != after

    def normalise(text):
        keep = []
        for line in text.split("\n"):
            stripped = line.rstrip()
            if not stripped.strip() or stripped.lstrip().startswith("#"):
                continue
            keep.append(stripped)
        return "\n".join(keep)

    return normalise(original) != normalise(new_text)


def _lock_write(target, bdir):
    """A gate in flight owns one file. The memory save reads this before committing."""
    try:
        os.makedirs(os.path.dirname(GATE_LOCK), exist_ok=True)
        with open(GATE_LOCK, "w", encoding="utf-8") as fh:
            json.dump({"pid": os.getpid(), "target": target, "backup_dir": bdir,
                       "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}, fh)
    except Exception as exc:
        note("gate lock write failed: %r" % (exc,))


def _lock_clear():
    try:
        if os.path.exists(GATE_LOCK):
            os.unlink(GATE_LOCK)
    except OSError:
        pass


def _restore(path, bdir, target):
    try:
        shutil.copy2(os.path.join(bdir, os.path.basename(target)), path)
        return True
    except Exception as exc:
        note("RESTORE FAILED target=%s err=%r" % (target, exc))
        return False


BASELINE_FILE = os.path.join(HOME, "self-improve", "baseline.json")


def _fresh_baseline():
    return {"since": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "accepted": {}, "refused": {}}


def load_baseline():
    """The baseline, or a fresh one that is written back.

    Owner via main 2026-12-17: a baseline that exists but cannot be parsed used to fall through to
    "since now" silently, and because save_baseline only ran when the file was missing, the broken
    file was never repaired. Every boot then stamped itself, nothing in the logs was ever newer
    than the stamp, and derive logged a healthy-looking idle forever. A dead loop that looks idle
    is worse than one that says it is broken, so an unreadable file is announced and rewritten.
    """
    if not os.path.exists(BASELINE_FILE):
        # No baseline yet: one starts now, so a finding is only ever a line newer than this run.
        return _fresh_baseline()
    try:
        with open(BASELINE_FILE, encoding="utf-8") as fh:
            data = json.load(fh)
        if not isinstance(data, dict):
            raise ValueError("not a JSON object")
        data.setdefault("since", "")
        data.setdefault("accepted", {})
        data.setdefault("refused", {})
        return data
    except Exception as exc:
        fresh = _fresh_baseline()
        note("baseline unreadable, resetting file=%s err=%r since=%s"
             % (BASELINE_FILE, exc, fresh["since"]))
        save_baseline(fresh)
        return fresh


def save_baseline(data):
    # Temp file plus rename, the same shape the gate now uses for a target: a crash mid-write
    # must not be able to leave a truncated baseline behind, because a truncated baseline is a
    # silently dead derive loop.
    tmp = BASELINE_FILE + ".tmp"
    try:
        os.makedirs(os.path.dirname(BASELINE_FILE), exist_ok=True)
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=1, sort_keys=True)
        os.replace(tmp, BASELINE_FILE)
    except Exception as exc:
        try:
            if os.path.exists(tmp):
                os.unlink(tmp)
        except OSError:
            pass
        note("baseline save failed: %r" % (exc,))


def _log_files():
    return [os.path.join(HOME, "logs", "selftest.log"),
            os.path.join(HOME, "session-logs", "errors.log"),
            os.path.join(HOME, "logs", "boot.log")]


# Lines that are the machinery talking about itself: a SUMMARY, a PASS, our own gate lines, and the
# suite's own bookkeeping. A finding is something the bot saw that it has not already accepted.
_NOT_FINDINGS = ("SUMMARY selftest", " selftest: ", "self-improve:", " PASS ", " PASS\t",
                 "=== selftest start", "TIMING ", "boot: probe")


def _signature(line):
    """Strip the parts that move between occurrences, so repeats collapse to one finding."""
    text = line.strip()
    text = re.sub(r"^\S+Z?\s+", "", text)              # leading timestamp
    text = re.sub(r"0x[0-9a-f]+", "0xADDR", text)
    text = re.sub(r"\b\d+(\.\d+)?s\b", "Ns", text)
    text = re.sub(r"\b\d{4,}\b", "N", text)
    text = re.sub(r"\b[0-9a-f]{8,}\b", "HASH", text)
    text = re.sub(r"=\d+(\.\d+)?", "=N", text)      # secs=0.4, status=429, rc=1
    text = re.sub(r"\b\d+(\.\d+)?\b", "N", text)   # any other bare number
    return text[:160]


def _owner_for(signature, allowed_only=True):
    """The file that owns a behaviour, found by the token the line carries, not by guessing."""
    tokens = [t for t in re.findall(r"[A-Za-z_][A-Za-z0-9_]{3,}", signature)][:6]
    roots = [os.path.join(WS, "config")]
    hits = {}
    for root in roots:
        for dirpath, _dirs, files in os.walk(root):
            for fn in files:
                if not fn.endswith(".py"):
                    continue
                full = os.path.join(dirpath, fn)
                rel = os.path.relpath(full, WS)
                try:
                    with open(full, encoding="utf-8", errors="replace") as fh:
                        body = fh.read()
                except OSError:
                    continue
                score = sum(1 for t in tokens if t in body)
                if score:
                    hits[rel] = hits.get(rel, 0) + score
    ranked = sorted(hits.items(), key=lambda kv: -kv[1])
    for rel, _score in ranked:
        if not allowed_only or (_allowed(rel) and not _denied(rel)):
            ok, _why = _inside_ws(rel)
            if ok:
                return rel
    return ""


def derive(threshold=3):
    """Read the bot's own logs and name the one thing that keeps happening.

    Owner via main 2026-12-17: the loop is not self-improving until a proposal comes from what the
    bot observed rather than from something handed to it. Narrow on purpose - the most frequent
    non-baselined finding, with the exact lines and their timestamps quoted, and the file that
    owns that behaviour. If nothing recurs, that is the answer and it is logged as such.
    """
    base = load_baseline()
    if not os.path.exists(BASELINE_FILE):
        # The stamp has to survive the boot that made it, or derive can never find anything
        # (found on the live boot 2026-12-17T16:19:56Z): with no file, load_baseline defaults to
        # "since now", so every line already in the logs is older than the stamp and the only
        # lines newer than it are the ones this boot writes after it. Saving it here makes the
        # next boot compare against this one instead of against itself.
        save_baseline(base)
        note("baseline created since=%s file=%s" % (base.get("since", ""), BASELINE_FILE))
    accepted = set(base.get("accepted", {}))
    since = base.get("since", "")
    seen = {}
    for path in _log_files():
        try:
            with open(path, encoding="utf-8", errors="replace") as fh:
                for raw in fh:
                    line = raw.rstrip("\n")
                    if not line.strip() or any(k in line for k in _NOT_FINDINGS):
                        continue
                    low = line.lower()
                    if not any(k in low for k in ("fail", "error", "warn", "traceback", "refused")):
                        continue
                    # Only what happened after the baseline was taken counts (auditor, via main
                    # 2026-12-17): these logs are appended forever, so without a stamp the first
                    # derived proposal would surface something already fixed and call it new.
                    if since:
                        m_ts = re.match(r"(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z)", line)
                        if not m_ts or m_ts.group(1) < since:
                            continue
                    sig = _signature(line)
                    if sig in accepted:
                        continue
                    entry = seen.setdefault(sig, {"count": 0, "lines": []})
                    entry["count"] += 1
                    if len(entry["lines"]) < 3:
                        entry["lines"].append(line.strip()[:200])
        except OSError:
            continue
    ranked = sorted(seen.items(), key=lambda kv: -kv[1]["count"])
    # A finding already refused for changing nothing must not be re-derived every boot (owner via
    # main 2026-12-17): the same signature with the same count and the same newest line is the
    # same evidence, and refusing it again only fills the log with identical lines that look like
    # activity. It becomes eligible again the moment the evidence moves.
    refused = base.get("refused") or {}
    def _unchanged(sig, info):
        rec = refused.get(sig) or {}
        return (rec.get("count") == info["count"]
                and rec.get("last") == (info["lines"][-1] if info["lines"] else ""))
    skipped = [sig for sig, info in ranked if _unchanged(sig, info)]
    ranked = [(sig, info) for sig, info in ranked if not _unchanged(sig, info)]
    if skipped and not ranked:
        rec = refused.get(skipped[0]) or {}
        return None, ("no-actionable-change (signature=%r count=%s unchanged since %s)"
                      % (skipped[0][:90], rec.get("count"), rec.get("at")))
    if not ranked or ranked[0][1]["count"] < threshold:
        best = ("%d occurrences" % ranked[0][1]["count"]) if ranked else "no findings"
        return None, "no-recurring-finding (threshold=%d, best=%s)" % (threshold, best)
    sig, info = ranked[0]
    owner = _owner_for(sig)
    if not owner:
        return None, "no-allowed-owner finding=%r count=%d" % (sig[:80], info["count"])
    return {
        "signature": sig,
        "count": info["count"],
        "quoted": info["lines"],
        "owner": owner,
    }, ""


def proposal_from_finding(finding):
    """Turn a finding into the smallest honest change: the file records what it keeps doing."""
    owner = finding["owner"]
    path = os.path.join(WS, owner)
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    marker = "# self-improve finding:"
    if marker in text:
        return None, "owner already records a finding"
    line = ("%s %r seen %d times in this bot's own logs (e.g. %r)"
            % (marker, finding["signature"][:110], finding["count"], finding["quoted"][0][:110]))
    lines = text.split("\n")
    insert_at = 1 if lines and lines[0].startswith("#!") else 0
    new_text = "\n".join(lines[:insert_at] + [line] + lines[insert_at:])
    patch = ("--- a/%s\n+++ b/%s\n@@ -%d,0 +%d,1 @@\n+%s\n"
             % (owner, owner, insert_at + 1, insert_at + 1, line))
    return {
        "id": "si-%s" % time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()),
        "target": owner,
        "observed": "recurring in this bot's own logs, %d times: %r (first quoted line: %r)"
                    % (finding["count"], finding["signature"][:110], finding["quoted"][0][:110]),
        "change": "record the finding at the top of %s so the next reader sees what this file keeps doing" % owner,
        "proof": "the suite must report failed=0 and skipped=0 after the change, or it is reverted",
        "patch": patch,
        "new_text": new_text,
        "signature": finding["signature"],
        "count": finding["count"],
        "quoted": finding["quoted"],
    }, ""


def _apply_to_text(text, patch_text):
    """Apply a single-hunk unified diff at the offset the header names.

    Auditor, via main 2026-12-17: the first version replaced the first matching run anywhere and
    ignored the @@ line, so a patch whose context did not match returned the file unchanged and a
    pure addition landed at line 1 whatever the header said. The gate then wrote identical bytes,
    the suite went green because nothing had changed, and the log recorded an ACCEPTED improvement
    that improved nothing. Here the hunk is applied at its stated position and any mismatch
    returns None, so the caller refuses instead of accepting a no-op.
    """
    lines = text.split("\n")
    hunk = None
    for raw in patch_text.split("\n"):
        if raw.startswith("@@"):
            m = re.match(r"@@ -(\d+)(?:,(\d+))? \+\d+(?:,\d+)? @@", raw)
            if not m:
                return None
            hunk = (int(m.group(1)), int(m.group(2)) if m.group(2) is not None else 1)
            break
    if hunk is None:
        return None
    start_line, count = hunk
    minus, plus = [], []
    for raw in patch_text.split("\n"):
        if raw.startswith("@@") or raw.startswith("---") or raw.startswith("+++") or not raw:
            continue
        if raw.startswith("-"):
            minus.append(raw[1:])
        elif raw.startswith("+"):
            plus.append(raw[1:])
        elif raw.startswith(" "):
            minus.append(raw[1:])
            plus.append(raw[1:])
    if not minus and not plus:
        return None
    idx = start_line - 1 if count else start_line
    if idx < 0 or idx > len(lines):
        return None
    if minus:
        if lines[idx:idx + len(minus)] != minus:
            return None
        return "\n".join(lines[:idx] + plus + lines[idx + len(minus):])
    return "\n".join(lines[:idx] + plus + lines[idx:])


def load_queue():
    try:
        with open(QUEUE, encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return []


def save_queue(items):
    try:
        os.makedirs(os.path.dirname(QUEUE), exist_ok=True)
        with open(QUEUE, "w", encoding="utf-8") as fh:
            json.dump(items, fh, indent=1)
    except Exception as exc:
        note("queue save failed: %r" % (exc,))


def run_suite():
    """The proof. Returns (ok, summary_line)."""
    try:
        p = subprocess.run([sys.executable, SUITE], capture_output=True, text=True,
                           timeout=SUITE_TIMEOUT, cwd=WS)
        out = (p.stdout or "") + (p.stderr or "")
    except Exception as exc:
        return False, "suite did not run: %r" % (exc,)
    summary = ""
    for line in out.split("\n"):
        if "SUMMARY selftest" in line:
            summary = line.strip()
    if not summary:
        return False, "suite printed no SUMMARY line"
    m = re.search(r"failed=(\d+)", summary)
    skipped = re.search(r"skipped=(\d+)", summary)
    ok = bool(m) and m.group(1) == "0" and bool(skipped) and skipped.group(1) == "0"
    return ok, summary


def gate(prop):
    """Apply, prove, keep or restore. One line in the log either way.

    The invariant is that the tree is clean after every exit path, including a cancellation
    (owner via main 2026-12-17): a gate killed mid-suite left config/build_router_next.py
    modified, and the session's periodic memory save then committed the half-finished work as
    "chore(hermes): periodic memory save". A lock marks the file a gate owns, and the backup is
    restored on return, on exception and on a signal.
    """
    pid = prop.get("id", "si-unknown")
    declared = prop.get("target", "")
    ok, targets, why = check_patch_targets(prop.get("patch", ""), declared)
    if not ok:
        note("%s REFUSED target=%s declared=%s reason=%s"
             % (pid, ",".join(targets) or "?", declared or "-", why))
        return False
    target = targets[0]
    rc, dirty, _ = _git("status", "--porcelain")
    if dirty:
        note("%s REFUSED target=%s reason=tree-not-clean (%d path(s))" % (pid, target, len(dirty.split("\n"))))
        return False
    path = os.path.join(WS, target)
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    bdir = os.path.join(BACKUPS, stamp)
    try:
        os.makedirs(bdir, exist_ok=True)
        shutil.copy2(path, os.path.join(bdir, os.path.basename(target)))
        note("%s BACKUP target=%s dir=%s" % (pid, target, bdir))
    except Exception as exc:
        note("%s REFUSED target=%s reason=backup-failed %r" % (pid, target, exc))
        return False
    try:
        with open(path, encoding="utf-8") as fh:
            original = fh.read()
    except OSError as exc:
        note("%s REFUSED target=%s reason=cannot-read-target %r" % (pid, target, exc))
        return False
    new_text = prop.get("new_text")
    if not isinstance(new_text, str) or new_text == original:
        # A green suite on unchanged bytes proves nothing (auditor, via main 2026-12-17).
        note("%s REFUSED target=%s reason=patch did not apply (result equals the original)"
             % (pid, target))
        return False
    if not functional_change(original, new_text, target):
        # Bytes differing is not evidence of an improvement (owner via main 2026-12-17): a
        # comment that records a finding changes nothing and must never reach ACCEPTED.
        sig = prop.get("signature")
        if sig:
            bdata = load_baseline()
            quoted = prop.get("quoted") or []
            bdata.setdefault("refused", {})[sig] = {
                "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "count": prop.get("count"),
                "last": quoted[-1] if quoted else "",
                "proposal": pid,
                "target": target,
            }
            save_baseline(bdata)
        note("%s REFUSED target=%s reason=no-functional-change finding=%s"
             % (pid, target, (sig or "(none)")[:90]))
        return False

    _lock_write(target, bdir)
    state = {"restored": False}

    def _restore_once():
        if not state["restored"]:
            state["restored"] = True
            _restore(path, bdir, target)

    prev_handlers = {}

    def _on_signal(signum, _frame):
        _restore_once()
        _lock_clear()
        note("%s INTERRUPTED target=%s signal=%d restored=%s"
             % (pid, target, signum, state["restored"]))
        os._exit(143)

    for sig in (getattr(signal, "SIGTERM", None), getattr(signal, "SIGINT", None),
                getattr(signal, "SIGHUP", None)):
        if sig is None:
            continue
        try:
            prev_handlers[sig] = signal.signal(sig, _on_signal)
        except Exception:
            pass

    try:
        # Write through a temp file and rename: opening the target with "w" once left it
        # truncated when an exception landed mid-write.
        tmp = path + ".si-tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as fh:
                fh.write(new_text)
            os.replace(tmp, path)
        except Exception as exc:
            try:
                if os.path.exists(tmp):
                    os.unlink(tmp)
            except OSError:
                pass
            note("%s REFUSED target=%s reason=apply-failed %r" % (pid, target, exc))
            return False
        suite_ok, summary = run_suite()
        if suite_ok:
            # Own commit naming the proposal (auditor, via main 2026-12-17): a self-improvement
            # change that lands inside the runtime's periodic memory save cannot be audited.
            try:
                _git("add", "--", target)
                msg = "self-improve(%s): %s" % (pid, (prop.get("change", "") or "gated change")[:90])
                rc, out, err = _git("commit", "-m", msg)
                note("%s COMMIT rc=%d %s" % (pid, rc, (out or err).split("\n")[0][:160]))
            except Exception as exc:
                note("%s COMMIT failed: %r" % (pid, exc))
            sig = prop.get("signature")
            if sig:
                bdata = load_baseline()
                bdata.setdefault("accepted", {})[sig] = {
                    "accepted_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                    "proposal": pid,
                }
                save_baseline(bdata)
                note("%s BASELINE recorded signature=%r" % (pid, sig[:110]))
            note("%s ACCEPTED target=%s observed=%r change=%r proof=%r suite=%r"
                 % (pid, target, prop.get("observed", "")[:120], prop.get("change", "")[:120],
                    prop.get("proof", "")[:120], summary))
            return True
        _restore_once()
        note("%s REFUSED target=%s reason=suite-not-green suite=%r restored from %s"
             % (pid, target, summary, bdir))
        return False
    except BaseException:
        _restore_once()
        raise
    finally:
        for sig, handler in prev_handlers.items():
            try:
                signal.signal(sig, handler)
            except Exception:
                pass
        _lock_clear()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--plan", action="store_true")
    ap.add_argument("--run", action="store_true")
    ap.add_argument("--patch", default="")
    ap.add_argument("--observed", default="")
    ap.add_argument("--propose", action="store_true")
    ap.add_argument("--derive", action="store_true")
    ap.add_argument("--threshold", type=int, default=3)
    ap.add_argument("--rationale", default="")
    ap.add_argument("--proof", default="")
    args = ap.parse_args()

    if args.patch:
        # The session enqueues its own proposal here (owner via main 2026-12-17): the same checks
        # run at enqueue time, so a bad proposal is refused with a line instead of sitting in the
        # queue until a boot. The gate re-checks everything again before it writes anything.
        try:
            with open(args.patch, encoding="utf-8") as fh:
                patch_text = fh.read()
        except OSError as exc:
            note("PROPOSE REFUSED reason=cannot read patch %r" % (exc,))
            return 2
        declared = ""
        for line in patch_text.split("\n"):
            if line.startswith("+++ b/"):
                declared = line[len("+++ b/"):].strip()
                break
        ok, targets, why = check_patch_targets(patch_text, declared or None)
        if not ok:
            note("PROPOSE REFUSED target=%s reason=%s" % (",".join(targets) or "?", why))
            return 2
        queue = load_queue()
        if len(queue) >= MAX_PENDING:
            note("PROPOSE REFUSED reason=queue-full pending=%d max=%d" % (len(queue), MAX_PENDING))
            return 2
        pid = "si-%s" % time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
        path = os.path.join(WS, targets[0])
        try:
            with open(path, encoding="utf-8") as fh:
                new_text = fh.read()
        except OSError as exc:
            note("PROPOSE REFUSED reason=cannot read target %r" % (exc,))
            return 2
        applied = _apply_to_text(new_text, patch_text)
        if applied is None or applied == new_text:
            note("PROPOSE REFUSED target=%s reason=patch did not apply" % targets[0])
            return 2
        queue.append({
            "id": pid, "target": targets[0],
            "observed": args.observed or "(not given)",
            "change": args.rationale or "(not given)",
            "proof": args.proof or "(not given)",
            "patch": patch_text,
            # The gate writes new_text, so the enqueue step materialises it from the patch by
            # applying it to a copy: one code path decides what the file becomes.
            "new_text": applied,
        })
        save_queue(queue)
        note("PROPOSE QUEUED id=%s target=%s pending=%d observed=%r change=%r proof=%r"
             % (pid, targets[0], len(queue), (args.observed or "")[:100],
                (args.rationale or "")[:100], (args.proof or "")[:100]))
        return 0

    if args.derive:
        finding, why = derive(args.threshold)
        if not finding:
            note("idle reason=%s" % (why,))
            return 0
        prop, why2 = proposal_from_finding(finding)
        if not prop:
            note("idle reason=%s finding=%r count=%d owner=%s"
                 % (why2, finding["signature"][:80], finding["count"], finding["owner"]))
            return 0
        queue = load_queue()
        if len(queue) >= MAX_PENDING:
            note("idle reason=queue-full pending=%d" % len(queue))
            return 0
        ok_chk, chk_targets, chk_why = check_patch_targets(prop["patch"], prop.get("target"))
        if not ok_chk:
            note("DERIVED REFUSED target=%s reason=%s" % (",".join(chk_targets) or "?", chk_why))
            return 2
        queue.append(prop)
        save_queue(queue)
        note("DERIVED id=%s target=%s count=%d signature=%r quoted=%r"
             % (prop["id"], prop["target"], finding["count"], finding["signature"][:120],
                finding["quoted"]))
        if args.plan:
            print(json.dumps(prop, indent=1)[:2000])
        return 0

    queue = load_queue()
    if not queue:
        prop, why = first_proposal()
        if not prop:
            note("idle reason=%s" % (why or "no proposal available"))
            return 0
        queue = [prop]
        save_queue(queue)

    prop = queue[0]
    ok, targets, why = check_patch_targets(prop.get("patch", ""))
    if args.plan:
        print(json.dumps({"id": prop.get("id"), "target": prop.get("target"),
                          "targets": targets, "allowed": ok, "reason": why,
                          "observed": prop.get("observed"), "change": prop.get("change"),
                          "proof": prop.get("proof")}, indent=1))
        return 0
    if args.run:
        gate(prop)
        save_queue(queue[1:])
    return 0


if __name__ == "__main__":
    sys.exit(main())
