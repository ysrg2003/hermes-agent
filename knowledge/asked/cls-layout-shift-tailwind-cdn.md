# Asked: high CLS on an Arabic RTL mobile landing page (CDN CSS + web font)

Topic keywords: cls, layout shift, tailwind, cdn, google fonts, arabic, rtl, mobile, pagespeed
Asked: 2026-12-05 via google.com/ai (AI Mode). Status: takeaway VERIFIED against primary docs (below).
Trigger: a measured mobile CLS far over target on a page we built.

## Query sent (generic, no URLs, names or account details)
Arabic landing page on mobile has a high CLS (0.3+). Suspected causes: Tailwind loaded from a CDN script and a Google web font. How do I fix it, with code examples?

## Takeaway (verified, apply this)
1. CLS good <= 0.1, poor > 0.25. Source: https://web.dev/articles/cls (fetched 2026-12-05).
2. Do not build CSS in the browser from a CDN script: ship static CSS (inline in a style tag for single-file pages). This matches our own design standard; the answer only confirms it.
3. For a web font, a fallback `@font-face` using `size-adjust`, `ascent-override`, `descent-override`, `line-gap-override` makes the fallback match the real font so nothing jumps. Both descriptors exist: https://developer.mozilla.org/en-US/docs/Web/CSS/@font-face/size-adjust and https://developer.mozilla.org/en-US/docs/Web/CSS/@font-face/ascent-override. First choice stays system fonts (CLS 0, no tuning).
4. Put `lang="ar" dir="rtl"` on the html tag in the markup. Give img and svg explicit width and height.

## Not saved
The answer's links lost their subdomains when copied, and it gave specific override numbers; neither was verified, so neither is kept. Compute override values with a tool, not from the answer.
