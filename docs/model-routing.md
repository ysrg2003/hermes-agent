# توجيه الموديلات: كيف يختار Hermes الموديل الذي يجيب

آخر تحقق من الكود: 2026-12-04. كل رقم هنا مأخوذ من الملفات الفعلية
(`config/build_router.py`، `config/config.yaml`، `config/verified_models.json`،
`knowledge/available_models.md`، `.github/workflows/hermes.yml`) أو من اختبارات
مسجلة بتاريخها، وليس من الذاكرة. لا توجد هنا مفاتيح ولا أسماء متغيرات مفاتيح،
فقط أسماء الموديلات وترتيبها وأعدادها.

## 1. الجدول الرئيسي: أي اسم مستعار يخدم أي مهمة وبأي ترتيب

| الاسم المستعار | يخدم | أول ما يُجرَّب | ثم يصعد إلى |
|---|---|---|---|
| `fast-model` | الدردشة اليومية والأسئلة (الافتراضي لكل رد) | رأس سلسلة fast (حالياً `gemini-4-hydrogen`) | بقية fast، ثم light، ثم heavy |
| `light-model` | المهام الصغيرة: التصنيف والموافقات والعناوين والمراقبة | رأس سلسلة light (حالياً `gemini-3.5-flash-lite`) | fast ثم heavy |
| `heavy-model` | البرمجة والمهام المعقدة (محجوزة، لا تُستهلك في الدردشة) | رأس سلسلة heavy (حالياً `command-a-plus-05-2026`) | fast ثم light |
| `build-model` | البناء وكتابة المحتوى والمساعدون الفرعيون | أول Gemini محقق بالاسم | بقية Gemini، ثم heavy، ثم fast، ثم light |
| `vision-model` | فهم الصور فقط | الحلقات القادرة على الرؤية في fast | light ثم heavy ثم شبكة Free-LLM |

وفي نهاية **كل** طبقة حلقة أخيرة اسمها `<tier>-fallback`: شبكة Free-LLM المحلية
(المنفذ 4001) تجيب بأي موديل مجاني شغال لحظتها. السلسلة الكاملة لـ `fast-model`
مثلاً: fast ثم fast-fallback ثم light ثم light-fallback ثم heavy ثم heavy-fallback.

## 2. السلالم الحالية (الحلقات الحيّة التي تعمل بها كل تشغيلة اليوم)

المصدر: `knowledge/available_models.md`، آخر تحقق كامل 2026-12-03 20:47 UTC. كاش التحقق
يُعاد استخدامه 20 ساعة، وتشغيلة المشروع 47337759459 سجلت في 2026-12-04:
`model cache hit: reusing 191 verified models (962 min old)` ثم
`live-verified 191 working models (light 79, fast 103, heavy 9)`.
كل حلقة = موديل على مفتاح واحد (لكل مفتاح حصته المجانية)، فالموديل الواحد على
N مفاتيح يظهر N حلقات متجاورة: القوي يُستنفد عبر كل مفاتيحه قبل الانتقال للأضعف.

الحلقات الحيّة حسب المنصة: Gemini 164، NVIDIA NIM 20، Cohere 7 (المجموع 191).
منها 170 حلقة قادرة على الرؤية (حسب الاسم، انظر القسم 6).

### heavy (9 حلقات)
| الترتيب | المنصة | الموديل | عدد الحلقات (مفتاح لكل حلقة) |
|---|---|---|---|
| 1–2 | cohere | `command-a-plus-05-2026` | 2 |
| 3 | cohere | `command-a-03-2025` | 1 |
| 4–5 | nvidia | `mistralai/mistral-large-4-1t-a52b` | 2 |
| 6–7 | nvidia | `nvidia/nemotron-3-ultra-550b-a55b` | 2 |
| 8–9 | nvidia | `nvidia/nemotron-3.5-super-vl-120b-a12b` | 2 |

### fast (103 حلقات)
| الترتيب | المنصة | الموديل | عدد الحلقات (مفتاح لكل حلقة) |
|---|---|---|---|
| 1–7 | gemini | `gemini-4-hydrogen` | 7 |
| 8–13 | gemini | `gemini-3-flash-preview` | 6 |
| 14–31 | gemini | `gemini-2.5-flash` | 18 |
| 32 | cohere | `c4ai-aya-expanse-32b` | 1 |
| 33 | cohere | `c4ai-aya-vision-32b` | 1 |
| 34–41 | gemini | `gemma-4-26b-a4b-it` | 8 |
| 42–43 | nvidia | `nvidia/nemotron-3.5-lightning-30b-a3b` | 2 |
| 44 | cohere | `command-a-reasoning-08-2025` | 1 |
| 45 | cohere | `command-a-vision-07-2025` | 1 |
| 46–51 | gemini | `gemini-3.5-flash` | 6 |
| 52–69 | gemini | `gemini-3.5-transcribe` | 18 |
| 70–79 | gemini | `gemini-3.6-flash` | 10 |
| 80–97 | gemini | `gemini-robotics-er-2-preview` | 18 |
| 98–99 | nvidia | `poolside/laguna-xs-2.1` | 2 |
| 100–101 | nvidia | `stepfun-ai/step-5-preview` | 2 |
| 102–103 | nvidia | `z-ai/glm-5.3-flash` | 2 |

### light (79 حلقة)
| الترتيب | المنصة | الموديل | عدد الحلقات (مفتاح لكل حلقة) |
|---|---|---|---|
| 1–18 | gemini | `gemini-3.5-flash-lite` | 18 |
| 19–34 | gemini | `gemini-2.5-flash-lite` | 16 |
| 35–36 | nvidia | `nvidia/nemotron-3-nano-omni-30b-a3b-reasoning` | 2 |
| 37–38 | nvidia | `nvidia/nemotron-3.5-bolt-e4b` | 2 |
| 39–49 | gemini | `gemini-3.1-flash-lite` | 11 |
| 50–59 | gemini | `gemini-3.1-flash-lite-preview` | 10 |
| 60–77 | gemini | `gemini-flash-lite-latest` | 18 |
| 78–79 | nvidia | `thinkingmachines/inkling-2-small` | 2 |

ملاحظة قابلة للمراجعة: في سلسلة fast ظهرت `gemini-3.5-transcribe` (18 حلقة) و`gemini-robotics-er-2-preview`
(18 حلقة). اسماهما يدلان على نسخ للنسخ الصوتي وللروبوتات، وقد ردّا على نداء الفحص
الصغير فدخلا السلسلة. لم يُقَس بعد أن ردودهما صالحة للدردشة. هذا بند مراجعة، لا حكم.

## 3. كيف يُصنَّف الموديل ويُرتَّب (من `build_router.py`)

1. **الاكتشاف:** كل متغير بيئة فيه `KEY` أو `TOKEN` (عدا قائمة مستثناة) يُسأل مزوّده عن
   قائمة الموديلات المتاحة لهذا المفتاح تحديداً (Gemini: `generateContent` فقط ودون
   tts/image/audio/embedding؛ OpenRouter: المنتهية بـ `:free` فقط؛ Groq: دون whisper/guard/tts/vision؛
   NVIDIA: دون guard/embed/safety/video وغيرها؛ Cloudflare: Text Generation فقط).
2. **الفحص الحي:** كل مرشح يتلقى نداء توليد حقيقياً صغيراً (4 رموز، مهلة 6 ثوانٍ). فقط
   من يرد بـ HTTP 200 يدخل. الفحص يعمل بـ 15 خيطاً متوازياً. الكاش يحفظ
   (المنصة، الموديل، اسم المتغير) ولا يحفظ قيم المفاتيح أبداً. التشغيلة المجدولة
   اليومية أو `FORCE_MODEL_VERIFY=1` تفرض تحققاً كاملاً.
3. **الطبقة (`tier()`):** بالاسم: تلميحات ثقيلة (`pro`، `405b`، `235b`، `550b`، `480b`، `120b`،
   `70b`، `72b`، `large`، `ultra`، `command-a-plus`، `kimi-k3`) وتلميحات خفيفة (`flash-lite`،
   `lite`، `mini`، `nano`، `small`، `1b`...`14b`، `micro`، `guard`)، بحدود كلمات حتى لا يُحسب
   `gemini` كـ `mini` ولا `27b` كـ `7b`. حجم أقل من 20B يعني light، و60B فأكثر يعني heavy،
   وما بينهما أو بلا حجم يعني fast. استثناء رسمي واحد: `command-a-03-2025` يُصنَّف heavy
   (Cohere تصفه بأنه أقوى موديلاتها).
4. **الترتيب داخل الطبقة (`MODEL_STRENGTH`):** الأقوى أولاً عبر كل مفاتيحه، ثم الأقوى التالي.
   القائمة المرتبة من الكود: `gemini-4-carbon`، `gemini-4-neon`، `gemini-4-hydrogen`،
   `gemini-3.1-pro`، `gemini-3-flash-preview`، `command-a-plus`، `command-a-03`، `mistral-large`،
   `nemotron-3-ultra-550b`، `gpt-oss-120b`، `nemotron-3.5-super-vl`، `llama-3.3-70b`،
   `gemini-2.5-flash`، `c4ai-aya-expanse`، `c4ai-aya-vision`، `qwen3.8-27b`، `gpt-oss-20b`،
   `glm-4.7-flash`، `minimax-m3.1-flash`، `gemini-3.5-flash-lite`، `gemini-2.5-flash-lite`،
   `gemma-4-26b`، `command-r7b`، `tiny-aya`. ما ليس في القائمة يُرتَّب بحجمه تنازلياً.
   مصادر الترتيب بتواريخها في `knowledge/model_evals.md`.
5. **الرؤية:** حسب اسم الموديل (كلمات مثل `vision`، `gemini`، `-vl`، `llama-4`، `gemma-4`).
   كل موديلات Gemini للدردشة متعددة الوسائط. هذه قاعدة اسم، ولم تُفحص بصورة حقيقية لكل حلقة.

## 4. الفشل وحدود المعدل (429) والمهلات

إعدادات الراوتر المولَّدة (`router_settings` في `build_router.py`):

| الإعداد | القيمة | المعنى |
|---|---|---|
| `timeout` / `request_timeout` | 45 ثانية | المزوّدون المجانيون يعلّقون كثيراً بدل أن يفشلوا؛ بعد 45 ثانية ننتقل |
| `num_retries` | 1 | محاولة إعادة واحدة على نفس الحلقة |
| `allowed_fails` | 1 | فشل واحد مسموح ثم تُوضع الحلقة في التبريد |
| `cooldown_time` | 60 ثانية | الحلقة التي فشلت لا تُجرَّب لمدة دقيقة |
| `fallbacks` | سلسلة لكل اسم مستعار | عند الفشل (بما فيه 429 و503) ينتقل إلى الحلقة التالية في السلسلة: مفتاح آخر لنفس الموديل، ثم موديل أضعف أو من منصة أخرى |

وعلى مستوى الوكيل (`config.yaml`، `fallback_providers`): إذا عاد رد فارغ يُعاد على `heavy-model`
ثم `fast-model`، بدل أن ينتهي المستخدم برد فارغ. وللمشروع تشغيلة تثبيت: مدخل `model_tier`
في `hermes.yml` (heavy افتراضي، أو fast، أو light) يغيّر `default` في الإعداد لتلك التشغيلة.
المساعدون الفرعيون: حتى 5 في وقت واحد (حدود المجاني) وكلهم على `build-model`.

قياس حي مسجل (اختبار A/B لغوي 2026-12-04، التشغيلة الثانية): نداءات مباشرة إلى `gemini-4-hydrogen`
على ستة مفاتيح فشل أحدها بـ HTTP 429 وخمسة بـ HTTP 503 في نداء واحد، ونجح ما عداه. أي أن
تقسيم الحصة على مفاتيح كثيرة هو ما يحمي الاستمرارية، لا موديل واحد.

## 5. خريطة المهام الجانبية (`config/config.yaml`)

| المهمة | الاسم المستعار |
|---|---|
| الدردشة الرئيسية | `fast-model` |
| approval، group_router، memory_query_rewrite، tts_audio_tags، profile_describer، goal_judge، monitor، mcp، title_generation | `light-model` |
| compression، curator، kanban_decomposer، triage_specifier، background_review، voice_chat | `fast-model` |
| vision | `vision-model` |
| moa_reference، moa_aggregator | `heavy-model` |
| المساعدون الفرعيون (delegation) | `build-model` |
| التحويل إلى كلام (TTS) | `edge` (مجاني، بلا مفتاح) |

## 6. قواعد اللغة (عربي ثم عربي، إنجليزي ثم إنجليزي)

- **حقيقة من الكود:** اسم `fast-model` كنشر هو الموديل الأول في سلسلة fast، أي `gemini-4-hydrogen`،
  فيُجرَّب أولاً دائماً. ترتيب «Aya أولاً» في سلسلة الدردشة (`_chat_priority`) لا يعمل إلا بعد
  فشل هذا الرأس، لأن الاسم المنشور مأخوذ من `chains["fast"][0]` لا من قائمة الدردشة المعاد ترتيبها.
- **استبعاد العائلات من الدردشة فقط:** المتغير `HERMES_CHAT_EXCLUDE` (قائمة عائلات مفصولة بفواصل)
  يُخرجها من سلسلة الدردشة فقط، ولا يمس light ولا build. القيمة الافتراضية فارغة: لا تُستبعد عائلة
  بسبب بلد منشئها، بل بقياس.
- **قياس A/B (2026-12-04، التشغيلة الثانية الصالحة، 16 نداء، حرارة 0.7):** المسار عبر `fast-model` ثمانية نداءات
  (4 عربي + 4 إنجليزي): 0 تسرب، وكلها خدمها `gemini-4-hydrogen`. المسار المباشر: ثمانية نداءات، 0 تسرب،
  14 من 16 ردوداً حقيقية (فشل واحد 429/503 ورد فارغ واحد). التشغيلة الأولى أُلغيت: ميزانية التفكير في
  `gemini-4-hydrogen` أكلت الردود عند حد 500 رمز. زمن الرد عبر الراوتر بالعربي بين 19 و110 ثانية في هذه العينة الصغيرة.
  هذا لا يبرر استبعاد العائلات الصينية من الطبقة السريعة (لم يخدم أي نداء غير `gemini-4-hydrogen`).
  لم تُختبر العائلات الأخرى لأنها لم تُخدَم.
- **الحارس الصادر (`config/outbound_guard.py`):** تنظيف نص الرد من أي كتابة غير عربية/لاتينية/أرقام
  قبل الإرسال (يحافظ على المصطلحات التقنية). الإثبات داخل الحاوية: التشغيلة 47329458174 (شبكة HTTP نظيفة،
  تصحيح الخصائص inert). استدعاؤه من `hermes.yml` مدموج منذ PR #10 وسيعمل في أول إقلاع بعده.

## 7. ما لا يغطيه هذا الملف

- قائمة اليوم الحيّة تتولد في `knowledge/available_models.md` ولا تُنسخ هنا حتى لا تقدم.
- مصادر ترتيب القوة وتواريخها: `knowledge/model_evals.md`. الشرح الأقدم للعلاقات: `docs/MODELS.md`.
- مفاتيح المنصات الأخرى (Groq، OpenRouter، Cerebras، Mistral، SambaNova، Cloudflare وغيرها) يقرؤها الراوتر
  إن وُجدت، لكنها لا تظهر في آخر تحقق كامل (164 + 20 + 7 مفتاحاً حياً فقط، انظر `config/verified_models.json`).
