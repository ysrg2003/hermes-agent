# Platform signup playbook (canonical URLs, verified Dec 3 2026)

THESE RULES ARE YOURS, HERMES (owner 53335972): every rule in this file -
blocked combos, identity choices, key minting, bootstrap sequence - is
your own operating playbook. Apply them yourself, autonomously, in every
run; they are not instructions for the human operators.

Blocked-platform rule (owner, standing): any platform with NO usable
free credit - not free, trial exhausted, or requiring a card/credit
payment - is a BLOCKED platform (matrix value walled:credit). Never
attempt registration there; record it in
knowledge/email_platform_matrix.md and move on. Seeded from the sweep:
Novita AI (trial credits not usable), Hugging Face Inference API
(requires credit).

Consent rule (owner, standing): NEVER consent to optional usage-data
sharing or research-study participation on the owner's behalf. If a
signup flow offers it as optional, DECLINE it. If it is mandatory to
create the account, do not sign up: mark the platform walled:consent in
your report and in knowledge/email_platform_matrix.md, and move on.

Identities available (full reference: knowledge/identities.md):
- hermes@hermesagent01.anonaddy.com — standalone identity, forwards into
  the agent mailbox, replies work (verified). Prefer this when a platform
  expects a real-person mailbox.
- hermesysrg@agentmail.to — programmatic inbox via the agentmail tools.

After each signup submit, poll the inbox with the agentmail tools:
verification links and OTP codes arrive there. A registration only counts when the platform
confirms it (email received or key verified by a live API call).

- Groq: https://console.groq.com — sign up with email, then API Keys.
- Google AI Studio: https://aistudio.google.com — requires a Google account;
  if you hold no Google credentials, that is the exact blocker to report.
- Cohere: https://dashboard.cohere.com — sign up, then API keys.
- OpenRouter: https://openrouter.ai — sign up, then Keys.
- Cloudflare Workers AI: https://dash.cloudflare.com — sign up, Workers AI,
  then create an API token.
- NVIDIA NIM: https://build.nvidia.com — sign up, generate an API key.

Retry ladder per platform: browser tools (chromium CDP is running; if
detached, /browser connect) -> patchright python script -> plain requests
-> web search for the current flow. Document every attempt in your report.

## Known walls (measured Dec 3 2026 on a datacenter browser; your mileage may differ from GitHub Actions)
- Groq refused signup with `signup_blocked` even on a real email domain: a
  network/IP-level refusal, not an email problem. If you hit it, changing
  the email will not help; try a different egress (the Actions runner IP)
  before declaring blocked.
- OpenRouter shows a bot screen ("Verifying your request" -> "Unable to
  complete action") and explicitly rejects temporary email domains.
  agentmail.to is a real domain; if the bot screen still refuses, document
  it and move on after the full retry ladder.
- Google AI Studio needs a Google account, and creating one needs phone
  verification: a genuine human-only wall. Report it as the exact blocker,
  do not burn time.
- Cloudflare: account creation works; the API-token/key gates sit behind an
  in-page "Complete the security check" that may never clear. Registered
  without key is a valid final status there, with the gate named.
- NVIDIA: hCaptcha clears by itself in ~40 s; the 6-digit code arrives in
  your agentmail inbox within ~2 min. Full signup takes ~8 min. This one is
  very doable: do it properly.
- Cohere: confirmation links can fail twice (truncation, "link is not in
  our system"); the NEWEST email's link is the one that works. Trial key
  afterwards. Very doable.

## Refinements from reference run 2 (Dec 3 2026, 11:12 EET)
- Cloudflare token that WORKS: go to the account API-tokens page directly
  (https://dash.cloudflare.com/profile/api-tokens), choose "Start from
  scratch" / custom token with the "Workers AI Read" permission. The
  Workers AI TEMPLATE wizard hangs on submit; do not use it.
- Google AI Studio: key issuance needs an existing Google account already
  signed into the browser; with that, no phone step and no email code is
  asked. If you hold no Google session, that is the exact blocker.
- OpenRouter: signup links are Clerk device-bound. The verification email
  link only works in the SAME browser session that submitted the signup
  (else __clerk_status=client_mismatch). Submit signup and click the email
  link in one continuous session that survives the bot screen; never switch
  sessions mid-flow.
- Groq: `signup_blocked` is network/IP-level. Try different egress if you
  have one; otherwise document it as the blocker.



## Gemini key expansion capability (owner 53335972, corrected by live test 2026-12-03)

When YOU (Hermes) mint Gemini keys, expand quota by project where the
account allows it: ONE key per GCP project (each project carries its own
separate quota), every key with NO expiry.

Tested limits (do not relearn these the hard way):
- NEW project creation can be walled: Cloud console may demand 2-step
  verification (the account holder's phone) before allowing project
  creation. If so, work only with the account's EXISTING projects.
- Existing projects are not all equal: some return 403 "free tier not
  available for this project, set up billing" on generateContent.
- RULE: verify EVERY project's key with a real generateContent call
  before recording it as working. A minted key is not a working key.

## Key minting rules (owner 53333312)

- Every API key minted on any platform MUST be created with NO expiry
  date. If a platform defaults to an expiry, override it to none/max.
  A key that expires silently kills the router later.

## Identity rules per platform (owner 53303878)

- **Gemini / Google AI Studio - identity order (soft rule, owner 53315208):**
  try other identities first (addy.io included); Gmail is the known-good
  fallback. Only mark a combo blocked after a REAL refusal (record it in
  the blocked-domain table below). Hermes's own Gemini keys normally come
  via the onboarding Gmail sign-in (knowledge/bootstrap_sequence.md).

## Known-blocked email-domain combos (owner 53301533) → generalized into the matrix (owner 53410885)

The table below is SEED DATA. The living reference is
**knowledge/email_platform_matrix.md**: a full per-email-method
compatibility matrix over all 84 platforms (gmail / addy / agentmail ×
platform = works / fail:reason / untested). Check the MATRIX before every
registration, update it the moment any attempt succeeds or fails, and
NEVER retry a combo recorded as failed there. The running 84-platform
sweep feeds it batch by batch.

Platforms that reject a given email domain are wasted attempts. NEVER try
a listed combo; skip instantly and either use a different email identity
(knowledge/identities.md) or mark the platform unregistrable in your
status report.

| Platform | Blocked domain | Seen | Note |
| --- | --- | --- | --- |
| NVIDIA NIM (build.nvidia.com) | anonaddy.com (addy.io aliases) | 2026-12-03 | "Not accepting emails from that domain" |
| Cohere (dashboard.cohere.com) | agentmail.to | 2026-12-03 | Signup refused: domain classified as temporary email (seen in Hermes run 4) |
| Google account creation (accounts.google.com) | anonaddy.com (addy.io aliases) | 2026-12-03 | Email + verification code accepted, final submit fails: "Sorry, we could not create your Google Account". Google identities only via real Gmail accounts (owner 53315208 context) |

Add a row the moment any platform rejects an email domain. Check this
table BEFORE choosing which identity to register with.

## حيلة مؤكدة: جلب المفاتيح المحجوبة بـ CORS من نفس الأصل (same-origin fetch)
عندما يمنع CORS قراءة رد API من صفحة أخرى (أو يمنع fetch المباشر من console لأصل مختلف): نفّذ `fetch` من تبويب مفتوح **على نفس أصل** المنصة (مثلاً صفحة المنصة نفسها بعد تسجيل الدخول)، فالطلب يحمل كوكيز/جلسة نفس الأصل ويتجاوز حاجز CORS. استخدمه للتحقق الحي من مفاتيح لا يمكن فحصها من خارج المتصفح. سُجِّلت بعد نجاحها في مسح 2026-12-03 (دفعة Z.AI/Baseten/Friendli).

## Site-specific: Inferbase (inferbase.com) - measured 2026-12-03
1. Its gateway 403s credentialed browser fetches with "CSRF token missing" even from a logged-in session; server-side (curl) verification with the API key works fine. Verify Inferbase keys via curl, not in-browser fetch.
2. PRIVACY RULE (standing): the Inferbase key-creation dialog defaults to storing request content for 90 days. Set "Store request content" to Off on EVERY key you create. Generalize: whenever any platform's key/settings dialog offers request logging or data retention, disable it by default.

## Site-specific: CheapLLM - measured 2026-12-03
Working OpenAI-compatible base is https://cheapllm.shop/v1 (HTTP 200 on /models). api.cheapllm.ai exists but 401s our keys - do not use it. Source: free-llm providers data + live curl test.

## Site-specific: LLM.kiwi - measured 2026-12-03
The dashboard blocks cross-origin browser calls (same-origin fetch trick needed for in-browser checks, see above). But the API itself verifies fine server-side: curl https://api.llm.kiwi/v1/models with the Bearer key returns 200. Rule: for LLM.kiwi, verify keys with curl; use the same-origin browser trick only for dashboard data.

## Rule (owner-confirmed 2026-12-03): signups go through browser_exec, never raw requests
Never attempt platform signups with raw HTTP (requests/curl POSTs to guessed endpoints). Real signup flows need JS, cookies, CSRF tokens and email verification - raw requests produce unrepairable garbage and false results (measured: run 9's execute_code signup script was sanitized to nothing). All signups: drive the real site with browser_exec on the CDP browser (127.0.0.1:9222), read the playbook's known-walls table first, and receive verification codes via agentmail tools.
