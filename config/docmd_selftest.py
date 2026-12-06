"""Run the docmd hook on real files, the way the gateway calls it.

usage: python3 config/docmd_selftest.py REAL.pdf [LONG.txt]
Prints what the model would receive (note text), then reads two sections of the
converted file the way the model is told to (sed -n style) to show chunk reads.
"""
import importlib.util
import os
import re
import sys
import types

here = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("docmd", os.path.join(here, "plugins", "docmd", "__init__.py"))
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

try:
    import markitdown
    print("SELFTEST interpreter=%s markitdown=importable" % sys.executable)
except Exception as exc:
    print("SELFTEST interpreter=%s markitdown=not importable (%s)" % (sys.executable, type(exc).__name__))


def show_chunks(note):
    m = re.search(r"Converted once to Markdown: (\S+)", note)
    if not m:
        print("SELFTEST no md path in note")
        return
    path = m.group(1)
    lines = open(path, encoding="utf-8").read().splitlines()
    for a, b in ((1, 12), (len(lines) // 2, len(lines) // 2 + 11)):
        print("SELFTEST chunk read %s lines %d-%d:" % (os.path.basename(path), a, b))
        for l in lines[a - 1:b]:
            print("  | " + l[:110])


def run(label, event):
    before = len(event.text)
    res = mod.on_dispatch(event=event, gateway=None, session_store=None)
    if not res:
        print("SELFTEST %s: hook returned None (message unchanged)" % label)
        return
    new = res["text"]
    print("SELFTEST %s: action=%s text %d -> %d chars; media_urls left=%s" % (
        label, res["action"], before, len(new), event.media_urls))
    print("----- text the model receives -----")
    print(new)
    print("----- end -----")
    show_chunks(new)


pdf = sys.argv[1]
ev = types.SimpleNamespace(text="لخّص لي الملف ده", media_urls=[pdf], media_types=["application/pdf"])
run("pdf attachment", ev)
if len(sys.argv) > 2:
    big = open(sys.argv[2], encoding="utf-8", errors="replace").read()
    run("huge paste", types.SimpleNamespace(text=big, media_urls=[], media_types=[]))
