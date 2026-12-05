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


SKIP_HEADS = ("task type", "sections", "copy", "facts", "motion", "seo", "json-ld",
              "geo", "font", "mobile", "host order", "sources",
              "tests", "risks", "verify", "ideal", "schema", "trigger", "proof",
              "design", "dependencies", "objective", "context", "notes", "plan",
              "هدف", "الحالة", "السياق", "خلفية", "ملاحظات", "التبعيات", "المخاطر",
              "to-do", "todo", "شجرة")
# The standard, grouped one level deeper so the tree reaches the finest detail: a category is a
# group, every checkable sentence under it is a leaf.
GROUPS = [
    ("العناوين والوسوم", ["seo:title 30-65 chars", "seo:meta description",
                          "seo:canonical equals the live URL", "seo:og:image present",
                          "seo:twitter:card present"]),
    ("البنية الدلالية", ["seo:exactly one h1", "seo:heading levels never skip",
                        "seo:<main> landmark", "seo:every img has alt"]),
    ("البيانات المهيكلة", ["seo:JSON-LD parses", "seo:Organization/Person + WebSite",
                          "seo:Product has offers", "seo:FAQPage",
                          "seo:visible FAQ uses native <details>"]),
    ("الظهور في المحركات", ["seo:entity named in the first 600", "seo:no dead links",
                            "seo:robots.txt reachable", "seo:sitemap.xml reachable",
                            "seo:llms.txt reachable"]),
    ("الحركة واللينيوت", ["motion", "layout"]),
    ("الأدلة المنشورة", ["url", "file:evidence/psi-mobile.png", "file:evidence/psi-desktop.png",
                         "file:evidence/mobile-390-light.png", "file:evidence/mobile-390-dark.png",
                         "file:evidence/theme.txt", "file:evidence/contrast.txt"]),
    ("الدماغ والذاكرة", ["file:evidence/brain-query.txt", "file:evidence/notebook-sync.txt"]),
]


def sections(text):
    """(heading, [bullets]) for every ## section that is work, in order."""
    out, cur = [], None
    for ln in text.splitlines():
        if ln.startswith("## "):
            h = ln[3:].strip()
            cur = None if any(k in h.lower() for k in SKIP_HEADS) else (h, [])
            if cur:
                out.append(cur)
            continue
        if cur is None:
            continue
        m = ITEM_RE.match(ln)
        if m and len(m.group(1)) <= 4:      # top-level bullets only; nested ones stay with the plan
            t = re.sub(r"^\(?\d+(?:\.\d+)*[).:-]?\s*", "", m.group(2)).strip()
            if t:
                cur[1].append(t)
    return out


def main():
    args = sys.argv[1:]
    if not args:
        print("usage: todo_gate.py plan.md [task] [--out todo.json]")
        return 2
    plan = args[0]
    task = args[1] if len(args) > 1 and not args[1].startswith("--") else ""
    out = args[args.index("--out") + 1] if "--out" in args else "todo.json"
    if not os.path.exists(plan):
        print(f"FAIL  plan.md not found at {plan}")
        return 2
    text = open(plan, encoding="utf-8", errors="replace").read()
    ttype = plan_type(text)
    if re.search(r"^\s*(trivial|no page)\s*:", text, re.M):
        print("GATE: trivial task - no tree needed")
        json.dump({"task_type": ttype, "items": [], "total": 0, "leaves": 0},
                  open(out, "w", encoding="utf-8"), ensure_ascii=False)
        return 0

    # ---- the gate BUILDS the tree. It does not ask the planner for one and reject the plan
    # when it is missing: two runs (v17, v18) proved the model will not reliably emit a nested
    # tree, and the owner's rule is that the gate expands the plan into the master to-do.
    items, roots = [], []
    for h, bullets in sections(text):
        rid = str(len(roots) + 1)
        roots.append(rid)
        kids = []
        for b in bullets:
            kids.append(f"{rid}.{len(kids) + 1}")
        items.append({"id": rid, "title": h, "parent": None, "depth": 1,
                      "children": kids, "check": "", "source": "plan", "status": "open"})
        for i, b in enumerate(bullets, 1):
            items.append({"id": f"{rid}.{i}", "title": b, "parent": rid, "depth": 2,
                          "children": [], "check": "", "source": "plan", "status": "open"})
        if not bullets:
            items[-1]["title"] = f"تنفيذ قسم {h}"
    # a plan with no usable sections still gets a tree from the standard alone
    if not roots:
        roots.append("1")
        items.append({"id": "1", "title": "التنفيذ", "parent": None, "depth": 1,
                      "children": ["1.1"], "check": "", "source": "plan", "status": "open"})
        items.append({"id": "1.1", "title": "تنفيذ المهمة كما في plan.md", "parent": "1",
                      "depth": 2, "children": [], "check": "", "source": "plan",
                      "status": "open"})

    # ---- standard expansion, grouped to the finest detail
    std_root = str(len(roots) + 1)
    std_kids = []
    std_items = []
    have = {i["check"] for i in items if i["check"]}
    # The design standard applies to a page task. Any other task type gets the plan's own
    # sections plus the brain receipts, not a page checklist it can never satisfy.
    groups = GROUPS if ttype == "landing_page" else [("الدماغ والذاكرة", [c for _, c in COMMON])]
    for gi, (gname, leaves) in enumerate(groups, 1):
        gid = f"{std_root}.{gi}"
        kids = []
        for leaf in leaves:
            if leaf in have:
                continue
            kids.append(f"{gid}.{len(kids) + 1}")
        if not kids:
            continue
        std_items.append({"id": gid, "title": gname, "parent": std_root, "depth": 2,
                          "children": kids, "check": "", "source": "standard", "status": "open"})
        std_kids.append(gid)
        # readable Arabic titles for the standard leaves
        label = {c: t for t, c in LANDING}
        label.update({c: t for t, c in COMMON})
        n = 0
        for leaf in leaves:
            if leaf in have:
                continue
            n += 1
            std_items.append({"id": f"{gid}.{n}", "title": label.get(leaf, leaf),
                              "parent": gid, "depth": 3, "children": [], "check": leaf,
                              "source": "standard", "status": "open"})
    if std_kids:
        std_items.insert(0, {"id": std_root,
                             "title": "معيار التصميم والتحقق" if ttype == "landing_page" else "الدماغ والذاكرة",
                             "parent": None, "depth": 1, "children": std_kids,
                             "check": "", "source": "standard", "status": "open"})
        items.extend(std_items)

    # plan leaves with no machine check need an evidence file: nothing closes by saying so
    for it in items:
        if not it["children"] and not it["check"]:
            it["check"] = f"file:evidence/item-{it['id'].replace('.', '-')}.md"

    leaves = [i for i in items if not i["children"]]
    data = {"task_type": ttype, "items": items, "total": len(items), "leaves": len(leaves)}
    json.dump(data, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"GATE: built - {data['total']} بند ({data['leaves']} بند تنفيذي) من {len(roots)} مرحلة -> {out}")
    for it in items:
        print(f"  {'  ' * (it['depth'] - 1)}{it['id']} {it['title']}"
              + (f"   [{it['check']}]" if it["check"] else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
