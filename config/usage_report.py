#!/usr/bin/env python3
"""Today's model usage, per model and per key, from the router's own ledger.

The ledger is written by config/router_hooks.py: one JSONL line per attempt, success or
failure, plus runtime/last_served.json for the response that actually came back.

What this can and cannot say about limits:
  * it counts every attempt the router saw - requests and tokens, per model, per key, per day;
  * a remaining figure is printed ONLY where a published limit is recorded in
    config/model_limits.json. Nothing here invents a limit, and a provider that publishes
    nothing programmatically (Gemini) always reads "limit not published";
  * an attempt that dies before the router answers (the gateway itself failing) is not in the
    ledger, so "used" can undercount. It never overcounts.

Usage: python3 config/usage_report.py [YYYY-MM-DD]
"""
import json
import os
import re
import sys
import time

LIMITS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "model_limits.json")


def runtime_dir():
    env = os.environ.get("HERMES_RUNTIME_DIR")
    if env and os.path.isdir(env):
        return env
    for base in ("/opt/data", os.environ.get("HERMES_HOME") or "", os.getcwd()):
        if not base:
            continue
        for cand in (os.path.join(base, "runtime"), os.path.join(base, ".hermes-memory", "runtime")):
            if os.path.isdir(cand):
                return cand
    return "/tmp"


def load_limits():
    try:
        with open(LIMITS_FILE, encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return {}


def load_day(day, rdir=None):
    rdir = rdir or runtime_dir()
    path = os.path.join(rdir, "usage-%s.jsonl" % day)
    rows = []
    try:
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    rows.append(json.loads(line))
                except Exception:
                    continue
    except FileNotFoundError:
        pass
    return rows


def last_served(rdir=None):
    rdir = rdir or runtime_dir()
    try:
        with open(os.path.join(rdir, "last_served.json"), encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return {}


def _limit_text(lim, served):
    """One line of published limits, or the honest 'limit not published'.

    Every figure printed here came from config/model_limits.json, which carries the page it
    was read from. Nothing is computed, rounded or remembered here.
    """
    if not lim:
        return "limit not published"
    parts = []
    rpd = lim.get("requests_per_day")
    if rpd:
        parts.append("used %d of %d req/day" % (served, int(rpd)))
        if served >= int(rpd):
            parts.append("EXHAUSTED")
    if lim.get("requests_per_day_with_credits"):
        parts.append("or %d req/day with %s credits" % (
            int(lim["requests_per_day_with_credits"]), lim.get("credits_threshold_usd") or 10))
    for k, label in (("requests_per_minute", "rpm"), ("tokens_per_minute", "tpm"), ("tokens_per_day", "tpd")):
        if lim.get(k):
            parts.append("%s %s" % (label, lim[k]))
    if not parts:
        return "limit not published"
    txt = ", ".join(parts)
    src = lim.get("source")
    if src:
        txt += " (%s)" % re.sub(r"^https?://", "", src).rstrip("/")
    return txt


def _limit_for(limits, provider, model, key):
    for table in ((limits.get(provider) or {}), (limits.get("*") or {})):
        if not isinstance(table, dict):
            continue
        for k in (model, key, "*"):
            if k in table:
                return table[k]
    return None


def summarise(rows, limits):
    agg = {}
    for r in rows:
        k = (r.get("provider") or "?", r.get("model") or "?", r.get("key") or "?")
        a = agg.setdefault(k, {"served": 0, "failed": 0, "ptok": 0, "ctok": 0, "unknown_tokens": 0})
        if r.get("kind") == "served":
            a["served"] += 1
            if r.get("prompt_tokens") is None and r.get("completion_tokens") is None:
                a["unknown_tokens"] += 1
            a["ptok"] += r.get("prompt_tokens") or 0
            a["ctok"] += r.get("completion_tokens") or 0
        else:
            a["failed"] += 1
    return agg


def render(day, rows, limits, served):
    out = ["Usage %s (router ledger: %s)" % (day, os.path.join(runtime_dir(), "usage-%s.jsonl" % day))]
    if served:
        when = time.strftime("%Y-%m-%d %H:%M:%SZ", time.gmtime(served.get("ts") or 0))
        line = "last served: %s via %s on %s (%s) at %s" % (
            served.get("model") or "?", served.get("key") or "?",
            served.get("provider") or "?", served.get("group") or "?", when)
        if served.get("fallback_from"):
            line += "  [fallback: configured head %s did not serve]" % served["fallback_from"]
        out.append(line)
    else:
        out.append("last served: no record yet (the router has not answered anything today)")
    agg = summarise(rows, limits)
    total_s = sum(a["served"] for a in agg.values())
    total_f = sum(a["failed"] for a in agg.values())
    out.append("today: %d served, %d failed attempts" % (total_s, total_f))
    if not agg:
        out.append("")
        out.append("no attempts recorded")
        return "\n".join(out)
    sources = set()
    out.append("")
    out.append("%-26s %-16s %-18s %8s %8s %14s  %s" % ("model", "key", "provider", "served", "failed", "tokens in/out", "limit"))
    for (prov, model, key), a in sorted(agg.items(), key=lambda kv: -kv[1]["served"]):
        lim = _limit_for(limits, prov, model, key)
        limtxt = _limit_text(lim, a["served"])
        if lim and lim.get("source"):
            sources.add(lim["source"])
        tok = "%s/%s" % (a["ptok"], a["ctok"])
        if a["unknown_tokens"]:
            tok += " (+%d unmeasured)" % a["unknown_tokens"]
        out.append("%-26s %-16s %-18s %8d %8d %14s  %s" % (
            model[:26], key[:16], prov[:18], a["served"], a["failed"], tok, limtxt))
    if sources:
        out.append("")
        for src in sorted(sources):
            out.append("limit source: %s" % src)
    out.append("")
    out.append("Counts only what the router saw. A request that failed before the router answered is not here, so these numbers can undercount and never overcount.")
    return "\n".join(out)


def main(argv):
    day = argv[1] if len(argv) > 1 else time.strftime("%Y-%m-%d")
    rows = load_day(day)
    print(render(day, rows, load_limits(), last_served()))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
