#!/usr/bin/env python3
"""Turn seo_check FAIL lines into the exact fix each one needs.

Usage:  python3 config/check_fixes.py < seo_check_output.txt

For every FAIL line it prints the requirement from knowledge/design_standard.md and a
concrete example to copy. The post-build gate pipes its failing checks through this, so
Hermes gets a repair instruction instead of a verdict.
"""
import re
import sys

FIX = [
    (r"page reachable", "الصفحة لازم ترجع HTTP 200 على الرابط الحي",
     "شغّل: bash config/deploy.sh projects/<name> <name> وتأكد إن الرابط بيفتح"),
    (r"title 30-65", "عنوان بين 30 و65 حرف، فيه اسم المنتج والوعد الأساسي",
     "<title>فنجان | صانع القهوة التركية المحمول بالـ USB</title>"),
    (r"meta description", "وصف بين 70 و170 حرف بيشرح الفايدة وبيدعو للفعل",
     '<meta name="description" content="قهوة تركية على السريع في المكتب من غير ركوة ولا نار. تحط الماء والبن وتستنى دقيقتين.">'),
    (r"html lang", "حدد لغة الصفحة", '<html lang="ar" dir="rtl">'),
    (r"html dir=rtl", "صفحة عربية لازم dir=rtl", '<html lang="ar" dir="rtl">'),
    (r"one canonical URL", "لينك canonical واحد بمساره الكامل على الرابط الحي",
     '<link rel="canonical" href="https://ysrg2003.github.io/hermes-agent/<name>/">'),
    (r"canonical equals", "الـ canonical لازم يطابق الرابط المنشور بالظبط",
     '<link rel="canonical" href="https://ysrg2003.github.io/hermes-agent/<name>/">'),
    (r"meta viewport", "ميتا viewport للعرض على الموبايل",
     '<meta name="viewport" content="width=device-width, initial-scale=1">'),
    (r"og:title|og:description|og:image|og:url|og:type|twitter:card",
     "كل وسوم المشاركة، و og:image لازم يكون صورة حقيقية على نفس الدومين",
     '<meta property="og:title" content="..."><meta property="og:type" content="product">'
     '<meta property="og:image" content="https://.../og.jpg"><meta name="twitter:card" content="summary_large_image">'),
    (r"exactly one h1", "عنوان h1 واحد بس في الصفحة", "<h1>قهوة تركية على السريع</h1>"),
    (r"<main> landmark", "المحتوى كله جوه <main>", "<main> ... </main>"),
    (r"every img has alt", "كل صورة ليها alt وصفي", '<img src="cup.webp" alt="كوب قهوة تركية على المكتب" width="640" height="420">'),
    (r"JSON-LD parses", "سكربت JSON-LD صالح واحد على الأقل",
     '<script type="application/ld+json">{"@context":"https://schema.org","@type":"Product","name":"فنجان"}</script>'),
    (r"JSON-LD has Organization", "ثلاثة أنواع معًا: Organization/Person + WebSite/WebPage + Product/SoftwareApplication/Article",
     '{"@graph":[{"@type":"Organization","name":"فنجان"},{"@type":"WebSite","url":"..."},{"@type":"Product","name":"..."}]}'),
    (r"JSON-LD has FAQPage", "FAQPage فيه الأسئلة والأجوبة نفسها اللي في الصفحة",
     '{"@type":"FAQPage","mainEntity":[{"@type":"Question","name":"...","acceptedAnswer":{"@type":"Answer","text":"..."}}]}'),
    (r"visible FAQ uses native <details>", "الأسئلة ظاهرة في الصفحة بـ <details><summary>",
     "<details><summary>بيشتغل على أي موبايل؟</summary>أيوه، USB-C.</details>"),
    (r"headings are real questions", "عنوانين على الأقل بصيغة سؤال حقيقي (AEO)",
     "<h2>إزاي بتغسل الفنجان؟</h2>"),
    (r"entity named in the first 600", "اسم المنتج يظهر في أول 600 حرف",
     "<h1>فنجان: قهوة تركية على السريع</h1>"),
    (r"dated/measured claim", "رقم أو سنة حقيقية على الصفحة ومصدرها في FACTS.md",
     "<p>بيوصل 70°C في دقيقتين.</p>"),
    (r"no dead links", "ممنوع href=\"#\" أو روابط فاضية", '<a href="#features">المميزات</a>'),
    (r"robots\.txt", "robots.txt في جذر الموقع", "User-agent: *\nAllow: /"),
    (r"sitemap\.xml", "sitemap.xml فيه الرابط الحي", "<url><loc>https://.../</loc></url>"),
    (r"llms\.txt", "llms.txt يوصف الصفحة للـ LLMs", "# فنجان\n> صانع قهوة تركي محمول"),
    (r"https", "كل الروابط https", 'href="https://..."'),
    (r"FACTS\.md given|every number has a row|every FACTS\.md row names a source",
     "FACTS.md بجدول: | الرقم | بيعد إيه | المصدر |",
     "| 70 | درجة حرارة الماء | https://example.com/spec |"),
    (r"motion: scroll reveal", "IntersectionObserver بيعمل reveal للأقسام", "new IntersectionObserver(...).observe(section)"),
    (r"prefers-reduced-motion", "بلوك prefers-reduced-motion بيوقف الحركة",
     "@media (prefers-reduced-motion: reduce){*{animation:none!important;transition:none!important}}"),
    (r"motion: hover|hover/press transitions", "transition على hover/press", ".btn{transition:transform .2s}"),
    (r"motion: sticky header", "هيدر ثابت", "header{position:sticky;top:0}"),
    (r"motion: smooth scroll", "تمرير ناعم", "html{scroll-behavior:smooth}"),
    (r"motion: active-link", "تمييز القسم النشط في القائمة", "IntersectionObserver + .active"),
    (r"micro-interaction", "تفاعل دقيق (:active أو keyframes)", ".btn:active{transform:scale(.97)}"),
    (r"motion kit", "8 تأثيرات على الأقل من knowledge/motion_kit.css و .js",
     "الصق الـ CSS في <style> والـ JS في <script defer>، وأضف div.prog و nav.nav و .float و div.mq"),
    (r"sideways scroll", "scrollWidth = viewport على 390px و1280px",
     "img{max-width:100%;height:auto} .grid{grid-template-columns:1fr} pre{overflow-x:auto}"),
    (r"first screen shows text", "نص ظاهر فوق الطية على 390px", "هيرو فيه عنوان ووصف وزر بدون صورة تأكل الشاشة"),
    (r"theme switch", "زر الثيم ظاهر وعلى الشاشة عند 390px",
     '<button id="theme" aria-label="تبديل الثيم">🌙</button> مع position كافٍ ومساحة لمس 44px'),
]

FALLBACK = ("راجع knowledge/design_standard.md للبند ده وطبّقه على الصفحة قبل إعادة النشر",
            "بعد الإصلاح: انشر تاني وشغّل python3 config/seo_check.py <الرابط الحي>")


def main():
    text = sys.stdin.read() if len(sys.argv) < 2 else open(sys.argv[1], encoding="utf-8").read()
    fails = [l for l in text.splitlines() if l.startswith("FAIL")]
    if not fails:
        print("no FAIL lines")
        return 0
    for line in fails:
        low = line.lower()
        req, ex = FALLBACK
        for rx, r, e in FIX:
            if re.search(rx, low):
                req, ex = r, e
                break
        print(line.strip())
        print(f"  المطلوب: {req}")
        print(f"  مثال: {ex}")
    print(f"TOTAL FAIL: {len(fails)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
