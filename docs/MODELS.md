# خريطة الموديلات والمنصات (المرجع الرسمي)

> المرجع الوحيد المُعتمد لكل موديل ومنصة وطريقة ارتباطها بالراوتر. يمتدّ من
> «السلّم التصعيدي القانوني» (المالك 55270380) ولا يفرّعه. الأرضية هنا هي
> الكود الفعلي: `config/build_router.py` (الاكتشاف والتحقق والسلاسل)،
> `config/config.yaml` (خريطة المهام)، و`.github/workflows/hermes.yml` (الإقلاع).
> القائمة الحيّة لموديلات اليوم تتولّد تلقائياً في `knowledge/available_models.md`
> كل إقلاع — لا تُنسخ هنا حتى لا تجف؛ هذا الملف يشرح الآلية والعلاقات والقواعد.

## 1. كيف تتصل القطع ببعضها

```
تيليجرام ──▶ Gateway (هيرمس) ──▶ free-router = LiteLLM على 127.0.0.1:4000
                                      │  أسماء مستعارة: light/fast/heavy/vision-model
                                      ▼
                          منصات LLM المجانية (9 منصات، مفاتيح متعددة لكل منصة)
                                      │  لو فشلت كل الحلقات
                                      ▼
                 شبكة Free-LLM على 127.0.0.1:4001 (github:nejib1/Free-LLM)
                 تغذّى بمفاتيح 8 منصات إضافية وترد بأي موديل مجاني شغّال
```

عند كل إقلاع، `build_router.py`:
1. يمسح متغيرات البيئة بحثاً عن مفاتيح (`*_KEY`/`*_TOKEN`، مع استثناءات).
2. يسأل كل منصة عن قائمة موديلاتها المتاحة **لهذا المفتاح**.
3. يختبر كل مرشح بنداء توليد حقيقي (ping حي) — أو يعيد استخدام كاش `knowledge/model_cache.json` لو عمره أقل من 20 ساعة (تشغيلة الجدولة اليومية تتحقق كاملاً دائماً، و`FORCE_MODEL_VERIFY=1` يفرض التحقق يدوياً).
4. يصنّف كل موديل حيّ في طبقة (light/fast/heavy) وقدرة (vision)، ثم يبني السلاسل ويكتب `/tmp/dynamic_router.yaml` + `knowledge/available_models.md`.

القيم السرية لا تُحفَظ أبداً — لا في الكاش ولا في التقارير؛ فقط `(المنصة، الموديل، اسم متغير المفتاح)`.

## 2. المنصات (كل منصة = حساب مجاني، ومفتاح واحد قد يرى عشرات الموديلات)

| المنصة | متغيرات المفاتيح | Base URL | بادئة LiteLLM | ملاحظات |
|---|---|---|---|---|
| Google Gemini | `GEMINI_API_KEY`, `GEMINI_KEY_1..10` | `generativelanguage.googleapis.com/v1beta` | `gemini/` | كل موديلات شات Gemini متعددة الوسائط (vision). الأثقل والأجود — طبقة heavy الأساسية |
| Groq | `GROQ_*` | `api.groq.com/openai/v1` | `groq/` | استبعاد whisper/guard/tts/vision من القائمة |
| OpenRouter | `OPENROUTER_*` | `openrouter.ai/api/v1` | `openrouter/` | الموديلات المنتهية بـ `:free` فقط |
| Cerebras | `CEREBRAS_*` | `api.cerebras.ai/v1` | `cerebras/` | |
| Cohere | `COHERE_KEY_*` | `api.cohere.com/v2` | `cohere_chat/` | موديلات `chat` endpoint فقط |
| Mistral | `MISTRAL_*` | `api.mistral.ai/v1` | `mistral/` | |
| NVIDIA NIM | `NVIDIA_KEY_*`, `NVAPI*` | `integrate.api.nvidia.com/v1` | `nvidia_nim/` | استبعاد guard/embed/safety/video |
| SambaNova | `SAMBANOVA_*` | `api.sambanova.ai/v1` | `sambanova/` | |
| Cloudflare Workers AI | `CLOUDFLARE_AI_KEY*` + `CLOUDFLARE_ACCOUNT_ID*` | `api.cloudflare.com/client/v4/accounts/<acct>/ai` | `openai/` + api_base صريح | مهمة Text Generation فقط؛ كل مفتاح يقترن بحسابه باللاحقة الرقمية |

**شبكة الأمان Free-LLM** (ليست منصة موديلات بل راوتر مجاني ثانٍ): تتغذى بمفاتيح
`ROUTEWAY_API_KEY`, `RUNCRATE_API_KEY`, `HANZO_API_KEY`, `PLUGSKY_API_KEY`, `CHEAPLLM_API_KEY` (القاعدة الصحيحة `cheapllm.shop` — `api.cheapllm.ai` يرفض 401), `MEGANOVA_API_KEY`, `GONKA_API_KEY` (`proxy.gonkabroker.com/v1`), `LLMKIWI_API_KEY`. تظهر في كل سلسلة كحلقة أخيرة باسم `<tier>-fallback` (`openai/auto`).

## 3. موديل واحد قد يعيش على أكثر من منصة

الراوتر لا يعامل «اسم الموديل» ككيان فريد: كل زوج `(منصة، موديل، مفتاح)` حلقة مستقلة،
والقاعدة: **أول مفتاح يجتاز الاختبار الحي يكسب الحلقة، وبقية مفاتيح نفس المنصة تبقى
خطوات fallback فورية خلفه.** أمثلة مؤكدة من بذرة التحقق (`config/verified_models.json`)
وقوائم اليوم الحية:

| الموديل | يظهر على | ملاحظة العلاقة |
|---|---|---|
| `openai/gpt-oss-120b` | Groq + Cloudflare Workers AI | نفس الموديل، منصتان مستقلتان — لو سقطت Groq يكمل على Cloudflare |
| `gemini-2.5-flash` | Gemini بمفاتيح `GEMINI_API_KEY` و`GEMINI_KEY_1..10` | نفس الموديل على نفس المنصة بعدة مفاتيح = fallback عبر الحصص (quota) لحظياً |
| `nvidia/nemotron-3.5-bolt-e4b` | NVIDIA بمفاتيح `NVIDIA_KEY_2` و`NVIDIA_KEY_3` | نفس نمط المفاتيح المتعددة |
| `c4ai-aya-vision-32b` | Cohere بمفاتيح متعددة | نسخة vision من عائلة aya |
| عائلة `nemotron` | OpenRouter (`:free`) + NVIDIA NIM | نفس العائلة ببنى مختلفة (ultra-550b vs super-vl) — ليست نفس الموديل، لكن بدائل عائلية |

## 4. تصنيف كل موديل: نوع العمل × الحجم

التصنيف آلي في `build_router.py::tier()` و`is_vision()` — لا قائمة يدوية تجف:

**الحجم/الطبقة:**
- **heavy** لو الاسم فيه: `pro`, `405b`, `235b`, `550b`, `480b`, `120b`, `70b`, `72b`, `large`, `ultra`, `command-a-plus`, `kimi-k3` (وبشرط ألا يكون الحجم الرقمي < 20B)، أو حجم رقمي ≥ 60B.
- **light** لو فيه: `flash-lite`, `lite`, `mini`, `nano`, `small`, `1b..14b`, `r7b`, `micro`, `guard`, `aya-vision`، أو حجم < 20B.
- **fast** الباقي (الطبقة الوسطى الافتراضية).

**القدرة (نوع العمل):**
- **vision**: الاسم فيه `vision`, `pixtral`, `omni`, `gemini`, `gpt-4o`, `llama-4`, `-vl`, `vl-`, `internvl`, `llava`, `minicpm-v`, `moondream`, `paligemma`, `gemma-4`, `gemma3`, `qwen2-vl`, `qwen2.5-vl`.
- **البحث** = أدوات (web/x_search toolsets) وليس خاصية موديل. **توليد الصور/الفيديو** = أدوات (مفاتيح FAL/xAI). **الصوت** = edge-tts / faster-whisper. هذه لا تدخل في تصنيف الراوتر إطلاقاً.

**جدول البذرة المحققة** (أزواج ثبتت بنداءات توليد حية 2026-12-03، لها أولوية داخل طبقتها):

| الموديل | المنصة | الحجم/الطبقة | vision؟ |
|---|---|---|---|
| `gemini-2.5-flash` | Gemini | fast | نعم |
| `gemini-2.5-flash-lite` | Gemini | light | نعم |
| `gemini-3-flash-preview` | Gemini | fast | نعم |
| `command-a-plus-05-2026` | Cohere | heavy | لا |
| `command-a-03-2025` | Cohere | fast | لا |
| `c4ai-aya-expanse-32b` | Cohere | fast (32B) | لا |
| `c4ai-aya-vision-32b` | Cohere | light (aya-vision) | نعم |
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

سلّم واحد قانوني: **light ← fast ← heavy ← شبكة Free-LLM**. كل اسم مستعار يمشي
طبقته أولاً ثم يكمل بقية السلّم (LiteLLM `fallbacks` في `/tmp/dynamic_router.yaml`؛
`timeout: 45s` لكل محاولة، `allowed_fails: 1`, `cooldown: 60s`).

| المهمة | الدخول | ترتيب الـ fallback الآلي | أين يُضبط |
|---|---|---|---|
| شات المستخدم وأسئلته اليومية | `fast-model` | fast ← light ← heavy ← net | `model.default` في config.yaml |
| مهام جانبية رخيصة (موافقات، عناوين، مراقبة، وصف، حكم، MCP، TTS tags، group_router) | `light-model` | light ← fast ← heavy ← net | `auxiliary.*` |
| مهام رؤية/صور مدخلة | `vision-model` | vision-fast ← vision-light ← vision-heavy ← fast-fallback (ولو لا شيء vision اليوم: سلسلة fast كاملة) | `auxiliary.vision` |
| برمجة وبناء صفحات ومحتوى ومهام معقدة | `heavy-model` | heavy ← fast ← light ← net | `delegation.model` (كل الأطفال مثبتون heavy — المالك 22:15)، `fallback_providers`، خانتَي `moa_*` |
| ضغط السياق وتنظيم الذاكرة وتفكيك المهام | `fast-model` | كما فوق | `auxiliary.compression/curator/kanban_decomposer/...` |
| الرد الفارغ من الموديل الأساسي | — | heavy-model ثم fast-model (سلّم الرد الفارغ، المالك 55222606) | `fallback_providers` في config.yaml |
| نفاد كل الحلقات | — | الشبكة ترد بأي موديل مجاني حي | حلقة `<tier>-fallback` في كل سلسلة |

تبديل جلسة الشات يدوياً: `/model heavy-model` (أو أي اسم مستعار) من تيليجرام —
جلسة فقط ما لم يُمرر `--global`.

## 6. الترتيب يُضبط بالقياس (المالك 22:21)

ترتيب الموديلات داخل كل طبقة لا يُخمَّن من الحجم أو التوفر: دورة تقييم قائمة في
`knowledge/model_evals.md` تشغّل مهمة صغيرة حقيقية من فئة واحدة على أعلى حلقات
السلسلة وتقارن الجودة ونقاء اللغة واتباع التعليمات. الدليل المؤرخ هناك هو وحده ما
يغيّر ترتيب البذرة `config/verified_models.json` (ذراع الأولوية داخل الطبقة) —
فئة أو فئتان في الدورة حفاظاً على الحصص. أول نقطة بيانات: فئة المحتوى (إعادة بناء
صفحة centum على heavy، 2026-12-03).

## 6. القواعد الدائمة (قرارات المالك)

- heavy محجوز للبرمجة/البناء/المعقّد (55268409)؛ الشات اليومي لا يستهلكه (55266362) —
  وبقرار 2026-12-03 22:15 كل شغل بناء محتوى/صفحات على heavy صراحة (مفاتيح Gemini مدفوعة القيمة، والجودة مطلوبة).
- الرؤية تذهب لحلقات vision-capable فقط (55260905).
- كل التقسيمات تربط في سلّم واحد (55270380).
- الأخف أولاً داخل طبقة light حفاظاً على الحصص (51885371).
- fast-model كان مربوطاً غلط بأول موديل light (~4B) حتى 3 ديسمبر — جزء من إحساس «الطبقة الخفيفة ضعيفة» كان هذا الخلل لا الموديلات.

## 7. ملفات مترابطة

- `config/build_router.py` — الاكتشاف والتحقق وبناء السلاسل (مصدر الحقيقة للآلية).
- `config/verified_models.json` — بذرة الأولويات المحققة.
- `config/config.yaml` — `model.default`, `fallback_providers`, `auxiliary.*`, `delegation.model`.
- `knowledge/available_models.md` — قائمة اليوم الحيّة (تتولد كل إقلاع؛ تشغيلة الجدولة تتحقق كاملاً).
- `knowledge/model_cache.json` — كاش 20 ساعة لتسريع الإقلاع (بلا قيم سرية).
- `AGENTS.md` — قواعد السلوك (الدرس 5: البناء على heavy).
- `.github/workflows/hermes.yml` — إقلاع Free-LLM (4001) ثم LiteLLM (4000) وفحص الصحة.
