# Notice and attribution

This skill is adapted from **review-skills** by Ahmed Mohammed (amElnagdy):
https://github.com/amElnagdy/review-skills

Original work: `skills/babysit-pr` (SKILL.md and `scripts/threads.sh`), licensed MIT.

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

- **`scripts/harvest.py` replaces `scripts/threads.sh`.** The published harvester needs the `gh` CLI,
  which this image does not ship. The rewrite uses the Python standard library only, reads `GH_TOKEN`
  from the environment, and adds `--reply` / `--resolve` so a reply body never passes through argv.
- **GitHub only.** The GitLab and Azure DevOps paths (`glab`, `az`), the GitLab discussion handling
  and the forge auto-detection are dropped. The bot's repos are on GitHub.
- **No debate-review dependency.** The `<!-- debate-review ... -->` marker parsing is dropped; the
  review-skills sibling package that writes those markers needs two locally signed-in coding-agent
  CLIs, which this runtime does not have. A thread from a bot or a human reviewer is handled the same
  way without markers.
- **Bot-specific rules added** to the skill body: stage only touched files (AGENTS.md Rule 8), never
  push a workflow change straight to `main` (learning log 10), run `config/check_workflow.py`, merge
  own bot-authored PRs only after a clean gate, and report in the owner's language with tool receipts.
- **The second-opinion section** folds in the refutation bar from `skills/debate-review` in the same
  upstream repo, adapted to a read-only `delegate_task` pass instead of two delegate lanes.
- Guard-skill hooks (`clean-code-guard`, `test-guard`, `wp-guard`, `woo-guard` from the sibling
  `guard-skills` repo) are not referenced: those skills are not installed here.
