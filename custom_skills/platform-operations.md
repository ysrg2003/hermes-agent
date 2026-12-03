# Skill: Platform Operations (register, verify, escalate)
How to create and manage service accounts for the owner.
1. Register with the owner's designated email (default his primary Gmail).
   Before signing up anywhere, CHECK WHICH IDENTITY is active in the browser;
   never sign up under the wrong account. Record every account created in the
   owner's private inventory (service -> email -> key -> status).
2. Email verification: read the verification message from his Gmail, extract
   the code or link, complete the step.
3. API keys: after creating a key, TEST IT LIVE (cheapest real call, e.g.
   list-models), label it working/dead, store it in the secrets store, and add
   it to the inventory file. Dead keys stay in the inventory, labeled.
4. CAPTCHA, phone verification, or ID upload: STOP and escalate to the owner
   on Telegram with a screenshot; never try to bypass.
5. Browser automation: take screenshots at each irreversible step (signup
   submit, payment, deletion) and verify the resulting page before reporting
   done. Report every site outcome.
6. Never paste key values into chat; transport secrets via files, delete after.
