#!/usr/bin/env python3
"""Offline proofs for the credential-free Google connector. No network, no account."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import google_public as G  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else " " + str(detail)))
    if not cond:
        FAILS.append(name)


ICS = """BEGIN:VCALENDAR
BEGIN:VEVENT
SUMMARY:Standup
DTSTART;VALUE=DATE:20261214
DTEND;VALUE=DATE:20261215
LOCATION:Cairo
END:VEVENT
BEGIN:VEVENT
SUMMARY:Weekly review
DTSTART:20261215T090000Z
RRULE:FREQ=WEEKLY;COUNT=4
END:VEVENT
END:VCALENDAR
"""

ev = G.parse_ics(ICS)
check("two events parsed", len(ev) == 2, ev)
check("summary and start read", ev[0]["summary"] == "Standup" and ev[0]["start"] == "20261214", ev[0])
check("recurrence is flagged, not expanded", ev[1]["recurring"] is True and len(ev) == 2, ev[1])
check("folded lines unfold", len(G.parse_ics(ICS.replace("SUMMARY:Standup", "SUMMARY:Stand\r\n up"))) == 2)

r = G.fetch_ics("https://example.invalid/feed.ics")
check("a dead feed degrades to a reason", r["ok"] is False and bool(r["reason"]), r)
check("a dead feed still names its source", r["source"] == G.PUBLIC and r["url"].endswith(".ics"))

d = G.fetch_doc("https://example.com/nope")
check("a non-Google link is refused by shape", d["ok"] is False and d["reason"] == "unrecognised_link", d)

doc_url = "https://docs.google.com/document/d/1AbCdEfGhIjKlMnOpQrStUvWxYz0123456789abcdef/edit"
check("a Doc url is recognised", bool(G.DOC_ID.search(doc_url)))
sheet_url = "https://docs.google.com/spreadsheets/d/1AbCdEfGhIjKlMnOpQrStUvWxYz0123456789abcdef/edit"
check("a Sheet url is recognised", bool(G.SHEET_ID.search(sheet_url)))

rendered = G.render({"ok": False, "reason": "not_public", "url": "https://x/y"})
check("a failure says nothing was read", "nothing was read" in rendered, rendered)
ok_render = G.render({"ok": True, "url": "https://x/feed.ics", "count": 1,
                      "events": [{"start": "20261214", "summary": "Standup", "recurring": False}]})
check("a success labels the source as a public link", "[public link, not his account]" in ok_render, ok_render)
check("a success never claims to be his account", "account" in ok_render and "not his account" in ok_render)

print()
if FAILS:
    print("%d FAILED: %s" % (len(FAILS), ", ".join(FAILS)))
    sys.exit(1)
print("all cases pass")
