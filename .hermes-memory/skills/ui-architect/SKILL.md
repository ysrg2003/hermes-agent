---
name: ui-architect
description: Use when building web UIs. Enforces layout & PSI 100 gates.
---

# بروتوكول تصميم وبناء الواجهات والصفحات

## 1. اختيار البنية المناسبة
- **صفحات الهبوط والمواقع التعريفية (Landing Pages):** التزم بملف HTML واحد ذاتي الاحتواء (`<40KB`) مع CSS مضمّن، خطوط النظام فقط (بدون Web Fonts)، وبدون أطر برمجية ثقيلة لتحقيق 100/100/100/100 على Lighthouse. راجع `knowledge/design_standard.md` وطبّق بنية الأقسام القياسية (skip link، هيدر ثابت، هيرو، إثبات أرقام، كروت مميزات، مقارنة، سعر واحد بقائمة، FAQ بـ `<details>`، CTA ختامي، فوتر).
- **تطبيقات الويب التفاعلية الكاملة:** استخدم Next.js (App Router) أو Vite + React + TypeScript مع Tailwind CSS وShadcn UI، وتحقّق بـ `npm run build` و`npx tsc --noEmit`.

## 2. قواعد التنفيذ والتباين
- **الأيقونة المفضلة (Favicon):** أضف `<link rel="icon" href="data:image/svg+xml,...">` مضمّناً في أي صفحة مستقلة؛ غيابه يسبب 404 على `/favicon.ico` ويُسقط تقييم Best Practices في Lighthouse من 100 إلى 96 بسبب `errors-in-console`.
- **الروابط والأزرار:** ممنوع `href="#"` أو أزرار بلا هدف؛ كل رابط داخلي يطابق `id` موجود، وكل زر شراء أو معاينة يشير لوجهة حقيقية.
- **التباين والخطوط العربية:** لا تقل نسبة تباين النص الأساسي عن `7:1` والنص الثانوي عن `4.5:1`. في العناوين العربية التي تحتوي كلمات إنجليزية، اجعل `line-height` بين `1.2` و`1.25` وتجنب إنهاء العنوان بنقطة بعد الكلمة الإنجليزية حتى لا تنفصل بصرياً في RTL.

## 3. بوابة الفحص والنشر الإلزامية قبل التسليم
1. **اختبار المتصفح (Patchright/Playwright):**
   - تحقّق من عدم وجود تمرير أفقي (`scrollWidth <= innerWidth`) عند عرض `320px` و`390px` و`1280px`.
   - تحقّق من أن كل رابط وزر و`<summary>` له مساحة لمس `>= 44x44px` على عرض `390px` (بما فيها روابط الفوتر — أعطها `min-width: 44px; padding: 0 8px`).
   - اضغط العناصر التفاعلية (مثل `<details>`) وتنقّل بالـ `Tab` للتأكد من ظهور `focus-visible` (`outline: 3px solid`).
2. **الفحص البصري:** التقط سكرين شوت على عرض `390px` وافحصه عبر `vision_analyze` لاكتشاف أي تداخل أو قص أو تزاحم.
3. **النشر والقياس الحي:** انشر عبر `bash config/deploy.sh <dir> <project>` وتأكد من رجوع `HTTP 200` على الرابط الحي. إذا أعاد PageSpeed Insights API خطأ `429`، شغّل `npx --yes lighthouse <live-url> --only-categories=performance,accessibility,best-practices,seo --chrome-flags="--headless --no-sandbox --disable-gpu"` باستخدام مسار Chromium من Patchright.

## 8. صفحة هبوط: الخطوات الإلزامية (معيار المستخدم)
1. اقرأ `knowledge/design_standard.md` كاملاً قبل أي كتابة (الأقسام 11 و11a و13).
2. انسخ `knowledge/motion_kit.css` و`knowledge/motion_kit.js` داخل الصفحة (12 تأثير حركة)، وأضف عناصر HTML اللي بيحتاجها الكيت (القسم 13).
3. كل رقم في الصفحة له سطر مصدر في FACTS.md.
4. انشر على الرابط الحي (`config/deploy.sh`) وبعدين شغّل `python3 config/seo_check.py <الرابط> --facts <الرابط>/FACTS.md` وكرّر الإصلاح لحد ما FAIL = 0.
5. قيّم الرابط الحي في pagespeed.web.dev موبايل وديسكتوب، وقدّم الأرقام الفعلية فقط.

## 9. بوابة الخطة قبل البناء (إلزامية — قرار المالك 2026-12-05)
قبل ما تكتب أي HTML، اكتب `plan.md` في جذر مساحة العمل، وخلّي `python3 config/plan_check.py plan.md` يطلع `FAIL = 0`. البناء ممنوع قبل كده، والحد الأقصى جولتين مراجعة.
- العناوين المطلوبة في الخطة: `# Plan` وبعده `## Sections` (3 عناصر على الأقل)، `## Copy` (النصوص الفعلية)، `## Facts` (كل رقم ومصدره + `FACTS.md`)، `## Motion` (8 تأثيرات على الأقل من `knowledge/motion_kit.css`)، `## SEO` (`meta description, canonical, og:title, og:description, og:image, og:url, og:type, twitter:card`)، `## JSON-LD` (`Organization/Person, WebSite/WebPage, Product/SoftwareApplication/Article, FAQPage` والـ FAQ في `<details>`)، `## GEO` (`robots.txt, sitemap.xml, llms.txt`)، `## Font + CLS` (خطوط النظام أو self-host، ممنوع Tailwind من CDN، ومساحة محجوزة للصور)، `## Mobile` (390px وبدون تمرير أفقي)، `## Host order` (cloudflare ثم vercel ثم gh-pages).
- الفحص بيقرا الخطة بالكلمات المفتاحية دي بالإنجليزي، فاكتبها زي ما هي حتى لو الشرح بالعربي.
- لو المهمة مش بناء صفحة، اكتب سطر واحد في `plan.md`: `no page: <السبب>`.
- بعد الخطة والبناء والنشر: نفس الفحص على الرابط الحي (`seo_check` + PSI موبايل وديسكتوب) وجولتين إصلاح تلقائي. الخطة اللي ما اتنفذتش = الصفحة مش مسلّمة.
