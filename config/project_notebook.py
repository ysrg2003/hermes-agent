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
  main
      Ensure the MAIN notebook (owner 55351909): the Telegram interface's own
      notebook for casual Q&A / general chat (no project is created for
      those), which also holds PROJECTS.md - the live map of every project
      (name, folder, notebook, repo, last_sync). Rebuilds + uploads the map.

Env: NOTEBOOKLM_CLIENT_ID/SECRET/REFRESH_TOKEN/PROJECT_ID (GitHub Secrets in
CI, .hermes-memory/.env locally). If the bridge errors, callers must report
to the user on Telegram and fall back to local reads - never work stale in
silence.
"""
import hashlib, html, json, os, re, subprocess, sys, tempfile, time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BRIDGE = os.path.join(ROOT, "config", "notebooklm.py")
REGISTRY = os.path.join(ROOT, ".hermes-memory", "notebooks.json")
DECISIONS = "DECISIONS.md"

MAIN_KEY = "_main"
MAIN_TITLE = "hermes-main-telegram"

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


HTML_EXT = {".html", ".htm", ".xhtml", ".xml", ".svg"}


def readable_text(full):
    """Text the notebook can actually ingest for this file.

    Markup uploaded through text_content is labelled text/markdown by the API and
    then reduces to nothing, so the source ends FAILED with error code 3 "The
    source is empty and contains no content" (2026-12-05: every index.html and
    sitemap.xml version in centum-landing). Strip markup to its text instead.
    """
    with open(full, encoding="utf-8", errors="replace") as f:
        raw = f.read()
    if os.path.splitext(full)[1].lower() not in HTML_EXT:
        return raw
    s = re.sub(r"(?is)<(script|style|noscript)\b.*?</\1>", " ", raw)
    s = re.sub(r"(?s)<!--.*?-->", " ", s)
    s = re.sub(r"(?i)<br\s*/?>|</(p|div|li|tr|h[1-6]|title)>", "\n", s)
    s = re.sub(r"(?s)<[^>]+>", " ", s)
    s = html.unescape(s)
    s = re.sub(r"[ \t\r\f\v]+", " ", s)
    s = re.sub(r"\n\s*\n+", "\n\n", s)
    return s.strip()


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


SYNC_CAP = 40


def rotate(name, entry, have):
    """Move a project to a fresh notebook before it hits the source cap.

    The old notebook is left untouched as a read-only archive; nothing in it is
    deleted (it cannot be). Every file is uploaded once into the new notebook.
    """
    rot = int(entry.get("rot", 0))
    new_rot = 2 if rot == 0 else rot + 1
    title = f"{name}-v{new_rot}"
    ok, out = bridge("ensure-notebook", "--title", title)
    if not ok:
        sys.exit(f"ROTATE FAILED for {title}: {out}")
    new_nb = out.splitlines()[-1].strip()
    entry["notebook"] = new_nb
    entry["rot"] = new_rot
    entry["hashes"] = {}
    entry["last_sync"] = None
    reg = load_registry()
    reg[name] = entry
    save_registry(reg)
    print(f"ROTATED {name} -> {title} ({new_nb}): the old notebook held {have} sources")
    return new_nb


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
    entry = reg[name]
    nb = entry["notebook"]

    # The API has no update and no delete (DELETE -> 501 UNIMPLEMENTED, PATCH ->
    # 404), so nothing uploaded can be replaced or removed. Growth must come only
    # from real edits, and a notebook must be rotated before it hits the cap
    # (centum-landing filled up at 58 sources and then refused every upload).
    ok_c, out_c = bridge("count", "--notebook", nb)
    try:
        have = int(out_c.strip().splitlines()[-1])
    except Exception:
        have = 0
    if have >= SYNC_CAP:
        nb = rotate(name, entry, have)
        entry = load_registry()[name]
    hashes = entry.setdefault("hashes", {})
    uploaded, skipped, failed = 0, 0, []
    tmpdir = tempfile.mkdtemp(prefix="nb-sync-")
    for full in project_files(project):
        rel = os.path.relpath(full, project)
        text = readable_text(full)
        if not text.strip():
            failed.append(rel + " (nothing left after markup strip)")
            continue
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
        prev = hashes.get(rel) or {}
        if prev.get("sha256") == digest and prev.get("notebook") == nb:
            skipped += 1
            continue
        up = os.path.join(tmpdir, os.path.basename(full) + ".txt")
        with open(up, "w", encoding="utf-8") as f:
            f.write(text)
        ok, out = bridge("add-text", "--notebook", nb, "--file", up,
                         "--title", rel)
        if ok:
            uploaded += 1
            try:
                src = json.loads(out).get("name")
            except Exception:
                src = None
            hashes[rel] = {"sha256": digest, "source": src, "notebook": nb,
                           "uploaded_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
            # Recorded after the upload lands, so a failed upload is retried next
            # sync instead of being believed.
            save_registry(reg)
        else:
            # Keep the bridge's own error text: without it a whole-notebook
            # rejection reads as "failed" with no cause (2026-12-05).
            failed.append(f"{rel} :: {(out or '').strip()[:500]}")
    reg[name]["last_sync"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    save_registry(reg)
    print(f"synced {uploaded} uploaded, {skipped} skipped (unchanged), "
          f"{len(failed)} failed -> {nb}"
          + (f" | FAILED: {'; '.join(failed)}" if failed else ""))
    # Keep the main notebook's project map current (owner 55351909).
    cmd_main()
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


def cmd_main():
    """Ensure the main notebook, rebuild the project map, upload it."""
    reg = load_registry()
    if MAIN_KEY not in reg:
        ok, out = bridge("ensure-notebook", "--title", MAIN_TITLE)
        if not ok:
            print(f"BRIDGE ERROR: {out}", file=sys.stderr)
            return 2
        reg[MAIN_KEY] = {"notebook": out.splitlines()[-1].strip(),
                         "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ",
                                                     time.gmtime()),
                         "last_sync": None, "path": None}
    nb = reg[MAIN_KEY]["notebook"]
    lines = ["# خريطة مشاريع Hermes (PROJECTS.md)", "",
             "كل مشروع مفتوح أو جارٍ، بمجلده ودفتره وآخر مزامنة.",
             "الدفتر الرئيسي هذا هو مرجع الأسئلة العامة والكلام اليومي؛",
             "مشروع جديد لا يُفتح إلا لعمل هندسي حقيقي.", ""]
    for name, e in sorted(reg.items()):
        if name == MAIN_KEY:
            continue
        repo = e.get('repo') or '(لا ريبو بعد)'
        lines.append(f"- **{name}**: folder `{e.get('path')}` - "
                     f"notebook `{e['notebook']}` - repo {repo} - "
                     f"last_sync {e.get('last_sync')} - "
                     f"status {e.get('status', 'open')}")
    if len(reg) <= 1:
        lines.append("(لا مشاريع مسجلة بعد)")
    map_path = os.path.join(os.path.dirname(REGISTRY), "PROJECTS.md")
    with open(map_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    ok, out = bridge("add-text", "--notebook", nb, "--file", map_path,
                     "--title", "PROJECTS.md")
    if not ok:
        print(f"BRIDGE ERROR: {out}", file=sys.stderr)
        return 2
    reg[MAIN_KEY]["last_sync"] = time.strftime("%Y-%m-%dT%H:%M:%SZ",
                                               time.gmtime())
    save_registry(reg)
    print(f"main notebook {nb} - PROJECTS.md synced "
          f"({len(reg) - 1} projects)")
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
    sub.add_parser("main")
    a = p.parse_args()
    if a.cmd == "sync":
        return cmd_sync(a.project)
    if a.cmd == "check":
        return cmd_check(a.project)
    if a.cmd == "notebook":
        return cmd_notebook(a.project)
    if a.cmd == "main":
        return cmd_main()
    return cmd_list()


if __name__ == "__main__":
    import argparse
    sys.exit(main())
