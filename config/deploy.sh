#!/usr/bin/env bash
# Publish a built static artifact and print a live URL.
# Direction (owner via main, 2026-12-04): publishing is Hermes's own
# capability. A page with no URL is not delivered.
#
# Order (owner decision via main, 2026-12-04 20:45), free tiers only:
#   1. Cloudflare Pages - DEFAULT. Only if the token really carries Pages:Edit.
#      The script asks Cloudflare at run time; it never assumes, and it never
#      prints the token. The Pages project is created through the API if missing.
#   2. Vercel (hobby) - only if VERCEL_TOKEN is set.
#   3. GitHub Pages on the gh-pages branch - proven, no extra credential.
#   Force one target (when the user asks for it): DEPLOY_TARGET=cloudflare|vercel|github.
#   A failure says so loudly; it does not invent a link.
#
# Usage:
#   bash config/deploy.sh <dir> <project>     # publish, print URL
#   bash config/deploy.sh --check             # say which path would serve
#   bash config/deploy.sh --preview <dir>     # temporary cloudflared tunnel
set -uo pipefail

CF_ACCOUNT_ID="${CLOUDFLARE_ACCOUNT_ID:-1ab604f5f1d18d7e37e3d92d06a1f0ec}"
REPO_SLUG="${DEPLOY_REPO_SLUG:-ysrg2003/hermes-agent}"
PAGES_BASE="https://ysrg2003.github.io/hermes-agent"

log() { echo "[deploy] $*" >&2; }  # stderr: callers capture stdout as the URL

cf_pages_ok() {
  # A Pages:Edit token can list Pages projects. A workers-only token gets an
  # authentication/permission error here, which is exactly the signal we want.
  [ -n "${CLOUDFLARE_API_TOKEN:-}" ] || { log "cloudflare: no token in env"; return 1; }
  local code
  code=$(curl -s -o /tmp/cf_pages_probe.json -w '%{http_code}' --max-time 20 \
    -H "Authorization: Bearer ${CLOUDFLARE_API_TOKEN}" \
    "https://api.cloudflare.com/client/v4/accounts/${CF_ACCOUNT_ID}/pages/projects")
  if [ "$code" = "200" ]; then
    log "cloudflare: token can reach Pages (Pages:Edit present)"
    return 0
  fi
  log "cloudflare: Pages not permitted (http ${code}) - falling back to gh-pages"
  return 1
}

cf_pages_deploy() {
  local dir="$1" project="$2" out
  curl -s -o /dev/null --max-time 20 -X POST \
    -H "Authorization: Bearer ${CLOUDFLARE_API_TOKEN}" -H "Content-Type: application/json" \
    --data "{\"name\":\"${project}\",\"production_branch\":\"main\"}" \
    "https://api.cloudflare.com/client/v4/accounts/${CF_ACCOUNT_ID}/pages/projects" || true
  log "cloudflare: deploying ${project} via wrangler"
  out=$(npx --yes wrangler@3 pages deploy "$dir" --project-name "$project" \
        --branch main --commit-dirty=true 2>&1)
  echo "$out" | grep -vi 'token' | tail -20
  echo "$out" | grep -oE 'https://[a-z0-9.-]+\.pages\.dev' | tail -1
}

vercel_deploy() {
  local dir="$1" project="$2" out
  [ -n "${VERCEL_TOKEN:-}" ] || { log "vercel: no token in env"; return 1; }
  log "vercel: deploying ${project}"
  out=$(cd "$dir" && npx --yes vercel@latest deploy --prod --yes --name "$project" --token "$VERCEL_TOKEN" 2>&1)
  echo "$out" | grep -vi 'token' | tail -10
  echo "$out" | grep -oE 'https://[a-z0-9.-]+\.vercel\.app' | tail -1
}

gh_pages_deploy() {
  local dir="$1" project="$2" tmp
  tmp=$(mktemp -d /tmp/ghpages.XXXXXX)
  if git ls-remote --exit-code --heads origin gh-pages >/dev/null 2>&1; then
    git fetch -q origin gh-pages || { log "gh-pages: fetch failed"; return 1; }
    git worktree add -q -B gh-pages "$tmp" origin/gh-pages || { log "gh-pages: worktree failed"; return 1; }
  else
    log "gh-pages: branch does not exist yet - creating it"
    git worktree add -q --detach "$tmp" HEAD || { log "gh-pages: worktree failed"; return 1; }
    ( cd "$tmp" && git checkout -q --orphan gh-pages && git rm -rqf . >/dev/null 2>&1 || true )
  fi
  mkdir -p "$tmp/$project"
  # Never copy a nested .git: git records the directory as a submodule gitlink (mode 160000),
  # GitHub Pages then fails its own checkout with "No url found for submodule path '<dir>' in
  # .gitmodules" and the published URL 404s (pages build #33, 2026-12-05 12:55). fenjan-v20 was
  # published, the URL never served, and the cause was exactly this.
  rsync -a --delete --exclude='.git/' --exclude='node_modules/' "$dir"/ "$tmp/$project"/
  for p in $(git -C "$tmp" ls-files -s 2>/dev/null | awk '$1=="160000"{print $4}'); do
    log "gh-pages: dropping stray gitlink $p"
    git -C "$tmp" rm -q --cached -- "$p" 2>/dev/null || true
    rm -rf "${tmp:?}/$p"
  done
  : > "$tmp/.nojekyll"
  ( cd "$tmp" \
    && git add -A \
    && { git diff --cached --quiet && log "gh-pages: no changes" || \
         git commit -qm "publish ${project} (built artifact)" ; } \
    && git push -q origin HEAD:gh-pages ) || { log "gh-pages: push failed"; return 1; }
  git worktree remove --force "$tmp" 2>/dev/null || rm -rf "$tmp"
  echo "${PAGES_BASE}/${project}/"
}

ensure_og_image() {
  # Every published page needs a real og:image at its own URL, not a tag pointing at a 404.
  # Render the artifact's own index.html at 1200x630 into the artifact directory before
  # publishing, so any host (Cloudflare, Vercel, gh-pages) serves it. Skipped when the file
  # is already newer than the page, and skipped with a log line when no Chrome is present.
  local dir="$1" chrome out
  [ -f "$dir/index.html" ] || return 0
  out="$dir/og.png"
  if [ -f "$out" ] && [ "$out" -nt "$dir/index.html" ]; then
    log "og: $out is newer than index.html - keeping it"
    return 0
  fi
  chrome=$(command -v google-chrome || command -v chromium || command -v chromium-browser || true)
  [ -n "$chrome" ] || { log "og: no chrome here, og.png left as is"; return 0; }
  local abs_dir abs_out
  abs_dir=$(cd "$dir" && pwd)
  abs_out="$abs_dir/og.png"
  "$chrome" --headless=new --no-sandbox --disable-gpu --hide-scrollbars \
    --window-size=1200,630 --virtual-time-budget=8000 \
    --screenshot="$abs_out" "file://$abs_dir/index.html" >/dev/null 2>&1 || true
  if [ -s "$abs_out" ]; then
    log "og: wrote $abs_out ($(wc -c <"$abs_out" | tr -d ' ') bytes, 1200x630)"
  else
    log "og: render produced no file"
  fi
}

preview() {
  local dir="$1" port url i
  port=$(python3 -c 'import socket;s=socket.socket();s.bind(("127.0.0.1",0));print(s.getsockname()[1]);s.close()')
  ( cd "$dir" && nohup python3 -m http.server "$port" >/tmp/preview_http.log 2>&1 & )
  nohup cloudflared tunnel --url "http://127.0.0.1:${port}" --no-autoupdate >/tmp/preview_tunnel.log 2>&1 &
  for i in $(seq 1 40); do
    url=$(grep -oE 'https://[a-z0-9-]+\.trycloudflare\.com' /tmp/preview_tunnel.log | head -1)
    [ -n "$url" ] && break
    sleep 1
  done
  if [ -z "${url:-}" ]; then log "preview: tunnel did not come up (see /tmp/preview_tunnel.log)"; return 1; fi
  echo "TEMPORARY PREVIEW (dies when the session ends): $url"
}

case "${1:-}" in
  --check)
    if cf_pages_ok; then echo "path: cloudflare-pages"; elif [ -n "${VERCEL_TOKEN:-}" ]; then echo "path: vercel"; else echo "path: gh-pages"; fi
    ;;
  --preview)
    [ -d "${2:-}" ] || { log "usage: deploy.sh --preview <dir>"; exit 2; }
    preview "$2"
    ;;
  *)
    DIR="${1:-}"; PROJECT="${2:-}"
    [ -d "$DIR" ] || { log "no such directory: ${DIR:-<empty>}"; exit 2; }
    [ -n "$PROJECT" ] || { log "usage: deploy.sh <dir> <project>"; exit 2; }
    ensure_og_image "$DIR"
    T="${DEPLOY_TARGET:-}"
    if [ -z "$T" ] || [ "$T" = cloudflare ]; then
      if cf_pages_ok; then
        url=$(cf_pages_deploy "$DIR" "$PROJECT")
        [ -n "$url" ] && { log "served by cloudflare-pages"; echo "$url"; exit 0; }
        log "cloudflare deploy produced no URL"
      fi
      [ "$T" = cloudflare ] && { log "cloudflare was requested and failed"; exit 1; }
    fi
    if [ -z "$T" ] || [ "$T" = vercel ]; then
      url=$(vercel_deploy "$DIR" "$PROJECT")
      [ -n "$url" ] && { log "served by vercel"; echo "$url"; exit 0; }
      [ "$T" = vercel ] && { log "vercel was requested and failed"; exit 1; }
    fi
    url=$(gh_pages_deploy "$DIR" "$PROJECT") || exit 1
    log "served by gh-pages"
    echo "$url"
    ;;
esac
