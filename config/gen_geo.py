#!/usr/bin/env python3
"""Guarantee the machine-readable files a published page must have.

fenjan-v20 was published with index.html + FACTS.md and no robots.txt,
sitemap.xml or llms.txt, so three tracker leaves (seo:robots.txt reachable,
seo:sitemap.xml reachable, seo:llms.txt reachable) could never pass and the
page shipped without them. Publishing is the runner's job, so the runner makes
sure they exist with the host the page is actually served from - the same way
config/fix_canonical.py fixes canonical/og:url after deploy.

What this writes (only what is missing or pointing at a stale host):
  robots.txt   User-agent: * / Allow: / + the live sitemap URL
  sitemap.xml  one <url><loc> for the live URL, lastmod today
  llms.txt     short plain-text description of the page for LLMs

The words come from the page itself (title, meta description) and FACTS.md, so
the numbers stay the ones the page already claims. This does not invent facts.

Usage: python3 config/gen_geo.py <dir> <live-url>
Exit:  0 = files changed (republish), 1 = nothing to change, 2 = bad arguments
"""
import datetime
import html
import os
import re
import sys


def read(path):
    try:
        with open(path, encoding="utf-8") as fh:
            return fh.read()
    except OSError:
        return ""


def page_title(doc):
    m = re.search(r"<title[^>]*>(.*?)</title>", doc, re.S | re.I)
    t = re.sub(r"\s+", " ", html.unescape(m.group(1))).strip() if m else ""
    return t


def page_desc(doc):
    for pat in (
        r'<meta[^>]+name=["\']description["\'][^>]+content=["\'](.*?)["\']',
        r'<meta[^>]+content=["\'](.*?)["\'][^>]+name=["\']description["\']',
        r'<meta[^>]+property=["\']og:description["\'][^>]+content=["\'](.*?)["\']',
    ):
        m = re.search(pat, doc, re.S | re.I)
        if m:
            return re.sub(r"\s+", " ", html.unescape(m.group(1))).strip()
    return ""


def facts_lines(path, limit=12):
    """Full fact sentences out of FACTS.md, without the markdown dressing.

    FACTS.md is written as markdown (bold labels, numbered items, a source line
    under each claim). llms.txt should read as plain sentences, so strip the
    emphasis and list markers and keep only lines that carry a whole claim.
    """
    out = []
    for raw in read(path).splitlines():
        line = raw.strip().lstrip("-*").replace("**", "").replace("__", "").strip()
        if not line or line.startswith("#") or line.startswith("|") or line.startswith("---"):
            continue
        if line.endswith(":") or len(line) < 25:
            continue
        out.append(re.sub(r"\s+", " ", line))
        if len(out) >= limit:
            break
    return out


def write_if_changed(path, text):
    old = read(path)
    if old == text:
        return False
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)
    return True


def main():
    if len(sys.argv) < 3:
        print("usage: gen_geo.py <dir> <live-url>", file=sys.stderr)
        return 2
    d, url = sys.argv[1], sys.argv[2]
    if not url.startswith("http"):
        print("gen_geo: live url is not a url: %s" % url, file=sys.stderr)
        return 2
    if not url.endswith("/"):
        url += "/"
    doc = read(os.path.join(d, "index.html"))
    if not doc:
        print("gen_geo: no index.html in %s - nothing to describe" % d, file=sys.stderr)
        return 2
    title = page_title(doc) or os.path.basename(os.path.abspath(d))
    desc = page_desc(doc)
    today = datetime.date.today().isoformat()
    changed = []

    robots = "User-agent: *\nAllow: /\n\nSitemap: %ssitemap.xml\n" % url
    if write_if_changed(os.path.join(d, "robots.txt"), robots):
        changed.append("robots.txt")

    sitemap = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        "  <url>\n    <loc>%s</loc>\n    <lastmod>%s</lastmod>\n"
        "    <changefreq>weekly</changefreq>\n    <priority>1.0</priority>\n"
        "  </url>\n</urlset>\n" % (url, today)
    )
    if write_if_changed(os.path.join(d, "sitemap.xml"), sitemap):
        changed.append("sitemap.xml")

    lines = ["# %s" % title]
    if desc:
        lines.append("> %s" % desc)
    lines += ["", "## Page", "- [%s](%s)" % (title, url)]
    facts = facts_lines(os.path.join(d, "FACTS.md"))
    if facts:
        lines += ["", "## Facts stated on the page (source in FACTS.md)"]
        lines += ["- %s" % f for f in facts]
    lines.append("")
    if write_if_changed(os.path.join(d, "llms.txt"), "\n".join(lines)):
        changed.append("llms.txt")

    if changed:
        print("gen_geo: wrote %s for %s" % (", ".join(changed), url))
        return 0
    print("gen_geo: robots.txt, sitemap.xml, llms.txt already correct for %s" % url)
    return 1


if __name__ == "__main__":
    sys.exit(main())
