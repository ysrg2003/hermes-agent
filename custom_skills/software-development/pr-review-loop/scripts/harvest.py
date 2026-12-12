#!/usr/bin/env python3
"""Harvest a GitHub pull request's reviewer threads and top-level review bodies in one JSON shape,
and reply inside a thread or resolve it. Standard library only: no gh CLI, no pip packages.

Usage
  harvest.py <number> [--repo owner/name] [--api-base URL]
  harvest.py <number> --reply <comment_id> --body-file <path> [--repo owner/name]
  harvest.py <number> --resolve <thread_id> [--repo owner/name]

Token: GH_TOKEN or GITHUB_TOKEN in the environment (needs pull-request read; reply/resolve need
write). Repo defaults to the cwd's git origin. --api-base defaults to https://api.github.com
(set it for GitHub Enterprise, e.g. https://ghe.example/api/v3).

Harvest output on stdout:
  forge, host, repo, pr, head, pr_author, capabilities,
  threads[]  thread_id (resolve with this), reply_to (reply with this), resolved, resolvable,
             outdated, author, author_bot, author_is_pr_author, path, line, original_line,
             line_side, comment_count, body, last_author, last_body
  reviews[]  id, author, author_bot, state, commit_id, submitted_at, body   (empty bodies dropped)
  unresolved count of unresolved threads

A round that reads only threads or only reviews misses half the findings: inline threads carry the
anchored findings, top-level bodies carry the summaries and numbered lists.
"""

import json
import os
import subprocess
import sys
import urllib.error
import urllib.request

GRAPHQL_QUERY = """
query($owner:String!,$repo:String!,$pr:Int!,$endCursor:String){
  repository(owner:$owner,name:$repo){
    pullRequest(number:$pr){
      headRefOid
      author{login}
      reviewThreads(first:100, after:$endCursor){
        pageInfo{ hasNextPage endCursor }
        nodes{
          id isResolved isOutdated path line originalLine diffSide viewerCanResolve
          first: comments(first:1){ totalCount nodes{ databaseId author{login __typename} body } }
          last:  comments(last:1){ nodes{ author{login} body } }
        }
      }
    }
  }
}
"""


def die(msg, code=1):
    sys.stderr.write(msg.rstrip() + "\n")
    sys.exit(code)


def token():
    tok = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if not tok:
        die("no token: set GH_TOKEN or GITHUB_TOKEN in the environment")
    return tok.strip()


def api_base(argv):
    base = os.environ.get("GITHUB_API_BASE") or "https://api.github.com"
    if "--api-base" in argv:
        base = argv[argv.index("--api-base") + 1]
    return base.rstrip("/")


def graphql_url(base):
    """GraphQL endpoint for a REST api base.

    api.github.com serves GraphQL at /graphql. GitHub Enterprise serves REST
    under /api/v3 but GraphQL at /api/graphql: /api/v3/graphql is a 404 on every
    GHE install, so the path is rewritten rather than concatenated.
    """
    b = base.rstrip("/")
    if b.endswith("/api/v3"):
        b = b[: -len("/api/v3")] + "/api"
    return b + "/graphql"


def call(url, tok, payload=None):
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(url, data=data, method="POST" if data else "GET")
    req.add_header("Authorization", "Bearer " + tok)
    req.add_header("Accept", "application/vnd.github+json")
    req.add_header("X-GitHub-Api-Version", "2022-11-28")
    req.add_header("User-Agent", "hermes-pr-review-loop")
    if data:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            raw = r.read().decode()
            return json.loads(raw) if raw.strip() else {}
    except urllib.error.HTTPError as e:
        body = e.read().decode(errors="replace")
        try:
            msg = json.loads(body).get("message", body)
        except Exception:
            msg = body
        die("GitHub API %s %s: %s %s" % (e.code, url, msg, body[:400]))


def repo_from_url(url):
    """owner/name from any git remote URL form: https://host/o/n(.git), git@host:o/n(.git),
    ssh://git@host/o/n(.git), or a nested path on GitHub Enterprise.

    Only the last two path segments are the repo: a GHE URL such as
    https://ghe.example/scm/o/n.git carries an install prefix, and returning the
    whole path made "scm" the owner and "o/n" the repo name.
    """
    u = url.strip()
    if "://" in u:
        u = u.split("://", 1)[1]
    if "@" in u.split("/", 1)[0]:
        u = u.split("@", 1)[1]
    sep = "/" if "/" in u.split(":", 1)[0] else ":"
    host, _, path = u.partition(sep) if sep == ":" else u.partition("/")
    path = path.strip("/")
    if path.endswith(".git"):
        path = path[:-4]
    parts = [p for p in path.split("/") if p]
    return "/".join(parts[-2:])


def repo_from_origin():
    try:
        url = subprocess.run(["git", "remote", "get-url", "origin"],
                             capture_output=True, text=True, check=True).stdout.strip()
    except Exception:
        die("no --repo given and no git origin in the cwd", 2)
    repo = repo_from_url(url)
    if "/" not in repo:
        die("could not read owner/name from origin %r; pass --repo" % url, 2)
    return repo


def harvest(base, tok, repo, pr):
    owner, name = repo.split("/", 1)
    gql = graphql_url(base)
    threads, reviews, cursor, head, pr_author = [], [], None, None, None
    while True:
        data = call(gql, tok, {"query": GRAPHQL_QUERY,
                                             "variables": {"owner": owner, "repo": name,
                                                           "pr": pr, "endCursor": cursor}})
        if "errors" in data:
            die("GraphQL errors: " + json.dumps(data["errors"])[:600])
        node = data["data"]["repository"]["pullRequest"]
        head = node["headRefOid"]
        pr_author = (node.get("author") or {}).get("login")
        page = node["reviewThreads"]
        for t in page["nodes"]:
            first = (t.get("first") or {}).get("nodes") or [{}]
            first = first[0]
            last = ((t.get("last") or {}).get("nodes") or [{}])[0]
            author = (first.get("author") or {})
            threads.append({
                "thread_id": t["id"],
                "reply_to": first.get("databaseId"),
                "resolved": t["isResolved"],
                "resolvable": t["viewerCanResolve"],
                "outdated": t["isOutdated"],
                "author": author.get("login"),
                "author_bot": author.get("__typename") == "Bot",
                "author_is_pr_author": author.get("login") == pr_author,
                "path": t.get("path"),
                "line": t.get("line") if t.get("line") is not None else t.get("originalLine"),
                "original_line": t.get("originalLine"),
                "line_side": t.get("diffSide"),
                "comment_count": (t.get("first") or {}).get("totalCount"),
                "body": first.get("body") or "",
                "last_author": (last.get("author") or {}).get("login"),
                "last_body": last.get("body") or "",
            })
        info = page.get("pageInfo") or {}
        if not info.get("hasNextPage"):
            break
        cursor = info.get("endCursor")
        if not cursor:
            break

    page_no = 1
    while True:
        page = call("%s/repos/%s/pulls/%d/reviews?per_page=100&page=%d" % (base, repo, pr, page_no),
                    tok)
        for r in page:
            body = r.get("body") or ""
            if not body.strip():
                continue
            user = r.get("user") or {}
            reviews.append({
                "id": r.get("id"),
                "author": user.get("login"),
                "author_bot": user.get("type") == "Bot",
                "state": r.get("state"),
                "commit_id": r.get("commit_id"),
                "submitted_at": r.get("submitted_at"),
                "body": body,
            })
        if len(page) < 100:
            break
        page_no += 1

    return {
        "forge": "github",
        "host": base.split("//", 1)[-1].split("/", 1)[0],
        "repo": repo,
        "pr": pr,
        "head": head,
        "pr_author": pr_author,
        "capabilities": {"outdated": True, "review_commit_id": True, "author_bot_flag": True},
        "threads": threads,
        "reviews": reviews,
        "unresolved": sum(1 for t in threads if not t["resolved"]),
    }


def reply(base, tok, repo, pr, comment_id, body_file):
    if not body_file or not os.path.exists(body_file):
        die("--reply needs --body-file pointing at the reply text", 2)
    with open(body_file, encoding="utf-8") as f:
        body = f.read()
    if not body.strip():
        die("refusing to post an empty reply", 2)
    out = call("%s/repos/%s/pulls/%d/comments/%s/replies" % (base, repo, pr, comment_id),
               tok, {"body": body})
    print(json.dumps({"posted": True, "id": out.get("id"), "html_url": out.get("html_url"),
                      "in_reply_to_id": out.get("in_reply_to_id")}, indent=1))


def resolve(base, tok, thread_id):
    mutation = ("mutation($t:ID!){resolveReviewThread(input:{threadId:$t})"
                "{thread{isResolved}}}")
    out = call(graphql_url(base), tok, {"query": mutation, "variables": {"t": thread_id}})
    if "errors" in out:
        die("GraphQL errors: " + json.dumps(out["errors"])[:600])
    state = out["data"]["resolveReviewThread"]["thread"]["isResolved"]
    print(json.dumps({"thread_id": thread_id, "isResolved": state}, indent=1))
    if not state:
        die("thread still unresolved", 1)


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    try:
        pr = int(argv[0])
    except ValueError:
        die("first argument must be the pull request number", 2)
    repo = argv[argv.index("--repo") + 1] if "--repo" in argv else repo_from_origin()
    base = api_base(argv)
    tok = token()
    if "--reply" in argv:
        reply(base, tok, repo, pr, argv[argv.index("--reply") + 1],
              argv[argv.index("--body-file") + 1] if "--body-file" in argv else None)
        return 0
    if "--resolve" in argv:
        resolve(base, tok, argv[argv.index("--resolve") + 1])
        return 0
    print(json.dumps(harvest(base, tok, repo, pr), indent=1, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
