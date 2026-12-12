#!/usr/bin/env python3
"""Make images with a free model, no key, no card, no account.

Route: the Pollinations image endpoint with model=flux and a referrer param.
Measured 2026-12-12: the same URL without the referrer returns HTTP 402; with it
returns HTTP 200 and ~53 KB of JPEG. So the referrer is part of the request, not
decoration. No other free text-to-image route was reachable without a key.

Style map lives in image_styles.py (one word in, prompt suffix out).

Usage:
  python3 image_build.py --subject "a lighthouse on a rocky coast" --styles photo,anime,watercolor,vector --outdir /tmp/img
  python3 image_build.py --probe
Prints one line per image (style, bytes, seconds), then the exact prompt used.
A failure prints one sentence naming the style and the HTTP status.
"""
import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import image_styles  # noqa: E402

BASE = "https://image.pollinations.ai/prompt/%s"
REFERRER = "hermes-agent"
# The free route answers 402 when it wants a pause, not when the request is wrong.
# Measured 2026-12-12: one image per request only when spaced out; 15s/25s/40s/60s
# of backoff got an image through on its third attempt.
BACKOFF = [15, 25, 40, 60]
ROUTE = {"model": "flux", "referrer": REFERRER}


def _url(prompt, width, height, seed=None, extra=None):
    q = {"width": width, "height": height, "nologo": "true", "model": ROUTE["model"],
         "referrer": ROUTE["referrer"]}
    if seed is not None:
        q["seed"] = seed
    if extra:
        q.update(extra)
    return (BASE % urllib.parse.quote(prompt)) + "?" + urllib.parse.urlencode(q)


def fetch(prompt, out_path, width=1024, height=1024, seed=None, attempts=5):
    """One image, with retries. Returns (bytes, seconds, url, attempt_used)."""
    last = None
    for i in range(attempts):
        url = _url(prompt, width, height, seed=seed)
        t0 = time.time()
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "hermes-image/1.0"})
            with urllib.request.urlopen(req, timeout=180) as r:
                data = r.read()
            if len(data) < 2000:
                raise RuntimeError("image too small (%d bytes)" % len(data))
            with open(out_path, "wb") as fh:
                fh.write(data)
            return len(data), time.time() - t0, url, i + 1
        except urllib.error.HTTPError as exc:
            last = "HTTP %s" % exc.code
        except Exception as exc:  # network, timeout, small body
            last = "%s: %s" % (type(exc).__name__, str(exc)[:80])
        if i < attempts - 1:
            time.sleep(BACKOFF[min(i, len(BACKOFF) - 1)])
    raise RuntimeError(last or "unknown error")


def probe():
    """Show what the route answers right now, so a 402 is never mistaken for a code bug."""
    prompt = "a lighthouse on a rocky coast, professional photograph"
    routes = [
        ("with referrer (used)", _url(prompt, 512, 512)),
        ("without referrer", (BASE % urllib.parse.quote(prompt)) + "?width=512&height=512&model=flux"),
    ]
    for label, url in routes:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "hermes-image/1.0"})
            with urllib.request.urlopen(req, timeout=90) as r:
                n = len(r.read())
            print("probe %-22s HTTP 200 %d bytes" % (label, n))
        except urllib.error.HTTPError as exc:
            print("probe %-22s HTTP %s" % (label, exc.code))
        except Exception as exc:
            print("probe %-22s error %s" % (label, type(exc).__name__))
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--subject")
    ap.add_argument("--styles", default="photo,3d,vector,anime")
    ap.add_argument("--outdir", default="/tmp/img")
    ap.add_argument("--width", type=int, default=1024)
    ap.add_argument("--height", type=int, default=1024)
    ap.add_argument("--seed", type=int, default=None)
    ap.add_argument("--attempts", type=int, default=5)
    ap.add_argument("--probe", action="store_true")
    ap.add_argument("--manifest", default=None, help="write JSON of what was made")
    ap.add_argument("--delay", type=int, default=6, help="seconds between styles")
    args = ap.parse_args()

    if args.probe:
        return probe()
    if not args.subject:
        print("need --subject (or --probe)")
        return 2

    os.makedirs(args.outdir, exist_ok=True)
    wanted = [s.strip() for s in args.styles.split(",") if s.strip()]
    unknown = [s for s in wanted if image_styles.resolve(s) is None]
    if unknown:
        print("unknown style(s): %s. known: %s"
              % (", ".join(unknown), ", ".join(image_styles.known())))
        return 2

    made, failed = [], []
    for idx, style in enumerate(wanted):
        if idx and args.delay:
            time.sleep(args.delay)
        key = image_styles.resolve(style)
        prompt = image_styles.build_prompt(args.subject, key)
        out = os.path.join(args.outdir, "%s.jpg" % key)
        try:
            size, secs, url, attempt = fetch(prompt, out, args.width, args.height, args.seed, args.attempts)
            print("image: style=%s bytes=%d %.1fs attempt=%d -> %s" % (key, size, secs, attempt, out))
            print("  prompt: %s" % prompt)
            made.append({"style": key, "prompt": prompt, "path": out, "bytes": size})
        except Exception as exc:
            print("image FAILED: style=%s error=%s" % (key, str(exc)[:160]))
            failed.append(key)

    print("images: %d of %d made" % (len(made), len(wanted)))
    if args.manifest:
        with open(args.manifest, "w") as fh:
            json.dump({"subject": args.subject, "made": made, "failed": failed}, fh, indent=2)
    return 0 if made else 1


if __name__ == "__main__":
    sys.exit(main())
