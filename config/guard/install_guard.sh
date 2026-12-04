#!/usr/bin/env bash
# Put the outbound language guard in front of the gateway's first message.
#
# Why a copy and not an env var: the `hermes` wrapper resets PYTHONPATH to
# /opt/hermes plus the venv site-packages before it starts python, so anything
# we export is dropped. Python imports sitecustomize automatically at startup
# when it is importable, so the guard only needs to be placed on one of those
# two paths. Last resort is a .pth shim in the venv, which runs the install
# itself (a .pth line that starts with "import " is executed).
#
# Proof, not assumption: this writes GUARD_PLACED=<path> (or none) to
# session-logs/guard-boot.log, and sitecustomize writes its own guard-boot line
# with the interpreter and whether install() came back active. If guard-boot.log
# has no line from the gateway interpreter, the guard is NOT live.
set -u
REPO_DIR="${REPO_DIR:-/opt/data/workspace}"
GUARD_DIR="$REPO_DIR/config/guard"
LOG_DIR="${HOME:-/opt/data}/workspace/.hermes-memory/session-logs"
mkdir -p "$LOG_DIR" 2>/dev/null || true
LOG="$LOG_DIR/guard-boot.log"

placed=""
if [ -f "$GUARD_DIR/sitecustomize.py" ]; then
  for dest in /opt/hermes/sitecustomize.py \
              /opt/hermes/.venv/lib/python3.14/site-packages/sitecustomize.py; do
    if cp "$GUARD_DIR/sitecustomize.py" "$dest" 2>/dev/null; then placed="$dest"; break; fi
  done
  if [ -z "$placed" ]; then
    for sp in /opt/hermes/.venv/lib/python3.14/site-packages; do
      if printf 'import sys; sys.path.insert(0, "%s"); import outbound_guard; outbound_guard.install()\n' \
           "$REPO_DIR/config" > "$sp/hermes_outbound_guard.pth" 2>/dev/null; then
        placed="$sp/hermes_outbound_guard.pth"; break
      fi
    done
  fi
fi
echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) | GUARD_PLACED=${placed:-none}" >> "$LOG"
echo "GUARD_PLACED=${placed:-none}"

# Positive self-test, printed to the job log so the proof is visible live:
# start a python exactly the way the `hermes` wrapper does (same interpreter,
# same PYTHONPATH) and let sitecustomize speak. If GUARD_SELFTEST appears with
# active=True, the hook that guards the gateway is in place in that interpreter.
SITE="/opt/hermes/.venv/lib/python3.14/site-packages"
if [ -x /opt/hermes/.venv/bin/python3 ]; then
  GUARD_STDOUT=1 PYTHONPATH="/opt/hermes:$SITE" /opt/hermes/.venv/bin/python3 \
    -c "print('GUARD_SELFTEST_OK')" 2>&1 | sed 's/^/GUARD_SELFTEST: /'
fi
[ -n "$placed" ] || exit 1
