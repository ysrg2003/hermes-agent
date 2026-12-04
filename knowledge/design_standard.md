# Design standard for any page Hermes builds

Owner direction via main, 2026-12-04: "build a landing page" means output at the
level of our own two sites. The bar lives here, not in anyone's instructions.
Read this before building a page, and grade the result against it before
reporting the page built.

Sources, measured from the live files on 2026-12-04 (not from screenshots):
- https://centum-template.vercel.app/ (31,477 bytes, one file, PSI 100/100/100/100 mobile)
- https://solancer-notion-template.vercel.app/ (36,703 bytes, one file, PSI 100 mobile)

## 1. Layout and rhythm
- One column, container max-width 1080-1140px, side padding 20px, centred.
- Section vertical padding 56-72px top and 40px bottom; alternate sections use
  the second background token so the page reads as bands, never one flat block.
- Content width inside a section: text blocks capped near 60-70 characters.
- Nothing wider than the viewport at 320px. No horizontal scroll, ever.

## 2. Type scale (system fonts only, no web fonts)
- Font stack: system-ui, -apple-system, "Segoe UI", Roboto, Arial, plus an
  Arabic-capable fallback ("Noto Sans Arabic" / "Segoe UI Arabic"). Zero font
  downloads; the reference sites ship none.
- Hero h1: clamp(34px, 5vw, 56px) up to clamp(2.2rem, 6vw, 3.7rem); weight 800;
  line-height 1.1-1.2; one accent-coloured fragment inside the sentence.
- Section h2: clamp(26px, 3.4vw, 38px), weight 700-800, with a one-line
  sub-heading underneath in the muted colour.
- Card title: 18-20px, weight 700. Body: 15-16px, weight 400, line-height 1.6-1.7.
- Small print, badges, footer: 13-14px (0.92-0.95rem), muted colour.
- Weights in use: 400 body, 650-700 labels and buttons, 800 headings. Nothing
  below 400, no italics for emphasis.

## 3. Colour tokens and contrast
Dark scheme, one accent family, one success green. Tokens (Solancer values,
Centum's navy family is equivalent):
- --bg #0b0d12, --bg2 #11141c, --card #141824, --line #262c40
- --tx #eceef4 (body text on bg: ~16:1), --mu #a9afc0 (muted: ~7:1)
- --ac #8fa8ff, --ac2 #b79cff (gradient accent), --on #0b0d12 (text on accent)
- Centum family: navy #0b1020, panel #111a36, green #22c55e with #04210f text on it.
- Rules: body text never below 7:1 on its background; muted text still ≥4.5:1;
  accent used for exactly one emphasis per section; never colour alone to carry
  meaning (add weight or a border).

## 4. Buttons and every interaction state
- Primary: pill (border-radius 999px) with min-height 48px and 0 24px padding,
  or 13px 24px with radius 10px; weight 700; 2px transparent border reserved so
  the hover border does not shift layout.
- Secondary: transparent fill, 2px border, same geometry as primary.
- States that must exist on every interactive element:
  default, hover (translateY(-4px) or a real background/border change),
  focus-visible (outline 3px solid accent, offset 3px), active, visited.
- Every button and nav link points at a real destination. A dead link, an href="#"
  with no target, or a button with no handler is a defect, not a placeholder.
- Tap targets ≥44x44px at phone width; nav links get padding, not bare text.

## 5. Cards and section patterns
- Cards: radius 12-16px, 1px --line border, --card fill, 18-22px padding, one
  h3, one short paragraph, hover = translateY(-4px) plus accent border.
- Recurring section order that both reference sites use: skip link, sticky
  header (logo + 3-5 nav links + one CTA), hero (h1 + sub + two CTAs + proof
  row), stats or social proof, feature cards, comparison or demo, single-price
  block with an included list, FAQ as native <details>, closing CTA, footer
  with links, contact and legal line.
- Pricing is one price with an explicit list of what is included. No tiers
  unless the product genuinely has tiers.

## 6. Mobile behaviour (test at 390px and 360px)
- Breakpoints at 820px and 560px, same as both reference sites.
- Nav collapses to a single row or a menu; hero stacks; two-column blocks become
  one; cards full width; tables scroll inside their own container.
- Headings clamp, never overflow; long words wrap; no fixed pixel widths that
  break at 320px.

## 7. Performance budget
- One self-contained HTML file with inline critical CSS. No frameworks, no
  libraries, no web fonts, no analytics or third-party scripts in the first
  paint. Only external requests that earn their place (a real badge or image),
  each sized and lazy-loaded.
- Budget: page under ~40KB of HTML+CSS, FCP and LCP ≤1.0s on Moto G Power with
  slow 4G, TBT under 50ms, CLS 0.
- Measured target: PSI mobile 100 Performance, 100 Accessibility, 100 Best
  Practices, 100 SEO. The reference sites hit exactly that.

## 8. "Done" means all of this is true
- <main> landmark present, one h1, headings in order, skip link.
- Every link and button clicked in a browser and verified to land somewhere
  real; no dead ends, no "#" stubs, no placeholder text anywhere.
- Phone-width screenshot taken at 390px and looked at.
- Contrast checked against the ratios above; focus-visible checked by tabbing.
- Title, meta description, Open Graph, canonical URL set.
- A live URL exists and is reachable. A page with no URL is not delivered.
- Grade stated in the report: pass or fail against this file, with the failing
  item named. Below the bar is not delivered.
