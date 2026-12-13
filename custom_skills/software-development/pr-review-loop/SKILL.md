---
name: pr-review-loop
description: "Work a pull request's review rounds to zero: harvest every finding, verify it against the code, fix the real blockers, reply in-thread and resolve. Use when a PR has reviewer comments or bot findings, when asked to babysit/watch/answer a PR, or after pushing a branch that a reviewer bot will re-check."
version: 1.0.0
author: Hermes Agent (adapted from amElnagdy/review-skills, MIT)
license: MIT
platforms: [linux, macos, windows]
metadata:
  hermes:
    tags: [pull-request, code-review, review-threads, github, gh, babysit, verification]
    category: software-development
    related_skills: [github, requesting-code-review, delegation-brief, test-driven-development]
---

# PR review loop

Carry a pull request from "reviewers commented" to "nothing left unanswered", without the owner
sitting on the page refreshing. A reviewer bot is a diff-anchored sampler: every push mints a new
round, a fix in one place lights up commentary nearby, and unanswered threads bury the real defect
under nitpicks. The job is to read every finding, decide what is actually true, fix what blocks, and
close every loop in writing.

This skill covers the **inbound** direction: other people's and bots' findings on a PR. Reviewing your
own diff before a commit is `requesting-code-review`; the `gh` mechanics are in `github`.

## Three rules that carry the whole loop

1. **Verify before you believe.** A bot's severity badge is a guess made without running anything.
   Treat every finding, P1 included, as a claim to check against the code. Bots are often right,
   which is why the loop is worth running, and confidently wrong often enough that shipping their
   suggestions unexamined introduces bugs.
2. **Every thread gets an answer.** Fixed, rejected, or deferred is only closed once you have said so
   in that thread and resolved it. Silence reads as "ignored", and it is how a real bug gets lost.
3. **Publish before you answer.** A "fixed" reply is only true once the remote branch carries the fix.
   Never post a confirmed reply, or resolve its thread, while the fix exists only in your working
   tree. Rejections need no push and can close at once.

## 1. Harvest the round

Findings arrive on two surfaces. A round that reads only one silently misses half of them, and that
is the most common way this loop goes wrong:

- **Inline review threads** carry the anchored findings. Each has a `thread_id` (to resolve) and a
  `reply_to` (to reply inside it).
- **Top-level review bodies** carry summaries and numbered lists. They have no thread to resolve;
  answer them with one PR comment per round.

Paths below are relative to this skill's directory.

```bash
python3 scripts/harvest.py <number> > /tmp/pr-<number>-round-<k>.json
# explicit repo / GitHub Enterprise (pass the REST base; the script rewrites it for GraphQL,
# because GHE serves GraphQL at /api/graphql and /api/v3/graphql is a 404 on every install):
python3 scripts/harvest.py 123 --repo owner/name --api-base https://ghe.example/api/v3
jq '{head, pr_author, unresolved, threads: (.threads|length), reviews: (.reviews|length)}' /tmp/pr-<n>-round-<k>.json
```

The script reads `GH_TOKEN` (or `GITHUB_TOKEN`) from the environment. **No `gh` CLI is needed** — it
speaks the REST and GraphQL APIs directly with the Python standard library, which is why it works in
this image as-is. Do not `apt-get install gh` for this skill.

Never trust a filtered count without its unfiltered twin. Print the raw totals first
(`jq '{threads: (.threads|length), reviews: (.reviews|length)}'`), then filter. A filter that
eliminates 100% of the items is presumed broken until you have checked the field names against the
actual payload (`jq '.threads[0] | keys'`). `jq` selects on a misspelled field fail silently empty,
and a "clean round" built on one is how a P1 gets merged under.

Never describe an object you did not fetch. If a query for a specific id comes back empty, that is a
stop signal: say "I can't see it" and fetch it another way. Do not narrate its presumed content.

## 2. Decide what counts as a reviewer finding

- `author_bot: true` is a bot. Reliable on GitHub (the API types the author), so no whitelist.
- `author_is_pr_author: true` with no bot flag is not a reviewer: that is the PR author talking. If
  the PR author is you, your own replies land here; skip them. Surface any other human comment to the
  owner instead of fixing it autonomously.
- If **every** review and thread in the harvest has `author_is_pr_author: true` (no bot, no other
  human), the round had no independent reviewer. Say that in the report in those words - "no
  non-author reviewer; the only review is the PR author's own" - and never let the round read as
  "reviewed and clean". This happened on 2026-12-13: Copilot was out of quota and the only review on
  the PR was posted from the same account that opened it.
- Any other human reviewer is always surfaced, never auto-fixed.

`outdated: true` means the line moved under the thread. The finding may already be fixed; check it
against current code before spending the round on it. A `comment_count` bump on a thread you already
handled means a bot followed up inside it.

**Coverage: only trust a field that names a sha.** Each review carries `commit_id`; compare it with
`head`. A review posted after your push but against an older sha did not review your push. If the
reviewer you expect has not posted against the current head, say "coverage unknown" rather than
calling the PR clean.

Bots post 5 to 10 minutes after a push, longer on a big diff. Do not poll tightly: do other work, then
harvest. A round is in once every reviewer you expect has either posted against the current head or
been marked unavailable after its own wait budget (10 minutes past its usual window). An unavailable
reviewer never blocks acting on the ones that did post — disclose the gap.

## 3. Classify by real impact, not by badge

**Blocking** (would ship a defect or stop the merge): a real bug or broken edge case in the changed
code; security, authorization, data-integrity or data-loss exposure; a violation of the change's own
stated contract or acceptance criteria; a migration or schema hazard; a failing or newly flaky check.

**Non-blocking** (real, ships nothing broken): naming, structure, docs, test nitpicks, micro
performance, "consider extracting", style.

When a finding is genuinely ambiguous, hold it as blocking until you have read enough code to demote
it. The asymmetry is deliberate: an over-cautious fix costs minutes, a missed P1 costs a production
bug.

## 4. Fix the blockers, then push once

- Reproduce first where you can. A probe that fails before the fix and passes after is what separates
  a real fix from a plausible edit. This matters most on findings you initially disagreed with.
- **One push per round, not one per finding.** Every push mints a new round; per-finding pushes
  multiply the rounds you sit through.
- Run the repo's own gate before pushing (`python3 config/check_workflow.py` before touching a
  workflow file, plus the project's tests/build). A fix that breaks the suite costs a whole round.
- Stage only the files you touched for this work item. Never `git add -A` or `git add .` from the repo
  root (AGENTS.md Rule 8: the runtime home must never reach the public repo).
- Workflow files are never pushed straight to `main` (learning log 10): branch, let GitHub parse it,
  confirm there is no "Invalid workflow file" run on the branch, then merge.
- When you disagree, prove it. Rejecting a finding is legitimate and common, but the reply must carry
  the evidence: the code path, the guard that already handles it, or the test that pins the behavior.
  "This is fine" is not a rejection.

## 5. Reply, then resolve

Answer inside the thread the finding came from. A fresh top-level comment leaves the original thread
open and forces the reader to correlate by hand.

```bash
# reply inside the thread (reply_to from the harvest). Body from a file: never pass
# prose through argv, and the token stays out of the command line.
python3 scripts/harvest.py <number> --reply <reply_to> --body-file /tmp/reply.md
# resolve the thread (thread_id from the harvest)
python3 scripts/harvest.py <number> --resolve <thread_id>
```

Order per finding: confirmed → reply naming the fix commit, then resolve. Rejected → reply with the
evidence, then resolve (no push needed). Deferred → file the issue, reply with its link, then resolve.

Attribution. Open every reply by naming the model writing it and the person it writes for, so no
reader has to guess whether a human weighed in:

```
I am <model-slug> writing on behalf of <owner>.

Confirmed and fixed in `a1b2c3d`. You were right that <the trigger> was never checked
against <the invariant>, so <the wrong result>. Reproduced with a failing test first
(`<test name>`), then fixed <what changed>.
```

Keep replies matter-of-fact: the verdict, then the evidence, briefly. No flattery, no severity
inflation, no em dashes. Write them in the language the thread is in.

Resolve only what is actually closed: fixed and pushed, rejected with evidence, or deferred with an
issue filed. Never resolve a thread whose question you have not answered. Resolution claims the loop
is closed, and a false claim is worse than an open thread.

## 6. Non-blockers: one batched ask per round

Do not interrupt per finding and do not silently decide. Once per round, after the blockers are
handled, bring the non-blocking findings to the owner as one list with a recommendation each (fix now
/ open an issue / reject) and let them choose. Then close each thread the same way as any finding.
Anything deferred gets a real issue with a link back to the thread, the file, and why it was deferred,
never just a title.

## 7. Second opinion on a contested finding

When a finding is real-looking but you cannot settle it from the code, do not guess and do not just
post it. Delegate one read-only pass to a reviewer child (`delegate_task`, brief per
`delegation-brief`) with the finding, both positions, and the instruction to **refute only with
code evidence**: a quoted line that contradicts the claim, a type/constant/invariant that makes it
impossible, a guard already in this diff, or no observable effect. A refutation without evidence is a
downgrade, not a refutation. Then decide yourself, and if you keep the finding against a refutation,
post it as contested with both sides' reasoning so the reader sees the argument.

## 8. Budgets, merge gate, and when to stop

One invocation gets the initial harvest plus at most **two consolidated repair pushes** and two
re-review cycles unless the owner asks to continue. Rounds should shrink; if round three is as large
as round one, the fix addressed a symptom, so say so instead of grinding.

At the budget boundary, stop and hand off: the exact remaining findings, unresolved threads, last
reviewed sha, and any reviewer that stayed unavailable. Never describe an unreviewed head as clean.

Before proposing a merge, re-harvest and re-read the PR's newest comments: a comment posted after your
last check is exactly the one that gets merged over. A finding is a new round, not a merge, and
silence past the usual window is something to report, not approval.

**Merging:** your own bot-authored PR on a project repo may be merged once the gate is clean (your
AGENTS.md flow: branch, validate, merge). A PR with a human reviewer, or on a repo you do not own,
goes to the owner with rounds run, blockers fixed with their shas, findings rejected and why, issues
filed, unresolved threads left, and CI state.

Stop and speak up instead of grinding when: a finding is right but demands work beyond the PR's scope;
two reviewers contradict each other and the code cannot settle it; the same finding recurs after one
retry; a human commented; CI fails for infrastructure reasons; the budget is spent; or the owner says
stop.

## Reporting

One short status message per round in the owner's language: what the round contained, what you fixed
with shas, what you rejected and why, what is left open. Never say "sent", "pushed" or "resolved"
without the tool receipt (the API response, the remote sha). Failed push or failed resolve = the loop
is still open; say so.

## Source and licence

Adapted from `amElnagdy/review-skills` (`skills/babysit-pr`, MIT, Copyright (c) 2026 Ahmed Mohammed).
The judgment, the two-surface harvest and the reply/resolve discipline come from that skill; the
harvester here is rewritten for this image (stdlib Python, token from the environment, no `gh`, no
GitLab/Azure, no debate-review dependency). See `NOTICE.md`.
