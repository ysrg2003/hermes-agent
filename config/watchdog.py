"""Alarm: shout on Telegram when a scheduled Hermes start produced no session.

Owner 2026-12-05 via main: "if the Hermes session is not up within 30 minutes of
a scheduled start, it reports to me".

Runs from .github/workflows/watchdog.yml, a separate workflow file on its own
schedule, so the alarm still fires when hermes.yml itself is the thing that is
stuck (waiting for "Approve and run", a failed run, or a dark 08:00).

Rule: for each scheduled start, at start+30..40 minutes, if no hermes.yml run
was created at or after that start, send one Telegram message with the run link.
"""
import datetime as dt
import json
import os
import urllib.parse
import urllib.request

REPO = os.environ.get("GITHUB_REPOSITORY", "ysrg2003/hermes-agent")
WORKFLOW = "hermes.yml"
GH_TOKEN = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN", "")
TG_TOKEN = os.environ.get("TELEGRAM_TOKEN", "")
CHAT_ID = os.environ.get("MY_CHAT_ID", "")
RUNS_URL = f"https://github.com/{REPO}/actions/workflows/{WORKFLOW}"

# Scheduled starts in UTC: the 08:00 Cairo briefing (06:00) and the 6-hourly
# backup restart (12:37, 18:37, 00:37). Keep in sync with hermes.yml's cron.
STARTS = [(6, 0), (12, 37), (18, 37), (0, 37)]

WINDOW_MIN = (30, 40)


def _get_json(url):
    req = urllib.request.Request(url, headers={
        "Authorization": f"Bearer {GH_TOKEN}",
        "Accept": "application/vnd.github+json",
        "User-Agent": "hermes-watchdog",
    })
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.load(r)


def runs_since(start):
    """hermes.yml runs created at or after `start` (a UTC datetime)."""
    iso = start.strftime("%Y-%m-%dT%H:%M:%SZ")
    url = (f"https://api.github.com/repos/{REPO}/actions/workflows/{WORKFLOW}"
           f"/runs?created=%3E%3D{urllib.parse.quote(iso)}&per_page=10")
    data = _get_json(url)
    return [r for r in data.get("workflow_runs", [])
            if r.get("created_at", "") >= iso]


def send_telegram(text):
    if not (TG_TOKEN and CHAT_ID):
        print("watchdog: no telegram credentials, alert text was:\n" + text)
        return False
    body = urllib.parse.urlencode({
        "chat_id": CHAT_ID,
        "text": text,
        "disable_web_page_preview": "true",
    }).encode()
    req = urllib.request.Request(f"https://api.telegram.org/bot{TG_TOKEN}/sendMessage", data=body)
    with urllib.request.urlopen(req, timeout=20) as r:
        print(f"watchdog: telegram sendMessage -> {r.status}")
    return True


def cairo_hhmm(start):
    """The scheduled start shown in the owner's timezone."""
    try:
        from zoneinfo import ZoneInfo
        return start.astimezone(ZoneInfo("Africa/Cairo")).strftime("%H:%M")
    except Exception:
        return start.strftime("%H:%M") + " UTC"


def check(now, runs_fn=runs_since, send_fn=send_telegram):
    """Return the alert text if one is due for `now`, else None."""
    for hour, minute in STARTS:
        start = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        late = (now - start).total_seconds() / 60.0
        if not (WINDOW_MIN[0] <= late <= WINDOW_MIN[1]):
            continue
        found = runs_fn(start)
        print(f"watchdog: start {start.isoformat()} late={late:.0f}min runs_since_start={len(found)}")
        if found:
            continue
        text = (
            f"⚠️ جلسة هيرمس ما قامتش خلال ٣٠ دقيقة من ميعاد البدء ({cairo_hhmm(start)} القاهرة).\n"
            "غالبًا التشغيل واقف مستني موافقة أو فشل قبل ما يبدأ.\n"
            f"{RUNS_URL}"
        )
        send_fn(text)
        return text
    return None


def main():
    now = dt.datetime.now(dt.timezone.utc)
    if os.environ.get("WATCHDOG_FORCE") == "true":
        # Test path (manual dispatch only): prove both halves of the alarm work
        # - the API query and a real Telegram delivery - without pretending a
        # session is missing. The message says it is a test.
        starts = [now.replace(hour=h, minute=m, second=0, microsecond=0) for h, m in STARTS]
        last = max([s for s in starts if s <= now], default=None)
        try:
            found = runs_since(last) if last else []
            print(f"watchdog: FORCE api ok, runs since {last.isoformat() if last else '-'}: {len(found)}")
        except Exception as exc:  # noqa: BLE001 - report, never hide
            print(f"watchdog: FORCE api FAILED: {exc}")
        sent = send_telegram("🧪 اختبار تنبيه هيرمس: القناة شغالة. (مش إنذار حقيقي)")
        print(f"watchdog: FORCE telegram sent={sent}")
        return
    result = check(now)
    if result is None:
        print("watchdog: nothing due")
    else:
        print("watchdog: alert sent")


if __name__ == "__main__":
    main()
