# Ideal result: code

Source: google.com/ai (Google AI Mode), queried 2026-12-05 in the browser, Arabic answer.
No secrets or account details in the query. Refresh after 90 days.

## Steps the answer gives
1. Understand the requirement and enumerate the edge cases (empty values, negatives, long strings,
   connection errors) before writing anything.
2. Design before coding: small functions, one responsibility each.
3. Write clean, readable code: names that say what they do, no duplication (DRY).
4. Write tests: the happy path, then the error and edge cases, so the code fails safely.
5. Refactor after green, then run the tests again to prove nothing broke.

## What "best" looks like
- Small functions with one job, not one long function doing everything.
- Input validation with clear exceptions instead of assuming good data.
- Docstrings and type hints, not scattered comments.
- Automated tests covering the possibilities, not a one-off manual try.

## Example from the answer (a discount price function in Python)
`pricing.py` with type hints and validation, plus `test_pricing.py`; the run ends
"3 passed in 0.02s". The answer also warns to use generated code with care.

## What this changed in our standards
- `tests` now requires a real command with an expected result, and `verify` for code requires the suite
  to run green, not "it looks right".
- `files` now requires every file named with its extension and its job, which matches how the answer
  splits code and test files.
