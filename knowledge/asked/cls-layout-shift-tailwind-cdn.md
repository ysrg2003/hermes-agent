# Asked: CLS 0.336 on an Arabic mobile landing page (Tailwind CDN + Google Fonts)

Topic keywords: cls, layout shift, tailwind, cdn, google fonts, arabic, rtl, mobile, pagespeed
Asked: 2026-12-05 via google.com/ai (AI Mode), Arabic query, no secrets or account details.
Trigger: real failing case, fenjan-v7 live page measured CLS 0.336 on PSI mobile.
Caveat: the answer's links lost their subdomains when copied (shown as googleapis.com); the real hosts are fonts.googleapis.com and fonts.gstatic.com. Check any link before use.

## Question
صفحة هبوط عربية على الموبايل فيها CLS 0.336. السبب غالباً Tailwind من CDN وخط ويب من Google Fonts. إزاي أصلحها بالتفصيل وبأمثلة كود؟

## Answer, distilled
1. CLS 0.336 is far over the 0.1 target. Tailwind browser script builds CSS after load, so the page jumps. Fix: ship a static minified CSS file (`tailwindcss -i in.css -o out.css --minify`, or the standalone CLI without Node) and link it in the head. For our single-file pages: inline the CSS in a style tag.
2. Web fonts: Arabic fonts (Cairo, Tajawal) have different line height and glyph width than system fonts, so a late font moves the text. Fix: preconnect, request only the weights used, and define a fallback `@font-face` with `size-adjust`, `ascent-override`, `descent-override`, `line-gap-override` so the fallback has the same metrics. Fontpie computes the values.
3. Put `lang="ar" dir="rtl"` on the html tag in the markup, never set it by script.
4. Reserve space: `width` and `height` on every img (plus `h-auto`), explicit width and height on inline SVG icons.

## How we apply it
- Our design standard already forbids web fonts and CDN CSS/JS; this answer confirms that is the right fix, not just a rule. First choice: system fonts, inline CSS, which gives CLS 0 with no fallback tuning.
- If a web font is ever allowed: use the size-adjust fallback from point 2.
- plan_check `font` item already rejects Tailwind CDN. check_fixes has a `lighthouse CLS` entry; its example now matches this answer.
