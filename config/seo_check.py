#!/usr/bin/env python3
"""SEO / GEO / AEO checker for a built page. Standard library only.

Usage: python3 config/seo_check.py <live-url> [--file local.html]
Prints one line per check: PASS / FAIL / WARN with the measured value, then a
total. Exit code 0 only when nothing FAILs. This is the measurement behind
section 10 of knowledge/design_standard.md: say "pass" only when this says so.
"""
import json, os, re, sys, urllib.request, urllib.parse
from html.parser import HTMLParser

UA = {"User-Agent": "Mozilla/5.0 (compatible; seo-check/1.0)"}

def get(url):
    try:
        r = urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=25)
        return r.status, r.read().decode("utf-8", "replace")
    except Exception as e:
        code = getattr(e, "code", 0)
        return code, ""

class P(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.meta = {}; self.links = []; self.title = ""; self._t = False
        self.h = []; self._h = None; self.ld = []; self._ld = False
        self.details = 0; self.summaries = []; self._s = False
        self.html = {}; self.main = 0; self.imgs = []; self.anchors = []
        self.text = []; self._skip = 0; self._buf = ""
    def handle_starttag(self, tag, a):
        a = dict(a)
        if tag == "html": self.html = a
        if tag == "title": self._t = True
        if tag == "meta":
            k = a.get("name") or a.get("property") or a.get("http-equiv")
            if k: self.meta[k.lower()] = a.get("content", "")
        if tag == "link": self.links.append(a)
        if tag in ("h1", "h2", "h3", "h4", "h5", "h6"): self._h = tag; self._buf = ""
        if tag == "script" and a.get("type") == "application/ld+json": self._ld = True; self._buf = ""
        if tag in ("script", "style"): self._skip += 1
        if tag == "details": self.details += 1
        if tag == "summary": self._s = True; self._buf = ""
        if tag == "main": self.main += 1
        if tag == "img": self.imgs.append(a)
        if tag == "a": self.anchors.append(a)
    def handle_endtag(self, tag):
        if tag == "title": self._t = False
        if tag in ("h1", "h2", "h3", "h4", "h5", "h6") and self._h == tag: self.h.append((tag, self._buf.strip())); self._h = None
        if tag == "script" and self._ld: self.ld.append(self._buf); self._ld = False
        if tag in ("script", "style") and self._skip: self._skip -= 1
        if tag == "summary" and self._s: self.summaries.append(self._buf.strip()); self._s = False
    def handle_data(self, d):
        if self._t: self.title += d
        if self._h: self._buf += d
        if self._ld: self._buf += d
        if self._s: self._buf += d
        if not self._skip: self.text.append(d)

PROBE = """<script>addEventListener('load',()=>setTimeout(()=>{
const d=document.documentElement,vw=innerWidth;
const vis=e=>{const r=e.getBoundingClientRect(),c=getComputedStyle(e);return r.width>1&&r.height>1&&c.visibility!=='hidden'&&c.display!=='none'&&+c.opacity>0.05};
const inView=[...document.querySelectorAll('h1,h2,p,a,button')].filter(e=>{const r=e.getBoundingClientRect();return vis(e)&&r.bottom>0&&r.top<innerHeight&&r.left<vw&&r.right>0&&(e.innerText||'').trim()});
const tb=[...document.querySelectorAll('[class*=theme],[id*=theme],[aria-label*=theme i],[aria-label*="الوضع"],[aria-label*="الداكن"],[aria-label*="داكن"]')].filter(e=>/button|a/i.test(e.tagName)||e.tagName==='INPUT'||e.getAttribute('role')==='button');
const o={sw:d.scrollWidth,vw:vw,firstScreenText:inView.length,theme:tb.filter(vis).filter(e=>{const r=e.getBoundingClientRect();return r.left>=0&&r.right<=vw+1}).length,themeFound:tb.length};
const pre=document.createElement('pre');pre.id='__probe';pre.textContent=JSON.stringify(o);document.body.appendChild(pre)},1500))</script>"""

def layout_probe(url, width, height):
    """Render the live page headless at width x height and measure real layout."""
    import os, shutil, subprocess, tempfile
    chrome = next((c for c in ("google-chrome", "chromium", "chromium-browser", "chrome") if shutil.which(c)), None)
    if not chrome: return None
    code, html = get(url)
    if code != 200: return None
    base = url if url.endswith("/") or "." in url.rsplit("/", 1)[-1] else url + "/"
    html = re.sub(r"(<head[^>]*>)", r'\1<base href="%s">' % base, html, count=1, flags=re.I) + PROBE
    with tempfile.TemporaryDirectory() as td:
        fp = os.path.join(td, "p.html"); open(fp, "w", encoding="utf-8").write(html)
        try:
            out = subprocess.run([chrome, "--headless=new", "--no-sandbox", "--disable-gpu", "--hide-scrollbars",
                f"--window-size={width},{height}", "--virtual-time-budget=6000", "--allow-file-access-from-files",
                "--dump-dom", "file://" + fp], capture_output=True, text=True, timeout=60).stdout
        except Exception:
            return None
    m = re.search(r'<pre id="__probe">(.*?)</pre>', out, re.S)
    return json.loads(m.group(1)) if m else None

def main():
    args = sys.argv[1:]
    if not args: print(__doc__); return 2
    url = args[0]
    if "--file" in args: html = open(args[args.index("--file") + 1], encoding="utf-8").read(); code = 200
    else: code, html = get(url)
    res = []
    def ck(name, ok, val="", warn=False):
        res.append(("PASS" if ok else ("WARN" if warn else "FAIL"), name, str(val)[:140]))
    ck("page reachable (HTTP 200)", code == 200, code)
    p = P(); p.feed(html)
    title = p.title.strip()
    ck("title 30-65 chars (66-90 warns: Google may cut it)", 30 <= len(title) <= 65 , f"{len(title)}: {title}", warn=30 <= len(title) <= 90)
    d = p.meta.get("description", "")
    ck("meta description 70-170 chars (171-230 warns)", 70 <= len(d) <= 170, len(d), warn=70 <= len(d) <= 230)
    ck("html lang set", bool(p.html.get("lang")), p.html.get("lang"))
    if p.html.get("lang", "").startswith(("ar", "he", "fa", "ur")):
        ck("html dir=rtl for an RTL language", p.html.get("dir") == "rtl", p.html.get("dir"))
    canon = [l.get("href") for l in p.links if l.get("rel") == "canonical"]
    ck("one canonical URL", len(canon) == 1, canon)
    if canon:
        norm = lambda u: u.rstrip("/")
        ck("canonical equals the live URL", norm(canon[0]) == norm(url.split("?")[0]), canon[0], warn=True)
    ck("meta viewport", "viewport" in p.meta)
    # QA pages are published noindex by the runner (HERMES_QA_NOINDEX=1): the tag is expected there,
    # so the gate must not send the agent to remove it. Promotion to indexable is a separate step.
    ck("robots meta allows indexing", ("noindex" not in p.meta.get("robots", "").lower()) or os.environ.get("HERMES_QA_NOINDEX") == "1", p.meta.get("robots", "(none, default allow)"))
    for k in ("og:title", "og:description", "og:image", "og:url", "og:type", "twitter:card"):
        ck(f"{k} present", bool(p.meta.get(k)), p.meta.get(k, "")[:60])
    h1 = [t for tag, t in p.h if tag == "h1"]
    ck("exactly one h1", len(h1) == 1, h1)
    # PSI accessibility 98 on fenjan-v15 was exactly Lighthouse's heading-order audit: an <h4>
    # with no <h3> before it. Measured locally first (lighthouse --only-categories=accessibility
    # named heading-order), then made a gate check so the repair pass fixes it by name.
    levels = [int(tag[1]) for tag, _ in p.h]
    skips, prev = [], 0
    for lv in levels:
        if lv > prev + 1:
            skips.append(f"h{prev or 0}->h{lv}")
        prev = lv
    ck("heading levels never skip a level (h1,h2,h3,h4 in order)", not skips, skips or levels)
    ck("<main> landmark", p.main == 1, p.main)
    noalt = [i.get("src", "")[:40] for i in p.imgs if "alt" not in i]
    ck("every img has alt", not noalt, noalt)
    # structured data
    types, faq_q, bad = [], [], []
    for raw in p.ld:
        try: j = json.loads(raw)
        except Exception as e: bad.append(str(e)[:60]); continue
        nodes = j.get("@graph", [j]) if isinstance(j, dict) else j
        for n in nodes:
            t = n.get("@type"); types += t if isinstance(t, list) else [t]
            if t == "FAQPage":
                for q in n.get("mainEntity", []): faq_q.append((q.get("name", ""), q.get("acceptedAnswer", {}).get("text", "")))
    ck("JSON-LD parses", p.ld and not bad, bad or f"{len(p.ld)} blocks")
    ck("JSON-LD has Organization/Person + WebSite/WebPage + Product/SoftwareApplication/Article",
       bool({"Organization", "Person"} & set(types)) and bool({"WebSite", "WebPage"} & set(types)) and bool({"Product", "SoftwareApplication", "Article", "Service"} & set(types)), types)
    ck("JSON-LD has FAQPage", "FAQPage" in types, types)
    if "Product" in types or "SoftwareApplication" in types:
        has_offer = '"offers"' in " ".join(p.ld)
        ck("Product has offers (price + currency)", has_offer and '"priceCurrency"' in " ".join(p.ld))
    # AEO: answer-first FAQ, schema matches the visible page
    ck("visible FAQ uses native <details>", p.details >= 5, p.details)
    if faq_q:
        vis = {re.sub(r"\s+", " ", s).strip() for s in p.summaries}
        miss = [q for q, a in faq_q if re.sub(r"\s+", " ", q).strip() not in vis]
        ck("every FAQPage question is visible on the page", not miss, miss[:2])
        short = [q for q, a in faq_q if not (25 <= len(a) <= 400)]
        ck("FAQ answers are answer-first: 25-400 chars in the schema", not short, short[:2])
        ck("FAQ count in schema == visible <details>", len(faq_q) == p.details, f"{len(faq_q)} vs {p.details}", warn=True)
    qh = [t for tag, t in p.h if tag in ("h2", "h3") and re.search(r"[?؟]", t)]
    ck("some headings are real questions (AEO)", len(qh) + len(p.summaries) >= 5, len(qh) + len(p.summaries))
    # GEO: entity clarity
    body = re.sub(r"\s+", " ", " ".join(p.text))
    first = body[:600]
    brand = re.sub(r"\W.*", "", title) if title else ""
    ck("entity named in the first 600 chars of text", bool(brand) and brand.lower() in first.lower(), brand)
    ck("a dated/measured claim is on the page (a year or a number with a unit)", bool(re.search(r"20\d\d|\d+\s?(ms|s|KB|%)", body)))
    anchors = [a.get("href", "") for a in p.anchors]
    ck("no dead links (empty or '#')", not [a for a in anchors if a in ("", "#")], [a for a in anchors if a in ("", "#")][:3])
    # site files (root of the host, then next to the page)
    u = urllib.parse.urlparse(url)
    base = f"{u.scheme}://{u.netloc}"
    here = url.rstrip("/") + "/" if not url.endswith("/") else url
    for name, must in (("robots.txt", "Sitemap:"), ("sitemap.xml", "<loc>"), ("llms.txt", "")):
        c1, b1 = get(base + "/" + name); c2, b2 = get(here + name)
        ok = (c1 == 200 and must in b1) or (c2 == 200 and must in b2)
        where = "host root" if (c1 == 200 and must in b1) else ("next to the page" if ok else "missing")
        ck(f"{name} reachable", ok, where)
        if ok and where == "next to the page" and name == "robots.txt":
            res.append(("WARN", "robots.txt only next to the page", "crawlers read it only at the host root; on a project site ysrg2003.github.io/<repo>/ it is not honoured"))
    ck("canonical/og:url use https", all(x.startswith("https://") for x in canon + [p.meta.get("og:url", "https://")]))
    # --- every number on the page must be traced to a source (FACTS.md) ---
    # FACTS.md rows: `| number | what it counts | source (URL or repo file) |`.
    # A number on the page with no row, or a row with an empty source, FAILS.
    fx = args[args.index("--facts") + 1] if "--facts" in args else ""
    if not fx:
        ck("FACTS.md given (every number on the page traced to a source)", False, "pass --facts <FACTS.md path or URL>")
    else:
        if fx.startswith("http"): _, ftxt = get(fx)
        else: ftxt = open(fx, encoding="utf-8").read()
        tr = str.maketrans("\u0660\u0661\u0662\u0663\u0664\u0665\u0666\u0667\u0668\u0669", "0123456789")
        page_nums = set(re.findall(r"\d+(?:[.,]\d+)?", body.translate(tr)))
        page_nums = {n for n in page_nums if not re.fullmatch(r"(19|20)\d\d", n) and n not in ("0", "1", "100")}
        rows = {}
        for line in ftxt.translate(tr).splitlines():
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if len(cells) >= 3 and re.fullmatch(r"\d+(?:[.,]\d+)?", cells[0]): rows[cells[0]] = cells[2]
        missing = sorted(n for n in page_nums if n not in rows)
        nosrc = sorted(n for n, src in rows.items() if not re.search(r"https?://|/|\.\w{2,4}", src))
        ck("every number on the page has a row in FACTS.md", not missing, missing[:12])
        ck("every FACTS.md row names a source (URL or file)", not nosrc, nosrc[:12])
    if "--file" not in args:
        css = " ".join(re.findall(r"<style[^>]*>(.*?)</style>", html, re.S | re.I))
        for href in [l.get("href", "") for l in p.links if l.get("rel") == "stylesheet" and l.get("href")][:3]:
            css += " " + get(urllib.parse.urljoin(url, href))[1]
        js = " ".join(re.findall(r"<script(?![^>]*ld\+json)[^>]*>(.*?)</script>", html, re.S | re.I))
        # fenjan-v20 shipped with its styling dependent on the Tailwind CDN runtime, which
        # produced no CSS: the page had 113 class attributes and not one rule for them, so it
        # rendered as plain unstyled text and still scored 100 accessibility (measured
        # 2026-12-05 1:23 PM). Length of CSS is not enough - the FontAwesome sheet alone is
        # 1938 rules - so check that the classes the page actually uses are defined.
        used = set()
        for _m in re.finditer(r'class="([^"]+)"', html):
            used.update(c.strip() for c in _m.group(1).split() if c.strip())
        css_flat = css.replace("\\", "")
        defined = [c for c in used if re.search(r"\." + re.escape(c) + r"[\s,{:]", css_flat)]
        ck("page ships CSS that defines the classes it uses", not used or len(defined) / len(used) > 0.8,
           f"{len(defined)}/{len(used)} classes have a rule")
        ck("motion: scroll reveal via IntersectionObserver", "IntersectionObserver" in js)
        ck("motion: prefers-reduced-motion block", "prefers-reduced-motion" in css)
        ck("motion: hover/press transitions", bool(re.search(r"transition\s*:", css)) and ":hover" in css)
        ck("motion: sticky header", bool(re.search(r"position\s*:\s*(sticky|fixed)", css)))
        ck("motion: smooth scroll", "scroll-behavior" in css and "smooth" in css)
        ck("motion: active-link highlight", bool(re.search(r"aria-current|\.active|is-active|\.current", css + js)))
        ck("motion: micro-interaction (:active or keyframes)", ":active" in css or "@keyframes" in css)
        both = css + " " + js
        kit = {
          "scroll progress bar": r"animation-timeline|\.prog\b|scroll-progress",
          "marquee/ticker": r"marquee|@keyframes\s*(mq|ticker|marq)",
          "staggered section reveal": r"(transition-delay|--i\b|nth-child\([^)]*\)[^{]*\{[^}]*delay|stagger)",
          "animated counters": r"data-count|countup|count-up",
          "hover tilt (3D)": r"rotateX|rotateY|perspective\(",
          "hover lift": r":hover[^}]*translateY\(\s*-",
          "button ripple": r"ripple|@keyframes\s*rp\b|--x\b",
          "animated gradient/SVG hero": r"@keyframes\s*\w*(drift|gradient|aurora|shift|flt|float)",
          "nav shrink on scroll": r"\.nav\.(sc|scrolled|stuck|shrink)|nav\.sc\b|classList\.toggle\([\"'](sc|scrolled|stuck)",
          "active-section highlight": r"classList\.(add|toggle)\([\"'](on|active|is-active|current)[\"']",
          "parallax-lite (transform)": r"parallax|animation-timeline\s*:\s*scroll|translate3d|data-speed",
          "page transitions": r"view-transition|startViewTransition",
        }
        got = [n for n, rx in kit.items() if re.search(rx, both, re.I)]
        ck("motion kit: at least 8 distinct effects (knowledge/motion_kit.css + .js has 12)", len(got) >= 8, f"{len(got)} found: " + ", ".join(got) + " | missing: " + ", ".join(n for n in kit if n not in got))
    for w, h, label in ((390, 800, "phone 390px"), (1280, 800, "desktop 1280px")):
        o = layout_probe(url, w, h) if "--file" not in args else None
        if o is None:
            ck(f"layout probe at {label} (needs headless Chrome)", False, "could not run", warn=True); continue
        ck(f"no sideways scroll at {label}", o["sw"] <= o["vw"] + 1, f"scrollWidth {o['sw']} vs viewport {o['vw']}")
        ck(f"first screen shows text at {label}", o["firstScreenText"] >= 3, f"{o['firstScreenText']} visible text elements")
        if w == 390:
            ck("theme switch visible and on-screen at 390px", o["theme"] >= 1, f"found {o['themeFound']}, visible {o['theme']}")
    for r in res: print(f"{r[0]:5} {r[1]}  [{r[2]}]")
    f = sum(r[0] == "FAIL" for r in res); w = sum(r[0] == "WARN" for r in res)
    print(f"TOTAL: {len(res) - f - w} pass, {w} warn, {f} fail")
    return 1 if f else 0

if __name__ == "__main__":
    sys.exit(main())
