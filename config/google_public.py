#!/usr/bin/env python3
"""The credential-free Google connector: public links only.

What this can read, with no account, no OAuth and no consent:
  * a public Google Calendar .ics feed (its "public address in iCal format")
  * a Google Doc shared with "anyone with the link" (exported as text)
  * a Drive file shared by link that is really a Doc/Sheet export

What it cannot read, ever, without a sign-in he has ruled out: his private Gmail, his private
calendar, a doc that is not shared. That is not a limitation to work around; it is the boundary.

Two rules this module keeps, because getting them wrong is worse than returning nothing:
  1. Every result says where it came from, as `source: "public_link"` plus the URL, so nobody
     can mistake public data for his account.
  2. A dead, revoked or never-public link degrades to a short reason, never to an exception and
     never to invented content.

Usage:
  python3 config/google_public.py ics  <feed-url>
  python3 config/google_public.py doc  <doc-url>
"""
import json
import re
import sys
import urllib.error
import urllib.request

UA = "hermes-google-public/1.0 (+https://github.com/ysrg2003/hermes-agent)"
TIMEOUT = 25
PUBLIC = "public_link"


def _get(url, timeout=TIMEOUT):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read().decode("utf-8", "replace"), None
    except urllib.error.HTTPError as e:
        # 401/403/404 all mean the same thing to a caller: this link is not readable publicly.
        return e.code, "", {401: "not_public", 403: "not_public", 404: "not_found"}.get(e.code, "http_%d" % e.code)
    except Exception as e:
        return 0, "", "unreachable_%s" % type(e).__name__


def _unfold(text):
    return re.sub(r"\r?\n[ \t]", "", text or "")


def parse_ics(text, limit=200):
    """Events from an iCalendar body, with no third-party library.

    Only the fields a person would want in a brief: when, what, where. Recurrence rules are
    reported as a flag rather than expanded, because expanding them without a full RRULE engine
    would produce invented occurrences.
    """
    events = []
    for block in re.findall(r"BEGIN:VEVENT(.*?)END:VEVENT", _unfold(text), re.S):
        def field(name):
            m = re.search(r"^%s[^:]*:(.*)$" % name, block, re.M)
            return m.group(1).strip() if m else ""
        ev = {
            "summary": field("SUMMARY"),
            "start": field("DTSTART"),
            "end": field("DTEND"),
            "location": field("LOCATION"),
            "recurring": bool(re.search(r"^RRULE", block, re.M)),
        }
        if ev["summary"] or ev["start"]:
            events.append(ev)
        if len(events) >= limit:
            break
    return events


def fetch_ics(url, limit=200):
    status, body, err = _get(url)
    if err or not body.strip():
        return {"ok": False, "source": PUBLIC, "url": url, "reason": err or "empty_body"}
    if "BEGIN:VCALENDAR" not in body:
        return {"ok": False, "source": PUBLIC, "url": url, "reason": "not_an_ics"}
    events = parse_ics(body, limit)
    return {"ok": True, "source": PUBLIC, "url": url, "count": len(events), "events": events}


DOC_ID = re.compile(r"/document/d/([a-zA-Z0-9_-]{20,})")
SHEET_ID = re.compile(r"/spreadsheets/d/([a-zA-Z0-9_-]{20,})")


def fetch_doc(url, max_chars=20000):
    """A link-shared Google Doc or Sheet, exported as plain text.

    The export endpoints answer a link-shared file with no credentials. A file that is not
    shared answers 401/403, which is reported as not_public rather than guessed at.
    """
    m = DOC_ID.search(url)
    kind, export = ("doc", "https://docs.google.com/document/d/%s/export?format=txt") if m else (None, None)
    if not m:
        m = SHEET_ID.search(url)
        kind, export = ("sheet", "https://docs.google.com/spreadsheets/d/%s/export?format=csv") if m else (kind, export)
    if not m:
        return {"ok": False, "source": PUBLIC, "url": url, "reason": "unrecognised_link"}
    status, body, err = _get(export % m.group(1))
    if err or not body.strip():
        return {"ok": False, "source": PUBLIC, "url": url, "kind": kind, "reason": err or "empty_body"}
    return {"ok": True, "source": PUBLIC, "url": url, "kind": kind,
            "chars": len(body), "text": body[:max_chars]}


def render(result):
    """One short block, always naming the public source, never implying it is his account."""
    if not result.get("ok"):
        return "public link unusable (%s): %s\nnothing was read from it." % (result.get("reason"), result.get("url"))
    head = "[public link, not his account] %s" % result["url"]
    if result.get("kind"):
        return head + "\n" + (result.get("text") or "")[:800]
    lines = [head, "%d event(s):" % result.get("count", 0)]
    for ev in (result.get("events") or [])[:10]:
        lines.append("  - %s | %s%s" % (ev.get("start"), ev.get("summary"),
                                        " (recurring)" if ev.get("recurring") else ""))
    return "\n".join(lines)


def main(argv):
    if len(argv) < 3 or argv[1] not in ("ics", "doc"):
        print(__doc__.strip().split("\n\n")[0])
        print("usage: google_public.py ics|doc <url>")
        return 2
    res = fetch_ics(argv[2]) if argv[1] == "ics" else fetch_doc(argv[2])
    print(render(res))
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
