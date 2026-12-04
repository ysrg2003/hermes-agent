#!/usr/bin/env python3
"""Tests for config/outbound_guard.py - run: python3 config/test_outbound_guard.py"""
import sys
sys.path.insert(0, 'config')
from outbound_guard import clean

CASES = [
    # (input, must_not_contain, must_contain)
    ("القالب سريع 需要 جداً", ["需", "要"], "القالب سريع"),
    ("ده كلام 而不是 كلام", ["而", "不"], "ده كلام"),
    ("تم 後に التنفيذ", ["後", "に"], "تم"),
    ("gjennom المشروع", ["gjennom"], "المشروع"),
    ("كلمة sbnniها غريبة", ["sbnni"], "كلمة"),
    ("أوبن إيه آي (OpenAI) شركة", [], "(OpenAI)"),
    ("شوف الرابط https://example.com/需要 هنا", [], "https://example.com/需要"),  # URLs are never rewritten
    ("الكود `const x = 1` شغال", [], "`const x = 1`"),
    ("Это русский текст", ["Это"], ""),
    ("Plain English sentence with words", [], "Plain English sentence with words"),
    ("日本語のテキスト", ["日"], ""),
    # dropping a foreign word must not leave a run of spaces behind: the owner
    # reads these messages live, so "تم الإرسال     المشروع" is a visible defect
    ("تم الإرسال 需要 к المشروع", ["需要", "к", "  "], "تم الإرسال المشروع"),
    # spacing inside a URL or a code span is never collapsed
    ("شوف https://example.com/a%20%20b هنا", [], "https://example.com/a%20%20b"),
]

fails = 0
for src, must_not, must in CASES:
    out = clean(src)
    for bad in must_not:
        if bad in out:
            print(f"FAIL leak {bad!r} survived: {src!r} -> {out!r}")
            fails += 1
    if must and must not in out:
        print(f"FAIL lost {must!r}: {src!r} -> {out!r}")
        fails += 1
print("all clean" if not fails else f"{fails} failures")
sys.exit(1 if fails else 0)
