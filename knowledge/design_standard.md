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
- Measured target: PSI 100 Performance, 100 Accessibility, 100 Best Practices,
  100 SEO on BOTH mobile and desktop: eight scores, all 100, with the theme
  switch and the motion of sections 8 and 9 switched on. The reference sites
  hit exactly that. Measure all eight before saying done.

## 8. Light/dark theme switch (required)
Both reference sites ship it (measured 2026-12-04 from the live files). A page
without it is below the bar.
- Two full token sets (section 3) selected by `data-theme="light"|"dark"` on
  <html>. The light set must pass the same contrast rules (body >=7:1, muted
  >=4.5:1) with its own accent shade; dark stays the default look.
- First visit follows `prefers-color-scheme`; the visitor's choice is saved in
  `localStorage` and wins afterwards.
- NO FLASH: a tiny inline <script> in <head>, before any CSS paints, reads the
  saved choice (or the media query) and sets the attribute at once. Reference:
  `try{var t=localStorage.getItem("k");if(!t)t=matchMedia("(prefers-color-scheme:light)").matches?"light":"dark";document.documentElement.setAttribute("data-theme",t)}catch(e){}`
  Wrap in try/catch so private mode never breaks the page.
- The switch is a real <button> in the sticky header: >=44x44px tap target
  (36px visible is not enough on its own; pad it), `aria-label` in the page's
  language, `aria-pressed` kept in step, visible focus ring, works from the
  keyboard. The icon is inline SVG or a CSS glyph, never an emoji (emoji fonts
  are missing on some phones and show as empty boxes).
- On switch also update `<meta name="theme-color">` and set `color-scheme` so
  scrollbars and form controls match.
- No layout shift: both themes share the same sizes; only colours change. Do
  not animate `background` on the whole page (repaint cost); a 0.2s colour
  transition on small elements is enough.
- Check both themes at 390px and 1280px: no unreadable text, no invisible
  borders, every state from section 4 still visible.

## 9. Motion and scroll effects (required, within the performance rules)
Start from the exact snippet in section 12 below: it is the exact CSS/JS of the Centum reference
page (https://centum-template.vercel.app/), which holds PSI 100 on all 8 with every effect on.
Both reference sites ship them. They must make the page feel alive without
costing a single point.
- Allowed properties: `transform` and `opacity` only. Never animate width,
  height, top/left, margin, box-shadow on big areas, or anything that moves
  layout. CLS stays 0.
- Scroll reveal: below-the-fold section elements (h2, sub-heading, cards,
  price block, FAQ items) start at opacity 0 and translateY(26-46px), and get an
  `.in` class from ONE IntersectionObserver (threshold ~0.12, unobserve after the
  first hit). Stagger siblings with a CSS variable delay (index % 6 * 0.11s).
  Duration 0.6-0.8s, easing cubic-bezier(.2,.7,.2,1). Total JS for all of it:
  well under 1KB, no library.
- NEVER hide anything above the fold. The hero, the h1 and the LCP element are
  visible on first paint with no reveal class (otherwise LCP and TBT suffer).
- Fail-safe: the hidden state only exists when JS has run (add a `js` class to
  <html> from the script), and a CSS `animation: ... 0s 3.5s forwards` returns any
  still-hidden element to visible, so a failed script never leaves blank sections.
- Hover/press transitions from section 4: 0.15-0.35s on transform and
  border-color; cards lift translateY(-4px).
- `@media (prefers-reduced-motion: reduce)`: no reveal hiding, no transitions
  (`transition:none!important`), `scroll-behavior:auto`. Test it by emulating
  the setting; the page must still be complete and readable.
- Optional, safe polish: `scroll-behavior:smooth` for anchors, a CSS-only
  `@view-transition{navigation:auto}` fade, keyframes with transform/opacity
  only. No autoplay video, no parallax libraries, no scroll-jacking.
- Navigation effects (required, same transform/opacity rule, CSS-first):
  sticky header (`position:sticky;top:0`) that shrinks or gains a shadow after
  scrolling a few px (one class toggled by the same small script, no layout shift:
  fixed header height, change only padding via transform or background/opacity);
  active-link highlight for the section in view (the same IntersectionObserver, one
  class swap); `scroll-behavior:smooth` plus `scroll-padding-top` for anchors;
  hover/focus transitions on every link, button and card; a visible micro-interaction
  on the main button (press scale .97) and on the theme switch.
- Content is never hidden from crawlers: reveal only changes opacity/transform,
  all text stays in the HTML, and nothing waits for JS to exist.
- Measure AFTER adding motion: Lighthouse mobile and desktop, all four scores
  100, CLS 0, TBT under 50ms, LCP not delayed. If motion costs a point, cut the
  effect, never the score.


## 10. SEO, GEO and AEO (required, each item is checkable)
Speed is not enough. The page must also be found (SEO), quoted by AI assistants
that read the web (GEO) and able to answer a question directly (AEO). The
reference site ships every item below (measured 2026-12-04). Run
`python3 config/seo_check.py <live-url>` and paste its TOTAL line in the report:
a page with any FAIL is not delivered; every WARN is named and explained.
SEO, on the page:
- <title> 30-65 characters (66-90 may be cut), brand and the one promise in it.
- Meta description 70-170 characters that says what it is, for whom, and one
  concrete number. Written for a person, not a keyword list.
- Exactly one h1, headings in order, `lang` (and `dir="rtl"` for Arabic) on <html>.
- One canonical URL, https, equal to the URL you publish. If the page is served
  from two URLs, both point to the one canonical.
- Open Graph (title, description, image, url, type) and twitter:card
  summary_large_image; the image is a real file that loads.
- Every image has alt text; link text says where it goes.
- Site files: `sitemap.xml` and `robots.txt` (with a `Sitemap:` line) at the
  host root. On a GitHub Pages project URL (`user.github.io/<repo>/page/`) crawlers
  read only the host root, which the project does not own: put the files next to
  the page anyway, say so in the report as a WARN, and recommend a domain or a
  user-level site for the real fix. Never claim robots.txt works there.
Structured data (JSON-LD, one `@graph`), must parse:
- Organization (name, url, logo) + WebSite + the main entity (Product or
  SoftwareApplication or Article) with `offers` (price, priceCurrency,
  availability) + FAQPage.
- The schema must match the visible page: every FAQPage question is a visible
  <summary>, the same count, same wording; prices and dates in the schema equal
  the ones on screen. Hidden or mismatched schema is a defect, not an extra.
AEO (answer engines and featured snippets):
- FAQ is 6-10 real questions people ask, each answered in the first sentence in
  25-60 words, then detail. Native <details>. No answer that starts with
  "it depends" or repeats the question.
- At least one section heading is phrased as a question, followed directly by
  its one-sentence answer.
GEO (generative engines quoting the page):
- Entity clarity: the first screen of text names the product and what it is in
  one plain sentence ("X is a Y that does Z for W"), with the same name used
  everywhere (no alternate spellings).
- Quotable facts: measured numbers with their unit, the method and a date
  ("100/100 on PageSpeed Insights, mobile, measured 2026-12-04"). No claim
  without a source or a date.
- `/llms.txt` (one-paragraph summary plus links to the key pages, as the
  reference does) next to or at the root of the site, and the same facts as the
  page, never different ones.
- Clear authorship and contact: a real contact line in the footer, the maker
  named, update date visible.

## 11b. Where pages are published (owner decision, 2026-12-04)
Default host is Cloudflare Pages (free). Fallback order: Vercel, then GitHub Pages.
When the user names a host, use that one (`DEPLOY_TARGET=cloudflare|vercel|github`).
Publish only through `config/deploy.sh` (the "Deploy page" workflow calls it) and
report which host served. Every rule in this file (PSI 100 x8, seo_check with its
layout and motion lines, FACTS.md) applies to the live URL on whatever host served.
On a `*.pages.dev` or `*.vercel.app` root URL, canonical/sitemap/robots use that root.

## 11a. Every number has a source (required, checkable)
A number on a page is a claim. Before it ships it must be traced to a source:
the product's own repo, its docs, or a measured result. Not memory, not a brief
that nobody checked (a brief once said 5 home layouts; the product has 8).
- The project keeps `FACTS.md` with one row per number on the page:
  `| number | what it counts | source (URL or repo file) |`.
- Count claims ("8 layouts", "9 providers", "24/7") are checked against the
  source named in the row, opened and read in this run.
- `python3 config/seo_check.py <url> --facts projects/<slug>/FACTS.md` fails on
  any page number without a row and on any row without a source.

## 11. "Done" means all of this is true
- FACTS.md exists and the facts check in seo_check.py has zero FAIL.
- <main> landmark present, one h1, headings in order, skip link.
- Every link and button clicked in a browser and verified to land somewhere
  real; no dead ends, no "#" stubs, no placeholder text anywhere.
- Phone-width screenshot taken at 390px and looked at, in BOTH themes, scrolled
  through the whole page (not just the top).
- Theme switch works, survives a reload without a flash, and respects the
  system setting on the first visit; reduced-motion emulation tested.
- PageSpeed Insights is THE measurement (owner standing rule, 2026-12-04): on the
  published live URL, open pagespeed.web.dev in the browser (no API key needed):
  https://pagespeed.web.dev/analysis?url=<url-encoded live URL>&form_factor=mobile
  and again with &form_factor=desktop. Wait for "Report from ...". Report the
  eight PSI scores (Performance, Accessibility, Best Practices, SEO, mobile and
  desktop), the report time, the live URL tested, and keep a screenshot of each
  report. All eight must be 100. The PSI API without a key returns 429, so use
  the page. Local Lighthouse is only a quick pre-check before publishing; it never
  replaces the PSI numbers in the report.
- `python3 config/seo_check.py <live-url>` run on the published URL: zero FAIL,
  its TOTAL line and every WARN reported (section 10).
- Motion checklist, all present on the live page (seo_check "motion" lines PASS):
  scroll reveal with IntersectionObserver, motion/hover transitions, micro-interactions,
  sticky header, active-link highlight, smooth scroll, prefers-reduced-motion block.
  With all of it on: all 8 PSI scores 100 (mobile and desktop, four each), TBT 0, CLS 0.
- The layout lines of that same seo_check run all PASS: no sideways scroll at 390px and
  1280px (scrollWidth equals the viewport), text visible on the first screen, theme switch
  visible and on-screen at 390px. PSI scores of 100 do not prove this; a page can score
  100 and still be blank on a phone. If a layout line FAILs, fix it and re-run before reporting.
- Contrast checked against the ratios above; focus-visible checked by tabbing.
- Title, meta description, Open Graph, canonical URL set.
- A live URL exists and is reachable. A page with no URL is not delivered.
- Grade stated in the report: pass or fail against this file, with the failing
  item named. Below the bar is not delivered.

## 12. Motion snippet (copied from the Centum reference page, PSI 100 on all 8)

Source: https://centum-template.vercel.app/ (inline CSS + 3 inline scripts, read 2026-12-04).
That page holds Lighthouse/PSI 100 mobile and desktop with all of this on. Copy these
patterns, rename the selectors to your page, keep the rules: transform and opacity
only, hero never hidden, everything off under reduced motion.

## What the reference does (and what it does not)
- Reveal on scroll: one IntersectionObserver, `.rv` -> `.in`, stagger via `--d`, 0.8s,
  removes the classes 1.9s later so hover transforms are not blocked. Fail-safe
  keyframe `fail` shows everything after 3.5s even if JS dies.
- Hero entrance: CSS keyframes `up` / `hi`, staggered by nth-child, no JS.
- Sticky nav: `position:sticky;top:0`. Nav link underline grows on hover/focus
  (`scaleX`, transform only).
- Buttons: lift + scale on hover, press scale .97 on :active. Cards lift -9px with a
  glow. Images lift. FAQ `details` fade/slide open.
- Smooth scroll: `html{scroll-behavior:smooth}`.
- Page-to-page fade: `@view-transition{navigation:auto}`.
- Theme toggle: `.tg` button, `data-t` on <html>, saved in localStorage, set by an
  inline script in <head> BEFORE first paint (no flash), meta theme-color updated.
- Reduced motion: one block kills all animation and transition.
- NOT in the reference: shrinking header, active-section link highlight. Add them
  only with the small additions at the bottom, and re-measure.

## CSS
```css
html{scroll-behavior:smooth}
.nav{position:sticky;top:0;z-index:9;background:rgba(11,16,32,.92);border-bottom:1px solid #1d2745}
nav a:hover{color:#fff}
.btn.p:hover{background:#4ade80}
.btn.o:hover{border-color:#7cc4ff}
/* motion: CSS only, transform/opacity only, no layout shift, off under reduced-motion */
@media(prefers-reduced-motion:no-preference){
@view-transition{navigation:auto}
::view-transition-old(root){animation:vtout .18s ease both}::view-transition-new(root){animation:vtin .28s ease both}
@keyframes vtout{to{opacity:0}}@keyframes vtin{from{opacity:0}}
@keyframes up{from{transform:translateY(44px)}to{transform:none}}@keyframes hi{from{transform:translateX(60px) scale(.92)}to{transform:none}}@keyframes fail{to{opacity:1;transform:none}}
@keyframes rise{from{opacity:0;transform:translateY(26px)}to{opacity:1;transform:none}}
@keyframes pop{from{opacity:0;transform:scale(.96)}to{opacity:1;transform:none}}
.hero .hg>div:first-child>*{animation:up .9s cubic-bezier(.2,.7,.2,1) both}
.hero .hg>div:first-child>:nth-child(2){animation-delay:.12s}.hero .hg>div:first-child>:nth-child(3){animation-delay:.24s}.hero .hg>div:first-child>:nth-child(4){animation-delay:.36s}.hero .hg>div:first-child>:nth-child(5){animation-delay:.48s}.hero .hg>div:last-child{animation:hi 1.1s cubic-bezier(.2,.7,.2,1) .2s both}
.nav{transition:box-shadow .3s}
nav a{position:relative;transition:color .2s}nav a:after{content:"";position:absolute;left:0;right:0;bottom:-5px;height:2px;background:#22c55e;transform:scaleX(0);transform-origin:left;transition:transform .25s}nav a:hover:after,nav a:focus-visible:after{transform:scaleX(1)}
.btn{transition:transform .18s,background .2s,border-color .2s,box-shadow .25s}
.btn:hover{transform:translateY(-4px) scale(1.04)}.btn.p:hover,.btn.s:hover{box-shadow:0 12px 34px rgba(34,197,94,.5)}.btn:active{transform:scale(.97)}
.card,.sg div,.lgc{transition:transform .25s,border-color .25s,box-shadow .25s}
.card:hover,.sg div:hover,.lgc:hover{transform:translateY(-9px) scale(1.02);border-color:#22c55e;box-shadow:0 22px 48px rgba(0,0,0,.45),0 0 0 1px #22c55e,0 0 34px rgba(34,197,94,.22)}
.shot,.shots img{transition:transform .35s,box-shadow .35s}.shots img:hover{transform:translateY(-8px) scale(1.03);box-shadow:0 24px 60px rgba(0,0,0,.5)}
details{transition:border-color .25s,background .25s}details[open],details:hover{border-color:#2f4aa0}details[open] p{animation:up .3s ease both}
summary{transition:color .2s}summary:hover{color:#7cc4ff}
.js .rv{opacity:0;transform:translateY(46px) scale(.97);transition:opacity .8s cubic-bezier(.2,.7,.2,1),transform .8s cubic-bezier(.2,.7,.2,1);transition-delay:var(--d,0s);animation:fail 0s 3.5s forwards}
.js .rv.in{opacity:1;transform:none}
.js h2.rv{transform:translateX(-40px)}[dir=rtl] .js h2.rv,.js[dir=rtl] h2.rv{transform:translateX(40px)}.js h2.rv.in{transform:none}
}
@media(prefers-reduced-motion:reduce){html{scroll-behavior:auto}*,*:before,*:after{animation:none!important;transition:none!important}}

.tg{width:36px;height:36px;border-radius:10px;border:1px solid #2a3560;background:transparent;color:inherit;cursor:pointer;font-size:18px;line-height:1;padding:0;flex:none;margin-inline-start:auto}
.tg:before{content:"\2600"}
html[data-t=light] .tg:before{content:"\263E"}
```

## JS 1: in <head> (theme before paint + reveal observer)
```js
try{var t=localStorage.getItem("ct");if(!t)t=matchMedia("(prefers-color-scheme:light)").matches?"light":"dark";document.documentElement.setAttribute("data-t",t)}catch(e){}
```
```js
if(!matchMedia("(prefers-reduced-motion:reduce)").matches&&window.IntersectionObserver){document.documentElement.className+=" js";addEventListener("DOMContentLoaded",function(){var io=new IntersectionObserver(function(e){e.forEach(function(x){if(x.isIntersecting){var t=x.target;t.classList.add("in");io.unobserve(t);setTimeout(function(){t.classList.remove("rv","in");t.style.removeProperty("--d")},1900)}})},{threshold:.12});document.querySelectorAll(".sec h2,.sec .sub,.sec .lead,.sec .card,.sec .shots img,.sec details,.sec .price,.sec .tw,.sg div,.lgc").forEach(function(el){el.classList.add("rv");el.style.setProperty("--d",(Array.prototype.indexOf.call(el.parentNode.children,el)%6)*.11+"s");io.observe(el)})})}
```

## JS 2: theme toggle click handler
```js
document.addEventListener("click",function(e){var b=e.target.closest&&e.target.closest(".tg");if(!b)return;var h=document.documentElement,t=h.getAttribute("data-t")==="light"?"dark":"light";h.setAttribute("data-t",t);b.setAttribute("aria-pressed",t==="light");try{localStorage.setItem("ct",t)}catch(x){}var m=document.querySelector("meta[name=theme-color]");if(m)m.content=t==="light"?"#f6f8fd":"#0b1020"})
```

## Optional small additions (not in the reference; measure PSI after adding)
```css
.nav.sc{box-shadow:0 6px 24px rgba(0,0,0,.28)}
nav a.on{color:#fff}nav a.on:after{transform:scaleX(1)}
```
```js
addEventListener("scroll",function(){document.querySelector(".nav").classList.toggle("sc",scrollY>8)},{passive:true});
```
Active link: observe each section id with a second IntersectionObserver
(rootMargin "-40% 0px -55% 0px") and toggle `.on` on the matching `nav a[href="#id"]`.
Header height stays fixed, so CLS stays 0.

## 13. Motion kit (REQUIRED on every landing page; checked by seo_check)

Files: `knowledge/motion_kit.css` (paste into the page's <style>) and `knowledge/motion_kit.js` (paste into an inline <script defer> at the end of body). 12 effects, all transform/opacity or IntersectionObserver, reduced-motion safe, no layout shift:
scroll progress bar, marquee/ticker, staggered section reveal (your base reveal + `transition-delay` per child), animated counters, hover tilt (3D), hover lift, button ripple, animated gradient hero, floating hero art, nav shrink on scroll, active-section highlight, parallax-lite via scroll-driven transform, page transitions (`@view-transition`).

HTML hooks the kit needs: `<div class="prog"></div>` as first child of body; `<nav class="nav">` with `.links a[href^="#"]` pointing at section ids; `.hero` with a `.float` child (art); `<div class="mq"><div class="mq-t"><span>..</span>...</div></div>` (duplicate the spans once, second copy aria-hidden); numbers as `<span data-count="120">120</span>` (the real number stays in the text, so no-JS and crawlers see it); `.card`, `.stat`, `.btn` classes on cards, stat boxes and buttons.

Rule: seo_check requires at least 8 of the 12 distinct effects on the live page (line "motion kit: at least 8 distinct effects"). A page below 8 is not Done. After adding the kit, measure PSI mobile + desktop on the live URL again (must stay 100 / TBT 0 / CLS 0). If PSI drops, remove the most expensive effect (parallax, tilt) first, never the reduced-motion block.
