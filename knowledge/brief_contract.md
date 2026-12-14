# Morning brief contract

The brief is the one message a day that is supposed to tell him what matters. It is only worth
sending if it is honest about what it does not know. A brief that sounds complete while it cannot
see his calendar or his inbox teaches him to distrust every other message.

## What the brief may read

Everything below is already on the box at 06:00 Cairo, no sign-in and no consent:

- `/opt/data/SOUL.md` and `/opt/data/memories/*.md` - who he is, how he wants to be spoken to, what
  he has already asked for, and any goals recorded there.
- `/opt/data/state.db` - the last turns of the live session, so the brief can pick up a thread
  instead of starting cold.
- `/opt/data/workspace/knowledge/daily_tasks.md` - the standing morning task list.
- `/opt/data/workspace/knowledge/*.md` - the project notes that are in the repo.
- The agent's own mailbox (AGENTMAIL) and anything it already received.
- The repository: open work, recent commits, and the run that is currently live.

## Public links are the one exception, and they must be labelled

If he shares a public calendar feed or a link-shared doc, the brief may read it with
`python3 config/google_public.py ics|doc <url>` - no sign-in, no consent, no account. Anything
that comes from there is said so in the same sentence, every time: "[public link, not his
account]". A public feed is not his calendar, and a shared doc is not his Drive, and the brief
must never let the two blur. A link that is dead or no longer public returns a reason and
nothing else; the brief says the link could not be read rather than filling the gap.

## What the brief may not claim

It has no access to his Gmail, his Google Calendar, his phone, or any account of his. So it must
never say "your day", "your schedule", "your meeting", "your email", or imply it checked them. If a
task in daily_tasks.md depends on one of those sources, the brief says that task cannot be done from
here, rather than inventing a plausible answer.

## The blind-spot line

Every brief ends with one short line naming what it could not see that day, in his words, for
example: "مش شايف الك্যালندر ولا الإيميل، فلو فيه مواعيد النهاردة ابعتها لي وأنا أجهزها."

If nothing was missing that day, the line says so plainly instead of being dropped. The line is part
of the message, not a log entry.

## Shape

1. One line of what today actually needs, before any detail.
2. At most three items, each with the reason it matters and the next concrete step.
3. Anything that changed since yesterday, in one sentence each.
4. The blind-spot line.

No headings, no bullet nesting, no filler. Arabic, the way he speaks. If there is nothing worth
saying, send one short line saying so rather than a padded list - a quiet day is allowed.

## The receipt

After sending, the brief writes only the Cairo date, sent or failed, the Telegram message id when
there is one, and the time, to `.hermes-memory/memories/briefing-receipts.log`. The message text
itself never goes into a file in the repo.
