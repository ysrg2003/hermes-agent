# Live-verified working models (77)

## Canonical escalation ladder (owner 55270380)
One authoritative order; task classes enter at their rung and every
rung walks upward, across keys then providers, to the Free-LLM net.

Entry points by task class:
- user Q&A / everyday chat -> `fast-model` (fast chain first)
- cheap side tasks (classify/approve/title/monitor) -> `light-model`
- vision tasks -> `vision-model` (vision-capable rungs only)
- coding / complex reasoning -> `heavy-model` (heavy RESERVED)

Ladder: light chain -> fast chain -> heavy chain -> Free-LLM net.
Each alias walks its own tier first, then links into the rest of
the ladder (fast-model: fast->light->heavy; heavy-model: heavy->fast->light).

- **light-1**: `cohere/command-r7b-12-2024` (COHERE_KEY_4)
- **light-2**: `nvidia/nvidia/nemotron-3-nano-omni-30b-a3b-reasoning` (NVIDIA_KEY_3) [vision]
- **light-3**: `nvidia/nvidia/nemotron-3-nano-omni-30b-a3b-reasoning` (NVIDIA_KEY_2) [vision]
- **light-4**: `cloudflare-ai/@cf/mistralai/mistral-small-3.1-24b-instruct` (CLOUDFLARE_KEY_2)
- **light-5**: `cloudflare-ai/@cf/mistralai/mistral-small-3.1-24b-instruct` (CLOUDFLARE_AI_KEY_3)
- **light-6**: `cloudflare-ai/@cf/mistralai/mistral-small-3.1-24b-instruct` (CLOUDFLARE_AI_KEY_4)
- **light-7**: `groq/allam-2-7b` (GROQ_KEY_1)
- **light-8**: `groq/allam-2-7b` (GROQ_API_KEY)
- **light-9**: `gemini/gemini-3.5-flash-lite` (GEMINI_API_KEY) [vision]
- **light-10**: `gemini/gemini-3.5-flash-lite` (GEMINI_KEY_9) [vision]
- **light-11**: `gemini/gemini-3.5-flash-lite` (GEMINI_KEY_8) [vision]
- **light-12**: `gemini/gemini-3.5-flash-lite` (GEMINI_KEY_1) [vision]
- **light-13**: `gemini/gemini-3.5-flash-lite` (GEMINI_KEY_3) [vision]
- **light-14**: `gemini/gemini-3.5-flash-lite` (GEMINI_KEY_2) [vision]
- **light-15**: `gemini/gemini-3.5-flash-lite` (GEMINI_KEY_5) [vision]
- **light-16**: `gemini/gemini-3.5-flash-lite` (GEMINI_KEY_4) [vision]
- **light-17**: `gemini/gemini-3.5-flash-lite` (GEMINI_KEY_7) [vision]
- **light-18**: `gemini/gemini-3.5-flash-lite` (GEMINI_KEY_6) [vision]
- **light-19**: `gemini/gemini-3.5-flash-lite` (GEMINI_KEY_18) [vision]
- **light-20**: `gemini/gemini-3.5-flash-lite` (GEMINI_KEY_10) [vision]
- **light-21**: `gemini/gemini-3.5-flash-lite` (GEMINI_KEY_11) [vision]
- **light-22**: `gemini/gemini-3.5-flash-lite` (GEMINI_KEY_12) [vision]
- **light-23**: `gemini/gemini-3.5-flash-lite` (GEMINI_KEY_13) [vision]
- **light-24**: `gemini/gemini-3.5-flash-lite` (GEMINI_KEY_14) [vision]
- **light-25**: `gemini/gemini-3.5-flash-lite` (GEMINI_KEY_15) [vision]
- **light-26**: `gemini/gemini-3.5-flash-lite` (GEMINI_KEY_16) [vision]
- **light-27**: `gemini/gemini-3.5-flash-lite` (GEMINI_KEY_17) [vision]
- **fast-1**: `cohere/c4ai-aya-expanse-32b` (COHERE_KEY_4)
- **fast-2**: `nvidia/nvidia/nemotron-3.5-lightning-30b-a3b` (NVIDIA_KEY_3)
- **fast-3**: `nvidia/nvidia/nemotron-3.5-lightning-30b-a3b` (NVIDIA_KEY_2)
- **fast-4**: `cloudflare-ai/@cf/qwen/qwen3.8-27b` (CLOUDFLARE_KEY_2)
- **fast-5**: `cloudflare-ai/@cf/qwen/qwen3.8-27b` (CLOUDFLARE_AI_KEY_3)
- **fast-6**: `cloudflare-ai/@cf/qwen/qwen3.8-27b` (CLOUDFLARE_AI_KEY_4)
- **fast-7**: `groq/qwen/qwen3.8-27b` (GROQ_KEY_1)
- **fast-8**: `groq/qwen/qwen3.8-27b` (GROQ_API_KEY)
- **fast-9**: `gemini/gemini-3-flash-preview` (GEMINI_API_KEY) [vision]
- **heavy-1**: `cohere/command-a-03-2025` (COHERE_KEY_4)
- **heavy-2**: `nvidia/nvidia/nemotron-3-ultra-550b-a55b` (NVIDIA_KEY_3)
- **heavy-3**: `nvidia/nvidia/nemotron-3-ultra-550b-a55b` (NVIDIA_KEY_2)
- **heavy-4**: `cloudflare-ai/@cf/openai/gpt-oss-120b` (CLOUDFLARE_KEY_2)
- **heavy-5**: `cloudflare-ai/@cf/openai/gpt-oss-120b` (CLOUDFLARE_AI_KEY_3)
- **heavy-6**: `cloudflare-ai/@cf/openai/gpt-oss-120b` (CLOUDFLARE_AI_KEY_4)

Task map lives in config.yaml (auxiliary + router_model). Owner rules:
heavy tier RESERVED for programming/complex work (55268409); everyday
Q&A never consumes it (55266362); vision tasks only to vision-capable
rungs (55260905). All divisions link into this one ladder (55270380).