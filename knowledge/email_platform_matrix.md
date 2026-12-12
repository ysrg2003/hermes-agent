# مصفوفة توافق البريد × المنصة (المالك 53410885 — مرجع إلزامي قبل أي تسجيل)

لكل منصة من الـ 84: أي طريقة بريد نجحت، وأيها فشل ولماذا. **لا تحاول أبداً تركيبة (بريد × منصة) مسجلة فاشلة هنا** — وفّر المحاولة وبدّل بريداً أو اعلن المنصة غير قابلة للتسجيل. المصفوفة تتغذى من: (1) نتائج الرنّات، (2) المسح الشامل الجاري (كل دفعة تُحدّثها فور ورودها)، (3) أي رفض جديد لحظة حدوثه — **دوّن النتيجة فوراً ولا تفقدها بين الرنّات (قاعدة الاستمرارية)**.

طرق البريد: `gmail` (بريد المستخدم/الـ onboarding)، `addy` (hermes@hermesagent01.anonaddy.com)، `agentmail` (hermesysrg@agentmail.to).
القيم: `works` / `fail:<سبب>` / `untested` / `n/a` (لا تتطلب بريداً) / `walled:consent` (التسجيل يشترط موافقة إلزامية على مشاركة بيانات الاستخدام أو دراسات بحثية — ممنوع الموافقة نيابة عن المالك؛ الاختياري يُرفض دائماً، والإلزامي يعني تخطّي المنصة). / `walled:credit` (لا رصيد مجاني صالح / غير مجانية / تشترط بطاقة أو دفع كريديت — منصة محظورة، لا تُحاول التسجيل فيها أبداً).

منصات شغالة خارج قائمة الـ 84 (موثقة في signup_playbook وverified_models): Mistral (gmail works)، SambaNova (gmail works) — غير موجودتين في كتالوج nejib1/Free-LLM لكنهما ضمن جرد Hermes.

| Platform | gmail | addy | agentmail | ملاحظات |
| --- | --- | --- | --- | --- |
| AI/ML API (aimlapi) | walled:credit | walled:credit | walled:credit | التسجيل + كود إيميل 6 أرقام + مفتاح يعمل على /v1/models (1,528 موديل)، لكن كل completion يرجّع 403 نفاد رصيد — لا طبقة مجانية (2026-12-12) |
| Hugging Face Inference API (huggingface) | walled:credit | walled:credit | walled:credit | خارج كتالوج الـ 84، أضافه المالك هدفاً؛ المسح: الـ Inference API يشترط كريديت مدفوع (2026-12-03) |

| Agnes AI (agnes-ai) | untested | untested | untested |  |
| AI Horde (OpenAI-compatible front) (ai-horde) | untested | untested | untested |  |
| AIHubMix (free models) (aihubmix) | untested | untested | untested |  |
| Aion Labs (aion-labs) | untested | untested | untested |  |
| AMD Radeon Cloud (Token Factory) (amd-radeon-cloud-china) | untested | untested | untested |  |
| AMD Token Lab (amd-token-lab) | untested | untested | untested |  |
| AxForge (axforge) | untested | untested | untested |  |
| Baichuan AI (baichuan) | untested | untested | untested |  |
| Baseten (baseten) | works (مفتاح team كامل، GET /models=200 + chat=200 موثّقان من الرنر 2026-12-03 14:34) | untested | untested |  |
| BazaarLink (bazaarlink) | untested | untested | untested |  |
| BentoML (bentoml) | n/a | n/a | n/a | أداة محلية — خارج المسح السحابي |
| Bytez (bytez) | untested | untested | untested |  |
| Cerebras (cerebras) | untested | untested | untested |  |
| Cerebrium (cerebrium) | untested | untested | untested |  |
| CheapLLM (cheapllm) | untested | untested | untested |  |
| Cloudflare Workers AI (cloudflare-workers-ai) | works | untested | untested | حسابان: الأول (1ab604f5) الحصة اليومية تنفد وتتجدد؛ الثاني (f175cd2e، توكن main-agent-workers-ai) موثّق active عبر tokens/verify في 2026-12-03 13:57 ومخزّن كـ CLOUDFLARE_AI_KEY_4 |
| Cohere (cohere) | works | untested | fail:نطاق مصنف مؤقت | run 4 |
| Dahl Inference (dahl-inference) | works | works | works | لا يتطلب بريداً أصلاً: 100M توكن مجاني، بلا بطاقة؛ chat=200 بعد token allocation (المسح 2026-12-03). 429 تحت الضغط = طابور لا حظر |
| Fireworks AI (fireworks-ai) | untested | untested | untested |  |
| FreeInference (freeinference) | untested | untested | untested |  |
| Friendli AI (friendli-ai) | walled:credit | walled:credit | walled:credit | المفتاح يوثّق (GET /models=200) لكن chat=403 «no remaining credits» — Tier 0 بلا رصيد صالح (قياس 2026-12-03 14:03) |
| Gonka Broker (gonka-broker) | untested | untested | untested |  |
| Google AI Studio (google-ai-studio) | works | fail:رفض إنشاء حساب Google من نطاق addy.io | untested | هويات Google عبر Gmail حقيقي فقط |
| Google Vertex AI express mode (Gemini Enterprise Agent Platform) (vertex-ai-express) | untested | untested | untested |  |
| GPT4All (gpt4all) | n/a | n/a | n/a | أداة محلية — خارج المسح السحابي |
| Groq (groq-cloud) | works (run4: signup ok, key not extracted) | fail:signup_blocked (IP-level, جرّب egress آخر) | untested | الرفض على addy شبكي لا نطاقي |
| Hanzo AI (hanzo) | untested | untested | untested |  |
| Hetzner Inference API (hetzner-inference) | untested | untested | untested |  |
| HPC-AI Model APIs (hpc-ai) | untested | untested | untested |  |
| Hyperbolic (hyperbolic) | untested | untested | untested |  |
| IBM watsonx.ai (Lite plan) (ibm-watsonx) | untested | untested | untested |  |
| iFlytek Spark Lite (iflytek-spark) | untested | untested | untested |  |
| Inception Labs (inception-labs) | untested | untested | untested |  |
| Inferbase (inferbase) | untested | untested | untested |  |
| Jan.ai (jan-ai) | n/a | n/a | n/a | أداة محلية — خارج المسح السحابي |
| Jina AI (Embeddings / Reader API) (jina-ai) | untested | untested | untested |  |
| Kilo AI Gateway (kilo-gateway) | untested | untested | untested |  |
| Kiosapi.id (kiosapi) | untested | untested | untested |  |
| KoboldCpp (koboldcpp) | n/a | n/a | n/a | أداة محلية — خارج المسح السحابي |
| llama.cpp (llama-cpp) | n/a | n/a | n/a | أداة محلية — خارج المسح السحابي |
| llamafile (llamafile) | n/a | n/a | n/a | أداة محلية — خارج المسح السحابي |
| LLM.kiwi (llm-kiwi) | untested | untested | untested |  |
| LLMTR (llmtr) | untested | untested | untested |  |
| LM Studio (lm-studio) | n/a | n/a | n/a | أداة محلية — خارج المسح السحابي |
| MegaNova AI (meganova) | untested | untested | untested |  |
| Mixlayer (mixlayer) | untested | untested | untested |  |
| Moark (Gitee AI) (moark) | untested | untested | untested |  |
| Modal (modal) | untested | untested | untested |  |
| ModelScope (modelscope) | untested | untested | untested |  |
| NLP Cloud (nlp-cloud) | untested | untested | untested |  |
| Nous Portal (nous-portal) | untested | untested | untested |  |
| Novita AI (novita-ai) | walled:credit | walled:credit | walled:credit | كريديت تجريبي غير صالح للاستخدام (المسح 2026-12-03) |
| NVIDIA NIM (nvidia-nim) | works | fail:"Not accepting emails from that domain" | untested |  |
| Ollama (ollama) | n/a | n/a | n/a | أداة محلية — خارج المسح السحابي |
| OpenRouter (openrouter) | works | untested | untested | شاشة bot قد ترفض |
| OpenTyphoon (Typhoon API) (opentyphoon) | walled:consent | walled:consent | walled:consent | تسجيل بالإيميل و200 RPM بدون سقف يومي، لكن الـAPI المجاني يجمع بيانات الاستخدام لتحسين النماذج — رفضها المالك 2026-12-12 |
| OrcaRouter (orcarouter) | untested | untested | untested |  |
| OVH AI Endpoints (ovh-ai) | untested | untested | untested |  |
| Plugsky (plugsky) | untested | untested | untested |  |
| Pollinations.ai (pollinations-ai) | untested | untested | untested |  |
| Qwen (Alibaba) (qwen-alibaba) | untested | untested | untested |  |
| Regolo.ai (regolo-ai) | untested | untested | untested |  |
| Replicate (replicate) | untested | untested | untested |  |
| Requesty (requesty) | untested | untested | untested |  |
| Routeway (routeway) | untested | untested | untested |  |
| Runcrate (free inference) (runcrate) | untested | untested | untested |  |
| Sail Research (sail-research) | untested | untested | untested |  |
| Sarvam AI (sarvam-ai) | untested | untested | untested |  |
| Scaleway Generative APIs (scaleway) | untested | untested | untested |  |
| SEA-LION API (sea-lion) | untested | untested | untested |  |
| SenseNova (SenseTime) (sensenova) | untested | untested | untested |  |
| SiliconFlow (siliconflow) | untested | untested | untested |  |
| SimpleLLM (simplellm) | untested | untested | untested |  |
| Tencent Cloud TokenHub (tencent-tokenhub) | untested | untested | untested |  |
| Text Generation WebUI (text-generation-webui) | n/a | n/a | n/a | أداة محلية — خارج المسح السحابي |
| Token Harbor (tokenharbor) | walled:consent | walled:consent | walled:consent | تسجيل + رابط إيميل + مفتاح يعمل على /v1/models، لكن مسارات المجاني مقفولة افتراضيًا وتفعيلها موافقة إلزامية على قراءة المحادثات وتدريب المزوّدين عليها — رفضها المالك 2026-12-12 |
| Token Harbor (token-harbor) | untested | untested | untested |  |
| Upstage (upstage) | untested | untested | untested |  |
| Vercel AI Gateway (vercel-ai-gateway) | untested | untested | untested |  |
| VLM Run Gateway (vlm-run) | works (G1، GET /v1/models=200، رصيد مجاني 2 دولار بلا بطاقة — المسح 2026-12-03) | untested | untested |  |
| Volcengine Ark (ByteDance Doubao) (volcengine-ark) | untested | untested | untested |  |
| Voyage AI (embeddings & rerankers) (voyage-ai) | works (G1، مفتاح موثّق بنداء embeddings حي 200 — المسح 2026-12-03) | untested | untested | trial_credits في الكتالوج لكن الطبقة المجانية تعمل بلا بطاقة |
| Z.AI (GLM) (z-ai) | untested | untested | untested |  |
| Zhipu BigModel (China) (zhipu-bigmodel) | untested | untested | untested |  |
| Zro (MoonMath) (zro) | untested | untested | untested |  |
