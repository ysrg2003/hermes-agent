#!/bin/bash
# One-time sign-in onboarding (owner 55548278, design knowledge/browser_session_design.md 53207876).
#
# The problem: Hermes's browser lives in a remote container - the user cannot
# type a password into it. The solution: run a HEADED chromium on a virtual
# display (Xvfb), share it over VNC, wrap it in the noVNC web client, and
# publish it through a cloudflared quick tunnel. The user opens ONE https
# link on his phone, sees the real Google/site page, types his credentials
# himself - no password ever enters Telegram. The session lands in the SAME
# persistent profile (/opt/data/browser-profile) the headless browser uses,
# so every later session is already signed in.
#
# Usage:  config/onboarding_browser.sh [start-url]     (default: Google sign-in)
# Prints: ONBOARDING_URL=<public noVNC link> - send THIS to the user.
# Stop:   config/onboarding_browser.sh stop
set -uo pipefail

PROFILE=/opt/data/browser-profile
DISPLAY_NUM=99
VNC_PORT=5900
WEB_PORT=6080
PIDFILE=/tmp/onboarding.pids

if [ "${1:-}" = "stop" ]; then
  [ -f "$PIDFILE" ] && kill $(cat "$PIDFILE") 2>/dev/null; rm -f "$PIDFILE"
  echo "onboarding stopped"
  exit 0
fi

START_URL="${1:-https://accounts.google.com/}"

# The headless browser holds a SingletonLock on the profile - release it first.
pkill -f "user-data-dir=$PROFILE" 2>/dev/null && sleep 3
mkdir -p "$PROFILE"

Xvfb ":$DISPLAY_NUM" -screen 0 1280x900x24 &
XVFB_PID=$!
sleep 2
x11vnc -display ":$DISPLAY_NUM" -forever -nopw -localhost -rfbport "$VNC_PORT" >/tmp/onboarding-x11vnc.log 2>&1 &
VNC_PID=$!
websockify --web /usr/share/novnc "$WEB_PORT" "localhost:$VNC_PORT" >/tmp/onboarding-web.log 2>&1 &
WEB_PID=$!

CHROME_BIN=$(ls -d /ms-playwright/chromium-*/chrome-linux*/chrome "$HOME"/.cache/ms-playwright/chromium-*/chrome-linux*/chrome 2>/dev/null | head -1)
[ -z "$CHROME_BIN" ] && CHROME_BIN=$(command -v chromium chromium-browser google-chrome 2>/dev/null | head -1)
DISPLAY=":$DISPLAY_NUM" "$CHROME_BIN" --no-sandbox --disable-dev-shm-usage \
  --user-data-dir="$PROFILE" --start-maximized "$START_URL" >/tmp/onboarding-chrome.log 2>&1 &
CHROME_PID=$!

cloudflared tunnel --url "http://localhost:$WEB_PORT" --no-autoupdate >/tmp/onboarding-tunnel.log 2>&1 &
TUN_PID=$!

URL=""
for _ in $(seq 1 30); do
  URL=$(grep -oE 'https://[a-z0-9-]+\.trycloudflare\.com' /tmp/onboarding-tunnel.log | head -1)
  [ -n "$URL" ] && break
  sleep 2
done

if [ -z "$URL" ]; then
  echo "ONBOARDING_ERROR: tunnel did not come up - see /tmp/onboarding-tunnel.log"
  kill $XVFB_PID $VNC_PID $WEB_PID $CHROME_PID $TUN_PID 2>/dev/null
  exit 1
fi

echo "$XVFB_PID $VNC_PID $WEB_PID $CHROME_PID $TUN_PID" > "$PIDFILE"
echo "ONBOARDING_URL=$URL/vnc.html?autoconnect=true&resize=scale"
