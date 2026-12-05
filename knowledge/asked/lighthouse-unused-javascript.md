# Asked: Lighthouse "reduce unused JavaScript" failure

Topic keywords: lighthouse, unused javascript, unused-javascript, code splitting, coverage, defer, bundle
Asked: 2026-12-05 via google.com/ai (AI Mode). Status: takeaway VERIFIED against primary docs. Synthetic test of the ask-ai step (no real project failure).

## Query sent (built by config/ask_query.py from a synthetic failing line carrying a URL, a runner path and a token-like string; all stripped)
In web development: how do I fix this check failure, with concrete steps and a short code example? Check: lighthouse unused-javascript: reduce unused JavaScript (potential savings 120 KiB)

## Takeaway (verified, apply this)
1. Find the unused code with the DevTools Coverage tab (Unused Bytes column). Source: https://developer.chrome.com/docs/lighthouse/performance/unused-javascript (fetched 2026-12-05).
2. Remove unused assets, and split code so heavy modules load only on use with dynamic `import()`. Same source (Code Splitting) and https://developer.mozilla.org/en-US/docs/Web/JavaScript/Reference/Operators/import .
3. For our single-file pages: the cheapest fix is to ship no framework script at all (inline CSS, tiny vanilla JS).

## Not saved
The answer also suggested defer on scripts and named bundlers (Vite, Webpack, Rollup). Not checked against a primary source here and not relevant to our no-bundler pages, so not kept.
