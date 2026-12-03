#!/usr/bin/env python3
"""Per-project GitHub repo manager (owner 55402502).

Every project gets its OWN repo: PRIVATE by default, or whatever visibility
the user specifies for that project. The repo is STORAGE/BACKUP ONLY -
execution always stays in the public hermes-agent workflow (private repos
on free GitHub get only 2000 Actions minutes/month; public gets unlimited).
NEVER add CI or scheduled workflows to a project repo.

Subcommands:
  ensure --project PATH [--public]
      Create the project's repo if the registry has none for it. Repo name
      = slugified folder name. Default visibility private; --public only
      when the user explicitly said so for this project. Records
      repo + repo_visibility in notebooks.json and refreshes PROJECTS.md.
  push --project PATH [--message MSG]
      Snapshot-push the project folder to its repo (ensuring it first).
      Commits whatever changed; exits 0 with "no changes" when clean.
  url --project PATH
      Print the repo URL from the registry (empty if none yet).

Token: GH_TOKEN first, then HERMES_VAULT_PAT (both are repo-scoped PATs in
CI via .hermes-memory/.env). Repo creation needs a classic PAT with repo
scope (verified: POST /user/repos works with the vault PAT). If creation
fails with 403/404, report to the user on Telegram - never silently skip
the backup.
"""
import json, os, re, subprocess, sys, time, urllib.request, urllib.error

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REGISTRY = os.path.join(ROOT, ".hermes-memory", "notebooks.json")

# Mirror the snapshot excludes of project_notebook.py, plus .github so no
# workflow can ever land in a project repo even by accident.
EXCLUDE = {".git", ".github", "node_modules", "__pycache__", ".venv", "venv",
           "dist", "build", ".next", ".cache"}


def load_registry():
    try:
        with open(REGISTRY, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def save_registry(reg):
    os.makedirs(os.path.dirname(REGISTRY), exist_ok=True)
    tmp = REGISTRY + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(reg, f, indent=2, ensure_ascii=False)
    os.replace(tmp, REGISTRY)


def token():
    for k in ("GH_TOKEN", "HERMES_VAULT_PAT"):
        v = os.environ.get(k, "").strip()
        if v:
            return v
    print("NO TOKEN: GH_TOKEN/HERMES_VAULT_PAT unset", file=sys.stderr)
    sys.exit(2)


def api(method, path, body=None):
    req = urllib.request.Request(
        "https://api.github.com" + path, method=method,
        headers={"Authorization": "token " + token(),
                 "Accept": "application/vnd.github+json",
                 "User-Agent": "hermes-project-repo"},
        data=json.dumps(body).encode() if body is not None else None)
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read() or b"{}")
        except Exception:
            return e.code, {}


def slug(path):
    name = os.path.basename(os.path.abspath(path))
    s = re.sub(r"[^a-z0-9-]+", "-", name.lower()).strip("-")
    return s or "project"


def owner_login():
    st, me = api("GET", "/user")
    if st != 200:
        print(f"API ERROR /user: {st} {me}", file=sys.stderr)
        sys.exit(2)
    return me["login"]


def cmd_ensure(project, public=False):
    reg = load_registry()
    name = slug(project)
    entry = reg.setdefault(name, {})
    if entry.get("repo"):
        print(entry["repo"])
        return 0
    login = owner_login()
    st, r = api("POST", "/user/repos",
                {"name": name, "private": not public,
                 "description": f"Hermes project: {name} (storage/backup only"
                                " - execution stays in hermes-agent)",
                 "auto_init": False})
    if st == 422:  # exists already (maybe created outside Hermes) - adopt it
        st2, r2 = api("GET", f"/repos/{login}/{name}")
        if st2 != 200:
            print(f"API ERROR adopt {name}: {st2} {r2}", file=sys.stderr)
            return 2
        r = r2
    elif st not in (200, 201):
        print(f"API ERROR create {name}: {st} {r}", file=sys.stderr)
        return 2
    entry["repo"] = r["html_url"]
    entry["repo_visibility"] = "public" if public else "private"
    entry["repo_created_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ",
                                             time.gmtime())
    save_registry(reg)
    print(entry["repo"])
    return 0


def git(project, *args, check=True):
    return subprocess.run(["git", "-C", project, *args], check=check,
                          capture_output=True, text=True)


def cmd_push(project, message=None):
    if cmd_ensure(project) != 0:
        return 2
    reg = load_registry()
    name = slug(project)
    url = reg[name]["repo"]
    if not os.path.isdir(os.path.join(project, ".git")):
        git(project, "init", "-q")
        git(project, "checkout", "-q", "-b", "main", check=False)
    # Keep forbidden/heavy paths out of the snapshot.
    excludes = os.path.join(project, ".git", "info", "exclude")
    with open(excludes, "w", encoding="utf-8") as f:
        f.write("\n".join(sorted(EXCLUDE)) + "\n")
    git(project, "add", "-A")
    if git(project, "status", "--porcelain").stdout.strip() == "":
        print("no changes")
        return 0
    git(project, "-c", "user.name=hermes-agent",
        "-c", "user.email=hermes-agent@localhost",
        "commit", "-q", "-m",
        message or f"snapshot {time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}")
    login = owner_login()
    auth = f"https://x-access-token:{token()}@github.com/{login}/{name}.git"
    git(project, "remote", "remove", "origin", check=False)
    git(project, "remote", "add", "origin", auth)
    r = git(project, "push", "-u", "origin", "main", "--force", check=False)
    if r.returncode != 0:
        print(f"PUSH ERROR: {r.stderr}", file=sys.stderr)
        return 2
    reg[name]["last_repo_push"] = time.strftime("%Y-%m-%dT%H:%M:%SZ",
                                                time.gmtime())
    save_registry(reg)
    print(f"pushed -> {url}")
    return 0


def cmd_url(project):
    print(load_registry().get(slug(project), {}).get("repo", ""))
    return 0


def main():
    import argparse
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    sp = sub.add_parser("ensure")
    sp.add_argument("--project", required=True)
    sp.add_argument("--public", action="store_true",
                    help="ONLY when the user explicitly asked for a public "
                         "repo for this project")
    sp = sub.add_parser("push")
    sp.add_argument("--project", required=True)
    sp.add_argument("--message")
    sp = sub.add_parser("url")
    sp.add_argument("--project", required=True)
    a = p.parse_args()
    if a.cmd == "ensure":
        return cmd_ensure(a.project, a.public)
    if a.cmd == "push":
        return cmd_push(a.project, a.message)
    return cmd_url(a.project)


if __name__ == "__main__":
    sys.exit(main())
