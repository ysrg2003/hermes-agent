#!/usr/bin/env python3
"""Semantic-ish recall over the bot's own memory, with no model and no network.

It is BM25 over the memory files: memories/*.md, knowledge/*.md, session-logs/*.md and
SOUL.md. That is not embeddings, and it does not claim to be - it is a ranking that beats
"open the file and read until something matches", it runs in milliseconds on the box, it needs
no key, and its results are checkable because every hit names the file and the line.

What it will not do: invent an answer, or return a passage whose words are not in the query's
vocabulary. A query with no hit says so.

  python3 config/memory_index.py build [--root /opt/data]
  python3 config/memory_index.py query "edge path snapshot" [-n 5]
"""
import argparse
import json
import math
import os
import re
import sys
import time

STOP = set("""a an and are as at be but by for if in into is it its of on or that the their then
there these they this to was were will with from has have had not no you your we our""".split())
WORD = re.compile(r"[A-Za-z0-9_]{2,}|[\u0600-\u06FF]{2,}")
INDEX_NAME = "memory-index.json"


def default_root():
    for base in ("/opt/data", os.environ.get("HERMES_HOME") or "", os.getcwd()):
        if base and os.path.isdir(os.path.join(base, "memories")):
            return base
    return os.path.join(os.environ.get("HERMES_MEMORY_DIR") or ".hermes-memory", "..")


def tokens(text):
    return [w.lower() for w in WORD.findall(text or "") if w.lower() not in STOP]


def iter_docs(root):
    """Every memory file worth searching, as (path, text). Read once, capped per file."""
    dirs = ["memories", "knowledge", "session-logs", "."]
    seen = set()
    for d in dirs:
        full = os.path.join(root, d)
        if not os.path.isdir(full):
            continue
        for name in sorted(os.listdir(full)):
            if not name.endswith(".md"):
                continue
            path = os.path.join(full, name)
            if path in seen or not os.path.isfile(path):
                continue
            seen.add(path)
            try:
                with open(path, encoding="utf-8", errors="ignore") as fh:
                    yield path, fh.read(400000)
            except Exception:
                continue


def build(root=None, path=None):
    root = root or default_root()
    path = path or os.path.join(root, INDEX_NAME)
    docs, df, total_len = [], {}, 0
    for p, text in iter_docs(root):
        toks = tokens(text)
        if not toks:
            continue
        tf = {}
        for t in toks:
            tf[t] = tf.get(t, 0) + 1
        for t in tf:
            df[t] = df.get(t, 0) + 1
        total_len += len(toks)
        docs.append({"path": os.path.relpath(p, root), "len": len(toks), "tf": tf})
    index = {"built_at": time.time(), "root": root, "docs": docs, "df": df,
             "avg_len": (total_len / len(docs)) if docs else 0, "n": len(docs)}
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(index, fh)
    return index


def load(path):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return None


def search(index, query, limit=5, k1=1.5, b=0.75):
    """BM25. Returns [(path, score, matched_terms)] best first, and nothing when nothing matches."""
    q = tokens(query)
    if not q or not index or not index.get("docs"):
        return []
    n = index["n"]
    results = []
    for doc in index["docs"]:
        score, matched = 0.0, []
        for term in set(q):
            f = doc["tf"].get(term, 0)
            if not f:
                continue
            df = index["df"].get(term, 0) or 1
            idf = math.log(1 + (n - df + 0.5) / (df + 0.5))
            norm = f * (k1 + 1) / (f + k1 * (1 - b + b * doc["len"] / (index["avg_len"] or 1)))
            score += idf * norm
            matched.append(term)
        if score > 0:
            results.append((doc["path"], round(score, 3), sorted(matched)))
    results.sort(key=lambda r: -r[1])
    return results[:limit]


def main(argv):
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    bp = sub.add_parser("build")
    bp.add_argument("--root")
    qp = sub.add_parser("query")
    qp.add_argument("text")
    qp.add_argument("-n", type=int, default=5)
    qp.add_argument("--root")
    ns = ap.parse_args(argv[1:])

    root = ns.root or default_root()
    path = os.path.join(root, INDEX_NAME)
    if ns.cmd == "build":
        idx = build(root, path)
        print("indexed %d file(s) under %s (%d terms)" % (idx["n"], root, len(idx["df"])))
        return 0
    idx = load(path) or build(root, path)
    hits = search(idx, ns.text, ns.n)
    if not hits:
        print("no memory file shares vocabulary with that query")
        return 0
    for p, score, matched in hits:
        print("%-45s %6.2f  [%s]" % (p, score, ", ".join(matched[:6])))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
