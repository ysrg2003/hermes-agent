"""sitecustomize: load the outbound language guard into every python that
starts with this directory on PYTHONPATH.

Why a sitecustomize and not a patch of upstream code: the gateway is a process
we do not own, and the guard must be live in it before the first message goes
out. Python imports sitecustomize automatically at interpreter startup when it
is importable, so putting this directory on PYTHONPATH is the one hook that
needs no change inside hermes itself.

Proof it loaded: it appends one line to
.hermes-memory/session-logs/guard-boot.log with the interpreter, whether
install() reported active, and which layers it patched. If that line is absent
in a session log, the guard did not load - that is the check, not a guess.

Any failure here is silent by design: a guard that breaks the process is worse
than a leak. The only trace of a failure is the log line saying so.
"""
import os
import sys


def _log_path():
    for base in (os.environ.get("HERMES_HOME"),
                 os.path.expanduser("~"),
                 "/opt/data",
                 os.getcwd()):
        if not base:
            continue
        p = os.path.join(base, "workspace", ".hermes-memory", "session-logs",
                         "guard-boot.log")
        if os.path.isdir(os.path.dirname(p)):
            return p
    return None


def _note(line):
    # GUARD_STDOUT=1 makes the note visible in a job log too, so the proof does
    # not depend on waiting for the session to end and the vault flush.
    #
    # STDERR, never stdout (owner via main 2026-12-16). A Hermes shell hook's stdout is a JSON
    # channel owned by Hermes: it reads what the hook prints there as the hook's result. This
    # note on stdout corrupted that channel on every hook run - "shell hook stdout was not valid
    # JSON (event=post_llm_call): guard-boot: ..." - which with the 30-minute heartbeat is 48
    # warnings a day in errors.log, burying real ones. Silence is the guard's right default on a
    # channel it does not own; stderr keeps the same visibility in a job log and cannot be
    # mistaken for a result.
    if os.environ.get("GUARD_STDOUT") == "1":
        try:
            sys.stderr.write(line.rstrip() + "\n")
            sys.stderr.flush()
        except Exception:
            pass
    path = _log_path()
    if not path:
        return
    try:
        with open(path, "a") as fh:
            fh.write(line.rstrip() + "\n")
    except Exception:
        pass


def _install():
    # 2026-12-12: install_guard.sh placed this file in the USER site
    # (/opt/data/.local/lib/python3.14/site-packages) because the venv site is
    # read-only for uid 1001. The old two candidates were "here" and its parent,
    # i.e. site-packages - so the import failed with "No module named
    # 'outbound_guard'" on every boot and the guard stayed inert. Look for the
    # module where the repo actually keeps it, and say what was tried.
    here = os.path.dirname(os.path.abspath(__file__))
    repo = os.environ.get("REPO_DIR") or "/opt/data/workspace"
    cands = [os.path.join(repo, "config"), os.path.join(os.getcwd(), "config"),
             here, os.path.dirname(here)]
    tried, found = [], None
    for cand in cands:
        tried.append(cand)
        if cand and os.path.isfile(os.path.join(cand, "outbound_guard.py")):
            found = cand
            if cand not in sys.path:
                sys.path.insert(0, cand)
            break
    if found is None:
        _note("guard-boot: outbound_guard.py not found, tried=%s" % (tried,))
    try:
        import outbound_guard
    except Exception as exc:
        _note("guard-boot: outbound_guard import failed: %s" % exc)
        return
    try:
        active = outbound_guard.install()
        report = getattr(outbound_guard, "LAST_REPORT", {})
        _note("guard-boot: interpreter=%s active=%s report=%s"
              % (sys.executable, active, report))
    except Exception as exc:
        _note("guard-boot: install failed: %s" % exc)


_install()
