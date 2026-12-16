#!/usr/bin/env bash
# Session browser, done the way a desktop does it (owner via main 2026-12-04).
#
# Why this file exists: the design doc claimed a persistent profile and a real
# browser; the code had mkdir plus --headless=new on Playwright's Chromium, so
# every run showed every site a brand-new device. That is what got a Google
# sign-in blocked (AGENTS.md log 11). This is the one entry point that makes
# the claim true:
#
#   browser.sh launch   restore the encrypted profile, start real Google Chrome
#                       HEADED on Xvfb, open CDP only so the toolset can attach
#   browser.sh save     tar the profile (minus caches), encrypt, push to the
#                       private vault repo (throttled, safe to call often)
#   browser.sh restore  decrypt that archive into the profile dir below
#
# Secrets: the profile is session cookies, so the archive lives in
# ysrg2003/hermes-agent-vault, AES-256 encrypted with BROWSER_PROFILE_KEY
# (GitHub Secret). Missing key = fresh profile, never a crash.
set -u
# One path variable each, derived from the image's HOME with the literal as the last
# fallback (owner via main 2026-12-16): a runner that exports HOME differently must not
# silently hand the browser a fresh profile.
PROFILE=${BROWSER_PROFILE_DIR:-${HOME:-/opt/data}/browser-profile}
VAULT_DIR=${HERMES_VAULT_DIR:-${HOME:-/opt/data}/hermes-vault}
ARCHIVE_REL=browser-profile/profile.tar.gz.enc
STAMP=/tmp/profile-save.stamp
SAVE_EVERY=${PROFILE_SAVE_SECONDS:-900}
DISPLAY_NUM=${BROWSER_DISPLAY_NUM:-99}
CDP_PORT=9222
LOG=/tmp/chrome.log

say() { echo "browser $*"; }

# The profile's state must be readable from the repo after the run. .hermes-memory/session-logs
# is NOT committed (0 files on main), so a receipt written there is invisible - which is how the
# profile question stayed unanswerable. .hermes-memory/memories IS committed, so the receipt goes
# there, one dated line per event.
state() {
  local f="${HERMES_WORKSPACE:-${HOME:-/opt/data}/workspace}/.hermes-memory/memories/browser-profile-state.md"
  mkdir -p "$(dirname "$f")" 2>/dev/null || return 0
  printf '%s | %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$*" >> "$f" 2>/dev/null || true
}

vault_ready() {
  [ -n "${HERMES_VAULT_PAT:-}" ] || { say "skip: HERMES_VAULT_PAT missing"; return 1; }
  if [ ! -d "$VAULT_DIR/.git" ]; then
    rm -rf "$VAULT_DIR"
    git clone -q "https://x-access-token:${HERMES_VAULT_PAT}@github.com/ysrg2003/hermes-agent-vault.git" "$VAULT_DIR" 2>/dev/null || return 1
  fi
  git -C "$VAULT_DIR" config user.name "Hermes Agent"
  git -C "$VAULT_DIR" config user.email "hermes-bot@users.noreply.github.com"
  git -C "$VAULT_DIR" pull -q --rebase -X ours 2>/dev/null || true
  return 0
}

do_restore() {
  [ -n "${BROWSER_PROFILE_KEY:-}" ] || { say "restore: BROWSER_PROFILE_KEY missing - fresh profile"; return 0; }
  vault_ready || { say "restore: vault unavailable - fresh profile"; return 0; }
  src="$VAULT_DIR/$ARCHIVE_REL"
  if [ ! -f "$src" ]; then
    if ls "$VAULT_DIR/$ARCHIVE_REL".part-* >/dev/null 2>&1; then
      cat "$VAULT_DIR/$ARCHIVE_REL".part-* > /tmp/profile-joined.enc && src=/tmp/profile-joined.enc
    else
      say "restore: no archive yet (first run)"; return 0
    fi
  fi
  mkdir -p "$PROFILE"
  if openssl enc -d -aes-256-cbc -pbkdf2 -pass env:BROWSER_PROFILE_KEY \
       -in "$src" 2>/dev/null | tar xzf - -C "$PROFILE" 2>/dev/null; then
    say "restore: OK ($(du -sh "$PROFILE" 2>/dev/null | cut -f1))"
  else
    say "restore: FAILED to decrypt/extract - fresh profile"
  fi
}

do_save() {
  [ -n "${BROWSER_PROFILE_KEY:-}" ] || { say "save: BROWSER_PROFILE_KEY missing"; return 1; }
  [ -d "$PROFILE" ] || { say "save: no profile dir at $PROFILE"; return 1; }
  now=$(date +%s); last=$(cat "$STAMP" 2>/dev/null || echo 0)
  if [ "${FORCE_SAVE:-0}" != "1" ] && [ $(( now - last )) -lt "$SAVE_EVERY" ]; then
    say "save: throttled (last save $(( now - last ))s ago)"; return 0
  fi
  echo "$now" > "$STAMP"
  vault_ready || { say "save: vault unavailable"; return 1; }
  mkdir -p "$VAULT_DIR/browser-profile"
  # Only the sign-in state is archived. Archiving the whole profile produced a 101.75 MB
  # file, over GitHub's 100 MB per-file limit, so every save was rejected by the remote
  # (2026-12-05, run 47526531102). Cookies plus the login database plus preferences are
  # what make a restored browser still signed in.
  # An array, not a space-separated string: "Local State" and "Login Data" contain
  # spaces, and unquoted expansion split them into fragments that tar then skipped
  # silently - which is how an 11,920-byte archive with no Local State got saved
  # (2026-12-05). Local State holds the key that lets Chrome decrypt the cookies.
  items=("Default/Network/Cookies" "Default/Cookies" "Local State" "Default/Preferences" \
         "Default/Login Data" "Default/Login Data For Account" "Default/Local Storage" \
         "Default/Session Storage" "Default/Web Data")
  if [ ! -f "$PROFILE/Local State" ] || { [ ! -f "$PROFILE/Default/Cookies" ] && [ ! -f "$PROFILE/Default/Network/Cookies" ]; }; then
    say "save: REFUSED - profile has no Local State or no Cookies; an archive of this would restore signed out"
    return 1
  fi
  rm -f "$VAULT_DIR/$ARCHIVE_REL"
  tar czf - -C "$PROFILE" --ignore-failed-read "${items[@]}" 2>/dev/null \
    | openssl enc -aes-256-cbc -pbkdf2 -salt -pass env:BROWSER_PROFILE_KEY \
      -out "$VAULT_DIR/$ARCHIVE_REL" || { say "save: encrypt failed"; return 1; }
  sz=$(stat -c %s "$VAULT_DIR/$ARCHIVE_REL" 2>/dev/null || echo 0)
  say "save: archive ${sz} bytes"
  if [ "$sz" -gt 95000000 ]; then
    say "save: over 95 MB - splitting into parts under the GitHub limit"
    rm -f "$VAULT_DIR/$ARCHIVE_REL".part-*
    split -b 45000000 -d -a 2 "$VAULT_DIR/$ARCHIVE_REL" "$VAULT_DIR/$ARCHIVE_REL.part-" || { say "save: split failed"; return 1; }
    rm -f "$VAULT_DIR/$ARCHIVE_REL"
  else
    rm -f "$VAULT_DIR/$ARCHIVE_REL".part-*
  fi
  cd "$VAULT_DIR" || return 1
  git add -A -- browser-profile 2>/dev/null
  if git diff --staged --quiet; then say "save: no change"; return 0; fi
  git commit -q -m "vault(browser): profile snapshot $(date -u +%Y-%m-%dT%H:%M:%SZ)"
  git pull -q --rebase -X ours 2>/dev/null || true
  push_out=$(git push origin main 2>&1); push_rc=$?
  printf '%s\n' "$push_out" | tail -20
  if [ "$push_rc" -eq 0 ]; then
    say "save: pushed ($(du -sh "$VAULT_DIR/browser-profile" 2>/dev/null | cut -f1))"
    state "save: pushed"
    return 0
  fi
  say "save: PUSH FAILED"
  state "save: PUSH FAILED"
  return 1
}

do_launch() {
  local bootlog="$HOME/workspace/.hermes-memory/session-logs/chrome-boot.log"
  mkdir -p "$(dirname "$bootlog")" 2>/dev/null || true
  # The restore result must be visible in the repo, not only in /tmp: the bootlog is committed
  # with the session, so a session that started on a fresh profile says so in writing. Without
  # this the profile question could only be answered by guesswork (Learning Log 11).
  local restore_out
  restore_out="$(do_restore 2>&1)"; printf '%s\n' "$restore_out" >>"$LOG" 2>&1 || true
  state "restore: $(printf '%s' "$restore_out" | tr '\n' ' ' | head -c 200)"
  mkdir -p "$PROFILE"

  local chrome_bin kind="google-chrome"
  chrome_bin=$(command -v google-chrome google-chrome-stable 2>/dev/null | head -1)
  [ -z "$chrome_bin" ] && [ -x /opt/google/chrome/chrome ] && chrome_bin=/opt/google/chrome/chrome
  if [ -z "$chrome_bin" ]; then
    chrome_bin=$(ls -d /ms-playwright/chromium-*/chrome-linux*/chrome "$HOME"/.cache/ms-playwright/chromium-*/chrome-linux*/chrome 2>/dev/null | head -1)
    kind=playwright-chromium
  fi

  # A real display, like a desktop session (Xvfb keeps no window manager).
  # Poll for the display's own socket instead of sleeping a guessed 2s: the socket is the
  # condition, the sleep was a guess. Ceiling 10s, and it continues either way
  # (docs/dynamic-values.md).
  pgrep -f "Xvfb :$DISPLAY_NUM" >/dev/null 2>&1 || Xvfb ":$DISPLAY_NUM" -screen 0 1280x900x24 >/tmp/xvfb.log 2>&1 &
  for _i in $(seq 1 10); do [ -S "/tmp/.X11-unix/X$DISPLAY_NUM" ] && break; sleep 1; done
  export DISPLAY=":$DISPLAY_NUM"

  # No extension, and nothing whose purpose is to defeat bot detection (owner via main
  # 2026-12-16): the buster captcha solver that used to load here is off. What stays is what
  # makes this an ordinary browser - a real headed Chrome, the persistent profile, the
  # locale and timezone, and a normal window size. If a site challenges us, we stop and say
  # so rather than working around it.
  local ext=""

  try_launch() {
    # shellcheck disable=SC2086
    nohup "$chrome_bin" --user-data-dir="$PROFILE" --remote-debugging-port=$CDP_PORT \
      --window-size=1280,900 --no-first-run --no-default-browser-check \
      --disable-dev-shm-usage $ext "$@" about:blank >>"$LOG" 2>&1 &
    local i
    for i in $(seq 1 15); do
      curl -sf "http://127.0.0.1:$CDP_PORT/json/version" >/dev/null 2>&1 && return 0
      sleep 2
    done
    return 1
  }

  local sandbox=on
  if ! try_launch; then
    pkill -f "user-data-dir=$PROFILE" 2>/dev/null; sleep 2
    sandbox=disabled
    try_launch --no-sandbox || true
  fi

  {
    echo "CHROME_BIN=$chrome_bin"
    echo "CHROME_KIND=$kind"
    echo "CHROME_SANDBOX=$sandbox"
    echo "DISPLAY=$DISPLAY"
    echo "RESTORE=${restore_out:-none}"
    "$chrome_bin" --version 2>&1 | head -1
    curl -s "http://127.0.0.1:$CDP_PORT/json/version" || echo "CDP NOT READY"
  } > "$bootlog" 2>&1
}

case "${1:-}" in
  restore) do_restore ;;
  save)    do_save ;;
  launch)  do_launch ;;
  *) echo "usage: $0 launch|save|restore"; exit 2 ;;
esac
