#!/usr/bin/env python3
"""Plan gate for every non-trivial task. Validates plan.md against a task-type standard.

Usage:
  python3 config/plan_check.py plan.md [task text]

The plan must declare its type:  `## Task type: landing_page`  (one of the keys below).
Unknown or missing type falls back to `generic`. A one-line `trivial: <reason>` (or
`no page: <reason>`) opts a task out, for tasks that need no plan.

A FAIL is not just a verdict. For each missing item it prints what the standard
requires and a concrete example, so one revision can close it.

Registry mirrored in knowledge/task_standards.md. landing_page is the first entry
and the strictest: fenjan-v7 (run 47409969537) shipped a page with 27 seo_check
failures, zero JSON-LD and zero motion effects, because nothing checked a plan
before the build.
"""
import re
import sys

# ---------------------------------------------------------------- check library
# head: any of these headings must exist.  need: every (regex, label) must appear.
# bullets: minimum bullet lines in the whole plan.
LIB = {
    "steps": dict(
        head=[r"sections", r"steps", r"الأقسام", r"أقسام", r"خطوات", r"الخطوات"],
        need=[], bullets=3,
        req="عنوان خطوات/أقسام وتحته 3 بنود على الأقل، كل بند اسمه واللي فيه",
        ex="## Steps\n- الخطوة 1: اللي هيتعمل بالظبط\n- الخطوة 2: ...\n- الخطوة 3: ..."),
    "copy": dict(
        head=[r"copy", r"النصوص", r"نصوص", r"المحتوى"],
        need=[], bullets=0, min_arabic=100,
        req="عنوان Copy وفيه النصوص الفعلية اللي هتتحط (100 حرف عربي على الأقل)، مش وصف للنصوص",
        ex="## Copy\nفنجان يصنع قهوة تركية على السريع في المكتب، من غير ركوة ولا نار."),
    "facts": dict(
        head=[r"facts", r"المصادر", r"الأرقام"],
        need=[(r"facts\.md", "مسار FACTS.md"), (r"https?://|[\w-]+\.(md|json|csv)\b", "رابط أو ملف مصدر")],
        bullets=0,
        req="عنوان Facts وفيه مسار FACTS.md + رابط أو ملف مصدر لكل رقم",
        ex="## Facts\nكل رقم له سطر في FACTS.md بمصدره (https://example.com/spec)"),
    "sources": dict(
        head=[r"sources", r"المصادر", r"مراجع"],
        need=[(r"https?://", "رابط مصدر واحد على الأقل"), (r"\b(primary|أولي|رسمي)\b", "مصدر أولي مش مدونة")],
        bullets=2,
        req="قائمة مصادر بروابط حقيقية، واحد منها على الأقل مصدر أولي/رسمي، ومصدر لكل استنتاج",
        ex="## Sources\n- https://example.com/official-report (primary)\n- https://example.org/analysis"),
    "files": dict(
        head=[r"files", r"الملفات", r"البنية"],
        need=[(r"\.(py|js|ts|sh|html|css|json|md|yml|yaml)\b", "اسم ملف واحد على الأقل بامتداده")],
        bullets=2,
        req="اذكر الملفات اللي هتتكتب أو تتعدل بأسمائها وامتداداتها، ووظيفة كل ملف",
        ex="## Files\n- config/thing.py: المنطق الأساسي\n- tests/test_thing.py: الاختبارات"),
    "tests": dict(
        head=[r"tests?", r"verification", r"التحقق", r"الاختبار"],
        need=[(r"\b(python3|pytest|bash|npm|node|curl|seo_check|lighthouse|assert|test)\b", "أمر أو أداة تحقق فعلية")],
        bullets=1,
        req="حدّد إزاي هتتحقق إن الشغل صح: أمر تشغيله أو اختبار أو أداة قياس، والنتيجة المتوقعة",
        ex="## Tests\n- python3 config/plan_check.py plan.md -> TOTAL: 0 fail\n- bash -n config/x.sh -> rc=0"),
    "schema": dict(
        head=[r"schema", r"data", r"البيانات", r"المخطط"],
        need=[(r"(input|output|مدخل|مخرج)", "شكل المدخل والمخرج"), (r"https?://|\.(csv|json|xlsx)\b", "مصدر البيانات")],
        bullets=2,
        req="شكل المدخل والمخرج (الأعمدة/الحقول وأنواعها) ومصدر البيانات",
        ex="## Schema\n- input: date, sku, qty\n- output: revenue by sku\n- source: https://example.com/export.csv"),
    "trigger": dict(
        head=[r"trigger", r"التشغيل", r"الجدولة"],
        need=[(r"(cron|schedule|webhook|event|جدول|حدث)", "طريقة التشغيل"), (r"(fail|error|فشل|خطأ)", "مسار الفشل")],
        bullets=1,
        req="إيه اللي بيشغّل الأتمتة، وإيه اللي يحصل لو فشلت (إعادة محاولة، تنبيه، إيقاف)",
        ex="## Trigger\n- cron every 30 min\n- on error: retry twice, then log and alert"),
    "host": dict(
        head=[r"host", r"النشر", r"deploy"],
        need=[(r"cloudflare", "cloudflare"), (r"vercel", "vercel"), (r"gh-pages", "gh-pages"), (r"(rollback|رجوع|استرجاع)", "خطة رجوع")],
        bullets=0,
        req="ترتيب النشر cloudflare ثم vercel ثم gh-pages، وخطة رجوع لو النشر فشل",
        ex="## Host order\ncloudflare, then vercel, then gh-pages\nrollback: redeploy the previous commit"),
    "proof": dict(
        head=[r"proof", r"الدليل", r"الضمان"],
        need=[(r"(social proof|testimonial|آراء|تقييمات|أرقام|عملاء)", "دليل اجتماعي"),
              (r"(guarantee|ضمان|استرداد)", "ضمان")],
        bullets=0,
        req="دليل اجتماعي (آراء أو أرقام حقيقية) + ضمان مكتوب بشروطه — من إجابة google.com/ai لمعيار landing_page",
        ex="## Proof\n- آراء عملاء حقيقية\n- أكثر من 1500 عميل\n- ضمان استرداد 14 يوم"),
    "ideal": dict(
        head=[r"ideal", r"المعيار المثالي"],
        need=[(r"knowledge/ideal/[a-z_]+\.md", "مسار knowledge/ideal/<type>.md")],
        bullets=0,
        req="الخطة لازم تنص إنها اتبنت على ملف المعيار المثالي knowledge/ideal/<type>.md",
        ex="## Ideal\nاتبنت على knowledge/ideal/landing_page.md (google.com/ai، 2026-12-05)"),
    "verify": dict(
        head=[r"verification", r"done", r"التحقق", r"التسليم"],
        need=[(r"(pass|fail|نجاح|فشل|رقم|number|score|rc\s*=?\s*0|0\s*(fail|خطأ)|>=|<=)", "معيار نجاح قابل للقياس")],
        bullets=1,
        req="معيار تسليم قابل للقياس: رقم أو نتيجة فحص، مش كلام عام",
        ex="## Verification\n- seo_check on the live URL: 0 FAIL\n- PSI mobile performance >= 90"),
    "risks": dict(
        head=[r"risks?", r"المخاطر"],
        need=[], bullets=1,
        req="بند واحد على الأقل للمخاطر وإزاي هتتعامل معاها",
        ex="## Risks\n- API rate limit: cache results for 24h"),
    # --- landing page only
    "motion": dict(
        head=[r"motion", r"الحركة"],
        need=[], bullets=0, min_effects=8,
        req="أسماء 8 تأثيرات على الأقل من knowledge/motion_kit.css",
        ex="## Motion\nscroll progress bar, marquee, staggered reveal, counters, tilt, lift, ripple, gradient"),
    "seo": dict(
        head=[r"seo"],
        need=[(r"meta description", "meta description"), (r"canonical", "canonical"), (r"og:title", "og:title"),
              (r"og:description", "og:description"), (r"og:image", "og:image"), (r"og:url", "og:url"),
              (r"og:type", "og:type"), (r"twitter:card", "twitter:card")],
        bullets=0,
        req="الثمانية بأسمائهم: meta description, canonical, og:title, og:description, og:image, og:url, og:type, twitter:card",
        ex="## SEO\nmeta description, canonical, og:title, og:description, og:image, og:url, og:type, twitter:card"),
    "jsonld": dict(
        head=[r"json-?ld"],
        need=[(r"organization|person", "Organization/Person"), (r"website|webpage", "WebSite/WebPage"),
              (r"product|softwareapplication|article", "Product/SoftwareApplication/Article"), (r"faqpage", "FAQPage")],
        bullets=0,
        req="Organization/Person + WebSite/WebPage + Product/SoftwareApplication/Article + FAQPage",
        ex="## JSON-LD\nOrganization, WebSite, Product, FAQPage"),
    "geo": dict(
        head=[r"geo"],
        need=[(r"robots\.txt", "robots.txt"), (r"sitemap\.xml", "sitemap.xml"), (r"llms\.txt", "llms.txt")],
        bullets=0,
        req="robots.txt و sitemap.xml و llms.txt",
        ex="## GEO\nrobots.txt, sitemap.xml, llms.txt"),
    "details": dict(
        head=[r"json-?ld", r"faq"],
        need=[(r"details", "<details>")], bullets=0,
        req="الـ FAQ ظاهر في الصفحة بـ <details><summary>، مش JSON-LD بس (القسم 10)",
        ex="<details><summary>سؤال</summary>جواب</details>"),
    "font": dict(
        head=[r"font", r"cls", r"الخطوط"],
        need=[(r"system font|self-host|@font-face|font-display", "استراتيجية الخط"),
              (r"aspect-ratio|reserved|width=|min-height|width.{0,6}height|محجوز", "مساحة محجوزة")],
        bullets=0, forbid=[r"tailwind.{0,24}cdn", r"cdn.{0,24}tailwind", r"cdn\.tailwindcss\.com"],
        req="خطوط النظام أو self-host، ممنوع Tailwind/CSS من CDN، ومساحة محجوزة للصور والنصوص",
        ex="## Font + CLS\nsystem font فقط، aspect-ratio و width/height محجوزة، font-display: swap"),
    "mobile": dict(
        head=[r"mobile", r"الموبايل"],
        need=[(r"390\s?px", "390px"), (r"sideways|scrollwidth|horizontal|أفقي", "قاعدة عدم التمرير الأفقي")],
        bullets=0,
        req="390px وقاعدة عدم التمرير الأفقي (scrollWidth = viewport)",
        ex="## Mobile\n390px، بدون تمرير أفقي (scrollWidth = innerWidth)"),
}

TYPES = {
    "landing_page": ["ideal", "steps", "copy", "facts", "proof", "motion", "seo", "jsonld", "details", "geo", "font", "mobile", "host"],
    "research": ["ideal", "steps", "sources", "facts", "verify"],
    "writing": ["ideal", "steps", "copy", "facts", "verify"],
    "code": ["ideal", "steps", "files", "tests", "verify"],
    "data": ["ideal", "steps", "schema", "facts", "verify"],
    "automation": ["ideal", "steps", "trigger", "tests", "verify"],
    "deployment": ["ideal", "steps", "host", "tests", "verify"],
    "generic": ["ideal", "steps", "verify", "risks"],
}

EFFECTS = r"scroll progress|\bprog\b|marquee|\bmq\b|stagger|reveal|counter|data-count|tilt|lift|ripple|gradient|float|nav shrink|shrink|active.?section|active.?link|parallax|view-transition|page transition|شريط التقدم|شريط متحرك|عدّاد|عداد"


def detect_type(text, low):
    m = re.search(r"(?im)^#+\s*task type\s*[:：]\s*([a-z_]+)", low)
    if m and m.group(1) in TYPES:
        return m.group(1), "declared"
    m = re.search(r"(?im)^\s*task type\s*[:：]\s*([a-z_]+)", low)
    if m and m.group(1) in TYPES:
        return m.group(1), "declared"
    t = (text or "").lower()
    rules = [
        ("landing_page", r"صفحة|landing|html|موقع|page|tailwind|seo"),
        ("research", r"ابحث|بحث|research|قارن|compare|investigate"),
        ("writing", r"اكتب|مقال|article|post|نص|draft|thread"),
        ("code", r"كود|code|script|سكربت|bug|fix|دالة|function|repo"),
        ("data", r"بيانات|data|csv|تقرير|report|تحليل|analysis"),
        ("automation", r"أتمتة|automation|cron|workflow|webhook|كل يوم|schedule"),
        ("deployment", r"انشر|deploy|نشر|host|release"),
    ]
    for name, rx in rules:
        if re.search(rx, t):
            return name, "inferred"
    return "generic", "fallback"


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    path = sys.argv[1]
    task_text = " ".join(sys.argv[2:]) if len(sys.argv) > 2 else ""
    try:
        t = open(path, encoding="utf-8").read()
    except OSError as e:
        print(f"FAIL  plan.md readable  [{e}]")
        print("  المطلوب: اكتب plan.md في جذر مساحة العمل قبل أي تنفيذ")
        print("  مثال: ## Task type: research  ثم ## Steps و ## Sources و ## Facts و ## Verification")
        print("TOTAL: 0 pass, 1 fail")
        return 1
    low = t.lower()

    if re.search(r"(?im)^\s*(no page|not a page|trivial|مهمة بسيطة|مفيش صفحة|مش صفحة|بدون صفحة)\s*[:：]", low):
        print("PASS  plan gate not applicable  [task declares itself trivial / no build]")
        print("TOTAL: 1 pass, 0 fail")
        return 0

    ttype, how = detect_type(t, low)
    print(f"TYPE  {ttype}  ({how})")
    import os
    ideal_path = f"knowledge/ideal/{ttype}.md"
    if not os.path.exists(ideal_path):
        print(f"NOTE  {ideal_path} مش موجود بعد: أول خطوة هي استعلام google.com/ai")
        print("      (إزاي أنجز المهمة، الخطوات اللي بتطلع أفضل نتيجة، شكل أفضل نتيجة بمثال) وبعدين اكتب الملف.")
    else:
        try:
            it = open(ideal_path, encoding="utf-8").read()
        except OSError:
            it = ""
        m = re.search(r"(?:refreshed|queried|محدّث|استعلام)[:\s]+(\d{4}-\d{2}-\d{2})", it)
        if m:
            import datetime
            try:
                age = (datetime.date.today() - datetime.date.fromisoformat(m.group(1))).days
                print(f"IDEAL {ideal_path} (آخر تحديث {m.group(1)}، عمره {age} يوم)")
                if age > 90:
                    print("NOTE  ملف المعيار المثالي أقدم من 90 يوم: أعد استعلام google.com/ai وحدّثه الأول.")
            except ValueError:
                pass
    bullets = len(re.findall(r"(?m)^\s*[-*+]\s+\S", t))
    arabic = len(re.findall(r"[\u0600-\u06FF]", t))
    fails = 0
    total = 0
    for key in TYPES[ttype]:
        spec = LIB[key]
        total += 1
        why = []
        if not any(re.search(h, low) for h in spec["head"]):
            why.append("مفيش عنوان " + "/".join(spec["head"][:3]))
        if spec.get("bullets") and bullets < spec["bullets"]:
            why.append(f"بنود {bullets} والمطلوب {spec['bullets']}")
        if spec.get("min_arabic") and arabic < spec["min_arabic"]:
            why.append(f"عربي {arabic} حرف والمطلوب {spec['min_arabic']}")
        if spec.get("min_effects"):
            n = len(set(re.findall(EFFECTS, low)))
            if n < spec["min_effects"]:
                why.append(f"تأثيرات {n} والمطلوب {spec['min_effects']}")
        for rx, label in spec["need"]:
            if not re.search(rx, low):
                why.append(f"ناقص: {label}")
        # A plan that SAYS "no Tailwind CDN" must not be rejected for naming it (fenjan-v11 lost
        # two rounds to that). A forbidden pattern counts only on a line with no negation word.
        NEG = re.compile(r"ممنوع|بدون|مفيش|من غير|لا |لن |مش |تجنب|avoid|\bno\b|\bnot\b|never|without|forbid|don't|instead of|بدل")
        for rx in spec.get("forbid", []):
            if any(re.search(rx, ln) and not NEG.search(ln) for ln in low.splitlines()):
                why.append("ممنوع موجود: CDN لـ Tailwind (القسم 7)")
        if not why:
            print(f"PASS  {key}")
            continue
        fails += 1
        print(f"FAIL  {key}")
        print("  الناقص: " + "; ".join(why))
        print("  المطلوب: " + spec["req"])
        print("  مثال:")
        for line in spec["ex"].splitlines():
            print(f"    {line}")
    print(f"TOTAL: {total - fails} pass, {fails} fail  (type {ttype})")
    if fails:
        print("أعد كتابة plan.md كامل بالبنود الناقصة دي، وما تنفذش المهمة قبل ما الفحص يطلع 0 fail.")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
