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

## Differences kept on purpose (37 keys at audit time) and why

Matched to desktop after the 2026-12-04 audit: `tools.tool_search` (auto, no explicit defer list), `delegation.max_concurrent_children` (10), `checkpoints.enabled` (on, desktop default off).

| Key(s) | Why we differ |
|---|---|
| model, providers, fallback_providers | The free LiteLLM router is the only model source. Aliases fast/heavy/light/vision/build. |
| toolsets | Explicit list (desktop: hermes-cli composite) so every toolset incl. memory, skills, session_search, cronjob is on by name. |
| agent.tool_use_enforcement, agent.intent_ack_continuation | Desktop "auto" keys on real model names (gpt/qwen/...). Our aliases match none, so auto would never enforce. |
| browser.cdp_url | The container starts its own Chromium on 9222. |
| auxiliary.* (19 entries) | Side tasks run on light/fast/heavy aliases so they do not burn the heavy-chain free quota. Desktop "auto" = main model. |
| tts.edge, stt.local | Egyptian Arabic voice, whisper "small" for Arabic. |
| memory.nudge_interval | 1 in one-shot project runs (one user turn only; desktop default 10 would never fire). Chat run keeps 10. |
| delegation.model, gateway_mode, independent_completions | Children use the build chain; Telegram stays live and children report as they finish. |
| approvals.mode | INTENTIONAL: off by the owner's explicit 2026-12-03 decision (full autonomy, no taps). Desktop is "smart". Confirmed again 2026-12-04: keep off. |
| cron.allow_agent_scheduling | Hermes must schedule its own follow-ups (desktop default false). |
| onboarding.* | Never re-offer first-contact menus after container restarts. |
| mcp_servers, gateway.platforms | Our MCPs and the Telegram gateway. Not in desktop defaults. |

## Streaming and tool calls (measured 2026-12-04, probe matrix, 5 trials each, real system prompt + tools)

| Alias | non-stream tool/text/empty | stream tool/text/empty |
|---|---|---|
| fast-model | 5/0/0 and 5/0/0 (two runs) | 5/0/0 and 5/0/0 |
| heavy-model | 2/0/3 and 5/0/0 | 2/0/3 and 5/0/0 |

Streaming is not the cause: stream and non-stream give the same result per run. Heavy is flaky (empty replies on some runs), independent of streaming. Fast always returns a tool call at router level, so the text-only exits seen in the agent come from the agent's own full prompt, not the router path.

## tools.tool_search A/B (measured 2026-12-04 23:37-23:53 EET, fast tier, 3 runs per arm)

Task, identical in all 6 runs: `اعمل ملف اسمه hello.txt فيه سطر ترحيب قصير.`

| slug | tools.tool_search | passes | pass-1 tool calls | final tool calls | rc | hello.txt |
|---|---|---|---|---|---|---|
| tsoff-1 | false | 1 | 2 | 2 | 0 | written |
| tsoff-2 | false | 3 | 0 | 2 | 0 | written |
| tsoff-3 | false | 1 | 2 | 2 | 0 | written |
| tsauto-1 | auto | 1 | 2 | 2 | 0 | written |
| tsauto-2 | auto | 2 | 0 | 2 | 0 | written |
| tsauto-3 | auto | 2 | 0 | 2 | 0 | written |

Pass-1 tool call: false 2/3, auto 1/3. Pooled 3/6 = 50%, the same rate measured before the switch, so tool_search does not explain narrate-then-stop. Kept at `auto` (desktop default). Side result: the 3-pass Arabic nudge loop rescued 3 of 3 runs that opened with a bare narration, and 6 of 6 runs delivered the file.

## Quality gate (2026-12-05, config/project_run.sh)

fenjan-v7 (run 47409969537) published a page that measured 16 pass / 0 warn / 27 fail on seo_check: no meta description, no canonical, no og/twitter tags, no `<main>`, zero JSON-LD, no FAQ, no FACTS.md, 0 of 12 motion effects. The agent wrote one HTML file and ran no check of its own. Standards are not guaranteed by the prompt, so the runner now enforces them: after publishing, run seo_check against the live URL, send Hermes one Arabic repair pass naming the failing items, republish and recheck, max 2 rounds. Excluded from the bar: repo-root files (robots.txt, sitemap.xml, llms.txt) and the browser-probe checks that need chromium the runner may not have. Both still appear in the log.
