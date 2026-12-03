# خريطة الموديلات والمنصات (المرجع الرسمي)

> المرجع الوحيد المُعتمد لكل موديل ومنصة وطريقة ارتباطها بالراوتر. يمتدّ من
> «السلّم التصعيدي القانوني» (المالك 55270380) ولا يفرّعه. الأرضية هنا هي
> الكود الفعلي: `config/build_router.py` (الاكتشاف والتحقق والسلاسل)،
> `config/config.yaml` (خريطة المهام)، و`.github/workflows/hermes.yml` (الإقلاع).
> القائمة الحيّة لموديلات اليوم تتولّد تلقائياً في `knowledge/available_models.md`
> كل إقلاع — لا تُنسخ هنا حتى لا تجف؛ هذا الملف يشرح الآلية والعلاقات والقواعد.
> (نسخة مصححة 2026-12-03 بعد مراجعة مستقلة طابقت كل سطر على الكود.)

## 1. كيف تتصل القطع ببعضها

```
تيليجرام ──▶ Gateway (هيرمس) ──▶ free-router = LiteLLM على 127.0.0.1:4000
                                      │  أسماء مستعارة: light/fast/heavy/build/vision-model
                                      ▼
                          منصات LLM المجانية (9 منصات، مفاتيح متعددة لكل منصة)
                                      │  بعد كل طبقة، حلقة أخيرة على الشبكة:
                                      ▼
                 شبكة Free-LLM على 127.0.0.1:4001 (github:nejib1/Free-LLM)
                 ترد بأي موديل مجاني شغّال حالياً
```

مهم: الشبكة ليست حلقة أخيرة واحدة في آخر السلّم فقط — الكود يلحق
`<tier>-fallback` في **نهاية كل طبقة** (`light-fallback`, `fast-fallback`,
`heavy-fallback`)، فالسلسلة الحقيقية مثلاً لـ fast-model هي:
`fast-1…N ← fast-fallback(الشبكة) ← light-1…N ← light-fallback(الشبكة) ← heavy-1…N ← heavy-fallback(الشبكة)`.

عند كل إقلاع، `build_router.py`:
1. يمسح متغيرات البيئة بحثاً عن مفاتيح (أي متغير فيه `KEY` أو `TOKEN`، مع استثناءات مسماة).
2. يسأل كل منصة عن قائمة موديلاتها المتاحة **لهذا المفتاح**.
3. يختبر كل مرشح بنداء توليد حقيقي (ping حي) — أو يعيد استخدام كاش `knowledge/model_cache.json` لو عمره أقل من 20 ساعة (تشغيلة الجدولة اليومية تتحقق كاملاً دائماً، و`FORCE_MODEL_VERIFY=1` يفرض التحقق يدوياً).
4. يصنّف كل موديل حيّ في طبقة (light/fast/heavy) وقدرة (vision)، ثم يبني السلاسل ويكتب `/tmp/dynamic_router.yaml` + `knowledge/available_models.md`.

القيم السرية لا تُحفَظ أبداً — لا في الكاش ولا في التقارير؛ فقط `(المنصة، الموديل، اسم متغير المفتاح)`.

## 2. المنصات (كل منصة = حساب مجاني، ومفتاح واحد قد يرى عشرات الموديلات)

| المنصة | متغيرات المفاتيح | Base URL | بادئة LiteLLM | ملاحظات |
|---|---|---|---|---|
| Google Gemini | `GEMINI_API_KEY`, `GEMINI_KEY_1..18` حالياً — والكود يلتقط أي متغير فيه `GEMINI` أو `GOOGLE` مع `KEY`/`TOKEN` | `generativelanguage.googleapis.com/v1beta` | `gemini/` | كل موديلات شات Gemini متعددة الوسائط (vision). رأس سلسلة البناء build-model بالاسم (المالك 22:15) |
| Groq | أي متغير فيه `GROQ` | `api.groq.com/openai/v1` | `groq/` | استبعاد whisper/guard/tts/vision من القائمة |
| OpenRouter | أي متغير فيه `OPENROUTER` | `openrouter.ai/api/v1` | `openrouter/` | الموديلات المنتهية بـ `:free` فقط |
| Cerebras | أي متغير فيه `CEREBRAS` | `api.cerebras.ai/v1` | `cerebras/` | |
| Cohere | أي متغير فيه `COHERE` | `api.cohere.com/v2` | `cohere_chat/` | موديلات `chat` endpoint فقط |
| Mistral | أي متغير فيه `MISTRAL` | `api.mistral.ai/v1` | `mistral/` | |
| NVIDIA NIM | أي متغير فيه `NVIDIA` أو `NVAPI` | `integrate.api.nvidia.com/v1` | `nvidia_nim/` | استبعاد guard/embed/safety/video/gliner/starcoder/ising/calibration |
| SambaNova | أي متغير فيه `SAMBANOVA` | `api.sambanova.ai/v1` | `sambanova/` | |
| Cloudflare Workers AI | `CLOUDFLARE*` + `CLOUDFLARE_ACCOUNT_ID*` | `api.cloudflare.com/client/v4/accounts/<acct>/ai` | `openai/` + api_base صريح | مهمة Text Generation فقط؛ كل مفتاح يقترن بحسابه باللاحقة الرقمية |

**شبكة الأمان Free-LLM** (راوتر مجاني ثانٍ، ليست منصة موديلات): تتغذى تلقائياً من
`GROQ_API_KEY`/`GEMINI_API_KEY`/`OPENROUTER_API_KEY`، ويضيفها الإقلاع صراحة من
المفاتيح المرقمة `GROQ/GEMINI/OPENROUTER/CEREBAS_KEY_N` (gemini تُسجل باسم google)،
ومن المفاتيح المختومة الثمانية: `ROUTEWAY_API_KEY` (`api.routeway.ai/v1`),
`RUNCRATE_API_KEY` (`api.runcrate.ai/v1`), `HANZO_API_KEY` (`api.hanzo.ai/v1`),
`PLUGSKY_API_KEY` (`api.plugsky.com/v1`), `CHEAPLLM_API_KEY` (القاعدة الصحيحة
`cheapllm.shop/v1` — `api.cheapllm.ai` يرفض 401), `MEGANOVA_API_KEY` (`api.meganova.ai/v1`),
`GONKA_API_KEY` (`proxy.gonkabroker.com/v1`), `LLMKIWI_API_KEY` (`api.llm.kiwi/v1`).
تظهر في نهاية كل طبقة باسم `<tier>-fallback` (`openai/auto`).

## 3. موديل واحد قد يعيش على أكثر من منصة

الراوتر لا يعامل «اسم الموديل» ككيان فريد: كل زوج `(منصة، موديل، مفتاح)` حلقة مستقلة.
**قاعدة ترتيب المالك (22:26، بكلماته): داخل الطبقة، الترتيب بقوة الموديل عبر
المفاتيح** — الأقوى يُستخدم عبر كل مفاتيحه واحداً تلو الآخر (كل مفتاح حصته
المستقلة)، ثم الأقوى تالياً بكل مفاتيحه، حتى الأضعف. فالموديل الواحد على N
مفاتيح = N حلقة متجاورة، والمجموعات مرتبة بقوة الموديل حسب التصنيف الموثق
بالمصادر (`knowledge/model_evals.md`)، وما ليس مصنفاً يُرتب بالحجم تنازلياً. أمثلة مؤكدة من البذرة وقوائم اليوم:

| الموديل | يظهر على | ملاحظة العلاقة |
|---|---|---|
| `openai/gpt-oss-120b` | Groq + Cloudflare Workers AI | نفس الموديل، منصتان مستقلتان — لو سقطت Groq يكمل على Cloudflare |
| `gemini-2.5-flash` | Gemini بعدة مفاتيح (`GEMINI_API_KEY`, `GEMINI_KEY_*`) | نفس الموديل على نفس المنصة بعدة مفاتيح = fallback عبر الحصص لحظياً |
| `nvidia/nemotron-3.5-bolt-e4b` | NVIDIA بمفاتيح متعددة | نفس نمط المفاتيح المتعددة |
| `c4ai-aya-vision-32b` | Cohere بمفاتيح متعددة | نسخة vision من عائلة aya |
| عائلة `nemotron` | OpenRouter (`:free`) + NVIDIA NIM | نفس العائلة ببنى مختلفة (ultra-550b vs super-vl) — بدائل عائلية لا نفس الموديل |

## 4. تصنيف كل موديل: نوع العمل × الحجم

التصنيف آلي في `build_router.py::tier()` و`is_vision()` — لا قائمة يدوية تجف.
المطابقة بحدود آمنة (مصححة 2026-12-03): تلميحات الحجم الرقمية تشترط حداً غير
أبجدي-رقمي من اليسار (فلا تطابق `7b` داخل `27b` ولا `1b` داخل `41b`)، والكلمات
تشترط حدود حروف (فلا تطابق `mini` داخل `gemini`/`minimaxai` ولا `pro` داخل `nemotron`).
وللكود تجاوزات رسمية `TIER_OVERRIDES` لما لا تصله الأنماط من الاسم (مثلاً
`command-a-03-2025` = heavy بوصف كوهير «أقوى موديلاتنا»)، مصدرها موثق في
`knowledge/model_evals.md`.

**الحجم/الطبقة:**
- **heavy** لو الاسم فيه: `pro`, `405b`, `235b`, `550b`, `480b`, `120b`, `70b`, `72b`, `large`, `ultra`, `command-a-plus`, `kimi-k3` (وبشرط ألا يكون الحجم الرقمي < 20B)، أو حجم رقمي ≥ 60B.
- **light** لو فيه: `flash-lite`, `lite`, `mini`, `nano`, `small`, `1b..14b`, `r7b`, `micro`, `guard`، أو حجم < 20B.
- **fast** الباقي (الطبقة الوسطى الافتراضية).
- ملاحظة: استخراج الحجم `size_b` يلتقط أول `\d+b` في الاسم، فيُقرأ `e4b` كـ 4B
  (bolt-e4b → light) و`a4b` في `gemma-4-26b-a4b-it` يبقى 26B لأن `26b` أسبق.

**القدرة (نوع العمل):**
- **vision**: الاسم فيه `vision`, `pixtral`, `omni`, `gemini`, `gpt-4o`, `llama-4`, `-vl`, `vl-`, `internvl`, `llava`, `minicpm-v`, `moondream`, `paligemma`, `gemma-4`, `gemma3`, `qwen2-vl`, `qwen2.5-vl`.
- **البحث** = أدوات (web/x_search toolsets) وليس خاصية موديل. **توليد الصور/الفيديو** = أدوات (مفاتيح FAL/xAI). **الصوت** = edge-tts / faster-whisper. هذه لا تدخل في تصنيف الراوتر إطلاقاً.

**جدول البذرة** (حقيقة فحص حي لكل مفتاح — تتجدد مع كل تحقق كامل؛ الطبقات محسوبة
بالمطابق المصحح، والترتيب داخل الطبقة بقوة الموديل الموثقة):

| الموديل | المنصة | الطبقة | vision؟ |
|---|---|---|---|
| `gemini-2.5-flash` | Gemini | fast — **مهجور** (يوجَّه تلقائياً لـ 3.5-flash-lite)؛ أولوية البذرة انتقلت لـ gemini-3-flash-preview | نعم |
| `gemini-2.5-flash-lite` | Gemini | light | نعم |
| `gemini-3-flash-preview` | Gemini | fast | نعم |
| `command-a-plus-05-2026` | Cohere | heavy | لا |
| `command-a-03-2025` | Cohere | heavy (flagship؛ وصف كوهير «أقوى موديلاتنا») | لا |
| `c4ai-aya-expanse-32b` | Cohere | fast (32B) | لا |
| `c4ai-aya-vision-32b` | Cohere | fast (32B) | نعم |
| `mistralai/mistral-large-4-1t-a52b` | NVIDIA | heavy (large) | لا |
| `minimaxai/minimax-m3.1-flash` | NVIDIA | fast | لا |
| `nvidia/nemotron-3-ultra-550b-a55b:free` | OpenRouter | heavy (550B) | لا |
| `nvidia/nemotron-3.5-super-vl:free` | OpenRouter | fast | نعم (`-vl`) |
| `@cf/meta/llama-3.3-70b-instruct-fp8-fast` | Cloudflare | heavy (70B) | لا |
| `@cf/openai/gpt-oss-120b` | Cloudflare | heavy (120B) | لا |
| `@cf/zai-org/glm-4.7-flash` | Cloudflare | fast | لا |
| `openai/gpt-oss-120b` | Groq | heavy (120B) | لا |
| `openai/gpt-oss-20b` | Groq | fast (20B) | لا |
| `qwen/qwen3.8-27b` | Groq | fast (27B) | لا |

## 5. الجدول الموحد: أي مهمة تدخل من أين وكيف تتصاعد تلقائياً

سلّم واحد قانوني، وكل اسم مستعار يمشي طبقته أولاً ثم يكمل بقية السلّم
(LiteLLM `fallbacks` في `/tmp/dynamic_router.yaml`؛ `timeout: 45s` لكل محاولة،
`allowed_fails: 1`, `cooldown: 60s`)، و**كل طبقة تُختم بحلقة `<tier>-fallback`
على شبكة Free-LLM** قبل الانتقال للطبقة التالية:

| المهمة | الدخول | ترتيب الـ fallback الآلي | أين يُضبط |
|---|---|---|---|
| شات المستخدم وأسئلته اليومية | `fast-model` | fast-1…N ← fast-fallback ← light chain ← light-fallback ← heavy chain ← heavy-fallback | `model.default` في config.yaml |
| مهام جانبية رخيصة (موافقات، عناوين، مراقبة، وصف، حكم، MCP، TTS tags، group_router) | `light-model` | light-1…N ← light-fallback ← fast chain ← … ← heavy-fallback | `auxiliary.*` |
| برمجة وبناء صفحات ومحتوى | **`build-model`** | **أول Gemini محقق حيّاً (بترتيب البذرة) ← بقية Geminis اليوم ← heavy chain ← heavy-fallback ← fast chain ← light chain** | `delegation.model` في config.yaml (كل الأطفال مثبتون عليه — المالك 22:15) |
| برمجة/مهام معقدة عامة (السلّم الاحتياطي) | `heavy-model` | heavy-1…N ← heavy-fallback ← fast chain ← light chain | `fallback_providers`، خانتَي `moa_*` |
| مهام رؤية/صور مدخلة | `vision-model` | vision-fast ← vision-light ← vision-heavy ← fast-fallback (ولو لا شيء vision اليوم: سلسلة fast كاملة) | `auxiliary.vision` |
| ضغط السياق وتنظيم الذاكرة وتفكيك المهام | `fast-model` | كما فوق | `auxiliary.compression/curator/kanban_decomposer/...` |
| الرد الفارغ من الموديل الأساسي | — | heavy-model ثم fast-model (سلّم الرد الفارغ، المالك 55222606) | `fallback_providers` في config.yaml |

لماذا `build-model` وليس heavy-model لشغل البناء؟ اتجاه المالك: «البناء والمحتوى
على Gemini» **بالاسم** — وتحت قواعد الحجم وحدها لا يصنَّف أي موديل Gemini heavy
(كل موديلات شات Gemini المجانية من عائلة flash)، فالسلسلة الثقيلة كانت ستكون
NVIDIA/Cohere فقط. الحل المُنفَّذ: سلسلة build-model يرأسها أول Gemini محقق حيّاً
ثم يتبعها باقي السلّم. تبديل جلسة الشات يدوياً: `/model <alias>` من تيليجرام —
جلسة فقط ما لم يُمرر `--global`.

## 6. الترتيب يُضبط بالدليل المنشور ثم بالقياس (المالك 22:21 و22:23)

لا تُبنى الترتيبات من الصفر: تُزرع أولاً من **الأدلة المنشورة** — لوحات الصدارة
العامة، صفحات موديلات المنصات، وثائق Google AI — مع **استشهاد مؤرخ بالمصدر** لكل
ترتيب مزروع. ثم تُستخدم مهامنا الصغيرة الداخلية **للتأكيد فقط** على مهامنا
التحديدية: نقاء العربية، اتباع التعليمات على برومبتاتنا، وسلوك الحصص المجانية —
فئة أو فئتان في الدورة كحد أقصى. الإجراء الكامل وسجل الأدلة المؤرخ في
`knowledge/model_evals.md`. الدليل المؤرخ هناك (منشور أو داخلي) هو وحده ما يغيّر
ترتيب البذرة `config/verified_models.json` (حقيقة الفحص لكل مفتاح + ترتيب الأولوية داخل الطبقة). أول جولة
تصنيف منشورة: 2026-12-03 (جدول المصادر الكامل في `knowledge/model_evals.md`؛ مرجع
عائلة Gemini: ai.google.dev). أول نقطة بيانات داخلية: فئة المحتوى (إعادة بناء صفحة
centum على build-model، 2026-12-03).

## 7. القواعد الدائمة (قرارات المالك)

- heavy محجوز للبرمجة/المعقّد (55268409)؛ الشات اليومي لا يستهلكه (55266362) —
  وبقرار 2026-12-03 22:15 كل شغل بناء محتوى/صفحات على سلسلة build-model
  (Gemini بالاسم أولاً).
- الرؤية تذهب لحلقات vision-capable فقط (55260905).
- كل التقسيمات تربط في سلّم واحد (55270380).
- الترتيب داخل كل طبقة بقوة الموديل عبر المفاتيح: الأقوى بكل مفاتيحه ثم التالي (22:26) — يلغي قاعدة «الأخف أولاً داخل light» القديمة (51885371).
- fast-model كان مربوطاً غلط بأول موديل light (~4B) حتى 3 ديسمبر — جزء من إحساس «الطبقة الخفيفة ضعيفة» كان هذا الخلل لا الموديلات.
- مطابقة الطبقات كانت substring ساذجة وتُسقط gemini في light (mini) وqwen-27b في light (7b) — صُححت بمطابقة حدود في 2026-12-03 (مراجعة مستقلة).

## 8. ملفات مترابطة

- `config/build_router.py` — الاكتشاف والتحقق وبناء السلاسل (مصدر الحقيقة للآلية).
- `config/verified_models.json` — **حقيقة الفحص الحي** (قاعدة المالك 22:28): تتجدد مع كل تحقق كامل — لكل مفتاح، بالضبط الموديلات التي ردت على نداء توليد حقيقي صغير على حصته. الوثائق الرسمية تلميحات ثانوية فقط.
- `config/config.yaml` — `model.default`, `fallback_providers`, `auxiliary.*`, `delegation.model`.
- `knowledge/available_models.md` — قائمة اليوم الحيّة (تتولد كل إقلاع؛ تشغيلة الجدولة تتحقق كاملاً).
- `knowledge/model_evals.md` — إجراء وسجل أدلة الترتيب (منشور + داخلي).
- `knowledge/model_cache.json` — كاش 20 ساعة لتسريع الإقلاع (بلا قيم سرية).
- `AGENTS.md` — قواعد السلوك (الدرسان 5 و6: البناء على build-model، والترتيب بالدليل).
- `.github/workflows/hermes.yml` — إقلاع Free-LLM (4001) بكل المفاتيح المختومة، ثم LiteLLM (4000) وفحص الصحة.
