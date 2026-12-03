#!/usr/bin/env python3
"""Per-project NotebookLM registry + sync (owner 55275157, expanded 55285983).

Every project gets ONE notebook, title == project folder name. The mapping
lives in .hermes-memory/notebooks.json (rides the vault mirror, survives
runs). Isolation rule: work in project X touches ONLY notebook X.

Subcommands:
  sync --project PATH
      ensure-notebook for the folder name, create DECISIONS.md if missing,
      upload every text file as a versioned source (skips .git, node_modules,
      binaries, >2MB), record last_sync in the registry.
  check --project PATH
      Exit 0 if every current project file has a source version newer than
      its mtime (the stale-notebook guard, precondition of ask-first);
      exit 1 + prints what's stale otherwise.
  notebook --project PATH
      Print the notebook resource name for this project (from the registry,
      creating it if missing).
  list
      Print the registry.

Env: NOTEBOOKLM_CLIENT_ID/SECRET/REFRESH_TOKEN/PROJECT_ID (GitHub Secrets in
CI, .hermes-memory/.env locally). If the bridge errors, callers must report
to the user on Telegram and fall back to local reads - never work stale in
silence.
"""
import json, os, subprocess, sys, time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BRIDGE = os.path.join(ROOT, "config", "notebooklm.py")
REGISTRY = os.path.join(ROOT, ".hermes-memory", "notebooks.json")
DECISIONS = "DECISIONS.md"

SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", "dist",
             "build", ".next", ".cache"}
SKIP_EXT = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".pdf", ".zip",
            ".tar", ".gz", ".mp4", ".mp3", ".wav", ".woff", ".woff2", ".ttf",
            ".eot", ".so", ".bin", ".db", ".sqlite", ".pyc", ".lock"}
MAX_BYTES = 2 * 1024 * 1024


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


def bridge(*args):
    """Run the notebooklm bridge; return (ok, stdout)."""
    r = subprocess.run([sys.executable, BRIDGE, *args],
                       capture_output=True, text=True, timeout=120)
    if r.returncode != 0:
        return False, (r.stderr or r.stdout).strip()
    return True, r.stdout.strip()


def project_files(path):
    for dirpath, dirnames, filenames in os.walk(path):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for fn in sorted(filenames):
            ext = os.path.splitext(fn)[1].lower()
            if ext in SKIP_EXT:
                continue
            full = os.path.join(dirpath, fn)
            try:
                size = os.path.getsize(full)
                # The Notebook API rejects empty sources (400 text_content
                # required), so skip zero-byte files instead of failing.
                if size == 0 or size > MAX_BYTES:
                    continue
            except OSError:
                continue
            yield full


def cmd_notebook(project):
    name = os.path.basename(os.path.abspath(project.rstrip("/")))
    reg = load_registry()
    if name in reg:
        print(reg[name]["notebook"])
        return 0
    ok, out = bridge("ensure-notebook", "--title", name)
    if not ok:
        print(f"BRIDGE ERROR: {out}", file=sys.stderr)
        return 2
    nb = out.splitlines()[-1].strip()
    reg[name] = {"notebook": nb, "created_at": time.strftime(
        "%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "last_sync": None,
        "path": os.path.abspath(project)}
    save_registry(reg)
    print(nb)
    return 0


def cmd_sync(project):
    name = os.path.basename(os.path.abspath(project.rstrip("/")))
    dec = os.path.join(project, DECISIONS)
    if not os.path.exists(dec):
        with open(dec, "w", encoding="utf-8") as f:
            f.write(f"# قرارات واتفاقات مشروع {name}\n\n"
                    "كل اتفاق أو قرار بين المستخدم والبوت عن هذا المشروع "
                    "يُسجَّل هنا بتاريخه، ويُزامَن كمصدر في دفتر المشروع.\n")
    rc = cmd_notebook(project)
    if rc != 0:
        return rc
    reg = load_registry()
    nb = reg[name]["notebook"]
    synced, failed = 0, []
    for full in project_files(project):
        rel = os.path.relpath(full, project)
        ok, out = bridge("add-text", "--notebook", nb, "--file", full,
                         "--title", rel)
        if ok:
            synced += 1
        else:
            failed.append(rel)
    reg[name]["last_sync"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    save_registry(reg)
    print(f"synced {synced} files to {nb}"
          + (f" | FAILED: {', '.join(failed)}" if failed else ""))
    return 1 if failed else 0


def cmd_check(project):
    """Stale guard: compare local mtimes to registry last_sync."""
    name = os.path.basename(os.path.abspath(project.rstrip("/")))
    reg = load_registry()
    entry = reg.get(name)
    if not entry or not entry.get("last_sync"):
        print("never synced")
        return 1
    last = time.mktime(time.strptime(entry["last_sync"], "%Y-%m-%dT%H:%M:%SZ"))
    stale = [os.path.relpath(f, project) for f in project_files(project)
             if os.path.getmtime(f) > last]
    if stale:
        print("stale: " + ", ".join(stale))
        return 1
    print("fresh")
    return 0


def cmd_list():
    for name, e in load_registry().items():
        print(f"{name}: {e['notebook']} (last_sync={e.get('last_sync')})")
    return 0


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    for c in ("sync", "check", "notebook"):
        sp = sub.add_parser(c)
        sp.add_argument("--project", required=True)
    sub.add_parser("list")
    a = p.parse_args()
    if a.cmd == "sync":
        return cmd_sync(a.project)
    if a.cmd == "check":
        return cmd_check(a.project)
    if a.cmd == "notebook":
        return cmd_notebook(a.project)
    return cmd_list()


if __name__ == "__main__":
    import argparse
    sys.exit(main())
