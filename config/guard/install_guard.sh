#!/usr/bin/env bash
# Put the outbound guard in front of the gateway's first message.
#
# 2026-12-12: guard-boot.log had 39 lines and every one said GUARD_PLACED=none.
# The copy targets were hardcoded to python3.14 site-packages and /opt/hermes,
# and the script never said WHY a copy failed, so a guard that never loaded
# looked the same as a guard that loaded and did nothing. This version asks the
# runtime for its own site dirs, tries the user site as a fallback, and writes
# the reason for every attempt into guard-boot.log.
set -u
REPO_DIR="${REPO_DIR:-/opt/data/workspace}"
GUARD_DIR="$REPO_DIR/config/guard"
LOG_DIR="${HOME:-/opt/data}/workspace/.hermes-memory/session-logs"
mkdir -p "$LOG_DIR" 2>/dev/null || true
LOG="$LOG_DIR/guard-boot.log"
note() { echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) | $*" >> "$LOG"; }

PYBIN=""
for cand in /opt/hermes/.venv/bin/python3 /opt/hermes/.venv/bin/python python3; do
  if [ -x "$cand" ] || command -v "$cand" >/dev/null 2>&1; then PYBIN="$cand"; break; fi
done

note "guard-install: user=$(id -un 2>/dev/null || echo '?') uid=$(id -u 2>/dev/null || echo '?') repo=$REPO_DIR python=${PYBIN:-none}"

if [ ! -f "$GUARD_DIR/sitecustomize.py" ]; then
  note "GUARD_PLACED=none reason=sitecustomize-missing-at-$GUARD_DIR"
  echo "GUARD_PLACED=none reason=sitecustomize missing"
  exit 1
fi

SITES=""
if [ -n "$PYBIN" ]; then
  SITES=$("$PYBIN" - <<'PY' 2>/dev/null
import site
paths = []
try:
    paths += [p for p in site.getsitepackages() if p]
except Exception:
    pass
try:
    paths.append(site.getusersitepackages())
except Exception:
    pass
seen = []
for p in paths:
    if p not in seen:
        seen.append(p)
print("\n".join(seen))
PY
)
fi
SITES="$(printf '%s\n/opt/hermes\n/opt/hermes/.venv/lib/python3.14/site-packages\n' "$SITES" | awk 'NF' | awk '!seen[$0]++')"

placed=""
for sp in $SITES; do
  mkdir -p "$sp" 2>/dev/null || true
  if cp "$GUARD_DIR/sitecustomize.py" "$sp/sitecustomize.py" 2>/dev/null; then
    placed="$sp/sitecustomize.py"; break
  fi
  if printf 'import sys; sys.path.insert(0, "%s"); import outbound_guard; outbound_guard.install()\n' \
       "$REPO_DIR/config" > "$sp/hermes_outbound_guard.pth" 2>/dev/null; then
    placed="$sp/hermes_outbound_guard.pth"; break
  fi
  note "guard-install: could not write to $sp (copy and .pth both failed)"
done

if [ -n "$placed" ]; then
  note "GUARD_PLACED=$placed"
else
  note "GUARD_PLACED=none reason=no-writable-site-dir tried=$(echo $SITES | tr '\n' ' ')"
fi
echo "GUARD_PLACED=${placed:-none}"

if [ -n "$PYBIN" ]; then
  GUARD_STDOUT=1 "$PYBIN" -c "print('GUARD_SELFTEST_OK')" 2>&1 | sed 's/^/GUARD_SELFTEST: /' >> "$LOG"
fi
[ -n "$placed" ] || exit 1
