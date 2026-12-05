#!/usr/bin/env python3
"""Point a published page at the host that actually serves it.

Usage: python3 config/fix_canonical.py <project-dir> <live-url>

fenjan-v15 shipped with <link rel=canonical> and og:url pointing at
https://finjan-coffee.pages.dev/ - a Cloudflare Pages domain that serves nothing
because there is no token. A canonical that names a dead domain tells Google the
real page is somewhere else, and it is exactly the kind of thing a model writes
from the plan instead of from the deploy result. The runner knows the URL the
page is actually served from, so the runner sets it after deploy.

Rewrites, only when they differ from <live-url>:
  index.html   <link rel="canonical" href>, <meta property="og:url" content>
  sitemap.xml  <loc> entries that are not under <live-url>
  robots.txt   Sitemap: line

Exit 0 when something changed (caller republishes), 3 when nothing changed,
2 when the directory has no index.html.
"""
import os
import re
import sys

FILES = ("index.html", "sitemap.xml", "robots.txt")


def rewrite_index(path, url):
    with open(path, encoding="utf-8") as f:
        src = f.read()
    out = src

    def sub(pattern, text):
        return re.sub(pattern, lambda m: m.group(1) + url + m.group(3), text, flags=re.I)

    # <link rel="canonical" href="..."> and the reversed attribute order.
    out = sub(r'(<link\b[^>]*\brel=["\']canonical["\'][^>]*\bhref=["\'])([^"\']*)(["\'])', out)
    out = sub(r'(<link\b[^>]*\bhref=["\'])([^"\']*)(["\'][^>]*\brel=["\']canonical["\'])', out)
    # <meta property="og:url" content="..."> and the reversed attribute order.
    out = sub(r'(<meta\b[^>]*\bproperty=["\']og:url["\'][^>]*\bcontent=["\'])([^"\']*)(["\'])', out)
    out = sub(r'(<meta\b[^>]*\bcontent=["\'])([^"\']*)(["\'][^>]*\bproperty=["\']og:url["\'])', out)
    return src, out


def rewrite_sitemap(path, url):
    with open(path, encoding="utf-8") as f:
        src = f.read()
    base = url.rstrip("/") + "/"
    out = re.sub(r"<loc>[^<]*</loc>", f"<loc>{base}</loc>", src)
    return src, out


def rewrite_robots(path, url):
    with open(path, encoding="utf-8") as f:
        src = f.read()
    base = url.rstrip("/") + "/"
    line = f"Sitemap: {base}sitemap.xml"
    if re.search(r"(?mi)^\s*Sitemap:.*$", src):
        out = re.sub(r"(?mi)^\s*Sitemap:.*$", line, src)
    else:
        out = src.rstrip("\n") + "\n" + line + "\n"
    return src, out


def main():
    if len(sys.argv) < 3:
        print(__doc__.strip().splitlines()[2], file=sys.stderr)
        return 2
    directory, url = sys.argv[1], sys.argv[2].strip()
    url = url.rstrip("/") + "/"  # a directory index is canonical with the trailing slash
    if not re.match(r"^https://[^/]+", url):
        print(f"fix_canonical: not an https URL: {url!r}", file=sys.stderr)
        return 2
    index = os.path.join(directory, "index.html")
    if not os.path.isfile(index):
        print(f"fix_canonical: no index.html in {directory}", file=sys.stderr)
        return 2
    changed = []
    for name, fn in (("index.html", rewrite_index), ("sitemap.xml", rewrite_sitemap), ("robots.txt", rewrite_robots)):
        path = os.path.join(directory, name)
        if not os.path.isfile(path):
            continue
        before, after = fn(path, url)
        if after != before:
            with open(path, "w", encoding="utf-8") as f:
                f.write(after)
            changed.append(name)
    for name in changed:
        print(f"fix_canonical: {name} now points at {url}")
    if not changed:
        print(f"fix_canonical: nothing to change, already {url}")
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
