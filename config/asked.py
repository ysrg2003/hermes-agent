#!/usr/bin/env python3
"""knowledge/asked lookup, so nothing is asked twice.

  python3 config/asked.py find <words...>   print matching files (best first); exit 0 if any, 1 if none
  python3 config/asked.py list              print every topic with its date
  python3 config/asked.py template <slug>   print an empty entry to fill after asking google.com/ai
"""
import glob, os, re, sys

D = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "knowledge", "asked")

def files():
    return sorted(f for f in glob.glob(os.path.join(D, "*.md")) if not f.endswith("README.md"))

def main():
    a = sys.argv[1:]
    if not a: print(__doc__); return 2
    if a[0] == "list":
        for f in files():
            t = open(f, encoding="utf-8").read()
            m = re.search(r"Asked:\s*(\d{4}-\d{2}-\d{2})", t)
            print(f"{os.path.basename(f)}  {m.group(1) if m else '?'}")
        return 0
    if a[0] == "template":
        slug = a[1] if len(a) > 1 else "topic"
        print(f"# Asked: {slug}\n\nTopic keywords: \nAsked: YYYY-MM-DD via google.com/ai (AI Mode), no secrets or account details.\nTrigger: \nCaveat: \n\n## Question\n\n## Answer, distilled\n\n## How we apply it\n")
        return 0
    if a[0] == "find":
        STOP = {"fail", "pass", "warn", "max", "the", "and", "page", "check"}
        words = [w.lower() for w in a[1:] if len(w) > 2 and w.lower() not in STOP and not w.replace(".", "").isdigit()]
        scored = []
        for f in files():
            low = open(f, encoding="utf-8").read().lower()
            n = sum(1 for w in words if w in low)
            if n: scored.append((n, f))
        for n, f in sorted(scored, reverse=True)[:5]:
            print(f"{n} words  knowledge/asked/{os.path.basename(f)}")
        return 0 if scored else 1
    print(__doc__); return 2

if __name__ == "__main__":
    sys.exit(main())
