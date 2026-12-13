---
name: router-delegate
description: "Run a delegated coding task end to end on the free router: write a self-contained four-block brief, dispatch it to a child with frozen premises, review the real diff yourself, re-run the gates yourself, allow two repair rounds, then land it from the parent. Use when work should be delegated to a child agent, when a task needs a worktree and a gate, or when a paid CLI agent wrapper would otherwise be imported."
version: 1.0.0
author: Hermes Agent
license: MIT
platforms: [linux, macos, windows]
metadata:
  hermes:
    tags: [delegation, subagent, code-review, gates, free-router, worktree]
    category: software-development
    related_skills: [delegation-brief, pr-review-loop, requesting-code-review, test-driven-development]
---

# Router delegate

The paid agent wrappers do one thing: hand a brief to a model, let it write code, review the
diff, commit. Every piece of that exists here already. `delegate_task` gives a child with worktree
isolation, the free router gives the model, the guard watches what leaves the box. What is missing
without this skill is the discipline, and the discipline is the whole product.

One child, one brief, one branch, a gate the parent runs itself, at most two repairs, and the
parent lands it. Never 22 tools wrapping 22 CLIs. Never a child that merges.

## Why the parent keeps the gate

A child reports what it believes it did. That report is a claim, not proof: models under-report
failed commands, quote the test they meant to run, and describe diffs they did not write. The
parent therefore reads the actual diff and re-runs the actual gate. This is not distrust of a
particular child, it is the same rule as reviewing a stranger's PR: verify before you believe.

## 0. Load delegation-brief with this skill

This skill is half of a pair. `delegation-brief` owns the brief itself: the four blocks, the
leave-untouched list, the gates, the report contract, the rework delta and the baseline rule. This
skill owns the loop around it: freeze, dispatch, review the diff, re-run the gate, two repairs, the
parent lands. Both repeat the same four blocks, so a run that loads one and skips the other ends up
with half the discipline and no sign that half is missing. Where they overlap,
`delegation-brief` is the authority.

Read `custom_skills/software-development/delegation-brief/SKILL.md` before writing the first brief
of a run (inside the live session the same file is
`.hermes-memory/skills/software-development/delegation-brief/SKILL.md`). If neither path can be
read, say so and do not dispatch: a brief written without it is the failure this pair exists to
prevent.

## 1. The four-block brief

Every dispatch carries exactly four blocks. A brief missing one of them is not ready to send, and
sending it anyway is how a child invents scope.

1. **Task and leave-untouched list.** What to build, where it lives, and the files or directories
   the child must not touch. Be specific about paths. "Do not touch config/, .github/, or the live
   session" is a real instruction; "be careful" is not.
2. **Verification loop, with the project's own commands.** Read the gate out of the repo before you
   write the brief: its test workflow, Makefile, package scripts, or the suite that already exists
   for that area. Quote the exact commands. Never invent a gate and never accept "tests pass" as a
   gate description.
3. **Action safety.** What the child may do (edit files in its worktree, run read-only commands) and
   what it may not (commit, push, merge, open a PR, install anything, touch secrets, message the
   owner, run destructive commands). State it plainly, because a child will otherwise do the helpful
   thing and push.
4. **Report contract.** Exactly what the report must contain: files changed with their paths, the
   commands run with their exit codes, what was verified and what was not, and anything the child
   could not do. A report that omits exit codes is not a report.

The brief is self-contained: the child does not see this conversation. Any fact it needs, it gets
in the brief.

## 2. Freeze the premises at dispatch

State the facts the child may rely on: the branch, the base commit, the file layout, the commands
that exist. If the parent's premises change mid-flight, the child is working from a stale world, so
stop and re-dispatch rather than patch a brief mid-run.

## 3. Dispatch

- One child per brief. Two children on the same files produce two diffs and no decision.
- The child works in its own branch or worktree. Isolation is what makes a bad attempt cheap.
- Record the dispatch: brief, base sha, time, and the **baseline gate output** you measured on that
  base sha (`python3 config/check_workflow.py ; echo exit=$?`). That record is what makes the review
  possible, the rework delta meaningful, and a red gate in the child's report distinguishable from a
  regression the child caused. The baseline moves: on 2026-12-13 it went 20,139 -> 18,669 -> 19,623
  chars inside a single working session.

## 4. Review the diff, then re-run the gate

In this order, every time:

1. `git diff <base>..<child-branch>` and read it. Not the summary, the diff. Check that the files
   match the leave-untouched list, that nothing unrelated was reformatted, and that the change does
   what the brief asked.
2. Re-run the gate yourself, in the parent's own shell, on the child's branch. Compare exit codes
   with the report. A mismatch means the report is wrong, and the mismatch itself is the finding.
3. Only then decide: land, repair, or stop.

## 5. Rework is a delta brief

A repair round sends a delta, not the original brief again: what is wrong, the evidence (the failing
command and its output, the diff line), and what must be true when it is done. Re-sending the whole
brief invites a rewrite and loses the parts that were already right.

**Two repair rounds maximum.** After the second, stop and report to the owner with what is done, what
is still failing, and the exact next step. A third round on the same failure means the brief was
wrong or the task does not fit the model, and grinding costs more than saying so.

## 6. Landing

The parent commits, pushes, opens the PR, and merges, using the flow in the project's own AGENTS.md
or its equivalent. The child never commits, pushes, or merges: a child with push rights is a child
that can land an unreviewed diff at 3am. If the parent cannot land it (no credential, no permission),
the work stays a branch and the owner hears why.

## 7. When the router cannot carry it

The free router is many providers with quotas, and some tasks are simply too large for what is
answering. Say so and stop when:

- every provider is cooling or exhausted, and the retry budget is spent
- the child returns a diff that does not address the brief after one correction
- the task needs context larger than the model can hold, and the brief cannot shrink it
- the gate needs a credential or a service that is not available

Say which of those happened. Do not silently degrade: a smaller model quietly producing a plausible
half-fix is the failure mode this section exists to prevent. Hand the task back with the evidence
rather than lowering the bar.

## 8. What this skill is not

It is not a wrapper around another CLI agent, and it does not import one. It encodes the loop, not a
vendor. If a future tool does the same thing better, the loop still applies: brief, freeze, dispatch,
review the diff, run the gate, two repairs, parent lands.
