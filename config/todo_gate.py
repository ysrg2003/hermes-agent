#!/usr/bin/env python3
"""To-do gate: turn a plan into a master to-do with nested sub-to-dos, then check it.

Owner directive via main, 2026-12-05:
  planner -> gate -> nested to-dos -> executor -> tracker that blocks skipped items.
The gate is not a second opinion on the plan text (plan_check.py does that). The gate
does three things the plan check cannot:

  1. requires the plan to carry a nested to-do tree (## To-do tree), so the plan is
     expressed as work items, not prose;
  2. EXPANDS it: every checkable item of knowledge/design_standard.md that the
     planner did not write as a leaf is appended automatically under a standard root,
     down to the finest detail (one leaf per checkable sentence);
  3. writes todo.json - a flat, ordered list with ids, depth, parent and the machine
     check that proves each leaf. config/todo_track.py then marks items done from
     evidence, and an item with no evidence stays open and blocks delivery.

Usage:
  python3 config/todo_gate.py plan.md [task text] [--out todo.json] [--dir <project dir>]

Exit: 0 tree accepted (todo.json written) | 3 rejected (FAIL lines say what to add)
      | 2 no plan.md
"""
import json
import os
import re
import sys

# ------------------------------------------------------------------ the standard
# Every leaf is one checkable sentence of knowledge/design_standard.md. check= is the
# machine check config/todo_track.py runs. Keep the labels in step with seo_check.py:
# a label that stops matching turns into a FAIL, which is the loud failure we want.
LANDING = [
    # section 11 "Done means all of this is true" + 1..10, one leaf per sentence
    ("index.html مكتوب في مجلد المشروع", "file:index.html"),
    ("FACTS.md موجود وكل رقم على الصفحة له سطر بمصدره", "file:FACTS.md"),
    ("عنوان الصفحة 30-65 حرف وفيه البراند والوعد", "seo:title 30-65 chars"),
    ("وصف ميتا 70-170 حرف وفيه رقم ملموس", "seo:meta description"),
    ("canonical واحد https ويساوي الرابط اللي الصفحة بتتقدم منه", "seo:canonical equals the live URL"),
    ("Open Graph كامل (title, description, image, url, type)", "seo:og:image present"),
    ("twitter:card = summary_large_image", "seo:twitter:card present"),
    ("h1 واحد بس", "seo:exactly one h1"),
    ("ترتيب العناوين ما بينطش مستوى (h2 بعديه h3 مش h4)", "seo:heading levels never skip"),
    ("<main> موجود وlang وdir صح", "seo:<main> landmark"),
    ("كل صورة لها alt", "seo:every img has alt"),
    ("JSON-LD واحد صالح للتحليل", "seo:JSON-LD parses"),
    ("JSON-LD فيه Organization + WebSite + الكيان الأساسي", "seo:Organization/Person + WebSite"),
    ("Product/SoftwareApplication فيه offers بسعر وعملة", "seo:Product has offers"),
    ("FAQPage في JSON-LD بنفس أسئلة الصفحة", "seo:FAQPage"),
    ("الأسئلة الظاهرة بـ <details> أصلية وكل سؤال في الـ schema ظاهر", "seo:visible FAQ uses native <details>"),
    ("اسم المنتج ووصفه في أول 600 حرف", "seo:entity named in the first 600"),
    ("كل الروابط والأزرار بتروح لمكان حقيقي (مفيش # فاضي)", "seo:no dead links"),
    ("robots.txt فيه سطر Sitemap", "seo:robots.txt reachable"),
    ("sitemap.xml موجود وفيه الصفحة", "seo:sitemap.xml reachable"),
    ("llms.txt موجود بنفس الأرقام", "seo:llms.txt reachable"),
    ("مفاتيح الحركة السبعة ظاهرة على الصفحة الحية", "motion"),
    ("اللينيوت سليم: مفيش تمرير أفقي 390 و1280، نص في أول شاشة، مفتاح الثيم ظاهر", "layout"),
    ("الصفحة الحية بترد 200 على الرابط المنشور", "url"),
    ("سكرين شوت PSI موبايل محفوظ (الثمانية كلهم 100)", "file:evidence/psi-mobile.png"),
    ("سكرين شوت PSI ديسكتوب محفوظ (الثمانية كلهم 100)", "file:evidence/psi-desktop.png"),
    ("سكرين شوت 390px الوضع الفاتح بعد تمرير الصفحة كلها", "file:evidence/mobile-390-light.png"),
    ("سكرين شوت 390px الوضع الغامق بعد تمرير الصفحة كلها", "file:evidence/mobile-390-dark.png"),
    ("الثيم بيفضل بعد الريلود وبيحترم إعداد النظام (دليل مكتوب)", "file:evidence/theme.txt"),
    ("التباين وفوكس-فيزيبل مفحوصين (دليل مكتوب بالنسب)", "file:evidence/contrast.txt"),
]
# Every task, whatever its type, must show the brain was asked before the edit and the notebook
# synced after it (owner directive 2026-12-05 via main). These are receipts on disk, not claims.
COMMON = [
    ("خريطة التبعيات اتبنت قبل أي تعديل (إيصال brain-query.txt)", "file:evidence/brain-query.txt"),
    ("الدفتر اتزامن بعد آخر تعديل (إيصال notebook-sync.txt)", "file:evidence/notebook-sync.txt"),
]
COMMON_TITLE = "الدماغ والذاكرة (brain_query + NotebookLM)"
STANDARDS = {
    "landing_page": ("معيار التصميم (design_standard.md)", LANDING),
}

TREE_HEADS = [r"to-?do tree", r"to-?dos", r"todo", r"شجرة المهام", r"المهام", r"قائمة المهام", r"تودو"]
TYPE_RE = re.compile(r"task\s*type\s*:?\s*([a-z_]+)", re.I)
ITEM_RE = re.compile(r"^(\s*)[-*]\s*(?:\[[ xX]\]\s*)?(.*\S)\s*$")


def norm(s):
    return re.sub(r"\s+", " ", s).strip().lower()


def plan_type(text):
    m = TYPE_RE.search(text)
    t = (m.group(1) if m else "generic").lower()
    return t if t in STANDARDS else "generic"


def parse_tree(lines):
    """Return a list of nodes: {title, depth, children[]} from the to-do tree block."""
    roots, stack = [], []
    for ln in lines:
        m = ITEM_RE.match(ln)
        if not m:
            continue
        indent = len(m.group(1).replace("\t", "    "))
        title = m.group(2)
        # drop a leading numbering like "1.2 " so titles read cleanly
        title = re.sub(r"^\(?\d+(?:\.\d+)*[).:-]?\s*", "", title).strip()
        depth = indent // 2
        node = {"title": title, "depth": depth, "children": []}
        while stack and stack[-1]["depth"] >= depth:
            stack.pop()
        if stack:
            stack[-1]["children"].append(node)
        else:
            roots.append(node)
        stack.append(node)
    return roots


def flatten(roots, prefix="", out=None, parent=None):
    out = [] if out is None else out
    for i, n in enumerate(roots, 1):
        nid = f"{prefix}{i}" if not prefix else f"{prefix}.{i}"
        out.append({"id": nid, "title": n["title"], "parent": parent,
                    "depth": nid.count(".") + 1, "children": [], "check": "",
                    "source": n.get("source", "plan"), "status": "open"})
        for o in out:
            if o["id"] == parent:
                o["children"].append(nid)
        flatten(n["children"], nid, out, nid)
    return out


def main():
    args = sys.argv[1:]
    if not args:
        print("usage: todo_gate.py plan.md [task] [--out todo.json] [--dir DIR]")
        return 2
    plan = args[0]
    task = args[1] if len(args) > 1 and not args[1].startswith("--") else ""
    out = args[args.index("--out") + 1] if "--out" in args else "todo.json"
    if not os.path.exists(plan):
        print(f"FAIL  plan.md not found at {plan}")
        return 2
    text = open(plan, encoding="utf-8", errors="replace").read()
    ttype = plan_type(text)

    # ---- locate the tree block
    lines = text.splitlines()
    start = None
    for i, ln in enumerate(lines):
        if ln.lstrip().startswith("#") and any(re.search(p, ln, re.I) for p in TREE_HEADS):
            start = i + 1
            break
    block = []
    if start is not None:
        for ln in lines[start:]:
            if ln.lstrip().startswith("#"):
                break
            block.append(ln)
    roots = parse_tree(block)

    fails = []
    if not roots:
        fails.append("مفيش قسم ## To-do tree في plan.md. القسم ده هو الشغل نفسه: كل بند فرعي "
                     "بقى مهمة مستقلة بتتنفذ وتتحقق لوحدها.\n"
                     "        المطلوب: قسم عنوانه '## To-do tree' وتحته شجرة متداخلة بمسافتين لكل مستوى:\n"
                     "        - [ ] 1 اسم الماستر\n"
                     "          - [ ] 1.1 مرحلة\n"
                     "            - [ ] 1.1.1 بند تنفيذي صغير (اسم ملف أو أمر أو قياس)\n"
                     "        والمستوى التالت إجباري في فرع واحد على الأقل.")
    else:
        def walk(ns, depth=1):
            for n in ns:
                yield n, depth
                yield from walk(n["children"], depth + 1)
        nodes = list(walk(roots))
        maxd = max(d for _, d in nodes)
        if len(roots) < 3:
            fails.append(f"شجرة المهام فيها {len(roots)} جذر بس. الحد الأدنى 3 جذور "
                         "(مثال: التخطيط، البناء، التحقق والنشر).")
        if maxd < 3:
            fails.append(f"أعمق مستوى في الشجرة {maxd}. لازم 3 مستويات على الأقل: مرحلة -> مجموعة -> بند تنفيذي.")
        if not any(re.search(r"تحقق|فحص|اختبار|قياس|verify|test|publish|نشر", n["title"], re.I)
                   for n in roots):
            fails.append("مفيش جذر للتحقق والنشر في الشجرة. كل خطة لازم تنتهي بمرحلة تحقق "
                         "(seo_check + PSI + لينيوت 390) ومرحلة نشر.")
        leaves = [(n, d) for n, d in nodes if not n["children"]]
        short = [n["title"] for n, _ in leaves if len(n["title"]) < 12]
        if short:
            fails.append("بنود تنفيذية قصيرة/مبهمة (لازم كل بند يقول إيه هيتعمل على أنهي ملف أو بأي أمر): "
                         + "; ".join(short[:5]))
        if len(leaves) < 10:
            fails.append(f"الشجرة فيها {len(leaves)} بند تنفيذي نهائي. الحد الأدنى 10 في خطة، "
                         "والباقي (كل بند في معيار التصميم) البوابة بتضيفه لوحدها.")
        # a section that names work must become a root; plan-format headings are not work
        FORMAT_HEADS = ("task type", "sections", "copy", "facts", "motion", "seo", "json-ld",
                        "geo", "font", "mobile", "host order", "steps", "files", "sources",
                        "tests", "risks", "verify", "ideal", "schema", "trigger", "proof",
                        "design", "dependencies", "objective", "context", "notes", "plan",
                        "هدف", "الحالة", "السياق", "خلفية", "ملاحظات", "التبعيات", "المخاطر")
        secs = [ln.lstrip("# ").strip() for ln in lines
                if ln.startswith("## ") and not any(re.search(p, ln, re.I) for p in TREE_HEADS)]
        missing = []
        for s_ in secs:
            key = norm(s_).split("(")[0].strip()
            if not key or any(key.startswith(f) or f in key for f in FORMAT_HEADS):
                continue
            if not any(key in norm(r["title"]) or norm(r["title"]) in key for r in roots):
                missing.append(s_)
        if missing:
            fails.append("أقسام في الخطة مالهاش جذر في الشجرة (كل قسم شغل لازم يتحوّل لمهام): "
                         + "; ".join(missing[:6]))

    if fails:
        print("GATE: rejected")
        for f in fails:
            print("FAIL  " + f)
        return 3

    # ---- expand with the standard, one leaf per checkable sentence
    todo = flatten(roots)
    groups = []
    if ttype in STANDARDS:
        groups.append(STANDARDS[ttype])
    groups.append((COMMON_TITLE, COMMON))
    for root_title, leaves in groups:
        have = {i["check"] for i in todo if i["check"]}
        root_id = str(len([i for i in todo if i["parent"] is None]) + 1)
        added = []
        for title, check in leaves:
            if check in have:
                continue
            added.append({"id": f"{root_id}.{len(added) + 1}", "title": title,
                          "parent": root_id, "depth": 2, "children": [], "check": check,
                          "source": "standard", "status": "open"})
        if added:
            todo.append({"id": root_id, "title": root_title, "parent": None, "depth": 1,
                         "children": [a["id"] for a in added], "check": "",
                         "source": "standard", "status": "open"})
            todo.extend(added)

    # plan leaves without a check need an evidence file, so no item can be closed by saying so
    for it in todo:
        if not it["children"] and not it["check"]:
            it["check"] = f"file:evidence/item-{it['id'].replace('.', '-')}.md"

    data = {"task_type": ttype, "items": todo,
            "total": len(todo), "leaves": sum(1 for i in todo if not i["children"])}
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=1)
    print(f"GATE: approved - {data['total']} بند ({data['leaves']} بند تنفيذي) -> {out}")
    for it in todo:
        print(f"  {'  ' * (it['depth'] - 1)}{it['id']} {it['title']}"
              + (f"   [{it['check']}]" if it["check"] else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
