"""Alarm: shout on Telegram when a scheduled Hermes start produced no live session.

Owner 2026-12-05 via main: "if the Hermes session is not up within 30 minutes of a
scheduled start, it reports to me".

Runs from .github/workflows/watchdog.yml, a separate workflow file on its own
schedule, so the alarm still fires when hermes.yml itself is the thing that is stuck.

A run existing is NOT enough - that was exactly today's failure: the 08:00 run sat at
"Action required" and the 12:37 one could queue forever. For each scheduled start, at
start+30..45 minutes, the alarm fires unless the newest run since that start is
in_progress AND its gateway step has started, which is when the session can actually
talk to Telegram. One alert per slot: the slot is marked before the next check looks.

Nothing here starts, stops or edits a session. Read-only on Actions, plus one small
marker file so a slot never alerts twice.
"""
import base64
import datetime as dt
import json
import os
import urllib.error
import urllib.parse
import urllib.request

REPO = os.environ.get("GITHUB_REPOSITORY", "ysrg2003/hermes-agent")
WORKFLOW = "hermes.yml"
GH_TOKEN = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN", "")
TG_TOKEN = os.environ.get("TELEGRAM_TOKEN", "")
CHAT_ID = os.environ.get("MY_CHAT_ID", "")
RUNS_URL = f"https://github.com/{REPO}/actions/workflows/{WORKFLOW}"

# Scheduled starts in UTC: the 08:00 Cairo briefing (06:00) and the 6-hourly backup
# restart (12:37, 18:37, 00:37). Keep in sync with hermes.yml's cron.
STARTS = [(6, 0), (12, 37), (18, 37), (0, 37)]

# Wide enough that one 15-minute cron fire still lands inside it after GitHub's delay.
WINDOW_MIN = (30, 45)

# The step that starts the gateway container. Once it is in_progress the session is
# booting and will reach Telegram; if it never appears, the run is still stuck.
GATEWAY_STEP = "Run model router and live Hermes gateway"

MARKER_DIR = ".hermes-memory/watchdog"


def _request(url, method="GET", body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers={
        "Authorization": f"Bearer {GH_TOKEN}",
        "Accept": "application/vnd.github+json",
        "User-Agent": "hermes-watchdog",
        "Content-Type": "application/json",
    })
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, json.loads(r.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        return e.code, {}


def runs_since(start):
    """hermes.yml runs created at or after `start` (a UTC datetime)."""
    iso = start.strftime("%Y-%m-%dT%H:%M:%SZ")
    url = (f"https://api.github.com/repos/{REPO}/actions/workflows/{WORKFLOW}"
           f"/runs?created=%3E%3D{urllib.parse.quote(iso)}&per_page=10")
    status, data = _request(url)
    if status != 200:
        raise RuntimeError(f"runs API returned {status}")
    return [r for r in data.get("workflow_runs", [])
            if r.get("created_at", "") >= iso]


def run_up(run):
    """(is the session up, a short reason). A queued or waiting run is not up."""
    number = run.get("run_number") or run.get("id")
    state = run.get("status")
    if state != "in_progress":
        return False, f"التشغيل #{number} لسه {state} (مش بدأ)"
    status, data = _request(f"https://api.github.com/repos/{REPO}/actions/runs/{run['id']}/jobs")
    steps = []
    if status == 200:
        for job in data.get("jobs", []):
            steps += job.get("steps", [])
    gateway = [s for s in steps if s.get("name") == GATEWAY_STEP]
    if not gateway:
        return False, f"التشغيل #{number} شغال بس خطوة الـ gateway لسه ما ظهرتش"
    step = gateway[0]
    if step.get("status") in ("in_progress", "completed"):
        return True, f"التشغيل #{number} والـ gateway {step.get('status')}"
    return False, f"التشغيل #{number} والـ gateway لسه {step.get('status')}"


def slot_key(start):
    return start.strftime("%Y-%m-%dT%H%M")


def already_alerted(start):
    path = f"{MARKER_DIR}/alert-{slot_key(start)}.txt"
    status, _ = _request(f"https://api.github.com/repos/{REPO}/contents/{path}")
    return status == 200


def mark_alerted(start, text):
    path = f"{MARKER_DIR}/alert-{slot_key(start)}.txt"
    body = {
        "message": f"watchdog: alert for the {start.isoformat()} slot",
        "content": base64.b64encode((text + "\n").encode()).decode(),
    }
    status, _ = _request(f"https://api.github.com/repos/{REPO}/contents/{path}", "PUT", body)
    print(f"watchdog: marker for {slot_key(start)} -> {status}")
    return status in (200, 201)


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
    try:
        from zoneinfo import ZoneInfo
        return start.astimezone(ZoneInfo("Africa/Cairo")).strftime("%H:%M")
    except Exception:
        return start.strftime("%H:%M") + " UTC"


def check(now, runs_fn=runs_since, up_fn=run_up, alerted_fn=already_alerted,
          mark_fn=mark_alerted, send_fn=send_telegram):
    """Alert if a scheduled start's session is not up. Returns the alert text or None."""
    for hour, minute in STARTS:
        start = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        late = (now - start).total_seconds() / 60.0
        if not (WINDOW_MIN[0] <= late <= WINDOW_MIN[1]):
            continue
        if alerted_fn(start):
            print(f"watchdog: slot {slot_key(start)} already alerted, quiet")
            continue
        try:
            runs = runs_fn(start)
        except Exception as exc:  # noqa: BLE001 - a broken check must be visible
            print(f"watchdog: runs API failed for {slot_key(start)}: {exc}")
            continue
        if not runs:
            reason = "مفيش أي تشغيل اتعمل خالص بعد الميعاد"
            link = RUNS_URL
        else:
            newest = max(runs, key=lambda r: r.get("created_at", ""))
            up, reason = up_fn(newest)
            print(f"watchdog: slot {slot_key(start)} -> {reason}")
            if up:
                continue
            link = f"https://github.com/{REPO}/actions/runs/{newest.get('id')}"
        text = (
            f"⚠️ جلسة هيرمس مش شغالة بعد ٣٠ دقيقة من ميعاد البدء ({cairo_hhmm(start)} القاهرة).\n"
            f"{reason}\n"
            f"{link}"
        )
        send_fn(text)
        mark_fn(start, text)
        return text
    return None


def main():
    now = dt.datetime.now(dt.timezone.utc)
    if os.environ.get("WATCHDOG_FORCE") == "true":
        # Test path (manual dispatch only): prove the API reads and a real Telegram
        # delivery without pretending a session is missing.
        starts = [now.replace(hour=h, minute=m, second=0, microsecond=0) for h, m in STARTS]
        last = max([s for s in starts if s <= now], default=None)
        if last:
            try:
                runs = runs_since(last)
                print(f"watchdog: FORCE runs since {last.isoformat()}: {len(runs)}")
                if runs:
                    newest = max(runs, key=lambda r: r.get("created_at", ""))
                    print(f"watchdog: FORCE newest run -> {run_up(newest)}")
            except Exception as exc:  # noqa: BLE001
                print(f"watchdog: FORCE api FAILED: {exc}")
        sent = send_telegram("🧪 اختبار تنبيه هيرمس: القناة شغالة. (مش إنذار حقيقي)")
        print(f"watchdog: FORCE telegram sent={sent}")
        return
    result = check(now)
    print("watchdog: alert sent" if result else "watchdog: nothing due")


if __name__ == "__main__":
    main()
