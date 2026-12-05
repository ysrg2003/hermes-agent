#!/usr/bin/env python3
"""Measure a live page with PageSpeed Insights and require every score to be 100.

Owner standard: pagespeed.web.dev is the official measurement, mobile and desktop,
and all eight scores must be 100. fenjan-v20 measured mobile 100/91/100/100 and
desktop 100/96/100/100, so Accessibility was the one gap and nobody was checking it
in the runner: the tracker leaf was MANUAL because PSI "needs a browser".

It does not. The PSI API runs the same Lighthouse engine Google's web page uses, so
the runner can measure the official number itself and fail the leaf when any
category is below 100. This script is that check.

Usage:
  python3 config/psi_check.py --url https://... [--require 100] [--json]
                              [--strategies mobile,desktop] [--timeout 180]

Output (text mode, one line per strategy, then one line per failing audit):
  PSI mobile performance=100 accessibility=91 best-practices=100 seo=100
  PSI-FAIL mobile accessibility: contrast - Background and foreground colors ...
  PSI-FAIL mobile accessibility: heading-order - Heading elements are not ...

Exit: 0 every category is at least --require | 1 something is below | 2 bad usage
      or PSI could not be reached (the caller must treat 2 as "not measured", not as pass)
"""
import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

API = "https://www.googleapis.com/pagespeedonline/v5/runPagespeed"
CATS = ["performance", "accessibility", "best-practices", "seo"]


def fetch(url, strategy, timeout, tries=5):
    """Ask PSI for one strategy, backing off when Google throttles the unkeyed API.

    Without a key the API answers HTTP 429 quickly (measured 2026-12-05). A key in
    PSI_API_KEY lifts the quota; the runner passes it through from GitHub Secrets.
    Five attempts spread over about three minutes, then the caller reports unmeasured.
    """
    q = [("url", url), ("strategy", strategy)] + [("category", c) for c in CATS]
    key = os.environ.get("PSI_API_KEY", "").strip()
    if key:
        q.append(("key", key))
    full = API + "?" + urllib.parse.urlencode(q)
    last = ""
    for attempt in range(tries):
        try:
            req = urllib.request.Request(full, headers={"User-Agent": "hermes-psi-check/1"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read().decode("utf-8")), ""
        except urllib.error.HTTPError as e:
            last = "HTTP %s" % e.code
            if e.code in (429, 500, 503):
                time.sleep(15 * (2 ** attempt))  # 15s, 30s, 60s, 120s
                continue
            return None, last
        except Exception as e:  # noqa: BLE001
            last = "%s: %s" % (type(e).__name__, e)
            time.sleep(5)
    return None, last


def scores(data):
    out = {}
    lh = (data or {}).get("lighthouseResult") or {}
    for cat, body in (lh.get("categories") or {}).items():
        sc = body.get("score")
        out[cat] = None if sc is None else int(round(sc * 100))
    return out


def failing_audits(data, categories=("accessibility", "performance", "seo", "best-practices")):
    """Audit ids that scored below 1 in the categories we care about.

    Only audits the category actually weighs are listed: scoreDisplayMode 'binary' or
    'numeric' with a score under 1. 'informative'/'manual' audits never affect a score.
    """
    lh = (data or {}).get("lighthouseResult") or {}
    audits = lh.get("audits") or {}
    refs = set()
    for cat in categories:
        body = (lh.get("categories") or {}).get(cat) or {}
        for ref in body.get("auditRefs") or []:
            if ref.get("weight", 0) > 0:
                refs.add((cat, ref.get("id")))
    bad = []
    for cat, aid in sorted(refs):
        a = audits.get(aid) or {}
        if a.get("scoreDisplayMode") not in ("binary", "numeric", "metricSavings"):
            continue
        sc = a.get("score")
        if sc is None or sc >= 1:
            continue
        title = (a.get("title") or aid).strip()
        bad.append((cat, aid, title))
    return bad


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", required=True)
    ap.add_argument("--require", type=int, default=100)
    ap.add_argument("--strategies", default="mobile,desktop")
    ap.add_argument("--timeout", type=int, default=180)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    if not a.url.startswith("http"):
        print("psi_check: not a url: %s" % a.url, file=sys.stderr)
        return 2

    result = {"url": a.url, "require": a.require, "strategies": {}, "ok": True, "unmeasured": []}
    for strategy in [s.strip() for s in a.strategies.split(",") if s.strip()]:
        data, err = fetch(a.url, strategy, a.timeout)
        if data is None:
            result["unmeasured"].append({"strategy": strategy, "error": err})
            result["ok"] = False
            print("PSI-UNMEASURED %s: %s" % (strategy, err))
            continue
        sc = scores(data)
        bad = failing_audits(data)
        under = [c for c in CATS if (sc.get(c) is None or sc[c] < a.require)]
        result["strategies"][strategy] = {
            "scores": sc,
            "failing": [{"category": c, "audit": i, "title": t} for c, i, t in bad],
            "below": under,
        }
        print("PSI %s %s" % (strategy, " ".join("%s=%s" % (c, sc.get(c)) for c in CATS)))
        for c, i, t in bad:
            print("PSI-FAIL %s %s: %s - %s" % (strategy, c, i, t[:110]))
        if under:
            result["ok"] = False

    if a.json:
        print(json.dumps(result, ensure_ascii=False, indent=1))
    if result["unmeasured"] and not result["strategies"]:
        return 2
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
