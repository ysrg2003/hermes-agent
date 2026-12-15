---
name: notebook-archive
description: Reference only. The notebook archive runs automatically from the post_llm_call hook; do not call notebook tools to archive a turn.
---

# Notebook archive (reference only)

The archive is automatic. A Hermes shell hook on `post_llm_call` runs
`config/notebook_archive.py` after each finished turn: it mints its own Google token and
writes the turn into the notebook named by `notebook_archive.notebook_name` in
`.hermes-memory/config.yaml`.

Nothing here needs to be called by the model. If the owner asks whether a turn was
archived, read `.hermes-memory/logs/archive.log` - it gets one line per attempt, with the
source name and state, or the reason it failed.
