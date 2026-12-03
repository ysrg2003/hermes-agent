# Platform signup playbook (canonical URLs, verified Dec 3 2026)

Use your own agentmail inbox for every registration. After each signup
submit, poll your inbox with the agentmail tools: verification links and
OTP codes arrive there. A registration only counts when the platform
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
