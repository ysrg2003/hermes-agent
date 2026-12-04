# Ideal result: automation

Source: google.com/ai (Google AI Mode), queried 2026-12-05 in the browser, Arabic answer.
No secrets or account details in the query. Refresh after 90 days.

## Steps the answer gives
1. Map the manual task first: the trigger (what starts it), the actions in order, the output. Automating a
   messy process multiplies the mess.
2. Pick the tool by scope: no-code (Zapier, Make) across apps, built-in scripting inside one ecosystem
   (Apps Script, Power Automate), Python for complex or local work.
3. Add error handling: what happens when a field is empty or a call fails (skip the row, alert, retry)
   instead of the whole thing stopping.
4. Test on 3 to 5 varied cases (a perfect case, a case with missing data) before trusting it.

## What "best" looks like
- The trigger, the actions and the output are written down and match the code.
- A failure path that reports instead of dying silently.
- Idempotent: running it twice does not double-post or double-send.

## Example from the answer
Registering customer data from an incoming form: trigger on form submit, action to clean and append the row,
output a confirmation message, plus an alert when a required field is empty.

## What this changed in our standards
- `trigger` now demands the failure path, and `tests` demands a dry run on varied cases. The standard had no
  idempotency or failure-path requirement for automations.
