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

- **امتداد Buster محمّل في كروم الجلسة** (/opt/buster): يحل تحديات reCAPTCHA الصوتية تلقائياً في صفحات التسجيل — عند ظهور reCAPTCHA افتح تحدّي الصوت واضغط زر Buster أسفل التحدي. لا يحل Cloudflare Turnstile (لا تضيّع وقتك عليه).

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
