#!/usr/bin/env python3
"""Copy a live SQLite database into a file that is safe to commit.

Why not just copy the file: SQLite in WAL mode keeps committed transactions in the -wal sidecar
until a checkpoint folds them into the main file. Copying state.db alone can therefore miss the
most recent committed turns - and copying state.db with its sidecars makes `git add` trip over a
file that vanishes mid-add, which is how the vault sync silently stopped pushing on 2026-12-14.

The online backup API reads through the WAL and produces one consistent file, safe against a
writer that is running at the time, with no checkpoint and no downtime.

  python3 config/db_snapshot.py --source .hermes-memory/state.db --dest /tmp/vault/state.db
"""
import argparse
import os
import sqlite3
import sys
import time


def snapshot(source, dest, timeout=30.0):
    """(pages, bytes) copied, or raises. Writes dest atomically via a temp file beside it."""
    if not os.path.isfile(source):
        raise FileNotFoundError(source)
    tmp = dest + ".tmp-%d" % os.getpid()
    src = sqlite3.connect("file:%s?mode=ro" % source, uri=True, timeout=timeout)
    try:
        # A live writer may hold the write lock; the backup API waits rather than failing fast.
        out = sqlite3.connect(tmp)
        try:
            src.backup(out)
            pages = out.execute("PRAGMA page_count").fetchone()[0]
            out.execute("PRAGMA journal_mode=DELETE")  # the copy carries no sidecars of its own
        finally:
            out.close()
    finally:
        src.close()
    os.replace(tmp, dest)
    return pages, os.path.getsize(dest)


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", default=".hermes-memory/state.db")
    ap.add_argument("--dest", required=True)
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args(argv[1:])
    try:
        pages, size = snapshot(a.source, a.dest)
    except Exception as exc:
        print("db snapshot FAILED (%s): %s" % (type(exc).__name__, exc))
        return 1
    if not a.quiet:
        print("db snapshot: %s -> %s pages=%d bytes=%d at %s"
              % (a.source, a.dest, pages, size,
                 time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
