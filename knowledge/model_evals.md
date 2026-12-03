# سجل تقييم الموديلات بالدليل (المالك عبر الوكيل الرئيسي 2026-12-03 22:21، معدّل 22:23)

ترتيب الموديلات داخل كل طبقة لا يُخمَّن من الحجم أو التوفر. الإجراء الدائم:

0. **قاعدة المالك 22:28 (تلغي اعتماد الوثائق كأساس):** الحقيقة تأتي من الفحص
   الحي لكل مفتاح — `build_router.py` يعيد توليد `config/verified_models.json`
   من نتائج الفحص عند كل تحقق كامل (FORCE_MODEL_VERIFY/الجدولة اليومية): لكل
   مفتاح، بالضبط الموديلات التي ردت. الوثائق الرسمية تلميحات ثانوية فقط.
1. **الزرع من الأدلة المنشورة** (22:23، بعد القاعدة 0 كتلميحات): لكل فئة مهام، يُبنى
   الترتيب المبدئي من مصادر موثوقة جاهزة — لوحات الصدارة العامة، صفحات الموديلات
   الرسمية للمنصات (مرجع عائلة Gemini: ai.google.dev / google.com/ai)، مع
   **استشهاد مؤرخ بالمصدر لكل موديل**. هذا يوفّر حصة مجانية ويمنع إعادة اختراع الترتيب.
2. **القياس الداخلي للتأكيد فقط**: مهمة صغيرة حقيقية من فئة واحدة على أعلى حلقتين
   أو ثلاث من سلسلة تلك الفئة في `knowledge/available_models.md` عبر الراوتر مباشرة
   (`curl 127.0.0.1:4000/v1/chat/completions` باسم الحلقة مثل `heavy-1`, `fast-2`)،
   للتحقق على مهامنا التحديدية: نقاء العربية، اتباع التعليمات على برومبتاتنا، سلوك
   الحصص المجانية. فئة أو فئتان في الدورة كحد أقصى.
3. **لا تعديل** لترتيب البذرة `config/verified_models.json` ولا جدول
   `docs/MODELS.md` إلا بدليل مؤرخ هنا (منشور أو داخلي).

## الأدلة المنشورة — جولة التصنيف الأولى 2026-12-03

| الموديل | الفئة/الحجم الرسمي | المصدر (تاريخ الاطلاع 2026-12-03) |
|---|---|---|
| `gemini-3-flash-preview` | «Frontier-class performance rivaling larger models at a fraction of the cost» — رأس سلسلة build-model | ai.google.dev/gemini-api/docs/models |
| `gemini-2.5-flash` | **مهجور** — الطلبات تُوجَّه تلقائياً إلى `gemini-3.5-flash-lite` («update your model string»). أُخرج من أولوية البذرة | ai.google.dev/gemini-api/docs/models |
| `gemini-2.5-flash-lite` | legacy يُقدَّم «until further notice»؛ الأخف والأرخص في عائلة 2.5 → light | ai.google.dev/gemini-api/docs/models |
| `gemini-3.5-flash-lite` | «fastest, most cost-effective 3.5 model» → light | ai.google.dev/gemini-api/docs/models |
| عائلة Gemini 4 (`gemini-4-carbon/neon/hydrogen`) | أقوى عائلة (carbon للهندسة المعقدة، hydrogen لكل يوم) — غير متاحة لمفاتيحنا المجانية اليوم (لا تظهر في قوائم /models)؛ تُدخل البذرة فور ظهورها محققة | ai.google.dev/gemini-api/docs/models |
| `command-a-plus-05-2026` | أحدث عائلة Command A وأول MoE لكوهير (vision + agentic + reasoning) → heavy | docs.cohere.com/v2/docs/models |
| `command-a-03-2025` | «our most performant model to date» (سياق 256k) → **heavy** (تجاوز رسمي في TIER_OVERRIDES؛ الاسم بلا حجم) | docs.cohere.com/v2/docs/models |
| `command-r7b-12-2024` | «small, fast» (7B) → light | docs.cohere.com/v2/docs/models |
| `c4ai-aya-expanse-32b` | 32B متعدد اللغات (23 لغة منها العربية) → fast | docs.cohere.com/v2/docs/models |
| `c4ai-aya-vision-32b` | 32B متعدد الوسائط → **fast + vision** (أُزيل تلميح aya-vision من LIGHT_HINTS؛ كان يُسقطها في light خطأً) | docs.cohere.com/v2/docs/models |
| `openai/gpt-oss-120b` (Groq + Cloudflare) | «flagship open-weight… 120B… production, high reasoning» → heavy | console.groq.com/docs/models + developers.cloudflare.com/workers-ai/models |
| `openai/gpt-oss-20b` (Groq) | 20B بسرعة ~1000 tps → fast | console.groq.com/docs/models |
| `qwen/qwen3.8-27b` (Groq) | 27B preview → fast | console.groq.com/docs/models |
| `@cf/zai-org/glm-4.7-flash` | «fast and efficient multilingual… dialogue, instruction-following» → fast | developers.cloudflare.com/workers-ai/models |
| `@cf/meta/llama-3.3-70b-instruct-fp8-fast` | 70B → heavy | developers.cloudflare.com/workers-ai/models |
| `nvidia/nemotron-3-ultra-550b-a55b` | 550B → heavy | docs.nvidia.com/nim/large-language-models/latest/supported-models.html |
| `nvidia/nemotron-3.5-super-vl-120b-a12b` | 120B رؤية → heavy + vision | docs.nvidia.com/nim/large-language-models/latest/supported-models.html |
| `mistralai/mistral-large-4-1t-a52b` | Mistral Large (فئة flagship) → heavy | docs.nvidia.com/nim/large-language-models/latest/supported-models.html |
| `minimaxai/minimax-m3.1-flash` | MiniMax M3.1 Flash (فئة flash سريعة) → fast | docs.nvidia.com/nim/large-language-models/latest/supported-models.html |

## القياسات الداخلية

### 2026-12-03 - فئة المحتوى/البناء (build chain) - نقطة البيانات الأولى
- المهمة الحقيقية: إعادة كتابة صفحة هبوط centum (جلسة بدأت على heavy-model ثم انتقلت
  لسلسلة build-model بعد تثبيتها؛ الرأس gemini-3-flash-preview حسب البذرة الجديدة).
- المرشحون للتأكيد الداخلي: أعلى حلقات build في قائمة اليوم. النتائج تُسجل هنا عند اكتمالها.

### 2026-12-03 - عيب توليد في الموديلات الخفيفة/السريعة: تسرّب محارف أجنبية في النص العربي
- الظاهرة: رسائل عربية للمستخدم خرجت من المسار الخفيف/السريع وفيها كلمات صينية ويابانية
  ونرويجية وحروف لاتينية عشوائية (خمس مخالفات في رسالتين، شات تيليجرام 23:47-23:52).
- التقييم: عيب توليد في طبقة light/fast عند توليد العربية، يُوزن في دورة التقييم عند
  ترتيب موديلات الشات — نقاء اللغة معيار رسوب.
- التخفيف المؤقت (معتمد من المشرف): فلتر إلزامي قبل إرسال أي رسالة عربية للمستخدم
  (سجل التعلم 7 في AGENTS.md) — فحص محارف، قائمة بيضاء للاتينية المشروعة فقط،
  إعادة توليد أو تنظيف عند المخالفة.
