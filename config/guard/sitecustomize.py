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
    if os.environ.get("GUARD_STDOUT") == "1":
        try:
            sys.stdout.write(line.rstrip() + "\n")
            sys.stdout.flush()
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
    here = os.path.dirname(os.path.abspath(__file__))
    parent = os.path.dirname(here)
    for cand in (parent, here):
        if cand not in sys.path:
            sys.path.insert(0, cand)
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
