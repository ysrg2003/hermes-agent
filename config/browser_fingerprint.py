#!/usr/bin/env python3
"""Report what the session browser tells a website about itself.

Runs inside the gateway container at boot and attaches to the same Chrome the agent's
tools use, so the numbers are the browser's, not the host's. Two stages:

  fingerprint  example.com: user agent, webdriver flag, languages, timezone, screen,
               device pixel ratio, WebGL vendor/renderer, cores, memory, plugins, audio.
  challenge    his own Payhip listing: final URL, title, and whether the page shows a
               challenge marker ("Just a moment", "Checking your browser", "Verify you
               are human"). That is the honest before/after: challenged or not.

Every stage writes one line and never raises: a probe that breaks a boot is worse than
no probe.
"""
import json
import os
import sys
import time
import traceback

CDP = os.environ.get("BROWSER_CDP_URL", "http://127.0.0.1:9222")
PROBE_URL = os.environ.get("BROWSER_PROBE_URL", "https://payhip.com/b/bH5Qt")
CHALLENGE_MARKERS = ("just a moment", "checking your browser", "verify you are human",
                     "enable javascript and cookies", "attention required")

FP_JS = """
(() => {
  const out = {};
  out.userAgent = navigator.userAgent;
  out.webdriver = navigator.webdriver;
  out.languages = navigator.languages;
  out.language = navigator.language;
  out.timezone = Intl.DateTimeFormat().resolvedOptions().timeZone;
  out.locale = Intl.DateTimeFormat().resolvedOptions().locale;
  out.screen = [screen.width, screen.height, screen.availWidth, screen.availHeight];
  out.window = [window.outerWidth, window.outerHeight, window.innerWidth, window.innerHeight];
  out.dpr = window.devicePixelRatio;
  out.cores = navigator.hardwareConcurrency;
  out.deviceMemory = navigator.deviceMemory;
  out.plugins = navigator.plugins ? navigator.plugins.length : null;
  out.pdfViewer = navigator.pdfViewerEnabled;
  out.hasChrome = !!window.chrome;
  out.notification = (typeof Notification !== "undefined") ? Notification.permission : null;
  try {
    const gl = document.createElement("canvas").getContext("webgl");
    const ext = gl && gl.getExtension("WEBGL_debug_renderer_info");
    out.webglVendor = ext ? gl.getParameter(ext.UNMASKED_VENDOR_WEBGL) : (gl ? gl.getParameter(gl.VENDOR) : null);
    out.webglRenderer = ext ? gl.getParameter(ext.UNMASKED_RENDERER_WEBGL) : (gl ? gl.getParameter(gl.RENDERER) : null);
  } catch (e) { out.webglVendor = "error:" + e.name; }
  try {
    const ac = new (window.AudioContext || window.webkitAudioContext)();
    out.audioSampleRate = ac.sampleRate;
    out.audioState = ac.state;
  } catch (e) { out.audioSampleRate = "error:" + e.name; }
  return out;
})()
"""


def stamp():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def main():
    try:
        from patchright.sync_api import sync_playwright
    except Exception:
        print("%s FINGERPRINT failed import patchright" % stamp())
        traceback.print_exc()
        return 0

    try:
        with sync_playwright() as p:
            # Chrome starts inside the container while the runner is still setting up, so
            # the first attach can arrive before the CDP port is listening. Retry rather
            # than reporting a browser failure that is really a timing failure.
            browser = None
            last = None
            for attempt in range(8):
                try:
                    browser = p.chromium.connect_over_cdp(CDP)
                    break
                except Exception as exc:
                    last = exc
                    time.sleep(15)
            if browser is None:
                raise last if last else RuntimeError("connect_over_cdp never succeeded")
            ctx = browser.contexts[0] if browser.contexts else browser.new_context()
            page = ctx.new_page()

            t0 = time.time()
            try:
                page.goto("https://example.com/", wait_until="domcontentloaded", timeout=45000)
                fp = page.evaluate(FP_JS)
                print("%s FINGERPRINT %s elapsed_ms=%d" % (stamp(), json.dumps(fp, ensure_ascii=False), int((time.time() - t0) * 1000)))
            except Exception:
                print("%s FINGERPRINT failed elapsed_ms=%d" % (stamp(), int((time.time() - t0) * 1000)))
                traceback.print_exc()

            t1 = time.time()
            try:
                page.goto(PROBE_URL, wait_until="domcontentloaded", timeout=45000)
                time.sleep(4)
                title = page.title()
                text = (page.inner_text("body") or "")[:4000].lower()
                hit = [m for m in CHALLENGE_MARKERS if m in text]
                print("%s CHALLENGE url=%s title=%r challenged=%s markers=%s elapsed_ms=%d" % (
                    stamp(), PROBE_URL, title, "yes" if hit else "no", ",".join(hit) or "-",
                    int((time.time() - t1) * 1000)))
            except Exception:
                print("%s CHALLENGE failed url=%s elapsed_ms=%d" % (stamp(), PROBE_URL, int((time.time() - t1) * 1000)))
                traceback.print_exc()
            page.close()
    except Exception:
        print("%s PROBE failed to attach to %s" % (stamp(), CDP))
        traceback.print_exc()
    return 0


if __name__ == "__main__":
    sys.exit(main())
