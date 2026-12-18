# Live-verified working models (6)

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

- **light-1**: `gemini/gemini-3.5-flash-lite` (GEMINI_API_KEY) [vision]
- **light-2**: `groq/openai/gpt-oss-20b` (GROQ_KEY_1)
- **fast-1**: `groq/qwen/qwen3.8-27b` (GROQ_KEY_1)
- **heavy-1**: `nvidia/nvidia/nemotron-3-ultra-550b-a55b` (NVIDIA_KEY_3)
- **heavy-2**: `cloudflare-ai/@cf/openai/gpt-oss-120b` (CLOUDFLARE_KEY_2)

Task map lives in config.yaml (auxiliary + router_model). Owner rules:
heavy tier RESERVED for programming/complex work (55268409); everyday
Q&A never consumes it (55266362); vision tasks only to vision-capable
rungs (55260905). All divisions link into this one ladder (55270380).