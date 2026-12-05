#!/usr/bin/env python3
"""Turn a failing line into a generic public technical question for google.com/ai.

  python3 config/ask_query.py "<failing line or short problem text>"

Rules (owner hardening via main, 2026-12-05): a query is a generic public technical question only.
Never raw failure lines, private task text, URLs, paths, account names, tokens or emails. This script
strips those and keeps the technical core (check name, metric, numbers, technology words). It exits 3
and prints nothing if the result would still carry something unsafe: write the question by hand then.
"""
import re, sys

SECRET = re.compile(r"(gh[pousr]_[A-Za-z0-9]{20,}|github_pat_\w+|sk-[A-Za-z0-9]{16,}|AIza[0-9A-Za-z_\-]{20,}|"
                    r"eyJ[A-Za-z0-9_\-]{20,}|[A-Fa-f0-9]{32,}|(?i:bearer|token|password|secret|api[_-]?key)\s*[:=]\s*\S+)")

def sanitize(text: str):
    t = text
    if SECRET.search(t):
        return None
    t = re.sub(r"\[[^\]]*\]", " ", t)                        # [raw values] first
    t = re.sub(r"https?://\S+", " ", t)
    t = re.sub(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b", " ", t)
    t = re.sub(r"(?<!\w)(/[\w.\-]+){2,}/?", " ", t)          # unix paths
    t = re.sub(r"\b[\w\-]+/[\w\-]+\b(?=\s|$)", " ", t)       # owner/repo
    t = re.sub(r"^\s*(FAIL|WARN|PASS)\s+", "", t)
    t = t.replace("[", " ").replace("]", " ")
    t = re.sub(r"\s+", " ", t).strip(" -:|")
    return t or None

def main():
    if len(sys.argv) < 2:
        print(__doc__); return 2
    s = sanitize(" ".join(sys.argv[1:]))
    if not s or len(s) < 8:
        return 3
    print(f"In web development: how do I fix this check failure, with concrete steps and a short code example? Check: {s}")
    return 0

if __name__ == "__main__":
    sys.exit(main())
