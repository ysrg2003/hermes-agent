#!/usr/bin/env python3
"""Local Lighthouse as a hard early gate inside the runner.

Usage: python3 config/lh_check.py /tmp/lh.json

This is NOT the PSI verdict. The owner's standard keeps pagespeed.web.dev (mobile +
desktop, all eight scores 100) as the official measurement, taken in the browser after
the run. This gate only catches gross breakage early, before a run is called done, and
prints each failure in the same FAIL line shape seo_check uses so check_fixes.py can
return the exact fix.

Thresholds are deliberately loose: they catch "shipped something broken", not "one
point short of 100".
"""
import json
import sys

CATS = {"performance": 60, "accessibility": 80, "best-practices": 80, "seo": 80}
METRICS = [
    ("cumulative-layout-shift", 0.25, "CLS", ""),
    ("largest-contentful-paint", 4000, "LCP", "ms"),
    ("total-blocking-time", 600, "TBT", "ms"),
    ("first-contentful-paint", 3000, "FCP", "ms"),
]
# audits worth naming, worst first
OPPS = [
    ("render-blocking-resources", "render-blocking resources"),
    ("unused-css-rules", "unused CSS"),
    ("unused-javascript", "unused JavaScript"),
    ("uses-responsive-images", "oversized images"),
    ("font-display", "font-display missing"),
    ("largest-contentful-paint-element", "LCP element"),
    ("layout-shift-elements", "layout shift elements"),
    ("color-contrast", "colour contrast"),
    ("image-alt", "image alt"),
    ("meta-description", "meta description"),
    ("link-text", "link text"),
    ("tap-targets", "tap targets"),
]


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    try:
        d = json.load(open(sys.argv[1], encoding="utf-8"))
    except Exception as e:
        print(f"FAIL  lighthouse report readable  [{e}]")
        print("TOTAL: 0 pass, 1 fail (local pre-check only, not PSI)")
        return 1
    fails = 0
    cats = d.get("categories", {})
    for k, floor in CATS.items():
        s = (cats.get(k) or {}).get("score")
        if s is None:
            continue
        v = round(s * 100)
        if v < floor:
            fails += 1
            print(f"FAIL  lighthouse {k} {v} (floor {floor})")
    audits = d.get("audits", {})
    for key, floor, label, unit in METRICS:
        a = audits.get(key) or {}
        v = a.get("numericValue")
        if v is None:
            continue
        if v > floor:
            fails += 1
            shown = round(v) if unit == "ms" else round(v, 3)
            print(f"FAIL  lighthouse {label} {shown}{unit} (max {floor}{unit})")
    named = 0
    for key, label in OPPS:
        a = audits.get(key) or {}
        if a.get("score") in (0, 0.0) and named < 6:
            named += 1
            fails += 1
            print(f"FAIL  lighthouse audit: {label}")
    print(f"TOTAL: {len(CATS) + len(METRICS) + named - fails} pass, {fails} fail (local pre-check only, not PSI)")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
