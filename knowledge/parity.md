# Parity: desktop Hermes vs our CI Hermes

Measured by `config/parity_probe.py` inside the real image (hermes v0.23.6) on every project run.
It loads Hermes's own DEFAULT_CONFIG (712 keys) and diffs it against our effective config.yaml.
Result on 2026-12-04: 712 keys, 37 differ. The other 675 are the desktop defaults.
Status: ON = same as desktop, DIFF = different on purpose, FIXED = was a gap, fixed.

| Feature | Desktop | Ours | Status | Evidence / fix |
|---|---|---|---|---|
| Skills + auto-creation | skill_manage tool; system prompt asks to save non-trivial workflows; background review; curator | skills toolset on, background_review aux on, curator ENABLED | ON | brain-proof-a created a skill in a project run. A `skills.creation_nudge_interval` key does not exist in v0.23.6 (removed). |
| Skill persistence | ~/.hermes/skills kept between sessions | chat run saves .hermes-memory/skills; project runs now export new skills to main (brain export, EXIT trap) | FIXED | commit 79959b6 |
| Memory (MEMORY.md/USER.md) | enabled, nudge every 10 user turns | memory status: injection, profile, tool all enabled; nudge 10 (chat), 1 (one-shot project runs) | ON / DIFF | probe `hermes memory status` |
| Session search | session_search tool | on, deferred behind tool_search | DIFF | config toolsets + tools.tool_search.defer |
| Context compression | enabled, threshold 0.5, protect_last_n 20 | same defaults, aux model fast-model | ON | PROBE KEY compression.* |
| Tool-use enforcement | auto by model name (gpt/qwen/...) | forced true (router aliases defeat auto) | FIXED | agent.tool_use_enforcement |
| Intent-ack continuation | auto (codex only) | true | FIXED | agent.intent_ack_continuation |
| Subagents / delegation | up to 10 children | 5 children, background mode, build-model | DIFF | free-tier rate limits |
| Scheduled tasks (cron) | cronjob tool | cronjob toolset on, agent scheduling allowed, jobs in git | ON | hermes cron list |
| Browser / web / vision | CDP or cloud browser, web tools, vision | CDP chromium 9222, web, vision-model | ON | hermes tools list |
| MCP | any server | filesystem, agentmail, github enabled | ON | hermes mcp list |
| Plugins | plugin system | config/plugins.txt, listed by probe | ON | hermes plugins list |
| Hooks | shell hooks in config | none configured (same as desktop default) | ON | hermes hooks list |
| Personality / SOUL.md | SOUL.md + /personality | .hermes-memory/SOUL.md | ON | repo |
| Checkpoints / rollback | default off (--checkpoints) | enabled true | FIXED | config.yaml |
| Approvals | smart | off (owner decision) | DIFF | owner decision Dec 3 |
| Streaming / reasoning display | defaults | defaults | ON | PROBE KEY display.* |
| Provider fallback | fallback_providers | heavy -> fast chain via router | DIFF | config.yaml |
| Credential pools | per-provider key rotation | per-key model lists, LiteLLM router rotates keys | DIFF | build_router.py |
| Gateway / chat | many platforms | Telegram | DIFF | by design |
| Background tasks | process_manage | deferred behind tool_search | DIFF | tools.tool_search.defer |
| Profiles | named profiles | single default profile | OFF | not needed |
| Install sync warning | none | "install out of sync (ffmpeg/pnpm)", ffmpeg is in Dockerfile.base | DIFF (cosmetic) | probe output |

Re-run: every project run prints `parity |` lines in its log. Update this file when a PROBE DIFF line appears that is not listed above.
