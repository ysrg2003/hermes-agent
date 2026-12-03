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
