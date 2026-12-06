# Centum rebuild trial evidence (stock Hermes, Gemini route)

Saved 2026-12-06 before the noindex change so the scored result survives.

- Run: https://github.com/ysrg2003/hermes-agent/actions/runs/47566251552 (slug centum-rebuild, tier build, 59 min, rc=99, state blocked)
- Live page: https://ysrg2003.github.io/hermes-agent/centum-rebuild/ (HTTP 200)
- Page size: index.html 2,114 bytes, FACTS.md 182 bytes. Header, three plain sections, one details item, five CSS rules. No images, no motion.

## PSI (pagespeed.web.dev, read from screenshots, 2026-12-05 23:49 to 23:50 Cairo)

| Form factor | Performance | Accessibility | Best Practices | SEO |
|---|---|---|---|---|
| Mobile | 100 | 100 | 100 | 100 |
| Desktop | 100 | 100 | 100 | 100 |

## Runner gate after two repair rounds: 8 of 17 failed

1. og:description missing
2. JSON-LD has Product only (no Organization/Person + WebSite/WebPage set)
3. JSON-LD has no FAQPage
4. Visible FAQ has 1 native details item (gate wants more)
5. Only 2 headings are real questions (the gate counted 2 and still failed it)
6. No dated or measured claim with a unit on the page
7. Number "9" on the page has no row in FACTS.md
8. Page CSS defines 4 of the 5 classes it uses

Log line: "gate: still 8 failures after 2 repair rounds - reported, not hidden".

## Reading

PSI 100 on every metric for a 2 KB page. The score does not measure the missing experience (AGENTS.md learning log entry 13).
The agent also committed to public main on its own (e5fbcde, 75466ef, 82ac058) because the run had no PROJECT_REPO.
