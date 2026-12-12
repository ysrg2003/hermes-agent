# Notice and attribution

This skill is adapted from **delegate-skills** by Ahmed Mohammed (amElnagdy):
https://github.com/amElnagdy/delegate-skills

Original work: `skills/*-delegate/references/writing-the-brief.md` and
`skills/*-delegate/references/review-and-land.md`, licensed MIT.

```
MIT License

Copyright (c) 2026 Ahmed Mohammed (amElnagdy)

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## What was changed for this repo

- The brief is written for `delegate_task` children in this repo, not for an external implementer CLI:
  the worktree, branch, project notebook and `DECISIONS.md` are named in the brief, and the child is
  told not to commit or push because the parent lands the work.
- The upstream relay/`result.json` machinery, the lane/fleet configuration (`delegate-setup`,
  `DELEGATE_ORCHESTRATOR`, `delegate-fleet.v1`), the per-implementer flags and the queue mechanics are
  all dropped: they configure external CLIs (Codex, Claude Code, Cursor, Aider, and others) that this
  image does not install and that would need a sign-in.
- Rework is expressed as a delta brief to the same child, and the review limits (surface, do not
  absorb; stop for scope changes) are kept.
