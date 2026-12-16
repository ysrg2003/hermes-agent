"""Rewrite a stored per-chat model that names a withdrawn model, before the gateway starts.

Why: the gateway remembers the model a chat last switched to (/model), and that memory outlives
every boot. When it names a model the provider has withdrawn, the first thing every ordinary
message does is call it, get a 404, and print a fallback notice into the chat - which is exactly
what he saw twice on 2026-12-15 while our router config no longer contained the id at all.

This runs inside the container, before `hermes gateway run`, and rewrites such a value to the
router alias. It is idempotent and it always says what it did:
  chat model rewrite: <n> stored model(s) replaced -> build-model (ids: ...)
  chat model rewrite: none found (scanned <files> files, <databases> databases)
"""
import argparse
import json
import os
import sqlite3
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

TARGET = os.environ.get("HERMES_CHAT_MODEL_TARGET", "build-model")


def dead_ids():
    """Bare model ids the registry calls withdrawn, provider ignored."""
    try:
        import model_registry as R
    except Exception:
        return set()
    ids = set()
    for prov, seed in (getattr(R, "SEED", {}) or {}).items():
        for m in (seed.get("dead") or []):
            ids.add(str(m))
    try:
        data = R.load()
        for key in (data.get("dead") or {}):
            ids.add(str(key).split("|")[-1])
        for prov, entry in (data.get("providers") or {}).items():
            for m in (entry.get("models") or []):
                if R.is_dead(data, prov, m):
                    ids.add(str(m))
    except Exception:
        pass
    return ids


def published_ids():
    """Every id the router actually publishes right now: aliases and model names.

    Owner via main 2026-12-16: a stored per-chat model must never be an id the router does not
    publish. The dead-id list could not catch `light-20` because nothing calls it dead - it is a
    tier alias this build never published - so every message paid a fallback and printed a
    notice into his chat. The rule is now the positive one: if the stored id is not in the
    published list, it is not a model this bot can serve, and it gets rewritten.
    """
    out = set()
    for path in ("/tmp/dynamic_router.yaml", "knowledge/dynamic_router.yaml"):
        try:
            with open(path, encoding="utf-8") as f:
                for line in f:
                    line = line.split("#", 1)[0].strip()
                    if "model_name:" in line:
                        name = line.split("model_name:", 1)[1].strip().strip("\"'")
                        if name:
                            out.add(name)
        except Exception:
            continue
    try:
        with open("knowledge/model_cache.json", encoding="utf-8") as f:
            data = json.load(f)
        for row in data.get("valid", []):
            if len(row) >= 2:
                out.add(str(row[1]))
    except Exception:
        pass
    # Aliases this build always serves, whatever the router file says.
    out.update({"build-model", "light-model", "fast-model", "heavy-model"})
    return out


def roots():
    out = []
    for base in (os.environ.get("HERMES_HOME"), os.path.expanduser("~"), "/opt/data"):
        if base and os.path.isdir(base):
            for sub in (os.path.join(base, ".hermes"), base):
                if os.path.isdir(sub) and sub not in out:
                    out.append(sub)
    return out


def rewrite_json(path, ids, hits, published=frozenset()):
    try:
        if os.path.getsize(path) > 4_000_000:
            return
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        return
    changed = []

    def walk(node, key=""):
        if isinstance(node, dict):
            return {k: walk(v, k) for k, v in node.items()}
        if isinstance(node, list):
            return [walk(v, key) for v in node]
        if isinstance(node, str):
            # Only values under a model key, never any string in the file: an unrelated string
            # that happens to look like an id must not be rewritten.
            k = (key or "").lower()
            if k == "model" or k.endswith("_model") or k == "default_model":
                bare = node.split("/")[-1]
                if bare and (bare in ids or (published and bare not in published)):
                    changed.append(node)
                    return TARGET
        return node

    out = walk(data)
    if not changed:
        return
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=2)
        hits.append((path, changed))
    except Exception:
        pass


def rewrite_db(path, ids, hits):
    """Rewrite model columns in a SQLite file. A .db name does not make a file a database.

    The container's memory dir carries files that end in .db and are not SQLite at all, and a
    sqlite3.DatabaseError there killed the whole scan on the first boot that ran this (it
    printed a traceback instead of the line the boot log needs). Nothing here may abort the
    scan: an unreadable file is skipped and the summary still prints.
    """
    try:
        con = sqlite3.connect(path, timeout=5)
        con.execute("PRAGMA busy_timeout=5000")
    except Exception:
        return
    try:
        tables = [r[0] for r in con.execute(
            "SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
        for table in tables:
            try:
                cols = [r[1] for r in con.execute('PRAGMA table_info("%s")' % table)]
            except Exception:
                continue
            for col in cols:
                if "model" not in col.lower():
                    continue
                for mid in ids:
                    try:
                        cur = con.execute(
                            'UPDATE "%s" SET "%s"=? WHERE "%s"=?' % (table, col, col),
                            (TARGET, mid))
                    except Exception:
                        continue
                    if cur.rowcount:
                        hits.append(("%s:%s.%s" % (path, table, col), [mid] * cur.rowcount))
        con.commit()
    except Exception:
        return
    finally:
        try:
            con.close()
        except Exception:
            pass


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", action="append", default=None)
    args = ap.parse_args(argv)
    ids = dead_ids()
    published = published_ids()
    # Rewrite when a stored model is dead OR is not published at all. With neither list there is
    # nothing to compare against, and saying so beats scanning blind.
    if not ids and not published:
        print("chat model rewrite: no dead-id or published-model list available, nothing scanned")
        return 0
    hits, files, dbs = [], 0, 0
    for root in (args.root or roots()):
        for base, dirs, names in os.walk(root):
            dirs[:] = [d for d in dirs if d not in (".git", "workspace", "node_modules")]
            for name in names:
                path = os.path.join(base, name)
                try:
                    if name.endswith(".json"):
                        files += 1
                        rewrite_json(path, ids, hits, published)
                    elif name.endswith(".db") or name.endswith(".sqlite"):
                        dbs += 1
                        rewrite_db(path, ids, hits)
                except Exception:
                    continue
    if not hits:
        print("chat model rewrite: none found (scanned %d files, %d databases)" % (files, dbs))
        return 0
    replaced = []
    for where, ids_hit in hits:
        replaced.extend(ids_hit)
    print("chat model rewrite: %d stored model(s) replaced -> %s (ids: %s; in %s)"
          % (len(replaced), TARGET, ", ".join(sorted(set(replaced))),
             ", ".join(sorted(set(w for w, _ in hits)))))
    return 0


if __name__ == "__main__":
    sys.exit(main())
