# Hermes Agent — وكيلك الشخصي على تيليجرام (مجاني 100%)

وكيل ذكاء اصطناعي شخصي يعمل 24/7 عبر تيليجرام، مبني على [Hermes Agent](https://github.com/NousResearch/hermes-agent) من Nous Research، ويعمل بالكامل على الموارد المجانية: GitHub Actions (مستودع عام = دقائق غير محدودة) + Cloudflare Workers (مجاني) + نماذج مجانية (Gemini / Groq / OpenRouter / Cerebras).

## البنية

```
أنت (تيليجرام)
   │
   ▼
Cloudflare Worker (worker/hermes-bridge.js)   ← يمسك الـ webhook أثناء نوم الخادم
   │  repository_dispatch (wake_hermes)
   ▼
GitHub Actions (.github/workflows/hermes.yml)
   ├── Free-LLM Router   (منفذ 4001) — الملاذ الأخير: أي نموذج مجاني شغال الآن
   ├── LiteLLM Waterfall (منفذ 4000) — Capability-First: heavy-model / fast-model
   └── Docker: nousresearch/hermes-agent
         ├── الذاكرة الدائمة: .hermes-memory/ (تُحفظ في Git كل 15 دقيقة)
         ├── AGENTS.md: خط إنتاج متعدد الوكلاء (5 مراحل)
         └── outbox/: الملفات تُرسل تلقائياً إلى تيليجرام
```

- الجلسة تعيش حتى 6 ساعات (حد Actions)، وإذا بقيت مهام قيد التنفيذ يجدد الخادم نفسه تلقائياً عبر `repository_dispatch` — استمرارية 24/7.
- عند الإغلاق يُعاد تفعيل الـ webhook للـ Worker ليستقبل رسائلك القادمة ويوقظ الخادم.
- مهمة صباحية يومية 08:00 بتوقيت القاهرة (`knowledge/daily_tasks.md`).

## الإعداد لأول مرة

### 1) بوت تيليجرام (BotFather)
1. افتح [@BotFather](https://t.me/BotFather) في تيليجرام وأرسل `/newbot`.
2. اختر اسماً ومعرّفاً ينتهي بـ `bot`.
3. احفظ التوكن الذي يعطيك إياه.
4. لمعرفة معرّفك الرقمي (chat id): أرسل أي رسالة لـ [@userinfobot](https://t.me/userinfobot).

### 2) أسرار GitHub (Settings → Secrets and variables → Actions)
| السر | الوصف |
|---|---|
| `TELEGRAM_TOKEN` | توكن البوت من BotFather |
| `MY_CHAT_ID` | معرّفك الرقمي في تيليجرام |
| `MY_GITHUB_PAT` | PAT بصلاحية `repo` + `workflow` (لتجديد الجلسة تلقائياً) |
| `GROQ_KEY_1` | مفتاح Groq — <https://console.groq.com/keys> |
| `GEMINI_KEY_1` | مفتاح Gemini — <https://aistudio.google.com/apikey> |
| `OPENROUTER_KEY_1` | مفتاح OpenRouter — <https://openrouter.ai/keys> |
| `CEREBRAS_KEY_1` | (اختياري) <https://cloud.cerebras.ai> |
| `WORKER_URL` | رابط الـ Worker بعد نشره |
| `AGENTMAIL_API_KEY` | (اختياري) بريد الوكيل المستقل |
| `NOTEBOOKLM_CLIENT_ID/SECRET/REFRESH_TOKEN/PROJECT_ID` | (مطلوب) جسر Gemini Notebook API الرسمي (`config/notebooklm.py`) |

يمكن إضافة مفاتيح إضافية بنفس النمط: `GROQ_KEY_2`، `GEMINI_KEY_2`... وسيلتقطها الموجه تلقائياً.

### 3) نشر Cloudflare Worker
```bash
cd worker
npx wrangler login
npx wrangler deploy
npx wrangler secret put TELEGRAM_TOKEN
npx wrangler secret put GITHUB_PAT
npx wrangler secret put ALLOWED_CHAT_ID
npx wrangler secret put GITHUB_REPO      # ysrg2003/hermes-agent
npx wrangler secret put WORKER_URL       # https://hermes-bridge.<sub>.workers.dev
```
ثم فعّل الـ webhook لأول مرة:
```
https://api.telegram.org/bot<TELEGRAM_TOKEN>/setWebhook?url=<WORKER_URL>
```

## الاستخدام
- أرسل أي رسالة للبوت: الـ Worker يوقظ الخادم ويرد عليك خلال ~دقيقة.
- `/stop` يغلق الجلسة ويحفظ الذاكرة.
- المهمة الصباحية تصلك 08:00 يومياً.

## الملفات
| الملف | الدور |
|---|---|
| `AGENTS.md` | الدستور الهندسي: خط إنتاج 5 مراحل + كاسر الحلقات |
| `config/config.yaml` | إعداد Hermes (النموذج، الأدوات، الصوت، MCP) |
| `config/system_prompt.md` | شخصية الوكيل وبروتوكولاته (SOUL.md) |
| `config/build_router.py` | موجه الشلال: يفحص كل مفتاح ونموذج حياً ويبني سلاسل heavy/fast |
| `config/archive_db.py` | أرشفة الجلسات الأقدم من 60 يوماً في Markdown بدل حذفها |
| `config/sanitize.py` | تنقية أي مفاتيح تسربت لملفات الذاكرة قبل كل commit |
| `worker/hermes-bridge.js` | جسر الإيقاظ + المراقب الذاتي |
