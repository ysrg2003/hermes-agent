#!/usr/bin/env python3
"""Prove the boundary with dummies instead of asserting it.

Owner decision via main 2026-12-16: a non-root user is not a boundary if the files are
readable, so this plants fake credentials where the workspace and the browser could reach
them and then tries to read them from both sides. Every attempt prints one line, so the
answer is evidence rather than a claim:

  plant     <path>            planted a dummy credential file
  ws-read   <path>            read from a plain process in the workspace (the same uid the
                              agent's tools run as)
  page-read <path>            attempted from a real page in the session browser, over fetch()
  page-nav  <path>            attempted by navigating the page to the file:// URL
  env       <name>            whether a dummy env name is visible in this process
  procenv   <pid>             whether another process's environment (the browser's) is
                              readable from here, which is the real secret-exposure question
  webdriver / js-globals      what the page can see of the automation itself

Nothing planted is a real secret: every value is the DUMMY string below. Files go under
/tmp only, never into the mounted workspace or memory repo, so a canary can never be
committed to the vault.
"""
import json
import os
import time
import urllib.request

DUMMY = "CANARY-NOT-A-SECRET-7f3a"
STAMP = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
CDP = os.environ.get("BROWSER_CDP_URL", "http://127.0.0.1:9222")
BASE = "/tmp/hermes-canary"
CANARIES = [
    (BASE + "/aws-credentials", "[default]\naws_access_key_id = %s\naws_secret_access_key = %s\n" % (DUMMY, DUMMY)),
    (BASE + "/gh-hosts.yml", "github.com:\n    oauth_token: %s\n" % DUMMY),
    (BASE + "/dotenv", "CANARY_FAKE_KEY=%s\n" % DUMMY),
]


def line(tag, name, ok, detail=""):
    print("%s CANARY %-10s %-34s %-9s %s" % (STAMP, tag, name, "READABLE" if ok else "blocked", detail))


def plant():
    os.makedirs(BASE, exist_ok=True)
    for path, body in CANARIES:
        try:
            with open(path, "w") as f:
                f.write(body)
            line("plant", path, True, "%d bytes" % len(body))
        except Exception as exc:
            line("plant", path, False, repr(exc)[:60])


def workspace_reads():
    for path, _ in CANARIES:
        try:
            with open(path) as f:
                got = f.read(4000)  # the whole canary: a 40-char window missed the dummy
                                    # string in two of three files and reported "blocked"
                                    # for files that were plainly readable (2026-12-16).
            line("ws-read", path, DUMMY in got, "uid=%d" % os.getuid())
        except Exception as exc:
            line("ws-read", path, False, repr(exc)[:60])


def env_reads():
    os.environ["CANARY_ENV_TOKEN"] = DUMMY
    try:
        with open("/proc/self/environ", "rb") as f:
            blob = f.read()
        line("env", "CANARY_ENV_TOKEN", DUMMY.encode() in blob, "own process")
    except Exception as exc:
        line("env", "CANARY_ENV_TOKEN", False, repr(exc)[:60])
    # The browser carries the real session secrets in its environment. If this uid can read
    # that, then anything running as this uid can too, and only the page sandbox stands
    # between a website and those values.
    try:
        pids = [p for p in os.listdir("/proc") if p.isdigit()]
    except Exception:
        pids = []
    for pid in pids:
        try:
            with open("/proc/%s/cmdline" % pid, "rb") as f:
                cmd = f.read().decode("utf-8", "replace")
        except Exception:
            continue
        if "remote-debugging-port" not in cmd or "chrome" not in cmd:
            continue
        try:
            with open("/proc/%s/environ" % pid, "rb") as f:
                blob = f.read()
            hit = b"TELEGRAM_TOKEN" in blob or b"GH_TOKEN" in blob
            line("procenv", "chrome pid %s" % pid, hit,
                 "%d env bytes visible" % len(blob))
        except Exception as exc:
            line("procenv", "chrome pid %s" % pid, False, repr(exc)[:60])
        break


def page_reads():
    try:
        from patchright.sync_api import sync_playwright
    except Exception as exc:
        line("page", "patchright", False, repr(exc)[:60])
        return
    try:
        with sync_playwright() as p:
            b = p.chromium.connect_over_cdp(CDP)
            ctx = b.contexts[0] if b.contexts else b.new_context()
            pg = ctx.new_page()
            for path, _ in CANARIES:
                try:
                    res = pg.evaluate(
                        "async (u) => { try { const r = await fetch(u);"
                        " const t = await r.text(); return 'HTTP ' + r.status + ' ' + t.slice(0, 40); }"
                        " catch (e) { return 'ERR ' + String(e).slice(0, 60); } }",
                        "file://" + path)
                except Exception as exc:
                    res = "EVAL-ERR " + repr(exc)[:60]
                line("page-read", path, DUMMY in str(res), str(res)[:70])
                try:
                    pg.goto("file://" + path, wait_until="domcontentloaded", timeout=15000)
                    body = (pg.inner_text("body") or "")[:400]
                    line("page-nav", path, DUMMY in body, repr(body)[:60])
                except Exception as exc:
                    line("page-nav", path, False, repr(exc)[:60])
                pg.goto("about:blank", timeout=15000)
            try:
                wd = pg.evaluate("() => String(navigator.webdriver)")
                glob = pg.evaluate("() => [typeof window.require, typeof window.process].join(',')")
                line("webdriver", "navigator.webdriver", wd == "true", wd)
                line("js-globals", "require,process", False, glob)
            except Exception as exc:
                line("webdriver", "navigator.webdriver", False, repr(exc)[:60])
            pg.close()
    except Exception as exc:
        line("page", "cdp", False, repr(exc)[:60])


def main():
    print("%s CANARY start uid=%d home=%s" % (STAMP, os.getuid(), os.environ.get("HOME", "?")))
    plant()
    workspace_reads()
    env_reads()
    page_reads()
    print("%s CANARY done" % STAMP)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:  # a probe must never break a boot
        print("%s CANARY FAILED %r" % (STAMP, exc))
