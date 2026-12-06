"""One attempt at google.com/ai in a fresh headless Chrome, no login.

Reads the prompt from stdin, prints the answer text on stdout, exits 0 only when it
has text. Any block (consent wall, captcha, "unusual traffic", no answer) exits 2 with
the reason on stderr. The parent kills this process at its own hard cap.
"""
import re
import sys
import time

prompt = sys.stdin.read().strip()
if not prompt:
    print("empty prompt", file=sys.stderr)
    sys.exit(2)

try:
    from patchright.sync_api import sync_playwright
except Exception as exc:
    print("patchright missing: %r" % (exc,), file=sys.stderr)
    sys.exit(2)

BLOCK = re.compile(r"unusual traffic|not a robot|captcha|/sorry/|before you continue", re.I)
t0 = time.time()
with sync_playwright() as pw:
    try:
        browser = pw.chromium.launch(channel="chrome", headless=True)
    except Exception:
        browser = pw.chromium.launch(headless=True)
    ctx = browser.new_context(locale="en-US", viewport={"width": 1280, "height": 900})
    page = ctx.new_page()
    page.set_default_timeout(15000)
    page.goto("https://www.google.com/ai", wait_until="domcontentloaded")
    for label in ("Accept all", "Reject all", "I agree"):
        try:
            page.get_by_role("button", name=label).first.click(timeout=2500)
            break
        except Exception:
            pass
    if BLOCK.search(page.url) or BLOCK.search(page.inner_text("body")[:3000]):
        print("blocked at entry: url=%s" % page.url[:120], file=sys.stderr)
        sys.exit(2)
    box = None
    for sel in ("textarea", "[role=textbox]", "input[type=text]", "[contenteditable=true]"):
        try:
            loc = page.locator(sel).first
            loc.wait_for(state="visible", timeout=6000)
            box = loc
            break
        except Exception:
            continue
    if box is None:
        # AI Mode without a login can come up with no input box: ask through the URL instead.
        snippet = re.sub(r"\s+", " ", page.inner_text("body"))[:160]
        print("no input box (url=%s body=%s); retrying with the query in the URL" % (page.url[:100], snippet), file=sys.stderr)
        from urllib.parse import quote
        page.goto("https://www.google.com/search?udm=50&q=" + quote(prompt[:800]), wait_until="domcontentloaded")
    else:
        box.click()
        box.fill(prompt)
        page.keyboard.press("Enter")
    last, stable = "", 0
    while time.time() - t0 < 50:
        time.sleep(2)
        try:
            txt = page.inner_text("main") if page.locator("main").count() else page.inner_text("body")
        except Exception:
            continue
        if BLOCK.search(txt[:3000]):
            print("blocked after submit: url=%s" % page.url[:120], file=sys.stderr)
            sys.exit(2)
        if len(txt) > len(prompt) + 200 and txt == last:
            stable += 1
            if stable >= 2:
                break
        else:
            stable = 0
        last = txt
    ans = last.replace(prompt, "", 1).strip()
    ans = re.sub(r"\n{3,}", "\n\n", ans)[:4000]
    if len(ans) < 40:
        print("no answer text: url=%s" % page.url[:120], file=sys.stderr)
        sys.exit(2)
    print(ans)
