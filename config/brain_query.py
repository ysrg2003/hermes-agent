#!/usr/bin/env python3
"""Local dependency query - the "ask the brain first" step, with no external service.

Owner directive via main 2026-12-05: before any change the executor must ask what it
touches - which files are related, what depends on them, where exactly to edit - so it
never has to re-read a whole project and never breaks a caller it did not know about.

The NotebookLM notebook is the upper layer (asynchronous: its API has no query endpoint
yet, so nothing can block on it). This is the synchronous layer: the project's own files
are the source of truth and they are already local, so the answer is computed here.

Usage:
  python3 config/brain_query.py <project dir>                      # whole map
  python3 config/brain_query.py <project dir> --file index.html    # what touches it
  python3 config/brain_query.py <project dir> --question "عدل السعر في البطل"
  python3 config/brain_query.py <project dir> --json

Exit: 0 always when the dir exists (a query is not a test); 2 when it does not.
"""
import json
import os
import re
import sys

TEXT_EXT = {".html", ".htm", ".css", ".js", ".mjs", ".py", ".md", ".json", ".yml",
            ".yaml", ".sh", ".txt", ".svg"}
SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "dist", "build", "evidence"}

# a reference to another file: href/src/import/require/@import/url(...)
REF_PATTERNS = [
    re.compile(r"""(?:href|src)\s*=\s*["']([^"'#?]+)""", re.I),
    re.compile(r"""(?:import|from)\s+["']([^"']+)["']"""),
    re.compile(r"""require\(\s*["']([^"']+)["']\s*\)"""),
    re.compile(r"""@import\s+(?:url\()?["']?([^"')\s]+)"""),
    re.compile(r"""url\(\s*["']?([^"')]+)["']?\s*\)"""),
    re.compile(r"""fetch\(\s*["']([^"']+)["']"""),
    re.compile(r"""content\s*=\s*["']([^"']+\.(?:png|jpg|jpeg|svg|webp|xml|txt|md))""", re.I),
]
PY_IMPORT = re.compile(r"^\s*(?:from\s+([\w.]+)\s+import|import\s+([\w.]+))", re.M)
PY_SYM = re.compile(r"^\s*(?:def|class)\s+(\w+)", re.M)
JS_SYM = re.compile(r"^\s*(?:export\s+)?(?:async\s+)?(?:function|const|let|var|class)\s+(\w+)", re.M)
PY_CALL = re.compile(r"\b(\w+)\s*\(")
JS_CALL = re.compile(r"\b(\w+)\s*\(")


def walk(root):
    out = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".")]
        for fn in filenames:
            if os.path.splitext(fn)[1].lower() in TEXT_EXT:
                out.append(os.path.join(dirpath, fn))
    return sorted(out)


def rel(root, p):
    return os.path.relpath(p, root).replace(os.sep, "/")


def read(p):
    try:
        return open(p, encoding="utf-8", errors="replace").read()
    except OSError:
        return ""


def resolve(root, base_dir, target):
    """Turn a reference into a project-relative file if it points at one."""
    if not target or target.startswith(("http://", "https://", "//", "data:", "mailto:", "#")):
        return None
    t = target.split("?")[0].split("#")[0]
    for cand in (os.path.normpath(os.path.join(base_dir, t)),
                 os.path.normpath(os.path.join(root, t.lstrip("/")))):
        if os.path.isfile(cand):
            return rel(root, cand)
    return None


def main():
    args = sys.argv[1:]
    if not args:
        print("usage: brain_query.py <project dir> [--file F] [--question Q] [--json]")
        return 2
    root = args[0]
    if not os.path.isdir(root):
        print(f"no such project dir: {root}")
        return 2
    want_file = args[args.index("--file") + 1] if "--file" in args else ""
    question = args[args.index("--question") + 1] if "--question" in args else ""
    as_json = "--json" in args

    files = walk(root)
    text = {rel(root, p): read(p) for p in files}
    deps = {f: set() for f in text}        # f -> files it references
    refs = {}                              # (f, line) -> list of targets
    symbols = {}                           # symbol -> [(file, line)]
    for f, body in text.items():
        base = os.path.dirname(os.path.join(root, f))
        for i, line in enumerate(body.splitlines(), 1):
            hits = []
            for pat in REF_PATTERNS:
                for m in pat.finditer(line):
                    r = resolve(root, base, m.group(1))
                    if r and r != f:
                        hits.append(r)
            for mod in PY_IMPORT.findall(line):
                name = (mod[0] or mod[1]).split(".")[0]
                for cand in (name + ".py", os.path.join(name, "__init__.py")):
                    r = resolve(root, base, cand)
                    if r and r != f:
                        hits.append(r)
            if hits:
                deps[f].update(hits)
                refs[(f, i)] = sorted(set(hits))
        for m in list(PY_SYM.finditer(body)) + list(JS_SYM.finditer(body)):
            symbols.setdefault(m.group(1), []).append((f, body[:m.start()].count("\n") + 1))

    # weak edges: a file's own name mentioned anywhere in another file. Without this a
    # page that only names og-image.png in a meta tag or in prose looks unrelated to it.
    base_of = {f: os.path.basename(f) for f in text}
    for f, body in text.items():
        for g, bn in base_of.items():
            if g == f or not bn or bn not in body:
                continue
            deps[f].add(g)
            for i, line in enumerate(body.splitlines(), 1):
                if bn in line:
                    refs.setdefault((f, i), [])
                    if g not in refs[(f, i)]:
                        refs[(f, i)].append(g)

    rev = {f: set() for f in text}
    for f, targets in deps.items():
        for t in targets:
            rev.setdefault(t, set()).add(f)

    def touch(target):
        """Everything a change to `target` reaches: deps, dependents, symbols, lines."""
        t = target.replace("\\", "/").lstrip("./")
        if t not in text:
            matches = [f for f in text if f.endswith(t) or t in f]
            t = matches[0] if matches else t
        base = os.path.basename(t)
        stem = os.path.splitext(base)[0]
        out = {"file": t, "depends_on": sorted(deps.get(t, [])),
               "depended_by": sorted(rev.get(t, [])),
               "symbols": {s: v for s, v in symbols.items() if any(x[0] == t for x in v)},
               "referenced_at": [], "callers": [], "also_change": []}
        for (f, line), targets in refs.items():
            if t in targets:
                out["referenced_at"].append({"file": f, "line": line})
        # who calls the symbols this file defines
        mine = [s for s, v in symbols.items() if any(x[0] == t for x in v)]
        for s in mine:
            for f, body in text.items():
                if f == t:
                    continue
                for i, line in enumerate(body.splitlines(), 1):
                    if re.search(rf"\b{re.escape(s)}\s*\(", line) and not re.match(r"\s*(def|class)\b", line):
                        out["callers"].append({"symbol": s, "file": f, "line": i})
        # files that must change together: shared references in both directions
        out["also_change"] = sorted(set(out["depended_by"]) | set(out["depends_on"]))
        return out

    if question and not want_file:
        # naive but honest: pick the files whose name or symbols the question mentions
        words = [w for w in re.findall(r"[\w\u0600-\u06FF.-]{3,}", question)]
        scored = []
        for f, body in text.items():
            score = 0
            for w in words:
                if w.lower() in f.lower():
                    score += 3
                score += len(re.findall(re.escape(w), body, re.I))
            if score:
                scored.append((score, f))
        scored.sort(reverse=True)
        # A confident match only. Guessing a file for a question that mentions nothing in
        # the project would send the executor to the wrong place, which is worse than
        # saying "no match" and showing the map.
        if not scored or scored[0][0] < 4:
            print("# مفيش تطابق واثق للسؤال - الخريطة الكاملة:")
            for f in text:
                if deps[f] or rev.get(f):
                    print(f"{f}  -> {', '.join(sorted(deps[f]))}  <- {', '.join(sorted(rev.get(f, [])))}")
            return 0
        want_file = scored[0][1]

    if want_file:
        rep = touch(want_file)
        if as_json:
            print(json.dumps(rep, ensure_ascii=False, indent=1))
            return 0
        print(f"# خريطة التبعيات: {rep['file']}")
        print(f"بيعتمد على: {', '.join(rep['depends_on']) or '-'}")
        print(f"بيعتمد عليه (هيتأثر): {', '.join(rep['depended_by']) or '-'}")
        print(f"لازم يتعدل معاه: {', '.join(rep['also_change']) or '-'}")
        if rep["symbols"]:
            print("الرموز اللي فيه: " + ", ".join(f"{s}:{v[0][1]}" for s, v in rep["symbols"].items()))
        if rep["referenced_at"]:
            print("مذكور في: " + ", ".join(f"{r['file']}:{r['line']}" for r in rep["referenced_at"][:12]))
        if rep["callers"]:
            print("بينده رموزه: " + ", ".join(f"{c['symbol']} في {c['file']}:{c['line']}" for c in rep["callers"][:12]))
        print(f"# {len(text)} ملف مفهرس")
        return 0

    if as_json:
        print(json.dumps({f: {"depends_on": sorted(deps[f]), "depended_by": sorted(rev.get(f, []))}
                          for f in text}, ensure_ascii=False, indent=1))
        return 0
    print(f"# {len(text)} ملف مفهرس في {root}")
    for f in text:
        if deps[f] or rev.get(f):
            print(f"{f}")
            if deps[f]:
                print(f"  -> {', '.join(sorted(deps[f]))}")
            if rev.get(f):
                print(f"  <- {', '.join(sorted(rev[f]))}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
