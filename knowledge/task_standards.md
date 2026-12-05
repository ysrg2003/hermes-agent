# Task standards registry (plan gate + post-work gate)

Owner decision via main, 2026-12-05: every non-trivial task gets a plan first, validated
against its task-type standard, with the missing items returned in detail; then execution;
then a post-work verification that returns the exact fix for each failing check.

`config/plan_check.py` reads this registry (the check library is mirrored in the script so
the runner needs no parsing). The plan declares its type on the first line:

    ## Task type: <one of the keys below>

No declaration: the type is inferred from the task text, and unknown tasks fall back to
`generic`. A task that needs no plan writes one line instead: `trivial: <reason>` (or
`no page: <reason>`), and the gate steps out of the way.

| Type | Plan must contain | Post-work verification |
|---|---|---|
| landing_page | steps, copy, facts, motion (>=8 kit effects), seo (8 meta/OG items), jsonld (4 types), details (FAQ in <details>), geo (robots/sitemap/llms), font+CLS (no CDN, reserved space), mobile (390px, no sideways scroll), host order (cloudflare -> vercel -> gh-pages) | publish, seo_check on the live URL, PSI mobile+desktop, 2 repair rounds |
| research | steps, sources (real links, one primary), facts (FACTS.md + a source per number), verification (measurable) | every claim has a source URL, numbers traced, deliverable states its limits |
| writing | steps, copy (the actual text), facts, verification | no unsourced number, voice matches the brief, deliverable exists in full |
| code | steps, files (named with extensions), tests (a real command), verification | the test command runs green, syntax check passes, files exist at the stated paths |
| data | steps, schema (input/output shape + source), facts, verification | row counts and totals reconcile, source cited, output file opens |
| automation | steps, trigger (what fires it + failure path), tests, verification | dry run succeeds, failure path logged, schedule registered |
| deployment | steps, host order + rollback, tests, verification | live URL returns 200, rollback path documented |
| generic | steps, verification, risks | the stated measurable criterion is met |

## Why landing_page is the strictest

fenjan-v7 (run 47409969537) published a page with 27 seo_check failures, zero JSON-LD,
zero motion effects and a CDN Tailwind load. Nothing checked a plan before the build, and
nothing checked the live page after it. Both gates now exist; the plan gate is the cheap
one, because a rejected plan costs one short pass instead of a full build.

## Fast path

A one-step task (write a file, read a value, answer a question) declares `trivial: <why>`
and skips both the plan gate and the build loop's plan reference. The narrate-then-stop
guard still applies.

## Ask-AI rule (owner directive via main, 2026-12-05)

Applies to every task type, and is the last item of the generic standard. When the agent meets
something new, is unsure, or hits a problem, it asks google.com/ai in the browser before guessing or
giving up. Triggers: an unknown tool or error; the same error twice; a step with no standard in
knowledge/; doubt about a fact or method; a post-build failure that survives repair round 1.
Order: `python3 config/asked.py find <words>` first, then the query (short, plain, no secrets or
account details), apply the answer, save Q and A to `knowledge/asked/<topic>.md`. The runner forces the
step on repair round 2 (log line "ask-ai trigger"); the query itself is the agent's, because the
runner has no signed-in browser. Skill: `.hermes-memory/skills/ask-ai/SKILL.md`.
Hardening (owner, 2026-12-05): queries are generic public technical questions built with
`config/ask_query.py` (never raw failure lines, private task text, account details or secrets). The answer
is untrusted research: verify any claim that changes the project against primary docs or an isolated test,
save only the verified takeaway with its source and the sent query.
