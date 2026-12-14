#!/usr/bin/env python3
"""Offline proofs for the BM25 memory index. No network, no model."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import memory_index as M  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else " " + str(detail)))
    if not cond:
        FAILS.append(name)


with tempfile.TemporaryDirectory() as root:
    os.makedirs(os.path.join(root, "memories"))
    os.makedirs(os.path.join(root, "knowledge"))
    open(os.path.join(root, "memories", "soul.md"), "w").write("Yousef wants fast answers.")
    open(os.path.join(root, "knowledge", "edge.md"), "w").write(
        "The edge snapshot proves continuity with a watermark before it answers.")
    open(os.path.join(root, "knowledge", "voice.md"), "w").write(
        "Voice notes are transcribed locally by faster-whisper.")
    open(os.path.join(root, "knowledge", "notes.txt"), "w").write("not markdown, not indexed")

    idx = M.build(root, os.path.join(root, M.INDEX_NAME))
    check("only markdown is indexed", idx["n"] == 3, idx["n"])
    check("the index records its term count", len(idx["df"]) > 5)

    hits = M.search(idx, "snapshot watermark continuity")
    check("the right file ranks first", hits and hits[0][0] == "knowledge/edge.md", hits)
    check("the matched terms are reported", hits and set(hits[0][2]) >= {"snapshot", "watermark"}, hits)

    voice = M.search(idx, "voice transcription whisper")
    check("voice query finds the voice file first", voice and voice[0][0] == "knowledge/voice.md", voice)

    none = M.search(idx, "zebra quantum bicycle")
    check("no shared vocabulary returns nothing, not a nearest guess", none == [], none)

    check("an empty query returns nothing", M.search(idx, "") == [])
    check("a missing index returns nothing instead of raising", M.search(None, "snapshot") == [])

print()
if FAILS:
    print("%d FAILED: %s" % (len(FAILS), ", ".join(FAILS)))
    sys.exit(1)
print("all cases pass")
