#!/usr/bin/env python3
"""Hermes <-> Gemini Notebook API (NotebookLM) bridge. Stdlib only.

Durable auth: OAuth2 refresh token (Desktop client, published consent app,
project hermes-notebook-516609). All values come from env (GitHub Secrets in CI):

  NOTEBOOKLM_CLIENT_ID, NOTEBOOKLM_CLIENT_SECRET,
  NOTEBOOKLM_REFRESH_TOKEN, NOTEBOOKLM_PROJECT_ID

Subcommands:
  ensure-notebook --title TITLE
      List notebooks; reuse the one with this displayName, else create it.
      Prints the full notebook resource name (notebooks/{id}) on stdout.
  add-text --notebook NAME --file PATH [--title T]
      Upload a local file as a versioned Markdown/plain-text source.
      The API has no update/delete-source yet (roadmap), so sync = new
      versioned source: "<title> · <UTC timestamp>".
  add-url --notebook NAME --url URL [--title T]
      Ingest a public web page or YouTube video.
  list [--notebook NAME]
      Without --notebook: list notebooks. With it: list its sources.

Token caching: access tokens are minted per invocation (jobs are short-lived;
refresh is one HTTP call). No state kept on disk.
"""
import argparse, json, os, sys, urllib.parse, urllib.request
from datetime import datetime, timezone

API = "https://notebook.googleapis.com/v1"
TOKEN_URL = "https://oauth2.googleapis.com/token"


def env(name):
    v = os.environ.get(name, "").strip()
    if not v:
        sys.exit(f"missing env {name}")
    return v


def post_form(url, fields):
    data = urllib.parse.urlencode(fields).encode()
    req = urllib.request.Request(url, data=data)
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read())


def api(method, path, token, body=None, raw=None, ctype=None, upload=False):
    base = "https://notebook.googleapis.com/upload/v1" if upload else API
    url = base + path
    headers = {
        "Authorization": f"Bearer {token}",
        "x-goog-user-project": env("NOTEBOOKLM_PROJECT_ID"),
    }
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    elif raw is not None:
        data = raw
        headers["Content-Type"] = ctype or "application/octet-stream"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=300) as r:
            txt = r.read().decode() or "{}"
            return json.loads(txt)
    except urllib.error.HTTPError as e:
        sys.exit(f"{method} {url} -> HTTP {e.code}: {e.read().decode()[:500]}")


def access_token():
    resp = post_form(TOKEN_URL, {
        "client_id": env("NOTEBOOKLM_CLIENT_ID"),
        "client_secret": env("NOTEBOOKLM_CLIENT_SECRET"),
        "refresh_token": env("NOTEBOOKLM_REFRESH_TOKEN"),
        "grant_type": "refresh_token",
    })
    if "access_token" not in resp:
        sys.exit(f"token refresh failed: {json.dumps(resp)[:300]}")
    return resp["access_token"]


def list_notebooks(token):
    out, page = [], None
    while True:
        q = f"?pageToken={page}" if page else ""
        resp = api("GET", f"/notebooks{q}", token)
        out.extend(resp.get("notebooks", []))
        page = resp.get("nextPageToken")
        if not page:
            return out


def list_sources(token, notebook):
    """All sources of a notebook, following nextPageToken.

    cmd_list used a single GET, so a notebook with more sources than one API
    page reported a page size as if it were the total (2026-12-05: centum-landing
    showed 50, which happened to be the whole list, but nothing proved it).
    """
    out, page = [], None
    while True:
        q = f"?pageToken={page}" if page else ""
        resp = api("GET", f"/{notebook}/sources{q}", token)
        out.extend(resp.get("sources", []))
        page = resp.get("nextPageToken")
        if not page:
            return out


def cmd_ensure(a):
    tok = access_token()
    for nb in list_notebooks(tok):
        if nb.get("displayName") == a.title:
            print(nb["name"])
            return
    nb = api("POST", "/notebooks", tok, {"display_name": a.title})
    print(nb["name"])


def versioned(title):
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    return f"{title} · {stamp}"


def cmd_add_text(a):
    tok = access_token()
    content = open(a.file, "r", encoding="utf-8", errors="replace").read()
    if len(content.encode()) > 950_000:
        sys.exit("file too large for one text source (1 MB limit)")
    title = versioned(a.title or os.path.basename(a.file))
    resp = api("POST", f"/{a.notebook}/sources", tok, {
        "display_name": title,
        "text_content": {"content": content},
    })
    print(json.dumps({"name": resp.get("name"), "state": resp.get("state")}))


def cmd_add_url(a):
    tok = access_token()
    body = {"web_content": {"url": a.url}}
    if a.title:
        body["display_name"] = a.title
    resp = api("POST", f"/{a.notebook}/sources", tok, body)
    print(json.dumps({"name": resp.get("name"), "state": resp.get("state")}))


def cmd_list(a):
    tok = access_token()
    if a.notebook:
        srcs = list_sources(tok, a.notebook)
        for s in srcs:
            print(f"{s.get('state','?'):10} {s.get('displayName','?')}  [{s.get('name')}]")
        print(f"TOTAL {len(srcs)}")
    else:
        for nb in list_notebooks(tok):
            print(f"{nb.get('displayName','?')}  [{nb.get('name')}]")


def cmd_count(a):
    tok = access_token()
    print(len(list_sources(tok, a.notebook)))


def main():
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("ensure-notebook"); e.add_argument("--title", required=True)
    t = sub.add_parser("add-text"); t.add_argument("--notebook", required=True)
    t.add_argument("--file", required=True); t.add_argument("--title")
    u = sub.add_parser("add-url"); u.add_argument("--notebook", required=True)
    u.add_argument("--url", required=True); u.add_argument("--title")
    l = sub.add_parser("list"); l.add_argument("--notebook")
    c = sub.add_parser("count"); c.add_argument("--notebook", required=True)
    a = p.parse_args()
    {"ensure-notebook": cmd_ensure, "add-text": cmd_add_text,
     "add-url": cmd_add_url, "list": cmd_list, "count": cmd_count}[a.cmd](a)


if __name__ == "__main__":
    main()
