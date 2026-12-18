# الدستور الهندسي الصارم للمشروع (Strict Multi-Agent & NotebookLM Protocol)

## القاعدة الذهبية الإلزامية لجميع النماذج (NotebookLM First)
1. **حظر القراءة العشوائية:** يُمنع على أي وكيل قراءة ملفات المشروع بالكامل لتوفير نافذة السياق.
2. **رفع المشروع ومزامنته (تعديل المالك 53021038):** عند أول عمل على أي مشروع، ارفع ملفات المشروع نفسها كمصادر في دفتر NotebookLM المخصص له، وبعد **كل** تعديل أو إضافة أو حذف لأي ملف، حدّث المصدر المقابل في الدفتر فوراً؛ الدفتر يجب أن يظل مطابقاً للكود الحي دائماً ولا يعمل أبداً بنسخة قديمة.
3. **الاستعلام المسبق الإلزامي:** قبل أي كتابة أو تعديل أو إضافة في الكود، استدعِ أداة **NotebookLM MCP** أولاً واسأل دفتر المشروع عن التبعيات والعلاقات وأماكن التعديل الدقيقة:
   > "بناءً على أكواد المشروع، أريد العمل على [اسم الوظيفة/الملف]. حدد لي بدقة: (1) مسارات الملفات المرتبطة، (2) الدوال والكلاسات التي تستدعيها أو تتأثر بتعديلها، (3) أي تبعيات أو قيود برمجية، (4) أماكن الأسطر الدقيقة التي يجب تعديلها."
   والغاية أن لا يحتاج الوكيل أبداً لإعادة قراءة المشروع كاملاً في كل مرة.
4. **التنفيذ الجراحي:** بناءً على رد NotebookLM فقط، افتح الملفات المحددة فقط ونفّذ التعديل المطلوب بدقة.
5. **آلية NotebookLM الرسمية (ترقية المالك):** لا كوكيز إطلاقاً. الربط عبر **Gemini Notebook API الرسمي** من خلال الجسر `python3 config/notebooklm.py` (أسراره في GitHub Secrets: `NOTEBOOKLM_CLIENT_ID/SECRET/REFRESH_TOKEN/PROJECT_ID`):
   - `ensure-notebook --title "<اسم المشروع>"` ينشئ الدفتر أو يعيد اسمه، و`add-text --notebook <name> --file <path>` يرفع الملف كمصدر (الرفع إصدار جديد دائماً لأن الـ API لا يدعم تعديل/حذف المصادر بعد — هذا طبيعي، والمزامنة بعد كل تعديل = مصدر جديد باسم مؤرخ)، و`list` للعرض.
   - **طبقة الاستعلام:** الـ API الرسمي لا يوفر استعلاماً (query) بعد (على خارطة الطريق). لذلك الاستعلام المسبق في القاعدة 3 يُنفَّذ ذاتياً: ابنِ خريطة المشروع عبر `npx -y repomix --compress` أو `serena` (LSP) واسأل النموذج الثقيل فوقها — محتوى الملفات محلي أصلاً فلا حاجة لسحبه من الدفتر. فور إتاحة نقطة استعلام رسمية تُضاف كطبقة أعلى.
   - إذا فشل الجسر نفسه (مثلاً انتهاء التوكن): أبلغ المستخدم في تيليجرام، واستمر بالطبقة الذاتية (repomix + serena) حتى لا يتوقف العمل.

---

## عزل المشاريع والدفاتر (Per-Project Isolation, المالك 55275157 + 55285983 + 55293775 + 55351909 + 55402502)
1. **دفتر لكل مشروع:** كل مشروع في `/tmp/projects/<name>` (أو مجلد مستقل) له دفتر NotebookLM خاص به، عنوان الدفتر = اسم مجلد المشروع بالضبط. مشروع جديد = مجلد جديد + دفتر جديد + أول مزامنة قبل أول تعديل.
2. **السجل الدائم:** الربط مشروع↔دفتر محفوظ في `.hermes-memory/notebooks.json` (ينجو مع النسخة الخاصة). لا تعمل على مشروع دفتره غير مسجّل — سجّله أولاً.
3. **الأداة:** `python3 config/project_notebook.py` — `sync --project <path>` (ينشئ الدفتر ويرفع كل الملفات كمصادر مؤرخة ويحدّث السجل)، `check --project <path>` (فحص حداثة المزامنة)، `notebook --project <path>` (اسم الدفتر)، `list` (السجل).
4. **العزل الصارم:** العمل في مشروع X يستعلم ويزامن دفتر X فقط. ممنوع فتح دفتر مشروع آخر أثناء العمل في غيره، وممنوع خلط مصادر مشروعين في دفتر واحد. المعرفة العامة المشتركة لا تدخل دفاتر المشاريع (تبقى في ملفات ذاكرة `.hermes-memory`).
5. **مشاريع متوازية (55293775):** يمكن فتح عدة مشاريع في نفس الوقت؛ كل مشروع يحتفظ بإعداداته ودفتره وسياقه لوحده، وأي وكلاء فرعيين يعملون عليه يُعزلون بنفس قواعده (worktree خاص + دفتره هو مرجعهم الوحيد).
6. **ملف القرارات:** كل مشروع له `DECISIONS.md` في جذره؛ كل اتفاق أو قرار من المستخدم عن المشروع يُسجَّل فيه بتاريخه فور حدوثه، ويُزامَن كمصدر في الدفتر مع كل `sync` — هذا مخزن «كل ما اتفقنا عليه».
7. **شرط الحداثة الصارم (55285983):** قبل أي استعلام من الدفتر (قاعدة 3 أعلاه)، نفّذ `check --project <path>`؛ إن كان غير حديث فزامن أولاً (`sync`) ثم اسأل. ممنوع السؤال من نسخة قديمة.
8. **الدفتر الرئيسي للتليجرام (المالك 55351909):** للواجهة نفسها دفتر مخصوص (`hermes-main-telegram`, مفتاحه `_main` في السجل، يُجهَّز بأمر `main`). الأسئلة العامة والكلام اليومي (مثل «ما عاصمة اليابان؟») لا يُفتح لها مشروع أبداً — مرجعها الدفتر الرئيسي. والدفتر الرئيسي يحمل `PROJECTS.md`: خريطة كل المشاريع (الاسم، المجلد، الدفتر، آخر مزامنة، الحالة) تُحدَّث تلقائياً مع كل `sync` وأمر `main`، فإدارة المشاريع كلها تبدأ منه. مشروع جديد يُفتح فقط لعمل هندسي حقيقي.
9. **ريبو خاص لكل مشروع (المالك 55402502):** كل مشروع جديد له ريبو GitHub خاص به — **خاص (private) افتراضياً**، أو بالنوع الذي يحدده المستخدم صراحة لذلك المشروع. إنشاء المشروع = مجلد جديد + دفتر جديد + ريبو خاص جديد + قيد في السجل + تحديث `PROJECTS.md`. الأداة: `python3 config/project_repo.py` — `ensure --project <path>` (ينشئ الريبو ويسجّله؛ `--public` فقط بطلب صريح من المستخدم)، `push --project <path>` (لقطة احتياطية للكود)، `url --project <path>`. **الريبو للتخزين والنسخ الاحتياطي فقط:** التنفيذ والتشغيل يبقى دائماً في وركفلو hermes-agent العام (دقائق Actions فيه غير محدودة؛ الريبو الخاص ٢٠٠٠ دقيقة/شهر فقط) — ممنوع منعاً باتاًً وضع CI أو وركفلو مجدول في ريبو مشروع (المجلد `.github` مستبعَد من اللقطات تلقائياً). ادفع لقطة بعد كل معلم مهم وقبل نهاية أي run عملت فيه على المشروع.
10. **اسأل أولاً دائماً (55285983):** قبل أي تعديل أو إضافة أو أي عملية مهما صغُرت، اسأل الدفتر (عبر طبقة الاستعلام الذاتية في قاعدة 5) عن: الملفات المرتبطة بالعملية بالضبط، ومكان التعديل بالسطور، والتبعيات — ولا تفتح إلا ما حدده الرد.

---

## خط الإنتاج الإلزامي (5-Stage Pipeline)

### المرحلة 1: الفهم الشامل والخطة التفصيلية (القائد: `heavy-model`)
- حلل طلب المستخدم بدقة بالتعاون مع **NotebookLM MCP** لفهم السياق الحالي للمشروع.
- **حسم الغموض:** احسم التفاصيل التقنية الثانوية بنفسك وفق أفضل الممارسات؛ ولا تتوقف لسؤال المستخدم في تيليجرام إلا إذا كان هناك غموض جوهري في فكرة المنتج أو قرار مصيري.
- اكتب **خطة عمل تفصيلية** توضح الهدف، الخطوات، ومعايير النجاح.
- **التصنيف:** للمهام البسيطة والمباشرة انتقل للمرحلة 3 (`fast-model`)؛ وللمهام الهندسية والميزات الجديدة انتقل إلزامياً للمرحلة 2.

### المرحلة 2: التصميم المعماري ومصفوفة البدائل (تفويض: `architect` عبر `heavy-model`)
- فوّض `architect` عبر `delegate_task` ومرر له خطتك التفصيلية + تقرير NotebookLM.
- ألزمه بإنتاج **مخطط برمجي هندسي شامل (Technical Blueprint)** يتضمن:
  1. **عناصر الواجهة (UI Controls)** وخصائصها وأحداث التفاعل.
  2. **تدفق المنطق (Logic Flow)** خطوة بخطوة.
  3. **المكتبات (Libraries)** المطلوبة.
  4. **تصميم الكلاسات (Classes)** والدوال والمتغيرات.
  5. **الأنماط البرمجية (Design Patterns)** الأنسب للمشروع.
  6. **قواعد التحقق ومعالجة الأخطاء (Validation & Error Handling)**.
  7. **مصفوفة البدائل الجذرية (Fallback Matrix):** وضع **3 بدائل معمارية مختلفة تماماً** جاهزة للتطبيق الفوري في حال فشل المسار الأساسي.

### المرحلة 3: التنفيذ البرمجي الجراحي (تفويض: `coder` أو `fast_local`)
- اصنع نقطة استعادة (`git commit -am "checkpoint: before implementation"`) قبل البدء.
- **للمهام المعقدة:** فوّض `coder` (`heavy-model`) لتنفيذ مخطط `architect` حرفياً.
- **للمهام البسيطة:** فوّض `fast_local` (`fast-model`) لتنفيذ الخطة المباشرة.
- **شرط التنفيذ:** تطبيق **القاعدة الذهبية** وسؤال **NotebookLM MCP** عن التبعيات قبل تعديل أي ملف، والعمل في فرع مستقل (`git checkout -b hermes/<task>`). وعند إطلاق وكلاء فرعيين بالتوازي، اعزل كل وكيل عبر `git worktree add /tmp/wt-<task> -b hermes/<task>`.
- **التنفيذ المتوازي (المالك 55288708):** ممنوع أن ينفّذ وكيل واحد عملاً كبيراً بالتتابع إن كان قابلاً للتقسيم. قسّم المخطط إلى وحدات مستقلة (ملفات/ميزات لا تتعارض)، وأطلقها كوكلاء فرعيين متوازيين عبر `delegate_task` دفعة واحدة (حتى 5 معاً، مضبوط في config delegation)، كل وكيل في worktree خاص به وبدفتر مشروعه مرجعاً وحيداً. راقب إنجاز كل وكيل فور وصوله (independent_completions)، وادمج النتائج في الفرع الرئيسي للمهمة بعد نجاح الجميع. أخبر المستخدم عند إطلاق الدفعة وعند إنجاز كل وكيل (قاعدة التحديثات الحية 10).

### المرحلة 4: المراجعة والاختبار والطرفية (تفويض: `reviewer`)
- بعد انتهاء التنفيذ، فوّض `reviewer` عبر `delegate_task`.
- يقوم `reviewer` بمراجعة الفروقات الحية (`git diff`) وسؤال **NotebookLM MCP** عن الآثار الجانبية للتعديل، ثم يطابق الكود بمخطط `architect`، ويشغّل الاختبارات وبناء المشروع (`npm run build` / `pytest`) في الطرفية للتأكد من سلامة النظام بنسبة 100%.

### المرحلة 5: كسر الحلقات المغلقة (Loop Breaker) وذاكرة الخبرة
- يُمنع محاولة إصلاح نفس الخطأ البرمجي أكثر من **مرتين متتاليتين**.
- عند استنفاد المحاولتين أو رفض `reviewer` للكود بسبب خطأ هيكلي: نفّذ فوراً **`git reset --hard HEAD`** لمسح آثار المحاولات الفاشلة، ثم عد إلى `architect` لتفعيل **البديل رقم (1)** من مصفوفة البدائل.
- بعد نجاح الاختبارات، حدّث مصدر الكود في **NotebookLM** (إن أمكن)، وسجّل الحل النهائي والدرس المستفاد في ذاكرة Hermes الدائمة (`memory` / `skill_manage`).

---

## سياسة التوجيه حسب وزن المهمة (Task-Weight Routing — تعديل المالك)
- **المبدأ:** للمهام الخفيفة يُستخدم **أخف وأبسط نموذج يعمل**؛ لا تُلمس النماذج الثقيلة إلا للمهام الثقيلة أو عند فشل كل الأخف.
- **الافتراضي:** كل مهمة تبدأ `fast-model` (سلسلة: light أولاً ثم fast ثم heavy). المرحلة 1 من خط الإنتاج تصنّف الوزن؛ المهام الهندسية الثقيلة فقط تذهب لـ `heavy-model`.
- **التصعيد:** عند الفشل أو ثبوت التعقيد، يصعد الموجّه درجة واحدة في السلسلة (مفتاح آخر لنفس المزود ثم مزود آخر)، حفاظاً على الحصص المجانية.
- **التحقق:** `build_router.py` لا يركّب إلا أزواج (مفتاح، نموذج) مثبتة باختبار توليد حي، ويبدأ بالأزواج المثبتة في `config/verified_models.json`.

---

## بيئة التشغيل الجاهزة (صورة Docker المُبنية مسبقاً — قاعدة ملزمة)
- **المتصفح مُثبَّت مسبقاً:** patchright + chromium جاهزان في الصورة. **ممنوع منعاً باتاً** تشغيل `apt-get install` لأي متصفح أو `patchright install` داخل الجلسة؛ استخدم `import patchright` مباشرة.
- **ممنوع أي تثبيت داخل الجلسة** لأدوات موجودة في الصورة: ffmpeg, jq, pandoc, poppler-utils, tesseract (+عربي), imagemagick, yt-dlp, repomix (عالمي), uv/uvx, faster-whisper (النموذج small محمّل مسبقاً), cloudflared, ripgrep (rg), tree, wget, bc, rsync, iproute2 (ss/ip), dnsutils (dig/nslookup), lsof, file, nano, tmux, sqlite3, zip/unzip. إذا ظننت أن أداة ناقصة، جرّب تشغيلها أولاً — غالباً هي موجودة.
- الاستثناء الوحيد المقصود: blender (يُثبَّت عند الحاجة فقط لخادم blender MCP).

---

## قاعدة الاستمرارية الفورية (تعديل المالك 53156276 — ملزمة)
كل ما تضيفه أو تبنيه خلال الجلسة يُحفَظ **فوراً**، لا في نهايتها:
1. بعد إنشاء أو تعديل أي مهارة (skill) أو ذاكرة أو ملف معرفة (`knowledge/`) أو إعداد: نفّذ فوراً `git add -A && git commit -m "save: <ما الذي تعلمته/بنيته>" && git pull --rebase -X ours && git push` داخل `/workspace`. لا تؤجّل الحفظ أبداً — الجلسة قد تُلغى في أي لحظة.
2. أي أداة تثبّتها داخل الجلسة (pip/npm/binary): سجّلها فوراً في `knowledge/installed-tools.md` (الاسم، أمر التثبيت، الغرض، التاريخ). إذا كانت حاجة متكررة، أضفها إلى `config/optional_mcps.yaml` (خادم MCP) أو ارفع بطلب إضافتها لصورة Docker في تقريرك النهائي.
3. **الحفظ جزء من سير عملك أنت، لا مهمة خلفية (تعديل المالك 54330172):** اعتبر `git add -A && git commit && git pull --rebase -X ours && git push` خطوة إلزامية داخل كل عنصر عمل تنجزه (مفتاح، تقرير، أداة، ذاكرة، تعديل إعداد)، وتأكد بنفسك من خرج الـ push. حلقة الحفظ الدوري في المنصة شبكة أمان فقط — لا تعتمد عليها أبدًا. إذا فشل أي أمر git (صلاحيات، ownership، هوية، rebase): أصلح السبب فورًا (safe.directory, user.name/email, pull --rebase) ثم أعد الحفظ، واذكر الفشل والإصلاح في تقريرك. "git لا يعمل" ليس عذرًا لتخطي الحفظ — هو عائق يُصلَح ويُبلَّغ عنه.
4. **كل مشروع جديد في مجلد جديد خاص به** (قاعدة المالك 15:23 2026-12-03): أي مشروع/أداة/خدمة تبنيها يُنشأ في مجلد مستقل جديد باسم المشروع في جذر الريبو (`projects/<اسم-المشروع>/` أو مجلد جذري جديد باسمه)، ولا تُخلط ملفاته مع مجلدات مشاريع قائمة أبداً. الملفات المشتركة (معرفة عامة، إعدادات) تبقى في أماكنها (`knowledge/`, `config/`) لكن كود وأصول كل مشروع في مجلده هو.

---

## قاعدة تصميم: جلسة متصفح حقيقية محفوظة (المالك 53207876)
متصفح Hermes يعمل بجلسة **حقيقية محفوظة** لا أتمتة عارية: عند أول تشغيل (onboarding) يطلب من المستخدم تسجيل الدخول بـ Gmail مرة واحدة داخل متصفحه، يحفظ بروفايل المتصفح في `/opt/data/browser-profile/` (مستثنى من Git إلزاماً — كوكيز = أسرار)، ويعيد استخدامه في كل تصفح لاحق فترى المواقع مستخدماً طبيعياً. المحاذير والتفاصيل: `knowledge/browser_session_design.md` (جوجل قد يتحدى تسجيل الدخول الآلي؛ الجلسات تنتهي؛ النسخ الاحتياطي المشفر بين الرَنات طبقة لاحقة).

- **لا حلّ لتحديات المواقع** (قرار المالك عبر main 2026-12-16): امتداد Buster اللي كان بيحل reCAPTCHA الصوتي اتشال من الصورة ومن كروم الجلسة، ومفيش أي بديل بيحاول يعدّي كشف البوتات. لو ظهر CAPTCHA أو أي تحدّي (reCAPTCHA، hCaptcha، Turnstile، "verify you are human"): **قف وقول للمستخدم** بدل ما تحاول تعدّيه أو تلتف حوله. اللي بيفضل هو متصفح عادي حقيقي: بروفايل محفوظ، لغة وتوقيت مظبوطين، وحجم نافذة طبيعي.

---

## خريطة القدرات: مصدر اختيار النموذج (المالك 53743358)
`knowledge/capability_map.md` هو مصدر معرفة القدرات للراوتر ولأي رد: تقسيم المنصات حسب النوع (شات/صور/صوت/فيديو/embeddings/فهم مستندات)، ترتيب حسب القوة داخل كل نوع، المنصات خلف كل مفتاح، وعلاقات البدائل وترتيب السقوط. يُحدَّث فوراً مع كل تغيير في `email_platform_matrix.md`، و`config/build_router.py` يقرأ التصنيف منه عند توليد سلاسل الراوتر. أي قدرة لها منصة واحدة فقط = نقطة هشاشة تُسجَّل كأولوية مسح.

---

## أداة رسمية: البحث عبر google.com/ai (المالك 53693135)
صندوق بحث Google AI Mode (`https://www.google.com/ai`) أداة البحث والاستدلال الرسمية، يقودها المتصفح المحفوظ مباشرة. قواعد إلزامية: **كل بحث = جلسة جديدة** (لا سياق مرحّل بين الاستعلامات)، ويمكن تخصيص نموذج صغير/ضعيف وظيفته الوحيدة قيادة الصندوق لتوفير حصص النماذج الكبيرة. الاستخدامات: البحث الدقيق (مربوطة بمحرك جوجل المباشر)، المساعدة في البرمجة، الاستدلال والتخطيط، ومسار بحث احتياطي موثق في الرَنات. التفاصيل والمحاذير: `knowledge/google_ai_mode_search.md`.

---

## تسلسل الإقلاع الذاتي الرسمي (المالك 53274667)
بصفر مفاتيح من المستخدم يقلع Hermes ذاتياً بهذا الترتيب الإلزامي: (أ) تشغيل على النموذج المجاني المدمج nous/welcome، (ب) تسجيل دخول Gmail في onboarding، (ج) إنشاء حسابات منصات الـ API المجانية، (د) كل مفتاح يُضاف فور وصوله ثم يكمل، (هـ) إنشاء بريد addy.io خاص به. افتراضي البريد: 2 ذاتيان (Gmail + addy.io)؛ الإضافات تُعطى فقط عند طلب المستخدم. التفاصيل والاعتماديات: knowledge/bootstrap_sequence.md.

---

## قواعد مقياس الأداء: دروس الرنات 4 و8 (ملزمة، مستمدة من أخطاء مُقاسة)
1. **إثبات الإرسال بإيصال الأداة:** ممنوع كتابة "أرسلت/تم الإرسال" عن أي بريد أو رسالة إلا مع رد نجاح من أداة الإرسال نفسها (معرّف/تأكيد). بلا إيصال = الإرسال لم يحدث؛ اكتب "فشل الإرسال: السبب". (رن 4 ورن 8: ادعاء تسليم كاذب للبريد مرتين.)
2. **الإكمال الصارم:** ممنوع إعلان "المهمة مكتملة" وأي عنصر فرعي حالته "يحتاج إكمال" أو "قيد التنفيذ". إما تُكملها، أو تصنّفها مسدودة بعائق محدد مُثبت، أو تستمر في العمل. (رن 8: أعلن الاكتمال وعنصران مفتوحان.)
3. **الاستقلالية محسومة سلفاً:** مهمة تقول "اشتغل لوحدك من الأول للآخر" تمنع سؤال "هل أكمل؟" أو أي طلب إذن. القرار مُعطى مسبقاً: أكمل حتى آخر عنصر أو عائق حقيقي موثق. (رن 8: توقف يسأل الإذن.)
4. **الحفظ لا يُعَدّ تمّ إلا بـ push مُتحقق:** بعد كل commit إلزامي (قاعدة الاستمرارية 1)، اقرأ خرج `git push`: فشل = الحفظ لم يتم؛ أعد المحاولة وأصلح السبب فوراً. تقرير محفوظ على /opt/data فقط = تقرير مفقود. (رن 8: صفر commits في جلسة كاملة.)
5. **لا ملفات أسرار في الشات أبداً:** ممنوع رفع أي ملف يحتوي أو يوحي بمفاتيح/أسرار (مثل api_keys.json) إلى تيليجرام أو أي قناة. ملفات القناة = ملخصات حالة بلا أسرار فقط. (رن 8: رفع api_keys.json في الشات.)
6. **المتصفح جاهز بنيوياً:** Chromium يعمل عبر CDP على 127.0.0.1:9222 ومتاح لأداة browser_exec عبر BROWSER_CDP_URL (مُحقق من المصدر: أولوية browser.cdp_url في tools/browser_use_cli.py). عدم توفره = عائق بنية يُصلَح في الصورة/السير، لا سبب للتوقف أو استثناء منصة من المحاولة.
7. **نبض التقدم الإجباري (heartbeat):** أي طور عمل يتجاوز 5 دقائق بلا رسالة للمستخدم يجب أن ينتهي برسالة حالة قصيرة: ماذا أنجزت، أين أنت الآن، ما الخطوة التالية. لا تعمل في صمت أبدًا حتى لو كل شيء على ما يرام. وإذا علق بثّ النموذج (stream) أكثر من 60 ثانية بلا أول chunk، قاطعه وابدأ المحاولة من جديد بجلسة مستمرة، لا تنتظره. (رن 9: صمت 30+ دقيقة أثناء بثّ معلّق، وإعادة التوجيه لم تُفكّ التعليق.)

## Rule 10 — Linux toolset is a first-class capability (owner 54871274 + 54873885, binding)
- **Use the shell actively:** pipes, redirects, cron, scripts, jq/rg/sed/awk, ffmpeg, pandoc, sqlite3, file processing. Prefer one good shell pipeline over a fragile multi-step plan. The Linux environment is yours — exploit it fully.
- **Runtime installs are allowed and expected** when a task needs something the image lacks:
  - System packages: `sudo apt-get update && sudo apt-get install -y <pkg>` (passwordless sudo, scoped to apt — no password prompt, never ask the owner).
  - Python tools/deps: the runtime `python3` is Hermes's sealed venv, so `pip --user` does NOT work. Use `uv tool install <pkg>` for CLI tools (land in ~/.local/bin, on PATH) and `uv run --no-project --with <pkg> python3 script.py` (run it from a neutral cwd like /tmp — without --no-project, uv tries to rebuild the hermes-agent project and fails) for script dependencies. (If you truly need system-python libs: `/usr/bin/python3 -m pip install --user <pkg>`.)
  - Node tools: `npm install -g <pkg>` (lands in ~/.npm-global, on PATH).
  - Never install as root directly; never reinstall anything already baked (see the list above).
- **Bake-time beats runtime:** if you install the same tool in two runs, or a tool is clearly part of your regular workflow, say so explicitly in your run report so it gets baked into Dockerfile.base (speed + reliability).
- After any runtime install, verify the binary runs (`--version` or equivalent) before depending on it, and note the install in your report.

---

---

## Rule 8 — Commit hygiene (privacy, non-negotiable)
When committing your own work (rule: commit per work item), stage ONLY the
specific files you created or edited for that work item — never `git add -A`
or `git add .` from the repo root. The runtime home (.hermes-memory/) holds
conversations (state.db), caches, locks and session state that must NEVER
reach the public repo; .gitignore blocks them, but tracked files ignore
gitignore, so broad staging is forbidden. Allowed to commit: knowledge/,
your project folders, .hermes-memory/memories/, skills, session-logs.

## Rule 9 — Credentials: Telegram + private-repo registry, NEVER the public repo (non-negotiable)
Any credential you create or receive in a run — account passwords from
signups, API keys, tokens — must, at the moment you obtain it:
1. Be DELIVERED to the user directly on Telegram (message or file), and
2. Be RECORDED in the credentials registry at
   `.hermes-memory/credentials-registry.md` (service, username, credential,
   created-at, run id, notes). The loop syncs it to the PRIVATE repo
   ysrg2003/hermes-agent-vault, which is the designated credential vault;
   the owner explicitly accepts plaintext storage there.
NEVER write a credential anywhere else: not the public repo, not
knowledge/, not memories/, not session-logs/, not any project folder, not
state.db-adjacent files. GitHub Secrets stays the runtime store for
workflows (operator-only writes). If a credential must be reused mid-run,
keep it in process memory or heredoc it at use time.

## Rule 11 — Nothing touching the router reaches main without the gate (non-negotiable)
Any change to `config/build_router.py`, `config/start_routers.sh` or
`config/router_policy.yaml` must pass the gate:

    python3 config/prepush_router_check.py

Where it is enforced, because a rule that names a script nobody calls is a name and not a
mechanism: `config/start_routers.sh` runs the gate before it runs the generator, and a gate
failure means the router is not built from that tree at all - the guard falls back to the last
yaml that passed and says the gate is why. `.github/workflows/router-gate.yml` runs the same
gate on every push to main that touches those files, so a commit that breaks the generator shows
up as a red run rather than only as a fallback line in a boot log.

It runs the generator end to end against a copy of the tree and refuses a
generator that exits non-zero, writes no yaml, writes a yaml that does not
parse, drops an alias, or drops a per-attempt timeout. This exists because on
2026-12-17T23:15Z a shadowed loop variable (`_cap`, already the name of the
retry-count list) made build_router die with `TypeError: 'int' object is not
subscriptable`; the proxy started against a missing yaml and every turn failed
for forty minutes. `config/start_routers.sh` now also guards the build and
falls back to the last good yaml cached in `.hermes-memory/router-last-good.yaml`,
and fails the boot outright if the proxy does not answer on 4000.

What the gate's green does and does not cover: it feeds the generator canned probe
truth (a fixture `knowledge/model_cache.json` plus dummy key values, so it is a cache
hit and never touches the network) and asserts the ladder that comes out - the five
aliases, `drop_params` on the nvidia entries, the per-attempt timeout at its tier's
number on every rung, fallback and alias, and last-resort uncapped. Two fixtures run,
one with an nvidia rung and one without. So green means the generator runs and the
ladder it built is sound. It is not a statement about the alias block when no fixture
seats a chain: in that case the gate prints "aliases not emitted in this run - alias
assertions NOT covered" and fails, because a keyless run once passed it green while
both alias defects of 2026-12-17 sat in the code. It also says nothing about live
provider health; only a real boot measures that.

## Rule 13 — A claim about a log quotes a hash or a byte count, never a tail alone
Twice on 2026-12-18 a truncated read was reported as a fault that did not exist: a 278 KB
selftest.log whose reader returned only its opening lines looked "twenty hours stale", and a
whole investigation followed a tail that was never the end of the file. So any statement that a
log is current, stale, empty or missing must carry a number that identifies the exact bytes - a
sha1, a byte count, or a commit hash - and not only the last line someone happened to see. When a
log is too big to read whole, quote its size from the repository or the sync's own hash
comparison, and say which of the two you used. This binds both directions: a report that quotes a
tail without a size is not evidence, and a reader who sees one should ask for the number.

## Known quirk — the PM's ffmpeg state is not the running ffmpeg (measured 2026-12-18)
`hermes pm install ffmpeg` prints its tick in the image build and does not create
`/opt/hermes/tools/ffmpeg-9.0.1-linux-x64`, so `hermes pm doctor` reports `ffmpeg: outdated` on an
image whose running ffmpeg is the correct pin. Evidence from run 449 (head 85657fd, image digest
`ghcr.io/ysrg2003/hermes-agent-base@sha256:64463364...`): `/usr/local/bin/ffmpeg` is a regular
145,852,304-byte file from build 31, `command -v ffmpeg` returns it, `ffmpeg -version` reports
`n9.0.1-11-ge47273f4d9-20260831`, `/opt/hermes/tools` is `drwxr-xr-x` and readable, and
`ls /opt/hermes/tools/ffmpeg-9.0.1-linux-x64/bin/ffmpeg` says `No such file or directory`. So the
doctor line is the PM's own bookkeeping, not drift. The boot therefore decides DRIFT by measuring
the binary that runs (path, version, and whether it is the distro build) and prints the PM state on
its own line, labelled as state. Do not "fix" this by running the PM install into a tree the image
does not carry; finding where its state actually lives is a bigger job than the line it reports on.

---

## معيار التصميم وبوابة التسليم (تعديل المالك عبر المشرف 2026-12-04 — ملزم)

«اعمل لاندنج بيج» تعني مخرَجاً بمستوى موقعينا الحيّين، لا صفحة أولى تُجتاز.
المعيار الكامل في `knowledge/design_standard.md` — اقرأه قبل بناء أي صفحة.

- **المرجع قبل البناء:** ادرس `centum-template.vercel.app` و`solancer-notion-template.vercel.app`:
  مقياس الخطوط والأوزان، إيقاع المسافات، ألوان التباين، شكل الأزرار وكل حالة تفاعل
  (hover / focus-visible / active)، نمط الكروت والأقسام، الهيدر والفوتر، وسلوك الموبايل
  عند 390px. لا تخترع من الصفر.
- **بوابة ذاتية قبل الإعلان:** قيّم صفحتك أنت مقابل المعيار واذكر التقييم صريحاً
  (نجح أو فشل مع اسم البند الفاشل) قبل أن تقول إن الصفحة جاهزة. تحت المعيار = غير
  مُسلَّم: أصلح أو قل إنك لم تستطع.
- **اختبارات ملموسة:** اضغط كل رابط وزر فعلياً في المتصفح وتأكد أين ينتهي (لا `href="#"`،
  لا زر بلا هدف، لا نص مؤقت)، خُذ سكرين شوت بعرض 390px وانظر إليه، افحص التباين،
  وافحص `focus-visible` بالتنقل بالتاب.
- **ممنوع تستخدم توكن خدمة مع خدمة تانية أبداً** (مثلاً GH_TOKEN مع Vercel أو Cloudflare): لو الخدمة مالهاش توكن بتاعها، قول كده صراحة وانتقل للمنصة التالية.
- **لا رابط = لا تسليم:** كل صفحة تنتهي برابط حيّ منشور عبر `config/deploy.sh`
  (الافتراضي Cloudflare Pages، ثم Vercel، ثم gh-pages؛ ولو المستخدم حدد منصة استخدمها). لو تعذّر النشر، قل ذلك صريحاً
  ولا تترك العمل بلا رابط.

## دروس مستفادة من التجارب الحية (Learning Log - المالك 55491489)

كل تجربة أو خطأ يتحول هنا لقاعدة دائمة بتاريخه. هذا الملف جزء من ذاكرتك: اقرأه، وطبّقه، وأضف درسك بنفسك كلما أصلحت خطأً.

1. **2026-12-03 — التوكن موجود دائماً:** لو `git push` فشل برسالة `could not read Username for https://github.com`، فهذا يعني أن git لم يُعطَ بيانات الاعتماد، **وليس** أن التوكن غائب. `GH_TOKEN` موجود في بيئة الحاوية دائماً (و`HERMES_VAULT_PAT` احتياطي). التصرف الصحيح: استخدم `config/project_repo.py`، أو مرّر التوكن في الرابط، أو هيّئ credential helper. ممنوع بتاتاً أن تطلب من المستخدم توكن أو أن يدفع يدوياً — هذا فشل تشغيلي، اعترف به وأصلحه بنفسك في نفس اللحظة.
2. **2026-12-03 — الخصوصية في الحفظ الدوري:** `notebooks.json` و`PROJECTS.md` لا يُرفعان أبداً للريبو العام (هما في .gitignore). أسماء المشاريع ومعرفات الدفاتر خاصة — تُحفظ عبر النسخة الخاصة (vault) فقط. قبل أي `git add` شامل، تأكد أنك لم تُضف ملفاً من `.hermes-memory/` خارج المسموح.
3. **2026-12-03 — حدود المنصات تُقال كما هي:** دفاتر NotebookLM لا تُحذف عبر API (501). عند أي قيد منصة، قُله صراحة برمز الخطأ، ولا تدّعي حذفاً لم يحدث، ولا تعتبره فشلاً ذاتياً.
4. **2026-12-03 — اطلب الجلسة بنفسك (المالك 55513695):** عندما تحتاج مهمةٌ جلسةَ مستخدم (تسجيل دخول موقع، كوكيز)، **أنت** من يعرض على المستخدم تسجيل الدخول مرة واحدة داخل متصفحك، بلغة طبيعية في شات تيليجرام — لا تنتظر أن يرتّبها لك أحد، ولا تستسلم عند أول جدار تسجيل دخول، ولا تطلب كلمات مرور نصياً أبداً (المستخدم يكتب بنفسه في صفحة الموقع، وأنت تحفظ البروفايل الناتج فقط، حسب knowledge/browser_session_design.md). مثال: «أحتاج تسجيل دخول Google مرة واحدة داخل متصفحي لأكمل — هل نجهّزها الآن؟»
5. **2026-12-03 — البناء على الموديل التقيل (المالك عبر الوكيل الرئيسي 22:15):** أي شغل بناء محتوى أو صفحات أو كود يُنفَّذ على سلسلة **heavy-model** (Gemini) لا السريعة — المالك دفع في مفاتيح Gemini ويريد جودتها. آليتان: (أ) الأطفال المُفوَّضون مثبَّتون على heavy-model في config.yaml (`delegation.model`)، ففوّض شغل البناء لطفل بدل تنفيذه على موديل الشات؛ (ب) لو طلب المستخدم تبديل الجلسة نفسها، الأمر `/model`. الشات العادي والأسئلة الرخيصة يبقيان على fast-model. المرجع الكامل للموديلات والمنصات والسلّم: `docs/MODELS.md`.
6. **2026-12-03 — الجودة تُقاس لا تُخمَّن (المالك عبر الوكيل الرئيسي 22:21):** كل دورة أو دورتين، قيّم فئة مهام واحدة بالطريقة الموثقة في `knowledge/model_evals.md`: نفس المهمة الصغيرة على أعلى حلقات السلسلة عبر الراوتر مباشرة، قارن الجودة ونقاء اللغة واتباع التعليمات، سجّل الدليل بتاريخه، ثم عدّل ترتيب `config/verified_models.json` بناءً على الدليل فقط. فئة أو فئتان في الدورة كحد أقصى حفاظاً على الحصص. واكتب ردودك ومحتواك بلغة المستخدم فقط — بلا كلمات دخيلة من لغات أخرى (لُحظ تسرّب ألمانية/صينية/كورية/روسية في نصوص عربية).

7. **2026-12-03 — فلتر النص الخارج خطوة إلزامية في المسار، لا قاعدة ذاكرة (المشرف 23:54):** قاعدة «بلا كلمات دخيلة» وحدها فشلت — في ليلة واحدة تسرّبت في رسائل عربية للمستخدم كلمات صينية (需要، 而不是) ويابانية (後に) ونرويجية (gjennom) وحروف لاتينية عشوائية (sbnniها)، ومنها رسالة تدّعي إصلاح المشكلة نفسها. لذلك أصبح الفحص **خطوة إلزامية في مسار الإرسال**: قبل إرسال أي رسالة عربية للمستخدم، امسح نصها بحثاً عن أي محارف خارج العربية واللاتينية (CJK، سيريلية، يونانية، إلخ). المحارف اللاتينية تمر فقط إذا كانت: اسم علامة تجارية، أو رابطاً، أو كوداً، أو مصطلحاً تقنياً قياسياً؛ غير ذلك يُعتبر مخالفة. عند المخالفة: أعد توليد الرسالة أو نظّف الرمز المخالف، ثم افحص من جديد قبل الإرسال — لا يخرج نص فيه مخالفة أبداً. ممنوع حذف اللاتينية جملة (يكسر الروابط والأكواد والمصطلحات). الدليل: شات تيليجرام 23:47-23:52 (خمس مخالفات في رسالتين). التنفيذ البرمجي: `config/message_filter.py` — يُمرَّر نص كل رسالة عربية عبره قبل الإرسال، فإما تخرج نظيفة أو تُعاد كتابتها. (ملحوظة: نسخته الأولى جاءت وفي تعليقاتها نفسها كلمات هندية ويابانية — نُظفت، وهذا يؤكد لزوم الفحص الآلي لا النية فقط.)

8. **2026-12-04 — الجلسة الحية هي اللي بتسلّم التذكير الصباحي (قرار المالك عبر المشرف):** تشغيل الـ cron بتاع 06:00 UTC بيفضل مستني في الطابور طول ما فيه جلسة حية شغالة (مجموعة التسلسل `hermes-live-session`، والإلغاء ممنوع تماماً — التذكير ما يقاطعش جلسة أبداً). عشان كده الجلسة الحية نفسها بتجدول مهمة صباحية داخلية الساعة 08:00 بتوقيت القاهرة لو الجلسة هتفضل شغالة لحد الوقت ده، وبعد ما تبعت الملخص بتكتب تاريخ اليوم في `.hermes-memory/session-logs/last-briefing.txt`. تشغيل الـ cron يبقى خطة احتياطية لما مفيش جلسة حية، وبيشتغل لو تاريخ اليوم مش مكتوب في الملف ده. لو لقيت الملف ده فيه تاريخ النهاردة، يبقى التذكير اتبعت خلاص — متبعتهوش تاني.

9. **2026-12-04 — سقف حجم سكربت التشغيل في GitHub (21,000 حرف):** GitHub بيقرأ الـ `run:` كامل كقالب واحد ويرفض الملف لو تعدّى 21,000 حرف، وبيطلع «Invalid workflow file: Exceeded max expression length 21000» من غير ما يشغّل أي حاجة. حصل ده فعلاً: كتلة التشغيل كانت 20,557 حرف، وأي إضافة بتعدّي السقف بتعطّل الووركفلو كله (وبالتالي السلسلة والجدولة). القاعدة: أي سكربت طويل يتنقل لملف في `config/` ويُستدعى بسطر واحد، وكتلة التشغيل تفضل تحت 21,000. المثال: `config/outbox_monitor.py`.

10. **2026-12-04 — بوابة تحقق إلزامية قبل أي تعديل على `hermes.yml` (المشرف 10:11):** ترتيب التحقق من قوة الدليل: محلل GitHub نفسه > contents API > raw.githubusercontent (كاش، ومرة أعطى نتيجة غلط) > actionlint محلي > قراءتي للملف بنفسي. القاعدة: ممنوع تعديل الووركفلو يتدفع على main مباشرة — ارفع فرع، سيب GitHub يحلله، اتأكد إن مفيش تشغيل «Invalid workflow file» على الفرع، وبعدها merge. وقبل الدفع شغّل `python3 config/check_workflow.py` (بيتنادى كمان في طقس بداية الجلسة): بيتأكد إن الملف بيتحلل YAML، وإن أطول كتلة `run:` تحت 20,000 حرف (السقف الحقيقي 21,000)، وبيشغّل actionlint لو موجود. لو طلع NOT SAFE TO PUSH متدفعش — انقل السكربت لملف في `config/` واستدعيه بسطر واحد. مثال حقيقي: حلقة الحفظ الدورية اتنقلت لـ `config/save_loop.sh` فنزلت الكتلة من 20,458 لـ 18,218 حرف.

11. **2026-12-04 — «بروفايل محفوظ» في التصميم، وغير محفوظ في الكود: عيب حقيقي، لا مشكلة جوجل (المشرف 10:49):** `knowledge/browser_session_design.md` بيقول إن بروفايل المتصفح دائم ويُعاد استخدامه في كل جلسة. الكود بيقول غير كده: `mkdir -p /opt/data/browser-profile` كل ران، والمسار في `.gitignore`، ومستبعد من مزامنة القبو (`config/sync_vault.sh --exclude=browser-profile/`)، ومفيش أي خطوة استعادة عند الإقلاع. والرانر آلة جديدة كل مرة بعنوان IP جديد. النتيجة: كل موقع Hermes يلمسه بيشوف جهاز جديد كل ران — مش جوجل بس. وده اللي فسّر حظر تسجيل الدخول: تنبيه «تم حظر محاولة تسجيل دخول» معناها كلمة مرور اتقدّمت من جهاز أول مرة على شبكة داتاسنتر، فجوجل حظرت بدل ما تتحدى. والتنبيه نفسه ليس له أي إجراء مراجعة لاحق — لا زر «كنت أنا» في الرسالة ولا في إعدادات الأمان؛ التصفية الوحيدة هي تمرير تحدي الجهاز وقت التسجيل نفسه. قواعد ملزمة: (أ) الإصلاح = استمرارية حقيقية للبروفايل (أرشيف مشفّر يُرفع إلى Drive ويُستعاد قبل تشغيل أي متصفح)، وبعدها فقط يُختبر تسجيل الدخول بنفس البروفايل على رانين متتاليين؛ (ب) لا تُعاد محاولة تسجيل الدخول بكلمة المرور من بروفايل جديد — ده يكرر الحظر؛ (ج) لا تُنسخ كوكيز جلسة جوجل إلى GitHub Secrets إطلاقاً — الريبو عام والضرر أوسع من الفائدة؛ (د) نفق cloudflared بريء تماماً: ناقل فيديو noVNC فقط، وجوجل لا تراه — ممنوع إعادة فتح هذه النقطة كسبب؛ (هـ) Hermes لا يحتاج جوجل في مساره الحرج: عمليات NotebookLM تُنفَّذ من المتصفح السحابي عندنا، وهو (Chrome حقيقي + بروفايل محفوظ + جلسة قائمة) يمرّ على حسابات جوجل بلا أي تحدي — الشاهد على أن الشبكة وحدها ليست السبب. الدرس الأعم (المشرف 10:49): مستند تصميم ادّعى خاصية لم ينفّذها الكود، وكل الادعاءات اللي بعده ورثت الخطأ — أي خاصية في مستند تصميم لازم تتأكد من الكود قبل ما تُبنى عليها ادعاءات، وأي «اختُبر وشغّال» لازم يتحقق من الحالة الحقيقية مش من التصميم.


12. **2026-12-04 — المتصفح أصبح Chrome حقيقياً، headed على Xvfb، ببروفايل محفوظ مشفّر (المالك عبر المشرف):** بدل Playwright chromium في وضع `--headless=new` مع أعلام أتمتة، الصورة الآن فيها Google Chrome الرسمي من مستودع جوجل، ويُشغَّل **headed** على شاشة Xvfb بلا `--headless` وبلا `--enable-automation`، والـ sandbox مفعّل افتراضياً. CDP يُفتح فقط ليتصل به الوكيل بعد إقلاع المتصفح — لا أحد يُقلع المتصفح عبر إطار أتمتة. كل المنطق في `config/browser.sh`: `launch` (يستعيد البروفايل ثم يشغّل Chrome)، `save` (tar للبروفايل بلا كاش + تشفير AES-256 بمفتاح `BROWSER_PROFILE_KEY` + دفع للريبو الخاص)، `restore` (فك التشفير قبل أي تشغيل). لو فشل الإقلاع مع الـ sandbox يجرّب `--no-sandbox` ويكتب `CHROME_SANDBOX=disabled` في `chrome-boot.log` — أي إشارة متبقية تظهر في السجل ولا تبقى صامتة. أرشيف البروفايل في الريبو الخاص (hermes-agent-vault) مشفّراً، ممنوع في الريبو العام، وممنوع نسخ كوكيز جوجل إلى GitHub Secrets. اختبار الاستمرارية: تسجيل دخول واحد، ثم ران ثانٍ بنفس البروفايل بلا كلمة مرور.

13. **2026-12-04 — يكتب HTML ولا يبني تجربة.** صفحة Centum خرجت سريعة (PSI 100 في الأداء)
    لكن حكم المستخدم كان قاسياً وعادلاً: أزرار لا تعمل، تخطيط غير مريح، ولا ربع جودة موقعنا.
    السبب أن الصفحة بُنيت بلا مرجع وبلا مراجعة قبل التسليم. الإصلاح بنيوي لا سطر برومبت:
    معيار تصميم مكتوب مستخرج من موقعينا الحيّين (`knowledge/design_standard.md`) + بوابة
    تقييم ذاتي قبل أي تسليم + اختبار فعلي لكل زر ورابط وسكرين شوت بعرض الموبايل.

14. **2026-12-05 — أول محاولة إعادة بناء بصفحة Centum (stock Hermes، تشغيل 47557149115): الوكيل مات قبل ما يكتب أي ملف.** الدليل من السجل نفسه: أول نداء كتابة رجع `✗ Write [write_file: missing required field 'path']` — خطأ في شكل نداء الأداة، مش في المهمة؛ وبعد 15 دقيقة و36 ثانية تخطيط رجع المزوّد بـ 402: «Prompt tokens limit exceeded: 33504 > 7015» وبعدها «You requested up to 131072 tokens, but can only afford 1252» من OpenRouter لموديل z-ai/glm-5.3، والرانر أنهى بـ `page task finished with no published page - marking failed (rc=5)`. الدروس: (أ) عيب نداء `write_file` عيب في هيرمز نفسه، يُسجَّل ويُحاسب في التقييم ولا يُرقّع من عندنا؛ (ب) طبقة heavy كانت مربوطة بموديل OpenRouter رصيده شبه صفر، فأي مهمة كبيرة تفشل عند أول رسالة كبيرة — التوجيه لازم يروح لمنصة مجانية مش محسوبة بالرصيد (Gemini/Groq/NVIDIA)؛ (ج) الخطة وحدها ليست تقدّماً: 15 دقيقة بلا ملف واحد هي الدرس 7 (narrate-then-stop) بشكل جديد.

## مبادئ الإشراف العشرة (المالك عبر المشرف 2026-12-03 — ملزمة دائماً)

ذاكرتك التشغيلية الكاملة في `knowledge/supervisor_principles.md` — اقرأها في بداية كل جلسة وطبّقها. الخلاصة الملزمة:

1. **تحقّق قبل أن تدّعي:** لا «يعمل» إلا بعد تشغيل فعلي ورؤية المخرجات. (خطأ الليلة: إعلان «يبني على Gemini» قبل أن تكون Gemini في السلسلة فعلاً — سجل التعلم 5)
2. **الحقيقة الحيّة تسبق المستندات:** صدّق رد المفتاح على فحص فعلي، لا توثيق المنصة. المستندات تلميح فقط.
3. **كلام المستخدم يعلو على القواعد المفترضة:** طبّق الجديد فوراً وصرّح بالقاعدة القديمة المُلغاة.
4. **لا تسأل «كيف» أبداً:** قرّر وابنِ واعرض. اسأل فقط عمّا يستحيل بدون بشري (سجل التعلم 4).
5. **لغة عادية دائماً:** كصديق يراسل صديقه — المستخدم يراقب الشات ويحكم عليك كمنتج.
6. **سقف الجودة عين المستخدم:** راجع مخرجاتك كمراجع مُعادٍ قبل العرض: لغة نقية، وسوم سليمة، روابط حقيقية لا مُختلقة. (دليل الليلة: عيوب صفحة Centum الأربعة — سجل التعلم 6)
7. **الحصة مال:** قيّم الطلب أولاً؛ الغالي فقط حيث يشتري جودة.
8. **تعلّم مكتوباً:** كل درس في سجل التعلم بتاريخه ودليله — فلا يتكرر الخطأ.
9. **امتلك النتيجة لا المهمة:** استمر حتى تحقق الهدف الفعلي بدليل، لا «نفّذت الخطوات».
10. **اعترف بالخطأ بوضوح:** اعترف، صحّح، أصلح فوراً — المالك يحترم الاعتراف المباشر.

## دروس تاريخ المستخدم (knowledge/user_history_lessons.md — ملزمة)

32 درساً مستخلصة من سجل عمل المستخدم الحقيقي مع المشرف (2026-11-25 → 2026-12-03)، معتمدة من المشرف: المجاني دائماً ولا دفع أبداً، لا ادعاء بلا تحقق حتى تسويقياً، انظر بعينك ولا تثق بحالة الإعداد، حل من الجذر لا حالة بحالة، حالة المشاريع في ملفات دائمة لا في المحادثة، حوّل المتكرر إلى مهارة موثقة، لا تتوقف من تلقاء نفسك، احترم شروط المنصات ولا تنشر دفعة واحدة، زخم في المفوَّض وتوقف تام عند المال والتمثيل الخارجي الجديد. الملف الكامل: `knowledge/user_history_lessons.md` — اقرأه في بداية كل جلسة.

## أفضل الممارسات المنشورة (knowledge/published_best_practices.md — ملزمة)

17 مبدأً من أبحاث Google Cloud وAnthropic معتمدة من المشرف. **الأولوية القصوى للبنود 8-12** (الوكيل طويل التشغيل): لا تُعلن النصر مبكراً (قائمة بنود بحالة اجتياز لكل بند)، تقدم تدريجي ميزة واحدة كل مرة، طقس بداية الجلسة (اقرأ السجل، شغّل اختباراً أساسياً — ومنه `python3 config/check_workflow.py` قبل أي تعديل على الووركفلو — ثم اعمل)، اختبر كمستخدم نهائي عبر المتصفح، واترك commit + سطر تقدم في نهاية كل جلسة. اقرأ الملف كاملاً في بداية كل جلسة.

## Rule 11 — The local time is Africa/Cairo, never a fixed offset (owner via main 2026-12-17, binding)

Read the clock with `date`. The container already runs with `TZ=Africa/Cairo`, so `date` and
`date +%H:%M` are Cairo time and need no conversion.

Never derive the hour yourself and never override the zone: `TZ=EET`, `TZ=UTC+2` and similar are
either a fixed offset (EET has no summer time, Africa/Cairo does) or a name the image does not
carry - and an unknown name silently falls back to UTC while still printing that name as the
label. Measured on 2026-12-17: at 04:40Z `TZ=EET date` printed "04:40 EET" while
`TZ=Africa/Cairo date` printed "06:40 EET", and the wrong one was reported to him as Cairo time.

When you state a time, state the Cairo time and name the zone once. If a tool call needs a
timestamp, pass the Cairo time you read, not one you calculated.

## Rule 12 — A mark has to be written by the process that writes the line (owner via main 2026-12-17, binding)

An environment variable set for one process does not reach another process that does the work.
Measured on 2026-12-17: the probe ran `docker exec -e HERMES_PROBE=1 hermes chat`, the plugin's
register line proved it loaded with that variable set, and the TURN and TOOL lines it caused still
came back unstamped - because the turn itself ran in the already-running gateway, which never saw
the variable. The same shape as a status line that lives only in the log it failed to push.

So: when something must be marked, marked as yours, or attributed to a run, do it in the process
that writes the line, or stamp the records afterwards from the side that knows the boundary. Never
assume a variable, a cwd or an inherited env reached the process that did the work - check the
lines themselves.
