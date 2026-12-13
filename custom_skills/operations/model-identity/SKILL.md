---
name: model-identity
description: Answer "which model are you on", "did you fall back", "which key served that", or "how much have I used today" from the router's own record. Use for any question about the model, the provider, the key, or the day's usage - and never answer those from configuration.
---

# Report what served, not what is configured

The configured default is not the answer. The router picks a model for every request and may
walk a fallback chain to get there. Answering with the configured model tells the person
something untrue about the reply they just read.

## Where the truth is
- `/opt/data/runtime/last_served.json` - the response that actually came back:
  `model`, `provider`, `key` (the env var NAME, e.g. `GEMINI_KEY_3`), `group` (the router rung),
  `configured_head`, `fallback_from`, `ts`, `prompt_tokens`, `completion_tokens`.
- `/opt/data/runtime/usage-YYYY-MM-DD.jsonl` - one line per attempt today, successes and
  failures.
- `python3 config/usage_report.py` - today's usage per model and per key, formatted, with the
  last served model at the top. Add a date argument for another day.

## How to answer
1. Read `last_served.json` first. Name the model in `model` and the provider in `provider`.
2. If `fallback_from` is set, say so in the same breath: the model that served, and that the
   configured one did not. In Arabic: "أنا الآن على X عبر Y، بعد أن فشل Z" - naming the served
   model first, the failed configured one second.
3. If the file is missing, or its `ts` is older than the current session, say you cannot tell
   which model served and stop. Never present the configured default as the model in use.
4. A key is named by its env var (`GROQ_KEY_1`), never by its value. Never print a key value.
5. For usage, run the report. Where a limit is recorded it says "used N of M"; where the
   provider publishes nothing it says "limit not published". Never state a remaining quota you
   did not compute from a recorded limit, and never estimate one.

## What not to say
- "I run on <configured model>" when the router may have served something else.
- Any remaining-quota number for a provider with no published limit (Gemini publishes none).
- A usage figure as if it were complete: the ledger counts what the router saw, so it can
  undercount and never overcount.
