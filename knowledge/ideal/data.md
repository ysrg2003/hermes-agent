# Ideal result: data

Source: google.com/ai (Google AI Mode), queried 2026-12-05 in the browser, Arabic answer.
No secrets or account details in the query. Refresh after 90 days.

## Steps the answer gives
1. Fix the decision and the audience before opening the data: which decision is this report for, and who
   reads it (management wants a summary and recommendations; a technical team wants method and detail).
2. Clean the data: remove duplicates, handle missing values, normalise formats (dates, city names), and
   hunt for entry errors that skew averages.
3. Explore: descriptive stats (means, percentages, growth), comparisons against earlier periods or other
   branches, then root cause by segmenting (age, region, channel) instead of stopping at "what happened".
4. Visualise to serve the point: line for time, bars for categories, pie for shares, and nothing decorative.

## What "best" looks like
- Inverted pyramid: conclusion and decision first, then the numbers that support it.
- Every figure reconciles: the totals in the table equal the totals in the text.
- One chart per idea, labelled axes and units, no chart that needs explaining.

## Example from the answer
A report answering "why did sales drop": executive summary with the answer, then the comparison table by
period and segment, then the recommended action.

## What this changed in our standards
- `schema` now requires the input and output shape plus the data source, and `verify` for data requires the
  totals to reconcile, not just "a report exists". The inverted-pyramid order is now named in the plan.
