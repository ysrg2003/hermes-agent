## Task type: landing_page

## Steps
- الخطوة 1: تجهيز هيكل HTML5 الكامل للرئيسية مع دعم اللغة العربية (dir="rtl") وسمات SEO الأساسية وJSON-LD.
- الخطوة 2: إضافة ثيم فاتح وغامق (Light & Dark Theme) مع حفظ الاختيار في localStorage وحماية ضد الوميض ببرمجية مخبأة في الـ head.
- الخطوة 3: تضمين تأثيرات الحركة الحية من knowledge/motion_kit.css و knowledge/motion_kit.js (8 تأثيرات على الأقل مثل reveal, float, tilt, scroll progress bar, marquee, counters, nav shrink).
- الخطوة 4: بناء أقسام الصفحة كاملة: الهيدر الثابت مع تبديل الثيم، القسم الرئيسي (Hero) مع وصف دقيق ومواصفات صانع القهوة المحمول، قسم المميزات، قسم خطوات الاستخدام، قسم الأسئلة الشائعة بـ <details>، نموذج الطلب، والفوتر.
- الخطوة 5: التحقق من النشر على Cloudflare Pages و Vercel وإجراء فحص seo_check واختبارات الأداء (PSI 100).

## Copy
فنجان هو أول صانع قهوة تركي محمول يعمل بالـ USB. سخّن قهوتك بأعلى دقة وبرغوة متكاملة، في السيارة، المكتب، أو في السفر بسعر 29 دولاراً فقط بدلاً من 49 دولاراً.

## Facts
- السعر: 29 دولاراً أمريكياً (مقارنة بـ 49$) | مسجل في projects/fenjan-landing/index.html
- ضمان الجودة: ضمان استبدال سنتين ودعم فني على مدار الساعة | مسجل في projects/fenjan-landing/index.html
- الأداء: استهلاك طاقة منخفض متوافق مع منافذ Type-C وشواحن السيارات والباوربانك | مسجل في knowledge/design_standard.md

## Motion
scroll progress bar, marquee, staggered reveal, counters, tilt, lift, ripple, gradient hero float, nav shrink, active-section highlight

## SEO
meta description, canonical, og:title, og:description, og:image, og:url, og:type, twitter:card

## JSON-LD
Organization, WebSite, Product, FAQPage

## GEO
robots.txt, sitemap.xml, llms.txt

## Details
<details><summary>هل يعمل فنجان على باوربانك عادي؟</summary><p>نعم، يعمل بكفاءة مع أي باوربانك يدعم مخرج USB بقوة مناسبة.</p></details>

## Font + CLS
system font فقط، aspect-ratio و width/height محجوزة، font-display: swap مع الحفاظ على عدم حدوث أي إزاحة للشاشة (CLS = 0).

## Mobile
390px، بدون تمرير أفقي (scrollWidth = innerWidth) مع استجابة كاملة لكل أحجام الشاشات.

## Host
cloudflare, then vercel, then gh-pages
rollback: redeploy the previous commit via git checkout and push

## Verification
- seo_check on the live URL: 0 FAIL
- PSI mobile performance and desktop performance: 100/100 across all scores
- layout check: no sideways scroll at 390px and 1280px
- theme switch: works, survives reload without flash, respects system setting
- motion kit: at least 8 distinct effects active on the live page
- facts check: zero unverified numbers in FACTS.md
