# Published artifacts are not this tree

Everything served under https://ysrg2003.github.io/hermes-agent/ comes from the
**gh-pages** branch. The folders here hold source and project notes; they are not
what the URLs serve.

## /centum/ (slug `centum`)

- Live: https://ysrg2003.github.io/hermes-agent/centum/
- Served from: `centum/index.html` on branch `gh-pages`.
- It does **not** match `projects/centum-landing/index.html` on `main`. That file is
  an older, different build of the page (different design and different copy); the
  live artifact was edited directly on `gh-pages` in Dec 2026.
- `deploy-page.yml` defaults to `path: projects/centum-landing`, `project: centum`.
  Running it with those defaults rsyncs main's older copy over `centum/` and brings
  back the claims removed on 2026-12-14 (commit `ad13aa0` on `gh-pages`): "the
  fastest Blogger template", a blanket 100/100 claim for mobile and desktop, a
  guarantee that the template code scores 100, and a fixed sale end date that did
  not match the live Payhip listing.
- Before publishing into the `centum` slug, bring main's copy up to date with the
  `gh-pages` artifact (or publish from a folder that actually holds the current
  page), so the honest copy is not overwritten.

The page's performance claim is deliberately narrow: on a clean install with no
third-party scripts, the demo at https://centumtemplate.blogspot.com/ measured 100
performance on mobile and desktop on 4 December 2026 (proof:
https://centum-template.vercel.app/speed/). Keep new copy inside that.

## /centum-landing/

A redirect to `/centum/` (meta refresh plus canonical) so there is one page and one
set of claims. Do not put content back there.
