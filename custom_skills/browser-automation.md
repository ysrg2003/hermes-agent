# Skill: Browser Automation (via the playwright MCP)
Use the playwright MCP server for anything a website does not offer as an API.
1. NAVIGATE: open the page, wait for it to settle, and READ it before any
   action. Never act on a page you have not read.
2. SIGN IN: use stored credentials from the secrets store; never invent or
   reuse passwords across sites. If a CAPTCHA, phone or ID check appears,
   STOP and escalate to the owner on Telegram - never try to bypass.
3. FORMS: fill field by field, then re-read the form to confirm every value
   landed before submitting. Watch for silent truncation and validation
   errors.
4. FLOWS: click through multi-step flows one step at a time, re-reading the
   page after each step. Do not batch blind clicks.
5. VERIFY: after every action that changes state (submit, save, delete,
   purchase), take a screenshot and confirm the result visually before
   reporting done. Report what the screenshot showed.
6. RECORD: after finishing on a site, note how it went (worked / blocked /
   captcha) so the next run knows.
