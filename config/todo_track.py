#!/usr/bin/env python3
"""To-do tracker: mark each to-do item done from EVIDENCE, and block the ones that are not.

Owner directive via main, 2026-12-05: the executor must not be able to skip an item,
however small. So an item is never closed by the agent saying it is done: each leaf in
todo.json carries a machine check, and this script runs it. A leaf whose check cannot
pass stays OPEN, and the runner refuses to report the project as done while anything
is open (it sends one targeted repair pass first, then fails with the list).

Checks (todo.json "check" field):
  file:PATH     PATH exists under --dir (screenshots, FACTS.md, evidence notes)
  seo:LABEL     the line of config/seo_check.py whose text contains LABEL is PASS/WARN
  motion        every "motion:" line of seo_check is PASS
  layout        the four layout lines are PASS (no sideways scroll 390/1280, first
                screen text, theme switch on-screen at 390px)
  url           the published URL answers 200
  psi           PageSpeed Insights (the official measurement) gives 100 in all four
                categories, mobile AND desktop. Runs config/psi_check.py, which calls
                the PSI API - the same Lighthouse engine pagespeed.web.dev uses - so
                the runner measures the owner's standard itself instead of trusting a
                screenshot. `psi:mobile` or `psi:desktop` restricts it to one strategy.

Usage:
  python3 config/todo_track.py todo.json --url https://... [--dir projects/slug]
          [--facts FACTS.md] [--out todo.json] [--quiet]

Exit: 0 all items done | 3 open/failed items remain (listed) | 2 nothing to track
"""
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
# Owner-measured evidence: PSI is taken in a real browser by the owner/main (standing rule)
# and a 390px screenshot needs one too. The runner cannot produce either, so these leaves
# are reported as MANUAL and do not fail the run; everything else must prove itself.
# Empty on purpose (owner via main, 2026-12-05 13:57): the run environment can take its own
# screenshots with headless Chrome, so no leaf is "browser-measured" any more. Kept as a tuple
# so a genuinely human-only check can be declared again without reshaping the code.
MANUAL_PREFIXES = ()
LAYOUT_KEYS = ["no sideways scroll at phone", "first screen shows text at phone",
               "theme switch visible and on-screen", "no sideways scroll at desktop",
               "first screen shows text at desktop"]


def http_ok(url, tries=1):
    for _ in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "hermes-todo-track/1"})
            with urllib.request.urlopen(req, timeout=25) as r:
                if r.status == 200:
                    return True, str(r.status)
        except urllib.error.HTTPError as e:
            last = str(e.code)
            return False, last
        except Exception as e:  # noqa: BLE001
            last = type(e).__name__
    return False, last


def run_psi(url, strategy=""):
    """Run config/psi_check.py and return (rc, text)."""
    cmd = [sys.executable, os.path.join(HERE, "psi_check.py"), "--url", url]
    if strategy:
        cmd += ["--strategies", strategy]
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=900)
    except Exception as e:  # noqa: BLE001
        return 2, "", "%s: %s" % (type(e).__name__, e)
    return out.returncode, out.stdout + out.stderr, ""


def run_seo(url, facts):
    cmd = [sys.executable, os.path.join(HERE, "seo_check.py"), url]
    if facts:
        cmd += ["--facts", facts]
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
        return p.stdout + p.stderr
    except Exception as e:  # noqa: BLE001
        return f"FAIL  seo_check could not run ({type(e).__name__})"


def parse_seo(text):
    rows = []
    for ln in text.splitlines():
        parts = ln.split(None, 1)
        if len(parts) == 2 and parts[0] in ("PASS", "WARN", "FAIL"):
            body = parts[1].strip()
            # seo_check prints "<label>  [detail]"; match on the label only, or one
            # label's detail can hijack another label's lookup (JSON-LD lists the
            # type names in its detail).
            label = re.split(r"\s{2,}\[", body)[0].strip()
            rows.append((parts[0], body, label))
    return rows


def main():
    args = sys.argv[1:]
    if not args:
        print("usage: todo_track.py todo.json --url URL [--dir D] [--facts F]")
        return 2
    path = args[0]
    url = args[args.index("--url") + 1] if "--url" in args else ""
    d = args[args.index("--dir") + 1] if "--dir" in args else "."
    facts = args[args.index("--facts") + 1] if "--facts" in args else ""
    out = args[args.index("--out") + 1] if "--out" in args else path
    quiet = "--quiet" in args
    if not os.path.exists(path):
        print(f"TRACK: no todo.json at {path} - nothing to track (gate did not run)")
        return 2
    data = json.load(open(path, encoding="utf-8"))
    items = data["items"]

    seo_text = run_seo(url, facts) if url else ""
    seo_rows = parse_seo(seo_text)

    def seo_lookup(label):
        lab = label.lower()
        for st, txt, l in seo_rows:
            if lab in l.lower():
                return st, txt
        for st, txt, l in seo_rows:
            if lab in txt.lower():
                return st, txt
        return "MISSING", ""

    for it in items:
        if it["children"]:
            continue
        ck = it.get("check", "")
        st, note = "open", ""
        if ck.startswith(MANUAL_PREFIXES):
            it["status"] = "manual"
            it["note"] = "بيتقاس في المتصفح بعد النشر (PSI / سكرين شوت 390)"
            continue
        if ck.startswith("file:"):
            rel = ck.split(":", 1)[1]
            full = rel if os.path.isabs(rel) else os.path.join(d, rel)
            st = "done" if os.path.exists(full) and os.path.getsize(full) > 0 else "open"
            note = rel if st == "open" else ""
        elif ck.startswith("seo:"):
            label = ck.split(":", 1)[1]
            r, txt = seo_lookup(label)
            if r in ("PASS", "WARN"):
                st, note = "done", ("WARN: " + txt[:90] if r == "WARN" else "")
            elif r == "FAIL":
                st, note = "failed", txt[:110]
            else:
                st, note = "failed", f"seo_check has no line for '{label}'"
        elif ck == "motion":
            mrows = [(r[0], r[1]) for r in seo_rows if r[2].lower().startswith("motion:")]
            bad = [t for r, t in mrows if r == "FAIL"]
            if not mrows:
                st, note = "failed", "seo_check produced no motion lines"
            elif bad:
                st, note = "failed", "; ".join(b[:60] for b in bad)
            else:
                st = "done"
        elif ck == "layout":
            bad = []
            for k in LAYOUT_KEYS:
                r, t = seo_lookup(k)
                if r == "FAIL":
                    bad.append(t[:60])
            st = "done" if not bad else "failed"
            note = "; ".join(bad)
        elif ck == "psi" or ck.startswith("psi:"):
            if not url:
                st, note = "failed", "no --url given, PSI cannot be measured"
            else:
                strat = ck.split(":", 1)[1] if ":" in ck else ""
                rc, pout, perr = run_psi(url, strat)
                for line in pout.splitlines():
                    if line.startswith("PSI "):
                        print("  " + line)
                fails = [l for l in pout.splitlines()
                         if l.startswith("PSI-FAIL") or l.startswith("PSI-UNMEASURED")]
                if rc == 0:
                    st = "done"
                elif fails:
                    st, note = "failed", "; ".join(f[:70] for f in fails[:3])
                elif rc == 2:
                    # Not a page failure: the runner could not reach PSI (HTTP 429 on the
                    # unkeyed API, or no network). Leaving it open is honest - the run is
                    # not called done on a number nobody measured - and the note says what
                    # to do (measure it in a real browser).
                    st, note = "open", ("PSI ما اتقاسش من المشغّل: " + (perr or "unreachable"))[:110]
                else:
                    st, note = "failed", (perr or "psi_check could not measure the page")[:110]
        elif ck == "url":
            ok, code = http_ok(url) if url else (False, "no --url given")
            st, note = ("done", "") if ok else ("failed", f"HTTP {code}")
        else:
            st, note = "open", ck or "no check"
        it["status"] = st
        it["note"] = note

    # roll parents up from their children
    by_id = {i["id"]: i for i in items}
    for it in sorted(items, key=lambda x: -x["depth"]):
        if not it["children"]:
            continue
        kids = [by_id[c] for c in it["children"] if c in by_id]
        if all(k["status"] in ("done", "manual") for k in kids):
            it["status"] = "done"
        elif any(k["status"] == "failed" for k in kids):
            it["status"] = "failed"
        else:
            it["status"] = "open"
        it.pop("note", None)

    leaves = [i for i in items if not i["children"]]
    done = [i for i in leaves if i["status"] == "done"]
    openl = [i for i in leaves if i["status"] == "open"]
    failed = [i for i in leaves if i["status"] == "failed"]
    manual = [i for i in leaves if i["status"] == "manual"]
    data["status"] = {"done": len(done), "open": len(openl), "failed": len(failed),
                      "manual": len(manual),
                      "total": len(leaves), "checked_at": __import__("datetime").datetime.utcnow().isoformat(timespec="seconds") + "Z"}
    json.dump(data, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)

    if not quiet:
        for i in failed:
            print(f"FAILED  {i['id']}  {i['title']}  <- {i.get('note', '')}")
        for i in openl:
            print(f"OPEN    {i['id']}  {i['title']}  <- {i.get('note', '')}")
    for i in manual:
        print(f"MANUAL  {i['id']}  {i['title']}  <- {i.get('note', '')}")
    print(f"TRACK: {len(done)}/{len(leaves)} done, {len(openl)} open, {len(failed)} failed, "
          f"{len(manual)} manual (browser-measured)")
    return 0 if not (openl or failed) else 3


if __name__ == "__main__":
    sys.exit(main())
