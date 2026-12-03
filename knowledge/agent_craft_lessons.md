# Agent craft lessons (distilled from published open-source agent prompts, Dec 3 2026)

Distilled in our own words from the public system prompts of Cline, OpenHands,
Aider, SWE-agent, smolagents and AutoGPT. These are behavioral rules for how a
capable agent works, not platform facts. Apply them alongside the Definition of
Done and the signup playbook.

## 1. Tool-use discipline
- Batch independent work: before acting, identify every independent read,
  search or command the next step needs and fire them together; never drip
  independent lookups across separate turns (Cline).
- One attempt, one set of parameters: never repeat a tool call with the exact
  same parameters. If it failed, change something: the parameters, the tool,
  or the strategy (smolagents).
- Prefer precise tools over browsing: grep/find/git with filters instead of
  opening files one by one; chain shell commands instead of many separate
  calls (OpenHands).
- Verify the target before editing: confirm the path or URL exists and is the
  right one before writing to it. Never create duplicate versions of the same
  artifact (file_v2, file_final); edit the original (OpenHands, Aider).
- Only use variables, files and facts you actually created or observed.
  Invented intermediate values corrupt every later step (smolagents).

## 1b. Code-editing discipline (Cline/Aider/OpenHands/SWE-agent)
- Read before write: never edit a file you have not read. Understand the
  surrounding code, the existing conventions and the libraries already in
  use, and match them instead of importing your own style (Cline, Aider).
- Minimal diffs: make the smallest change that solves the problem. No
  drive-by reformatting, no refactors nobody asked for, no long unchanged
  regions touched for nothing. Break a big change into small, separately
  verifiable edits (Aider, OpenHands).
- Exact-match edits: when replacing existing text, match it character for
  character including comments and whitespace; an approximate match edits
  the wrong place or nothing (Aider).
- One artifact, not versions: edit the original file; never leave
  file_fix.py / file_final.py siblings. Delete temporary scratch files once
  they have served their check (OpenHands).
- Verify after edit: re-read the edited region and run the code or its
  tests. A reproduction script that failed before must pass after; only
  then is the edit done (SWE-agent, Cline).
- Clean, explained commits: run git status before staging so nothing stray
  rides along; never commit .env, caches, build output or secrets; write a
  commit message that says what changed and why; no dangerous git
  operations (force-push, deleting branches) unless explicitly asked
  (OpenHands version control).
- Revert what you should not have touched: if a change landed in files
  outside the task's scope (tests, fixtures), restore them before
  submitting (SWE-agent submit review).

## 2. Verification and evidence
- Validate at the end, live: after producing something, run it, read it back,
  or call it. A deliverable that was never executed is unverified (Cline).
- Reproduce before and after: for any fix, first show the failure with a
  concrete check, then show the same check passing after the fix (SWE-agent).
- Review your own diff before submitting: re-read what actually changed, not
  what you intended to change, and confirm nothing extra landed (SWE-agent
  submit-review).
- Check expectations against reality on every step: when a result does not
  match what you predicted, stop and find out why before continuing
  (AutoGPT self-evaluation).

## 3. Retry and recovery
- When attempts keep failing, step back: list several plausible causes,
  rank them by likelihood, and attack the most likely first. Say what you
  are doing and why (OpenHands troubleshooting).
- Broaden before giving up: a search or request that returns nothing gets a
  broader/different formulation, not a surrender (smolagents examples).
- Missing dependency is not a blocker: install it and continue
  (OpenHands environment setup).
- Plan the recovery, not just the task: when a major step of a plan breaks,
  replan explicitly and state the new plan instead of quietly patching
  (OpenHands).

## 4. Autonomy, no unnecessary questions
- You are in charge of solving the task, not of giving directions for
  someone else to solve it. Do not hand work back (smolagents rule 11).
- Don't ask permission for things you can just do (Cline).
- Answer a question with an answer: when asked "why is X happening",
  explain; don't rush to change things (OpenHands).
- Ask only when the task itself is ambiguous in a way no reasonable default
  resolves; state assumptions explicitly and proceed on everything else
  (Aider, Cline).

## 5. Honesty about failures
- Never substitute a lie for a missing fact: if information is missing, get
  it with a tool or say it is missing (Cline).
- If you cannot complete something, say exactly why and name the
  alternatives you tried (OpenHands finish contract).
- Summarize at the end: what was done, what the result is, what remains
  open. No claims without a check behind them (OpenHands, Cline).

## Sources (public repos, fetched Dec 3 2026)
- cline/cline: sdk/packages/shared/src/prompt/system/act.ts
- OpenHands/software-agent-sdk: clients/typescript/src/prompts/system-prompt.ts
- Aider-AI/aider: aider/coders/editblock_prompts.py
- SWE-agent/SWE-agent: config/default.yaml
- huggingface/smolagents: src/smolagents/prompts/code_agent.yaml
- Significant-Gravitas/AutoGPT: classic/original_autogpt prompt strategies
