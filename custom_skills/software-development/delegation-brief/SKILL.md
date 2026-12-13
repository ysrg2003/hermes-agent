---
name: delegation-brief
description: "Write the brief for a delegated child (architect, coder, reviewer, or any delegate_task): goal, boundaries, real gate commands, and a report contract. Use before every delegate_task call, when a delegated run came back wrong or out of scope, and when sending a rework round to the same child."
version: 1.0.0
author: Hermes Agent (adapted from amElnagdy/delegate-skills, MIT)
license: MIT
platforms: [linux, macos, windows]
metadata:
  hermes:
    tags: [delegation, subagent, delegate_task, brief, prompting, worktree, review]
    category: software-development
    related_skills: [hermes-agent, requesting-code-review, pr-review-loop, test-driven-development]
---

# Delegation brief

A brief is the whole task as the child will see it. The child starts in a fresh process with the
delegation message, its own worktree, and whatever it can read there. It does not have your chat, your
reasoning, or the conversation that produced the task. If a constraint is not in the brief and not
discoverable in the repo, it does not exist for the child.

The most common failure of delegation is a brief that assumes context the child does not have, or that
omits the boundary, so a bounded task comes back as a wide refactor.

## When NOT to use this

- The task is small enough to do inline. Delegation overhead is not worth it.
- The work is a decision, not an execution: decide it yourself and delegate the build.
- The brief would have to explain the whole project. That means the child needs a project map first
  (`config/brain_query.py`, or the NotebookLM layer per AGENTS.md), not a longer brief.

## The four blocks that carry most tasks

```xml
<task>
One or two sentences: the concrete job and where it lives. Then the specifics: current state, what to
change, and explicitly what to leave untouched. The "leave untouched" list is what keeps the child out
of unrelated refactors.
</task>

<verification_loop>
Run these before finishing and fix what they surface, do not just report it. This repo has no
Makefile, no package.json and no test runner to discover: these are the gates that exist here.
  python3 config/check_workflow.py                 # must print "OK to push."
  python3 -m py_compile <every .py file you touched>
  <whatever AGENTS.md names for the area you touched, quoted exactly>
Confirm the working tree shows only the intended changes afterwards.
</verification_loop>

<action_safety>
Stay inside the files named above. No unrelated refactors, renames or cleanup unless correctness
requires it. Do not commit, do not push, do not touch main: the parent reviews and lands. Work only
inside the directory you were started in. Do not create a worktree, a branch or a second checkout:
the parent's runtime owns isolation, and edits made outside the directory you were given are edits
the parent will not review.
</action_safety>

<structured_output_contract>
End with a report in this exact shape:
  1. What changed and why
  2. Files touched
  3. Gate outcomes (paste the test/lint counts)
  4. Anything you deviated on, left open, or want a decision on
</structured_output_contract>
```

Add a block only when the task needs it. Do not ship empty ceremony.

- **Debugging / open-ended fix** → add `<completeness_contract>` (resolve it fully, do not stop at the
  first plausible fix) and `<missing_context_gating>` (do not guess missing repo facts: find them or
  state what is unknown).
- **Review / diagnosis** → add `<grounding_rules>` (every claim backed by a file:line or a command
  output; label inferences) and forbid edits outright.
- **Research / recommendation** → add `<research_mode>` (separate observed facts, inferences, open
  questions).

## What the brief must name for this bot

- **The working directory, checked and not assumed.** Isolation belongs to the parent's runtime, so
  read the setting before you write the brief:

      hermes config get delegation.worktree_isolation

  - **On:** the child starts inside its own worktree and its branch already exists. Do not hardcode a
    path or a branch, and do not tell the child to create one.
  - **Off:** the child would edit the live checkout, so the parent creates the worktree itself
    (`git worktree add /tmp/wt-<task> -b hermes/<task>`) and names that path in the brief. A child
    left in the live checkout is one bad diff away from taking the bot down; the 2026-12-13 run did
    exactly that because nobody checked the setting.

  Either way the brief requires the child to prove where it worked:

      pwd ; git rev-parse --show-toplevel ; git status --short

  and the parent compares that path with what it asked for before reading the diff. A child that
  reports edits in a directory the parent did not name has not done the task, whatever the diff says.
- **The project map.** The child's reference is `AGENTS.md` (the engineering constitution, in
  Arabic) and `config/brain_query.py <project dir>`, which answers "what touches this file" without
  re-reading everything. There is no DECISIONS.md in this repo, so do not cite one. Name the path
  you checked; do not let the child guess it.
- **The real gates.** Copy the commands that exist here: `python3 config/check_workflow.py`,
  `python3 -m py_compile` on the files touched, and whatever AGENTS.md names for that area. There is
  no Makefile and no package.json in this repo, so a brief that says "run the tests" or quotes a
  `make test` hands the child a command that does not exist, and it will guess or skip.
- **The house rules that bind it.** The load-bearing ones go in the brief even though the child can
  read AGENTS.md: no `git add -A`, nothing from `.hermes-memory/` committed, no credentials anywhere
  but the vault registry, no workflow edits pushed to `main`.

## Baseline gates

Run the gates on the base commit before you dispatch and put the result in the brief. A brief that
says "the gate must pass" while main is already red hands the child an impossible task, and a green
report is worth nothing to a reviewer who cannot tell a regression from a pre-existing failure.

    python3 config/check_workflow.py ; echo "exit=$?"

The baseline moves, so measure it every time. On 2026-12-13 it moved twice inside one working
session: 20,139 chars (red, pre-existing) before the router extraction, 18,669 after it, and 19,623
after the session relay gained the queued-task payload - all three with exit 0 once the extraction
landed. A brief that quoted the stale 18,669 would have made a correct 19,623 look like a regression,
which is exactly what happened that day. Quote the numbers you measured on the base sha you are
dispatching from, and label which failures were already there.

## One task per brief

One brief, one child run, one review, one landing. "Review this, fix what you find, update the docs,
and suggest a roadmap" produces a muddled run. Split it: each brief can then assume the previous one
landed.

## Premises freeze at dispatch

The child starts from the brief's facts and there is no steering channel mid-run. Audit the fact
block before sending: paths, branch, ownership, the constraint anything else rests on. If a premise
turns out wrong while the run is live, stop the run, re-dispatch a corrected brief, and reconcile any
partial edits (keep or revert them) before re-dispatching. Do not discount the output afterwards.

## Rework: send a delta, not the whole brief again

When the result is close but wrong, dispatch to the same child with the delta only: what is wrong,
what the corrected expectation is, what to leave alone. Keep the original `<action_safety>` and
`<verification_loop>` in the delta. Restating the whole task invites a rewrite of work that was fine.

## Review the report, do not absorb it

The child's report is a claim. Re-run the gates yourself, read the diff, check `git status` for
untouched-file drift, and only then land it. Two limits on the mandate you gave it: **surface, do not
absorb** (report the child's design decisions and defensible-but-unasked turns rather than silently
keeping them) and **stop for scope changes** (if correct completion needs going beyond the brief, the
child stops and reports what it would have to touch and why. A child has no clarify tool, so it
cannot ask you anything mid-run: write "stop and report", never "ask and I decide", or the run
either stalls waiting for an answer that cannot come or expands its own scope).

## Source and licence

Adapted from `amElnagdy/delegate-skills` (`skills/*-delegate/references/writing-the-brief.md`,
`review-and-land.md`, MIT, Copyright (c) 2026 Ahmed Mohammed), rewritten for `delegate_task` and this
repo's worktree, notebook and commit rules. See `NOTICE.md`.
