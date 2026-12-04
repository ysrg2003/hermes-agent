#!/usr/bin/env python3
"""Parity probe: run INSIDE the Hermes image with the hermes venv python.
Compares the installed Hermes DEFAULT_CONFIG (what desktop Hermes ships with)
against OUR effective config (the state-dir config.yaml) and prints a table.
Usage: parity_probe.py [our_config.yaml] [--md out.md]"""
import sys, os, json, glob
home = "/opt/hermes"
sys.path[:0] = [home] + glob.glob(home + "/.venv/lib/python*/site-packages")
try:
    import yaml
except Exception as e:
    print("PROBE-ERR no yaml", e); sys.exit(0)
D = None
for mod in ("hermes_cli.config", "hermes_cli.defaults"):
    try:
        m = __import__(mod, fromlist=["x"])
        D = getattr(m, "DEFAULT_CONFIG", None)
        if D: print("PROBE default config from", mod); break
    except Exception as e:
        print("PROBE-ERR import", mod, repr(e)[:150])
if not D:
    sys.exit(0)
args = [a for a in sys.argv[1:] if not a.startswith("--")]
cfgp = args[0] if args else os.path.expanduser("~/.hermes/config.yaml")
try: ours = yaml.safe_load(open(cfgp)) or {}
except Exception as e: ours = {}; print("PROBE-ERR our config", cfgp, repr(e)[:100])

def flat(d, p=""):
    for k, v in d.items():
        kk = f"{p}{k}"
        if isinstance(v, dict) and v and len(kk.split(".")) < 2:
            yield from flat(v, kk + ".")
        else:
            yield kk, v
def get(d, path):
    for part in path.split("."):
        if not isinstance(d, dict) or part not in d: return "<unset>"
        d = d[part]
    return d
rows = []
for k, dv in flat(D):
    ov = get(ours, k)
    if ov == "<unset>": st = "DEFAULT (same as desktop)"
    elif ov == dv: st = "ON-explicit (same)"
    else: st = "DIFFERENT"
    rows.append((k, dv, ov, st))
short = lambda x: json.dumps(x, ensure_ascii=False)[:70]
print(f"PROBE desktop default keys: {len(rows)}; ours differ: {sum(r[3]=='DIFFERENT' for r in rows)}")
for k, dv, ov, st in rows:
    if st == "DIFFERENT": print(f"PROBE DIFF | {k} | desktop={short(dv)} | ours={short(ov)}")
import re
for k, dv, ov, st in rows:
    if re.search(r"nudge|skill|review|curator|memory|checkpoint|compress|session|stream|reason|goal|max_turns|hook|plugin|redact|cache|timeout", k):
        print(f"PROBE KEY | {k} | desktop={short(dv)} | ours={short(ov) if ov!='<unset>' else '-'} | {st}")
extra = [k for k, _ in flat(ours) if k not in {r[0] for r in rows}]
print("PROBE ours-only keys:", ", ".join(extra)[:600])
if "--md" in sys.argv:
    out = sys.argv[sys.argv.index("--md") + 1]
    with open(out, "w") as f:
        f.write("| config key | desktop default | ours | status |\n|---|---|---|---|\n")
        for k, dv, ov, st in rows:
            f.write(f"| `{k}` | `{short(dv)}` | `{short(ov) if ov!='<unset>' else '-'}` | {st} |\n")
