---
name: model-status
description: Use when the owner asks which models are working, what is available, why the /model menu shows a number, or whether the models renew. Answers from the ladder the router wrote this boot, per provider, in one short message.
---

# What is actually working

The `/model` menu counts entries in each provider's model list. That is not a count of
models that answer, and it is not ours to change. The honest answer comes from the file
the router writes on every boot.

## Where the truth is

`knowledge/available_models.md`, written by `config/build_router.py` at each boot. It opens
with `# Live-verified working models (N)` and then lists the ladder: `light-N`, `fast-N`,
`heavy-N`, each entry a provider, a model id and the key it answered on. Every entry in
that list answered a real probe; nothing unverified is in it.

## How to answer

One short message, no wall of text:

1. One line per provider that appears in the ladder, with the model it contributes to the
   chain and which tier it sits in. Five providers is five lines.
2. One line with the chain sizes from the same file: how many rungs each tier has.
3. One line saying what the menu number is: the provider menu's entry count, not a count of
   working models - the working set is what this message lists.
4. If the owner asks whether they renew: the router re-probes at each boot and rewrites this
   file, so a model that stops answering drops out of the ladder on the next boot rather
   than lingering as a claim.

If the file is missing or older than the current boot, say the router has not written it
yet this session and give him what the ladder had at the last boot - do not fill the gap
with the menu numbers.

## Rules

- Never present a menu count as a number of working models.
- Never list a model that is not in the ladder file for this boot.
- Keep it to the lines above. He asked what works, not for the router's internals.
