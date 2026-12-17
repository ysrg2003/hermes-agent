"""docmd: documents and huge pastes become a .md file plus a short outline.

Runs as a pre_gateway_dispatch hook, once per inbound message, before the model
sees anything. For each attached document it converts the file once to Markdown
(MarkItDown first, pdftotext / pandoc as fallback) and rewrites the message text to
a short note: path, size, page count, a preview and an outline with line numbers.
The model then reads only the sections it needs. A huge pasted message is written
to a .md file the same way. The routing and the config are not touched here.

Every decision prints one line starting with "docmd:" (stdout, so it lands in the
gateway log) and is appended to $HERMES_HOME/session-logs/docmd.log.
"""
import logging
import os
import re
import shutil
import subprocess
import sys
import time

log = logging.getLogger("docmd")

HOME = os.environ.get("HERMES_HOME") or os.path.join(os.path.expanduser("~"), ".hermes")
OUT_DIR = os.path.join(HOME, "cache", "docs_md")
LOGF = os.path.join(HOME, "session-logs", "docmd.log")
HUGE_CHARS = int(os.environ.get("DOCMD_HUGE_CHARS", "20000"))
CONVERT_TIMEOUT = int(os.environ.get("DOCMD_TIMEOUT", "120"))
DOC_EXT = {".pdf", ".docx", ".doc", ".xlsx", ".xls", ".pptx", ".ppt", ".html",
           ".htm", ".txt", ".md", ".csv", ".json", ".xml", ".epub", ".rtf", ".log"}
TEXT_EXT = {".txt", ".md", ".csv", ".json", ".xml", ".log"}


def _note(line):
    line = "docmd: " + line
    try:
        # STDERR, never stdout (owner via main 2026-12-17). A plugin's stdout is the CLI's answer
        # channel: the boot canary's note ("docmd: boot canary: file=... md=docmd-canary-...md")
        # was arriving inside every one-shot reply, which is what plain-prompt caught at 08:07Z.
        print(line, file=sys.stderr, flush=True)
    except Exception:
        pass
    try:
        os.makedirs(os.path.dirname(LOGF), exist_ok=True)
        with open(LOGF, "a", encoding="utf-8") as fh:
            fh.write(time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()) + " " + line + "\n")
    except Exception:
        pass


def _run(cmd, timeout=None):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, errors="replace",
                           timeout=timeout or CONVERT_TIMEOUT)
        if p.returncode == 0 and p.stdout.strip():
            return p.stdout
    except Exception as exc:
        log.debug("docmd cmd %s failed: %s", cmd[0], exc)
    return None


def _xlsx_fallback(path):
    try:
        import openpyxl
    except Exception:
        return None
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    out = []
    for ws in wb.worksheets:
        out.append("## Sheet: %s\n" % ws.title)
        for row in ws.iter_rows(values_only=True):
            cells = ["" if c is None else str(c) for c in row]
            if any(cells):
                out.append("| " + " | ".join(cells) + " |")
        out.append("")
    return "\n".join(out)


def convert(path):
    """Return (markdown, engine) or (None, reason)."""
    ext = os.path.splitext(path)[1].lower()
    if ext in TEXT_EXT:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            return fh.read(), "plain-text"
    try:
        from markitdown import MarkItDown  # type: ignore
        res = MarkItDown().convert(path)
        txt = getattr(res, "text_content", None) or getattr(res, "markdown", None)
        if txt and txt.strip():
            return txt, "markitdown-lib"
    except Exception as exc:
        log.debug("docmd markitdown lib unavailable: %s", exc)
    exe = shutil.which("markitdown")
    for cmd, name in (([exe, path] if exe else None, "markitdown-cli"),
                      (["python3", "-m", "markitdown", path], "markitdown-py3")):
        if cmd:
            out = _run(cmd)
            if out:
                return out, name
    if ext == ".pdf" and shutil.which("pdftotext"):
        out = _run(["pdftotext", "-layout", path, "-"])
        if out:
            return out, "pdftotext-fallback"
    if ext in (".docx", ".pptx", ".html", ".htm", ".rtf", ".epub", ".doc") and shutil.which("pandoc"):
        out = _run(["pandoc", "-t", "gfm", "--wrap=none", path])
        if out:
            return out, "pandoc-fallback"
    if ext in (".xlsx", ".xls"):
        out = _xlsx_fallback(path)
        if out:
            return out, "openpyxl-fallback"
    return None, "no converter produced text"


def _pages(path, md):
    ext = os.path.splitext(path)[1].lower()
    if ext == ".pdf" and shutil.which("pdfinfo"):
        out = _run(["pdfinfo", path], 30)
        m = re.search(r"^Pages:\s+(\d+)", out or "", re.M)
        if m:
            return int(m.group(1))
    if ext == ".pptx":
        n = len(re.findall(r"<!-- Slide number", md))
        return n or None
    return None


def _outline(md, maxn=40):
    lines = md.splitlines()
    heads = [(i + 1, l.strip()) for i, l in enumerate(lines) if re.match(r"^#{1,4}\s+\S", l)]
    if len(heads) >= 3:
        step = max(1, len(heads) // maxn + (1 if len(heads) % maxn else 0))
        return ["L%d: %s" % (n, t[:90]) for n, t in heads[::step][:maxn]]
    out = []
    block = max(100, len(lines) // maxn + 1)
    for n in range(0, len(lines), block):
        seg = next((s.strip() for s in lines[n:n + block] if s.strip()), "")
        out.append("L%d: %s" % (n + 1, seg[:90]))
    return out[:maxn]


def _preview(md, n=900):
    return re.sub(r"\s+", " ", md[:n * 2]).strip()[:n]


def _write_md(md, stem):
    os.makedirs(OUT_DIR, exist_ok=True)
    stem = re.sub(r"[^A-Za-z0-9._-]+", "_", stem)[:60] or "doc"
    path = os.path.join(OUT_DIR, "%s_%d.md" % (stem, int(time.time())))
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(md)
    return path


def _note_block(title, mdpath, md, engine, pages):
    lines = md.count("\n") + 1
    parts = [title,
             "Converted once to Markdown: %s" % mdpath,
             "Size: %d chars, %d lines%s. Engine: %s." % (
                 len(md), lines, (", %d pages" % pages) if pages else "", engine),
             "Preview of the start: " + _preview(md),
             "Outline (line numbers):"]
    parts += ["  " + o for o in _outline(md)]
    parts.append("The full text is NOT in this message. Read only the sections you need, about "
                 "150 lines at a time: sed -n 'START,ENDp' FILE, or read_file with offset and "
                 "limit; use grep -n to find a term. Summarize from what you read and say which "
                 "line ranges you used. Never cat the whole file.")
    return "\n".join(parts)


def _drop_media(event, idx):
    for attr in ("media_urls", "media_types"):
        lst = getattr(event, attr, None)
        if isinstance(lst, list) and idx < len(lst):
            try:
                del lst[idx]
            except Exception:
                pass


def on_dispatch(event=None, gateway=None, session_store=None, **kwargs):
    try:
        text = getattr(event, "text", "") or ""
        urls = list(getattr(event, "media_urls", None) or [])
        blocks = []
        done = []
        for i, p in enumerate(urls):
            if not isinstance(p, str) or not os.path.isfile(p):
                continue
            ext = os.path.splitext(p)[1].lower()
            if ext not in DOC_EXT:
                continue
            t0 = time.time()
            md, engine = convert(p)
            name = os.path.basename(p)
            if not md:
                _note("convert FAILED file=%s reason=%s (left untouched)" % (name, engine))
                continue
            mdpath = _write_md(md, os.path.splitext(name)[0])
            pages = _pages(p, md)
            blocks.append(_note_block("[Document received: %s, %d KB]" % (name, os.path.getsize(p) // 1024),
                                      mdpath, md, engine, pages))
            _note("converted file=%s engine=%s in=%dKB md=%d chars lines=%d pages=%s secs=%.1f -> %s" % (
                name, engine, os.path.getsize(p) // 1024, len(md), md.count("\n") + 1, pages,
                time.time() - t0, mdpath))
            done.append(i)
        if blocks:
            for i in reversed(done):
                _drop_media(event, i)
            cut = re.search(r"\n?\[Content of ", text)
            caption = text[:cut.start()] if cut else text
            if len(caption) > HUGE_CHARS:
                caption = caption[:1000]
            new = (caption.strip() + "\n\n" if caption.strip() else "") + "\n\n".join(blocks)
            _note("rewrote message: %d chars -> %d chars" % (len(text), len(new)))
            return {"action": "rewrite", "text": new}
        if len(text) > HUGE_CHARS and not text.lstrip().startswith("/"):
            mdpath = _write_md(text, "paste")
            new = _note_block("[Long message: %d chars moved to a file]" % len(text), mdpath, text,
                              "pasted-text", None)
            _note("long message %d chars -> %s; rewrote to %d chars" % (len(text), mdpath, len(new)))
            return {"action": "rewrite", "text": new}
    except Exception as exc:
        _note("hook error (message passed through unchanged): %r" % (exc,))
    return None


def _synthetic_pdf(pages=4):
    """A tiny valid multi-page PDF with invented text only (no user data)."""
    objs = []
    kids = " ".join("%d 0 R" % (4 + 2 * i) for i in range(pages))
    objs.append("<< /Type /Catalog /Pages 2 0 R >>")
    objs.append("<< /Type /Pages /Kids [%s] /Count %d >>" % (kids, pages))
    objs.append("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    for i in range(pages):
        body = "BT /F1 12 Tf 72 720 Td (Synthetic canary page %d. Invented text, no user data.) Tj ET" % (i + 1)
        objs.append("<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents %d 0 R "
                    "/Resources << /Font << /F1 3 0 R >> >> >>" % (5 + 2 * i))
        objs.append("<< /Length %d >>\nstream\n%s\nendstream" % (len(body), body))
    out = "%PDF-1.4\n"
    offs = []
    for n, o in enumerate(objs, 1):
        offs.append(len(out))
        out += "%d 0 obj\n%s\nendobj\n" % (n, o)
    xref = len(out)
    out += "xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    for o in offs:
        out += "%010d 00000 n \n" % o
    out += "trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)
    return out.encode("latin-1")


def _boot_canary():
    """Privacy canary (owner via main 2026-12-06): documents must never be copied to the vault.
    Writes invented files where Hermes caches attachments (cache/documents) and where this plugin
    writes its .md (cache/docs_md), converts a synthetic 4-page PDF, and logs filenames, sizes and
    timings only. The vault sync excludes /cache/, so these names must be absent from every vault
    commit; the check is by filename."""
    try:
        tag = time.strftime("%H%M%S", time.gmtime())
        docs = os.path.join(HOME, "cache", "documents")
        os.makedirs(docs, exist_ok=True)
        pdf = os.path.join(docs, "docmd-canary-%s.pdf" % tag)
        with open(pdf, "wb") as fh:
            fh.write(_synthetic_pdf(4))
        t0 = time.time()
        md, engine = convert(pdf)
        if not md:
            _note("boot canary: conversion produced nothing for docmd-canary-%s.pdf (%s)" % (tag, engine))
            return
        mdpath = _write_md(md, "docmd-canary-%s" % tag)
        _note("boot canary: file=%s pages=%s chars=%d engine=%s secs=%.1f md=%s loaded_from=%s" % (
            os.path.basename(pdf), _pages(pdf, md), len(md), engine, time.time() - t0,
            os.path.basename(mdpath), __file__))
    except Exception as exc:
        _note("boot canary error: %r" % (exc,))


def register(ctx):
    ctx.register_hook("pre_gateway_dispatch", on_dispatch)
    try:
        import threading
        threading.Thread(target=_boot_canary, daemon=True).start()
    except Exception:
        pass
    _note("plugin loaded: pre_gateway_dispatch registered, python=%s, huge_chars=%d" % (sys.executable, HUGE_CHARS))
