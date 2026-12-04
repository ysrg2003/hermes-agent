#!/usr/bin/env python3
"""Pre-build plan gate. Validates plan.md against knowledge/design_standard.md.

Usage:
  python3 config/plan_check.py plan.md

The build may not start until this prints zero FAIL. Every FAIL names the missing
item and the standard section it comes from, so the agent can fix it in one pass.

Why: fenjan-v7 (run 47409969537) published a page with 27 seo_check failures,
zero JSON-LD and zero motion effects. A post-build check alone finds the damage
after the tokens are spent. The plan is the cheap place to catch it.
"""
import re
import sys

EFFECTS = {
    "scroll progress bar": r"scroll progress|\bprog\b|شريط التقدم",
    "marquee/ticker": r"marquee|\bmq\b|شريط متحرك",
    "staggered section reveal": r"stagger|reveal",
    "animated counters": r"counter|data-count|عدّاد|عداد",
    "hover tilt (3D)": r"tilt",
    "hover lift": r"lift",
    "button ripple": r"ripple",
    "animated gradient hero": r"gradient",
    "floating hero art": r"float",
    "nav shrink on scroll": r"nav shrink|shrink",
    "active-section highlight": r"active.?section|active.?link",
    "parallax-lite": r"parallax",
    "page transitions": r"view-transition|page transition",
}

BANNED = [
    (r"cdn\.tailwindcss\.com|@tailwindcss/browser|tailwind\s+browser\s+cdn",
     "plan still uses the Tailwind browser CDN; section 7/2 forbids it (14 KB+ JS, font swap, CLS)"),
    (r"cdn\.jsdelivr\.net/npm/@tailwindcss", "plan still uses the Tailwind CDN via jsdelivr"),
    (r"tailwind.{0,24}cdn|cdn.{0,24}tailwind", "plan still leans on a Tailwind CDN; section 7 forbids it"),
]


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    path = sys.argv[1]
    try:
        t = open(path, encoding="utf-8").read()
    except OSError as e:
        print(f"FAIL  plan.md readable  [{e}]")
        print("TOTAL: 0 pass, 0 fail (no plan)")
        return 1
    low = t.lower()
    res = []

    def ck(name, ok, detail=""):
        res.append(("PASS" if ok else "FAIL", name, "ok" if ok else str(detail)[:200]))

    # A task that does not build a page has nothing to plan. The plan pass writes
    # this one line instead, and the gate steps out of the way.
    if re.search(r"(?im)^\s*(no page|not a page|مفيش صفحة|مش صفحة|بدون صفحة)", low):
        print("PASS  plan gate not applicable  [task declares no page]")
        print("TOTAL: 1 pass, 0 fail")
        return 0

    # --- sections and copy (section 1, 5)
    has_sections = re.search(r"(?m)^#+.*\b(sections|sections? and copy|الأقسام|أقسام)\b", low) is not None
    bullets = len(re.findall(r"(?m)^\s*[-*+]\s+\S", t))
    ck("plan names the page sections", has_sections and bullets >= 3,
       f"sections heading={has_sections}, bullets={bullets} (need a 'Sections' heading and >=3 bullets)")
    arabic = len(re.findall(r"[\u0600-\u06FF]", t))
    ck("plan carries the actual copy", arabic >= 100, f"{arabic} Arabic chars (need >=100 of real page copy)")

    # --- facts (section 11a)
    has_facts = "facts.md" in low
    has_source = re.search(r"https?://|[\w-]+\.(md|json|csv)\b", t) is not None
    ck("plan traces every number to a source", has_facts and has_source,
       f"FACTS.md={has_facts}, a source URL/file={has_source}")

    # --- motion (section 13)
    found = [k for k, rx in EFFECTS.items() if re.search(rx, low)]
    ck("plan picks at least 8 motion-kit effects", len(found) >= 8,
       f"{len(found)}/8 found: {', '.join(found) if found else 'none'}")

    # --- SEO / GEO / AEO (section 10)
    seo = ["meta description", "canonical", "og:title", "og:description", "og:image",
           "og:url", "og:type", "twitter:card"]
    miss = [s for s in seo if s not in low]
    ck("plan lists the meta/OG items", not miss, f"missing: {miss}" if miss else "all 8 listed")
    jl = []
    if not re.search(r"organization|person", low):
        jl.append("Organization/Person")
    if not re.search(r"website|webpage", low):
        jl.append("WebSite/WebPage")
    if not re.search(r"product|softwareapplication|article", low):
        jl.append("Product/SoftwareApplication/Article")
    if "faqpage" not in low:
        jl.append("FAQPage")
    ck("plan lists the JSON-LD types", not jl, f"missing: {jl}" if jl else "all listed")
    geo = [s for s in ("robots.txt", "sitemap.xml", "llms.txt") if s not in low]
    ck("plan lists robots/sitemap/llms", not geo, f"missing: {geo}" if geo else "all listed")
    ck("plan puts the FAQ in native <details>", "details" in low,
       "<details> not mentioned (section 10 requires a visible FAQ in native <details>)")

    # --- CLS and font strategy (sections 2, 7)
    banned = [why for rx, why in BANNED if re.search(rx, low)]
    ck("plan keeps the font strategy CLS-safe", not banned, "; ".join(banned) if banned else "no CDN font/Tailwind")
    font = re.search(r"system font|self-host|@font-face|font-display", low) is not None
    cls = re.search(r"aspect-ratio|reserved|width=|min-height|font-display|سطر محجوز|مساحة محجوزة", low) is not None
    ck("plan states a font + reserved-space strategy", font and cls,
       f"font strategy={font}, reserved space={cls}")

    # --- mobile (section 6)
    mob = ("390px" in t or "390 px" in t) and re.search(r"sideways|scrollwidth|horizontal|أفقي", low) is not None
    ck("plan covers the 390px layout", mob, "needs 390px and a no-sideways-scroll note")

    # --- hosting (section 11b)
    host = all(k in low for k in ("cloudflare", "vercel", "gh-pages"))
    ck("plan states the host order", host, "needs cloudflare, vercel and gh-pages in order")

    for st, name, detail in res:
        print(f"{st}  {name}  [{detail}]")
    fails = sum(1 for st, _, _ in res if st == "FAIL")
    print(f"TOTAL: {len(res) - fails} pass, {fails} fail")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
