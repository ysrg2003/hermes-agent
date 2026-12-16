# Values that must be measured, not written

Owner, 2026-12-16, through main: "he does not want anything fixed, he wants it smart."

Nothing hardcoded that can be determined at runtime. This file is the rule for every change
that follows, and the checklist to run before adding a constant.

## The three layers

Every value that comes from the world gets three layers, in this order:

1. **Measured now.** What the last probe, ping, API listing or container actually reported.
2. **Last known good, cached.** The previous measured value, kept in the vault, used when this
   boot's measurement fails or comes back empty.
3. **Code default.** A literal that keeps the bot working when both of the above are missing.

A bot that cannot answer because it has nothing cached is worse than one with a hardcoded last
resort. Layer 3 is not a failure of this rule; it is part of it.

## The poll rule

Any wait is a poll on the actual condition, with a ceiling:

- Poll the thing you are waiting for (`docker exec ... hermes cron list`, `curl /json/version`,
  the X socket, the gateway's own answer), not a clock.
- Every poll has a ceiling.
- **A poll that hits its ceiling continues, it never blocks.** A boot that hangs waiting for a
  condition that will never be true is worse than a boot that proceeds and logs.

Bare `sleep N` is a defect. When a delay has no condition to poll (a delivery grace period, for
example), poll the nearest real thing (the API answers, the file exists) and say so in a comment.

## Paths

A path appears once, in one variable, and is referenced everywhere. A wrong path is a silent
no-op, and a silent no-op reads exactly like a working feature: that is how the archive wrote
nothing for a day. Every path-derived action logs the path it used.

## What stays written

Chain sizes, timeouts and orders stay as literals until a measurement proves them wrong, and any
change of that kind lands behind a switch so a bad measurement can be undone without a revert.
