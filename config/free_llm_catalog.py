"""Filter the Free-LLM net's catalog before it starts, so a dead model id cannot come back.

The net (nejib1/Free-LLM) loads its catalog from the network: a disk cache at
$FREE_LLM_HOME/catalog.json for a fast start, then a refetch from cfg.catalog.url
(https://free-llm.com/catalog.json by default) when that cache is older than
catalog.refresh_hours, then a GitHub mirror, then the snapshot bundled in the package.
Patching the package's own files therefore lasts until the next refresh.

So this does three things at boot, in the same spirit as the gateway config rewrite:
  1. fetch the live catalog (or the bundled snapshot when the fetch fails - a stale
     filtered catalog beats a fresh unfiltered one),
  2. drop every model id the registry knows is dead or withdrawn,
  3. write it as the net's cache with a fresh mtime, pin refresh_hours to the maximum the
     net honours, and point cfg.catalog.url at our own local copy served from disk.
A manual refresh then re-reads the filtered copy instead of the live catalog.

Usage: python3 config/free_llm_catalog.py [--home DIR] [--port N] [--no-serve]
Prints one line: "free-llm catalog: ..." with the source, the ids removed and the URL.
"""
import argparse
import json
import os
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

LIVE_URL = "https://free-llm.com/catalog.json"
# Second source: the project's own published snapshot. free-llm.com answers 403 to a plain
# client on a CI runner (seen on the first boot), so this is the fresh-ish path that still
# works; the copy inside the npx package is the last resort.
MIRROR_URL = "https://raw.githubusercontent.com/nejib1/Free-LLM/main/router/catalog.snapshot.json"
UA = "hermes-agent/1.0 (catalog filter)"


def home_dir():
    return os.environ.get("FREE_LLM_HOME") or os.path.join(os.path.expanduser("~"), ".free-llm")


def fetch(url, timeout=20):
    req = urllib.request.Request(url, headers={"user-agent": UA, "accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def bundled_snapshot():
    """The catalog shipped inside the npx-installed package, newest first."""
    root = os.path.join(os.path.expanduser("~"), ".npm", "_npx")
    found = []
    for base, _dirs, files in os.walk(root):
        for name in files:
            if name in ("catalog.snapshot.json", "providers.json"):
                p = os.path.join(base, name)
                found.append((os.path.getmtime(p), p))
    return max(found)[1] if found else None


def dead_ids():
    """(provider, model) pairs the registry marks dead, plus each provider's seed dead list."""
    import model_registry as R
    data = R.load()
    pairs = set()
    for prov in (data.get("providers") or {}):
        for model in ((data.get("providers") or {})[prov].get("models") or []):
            if R.is_dead(data, prov, model):
                pairs.add((prov, model))
    for prov, seed in (getattr(R, "SEED", {}) or {}).items():
        for model in (seed.get("dead") or []):
            pairs.add((prov, model))
    for key in (data.get("dead") or {}):
        if "|" in key:
            prov, model = key.split("|", 1)
            pairs.add((prov, model))
    return pairs


def dead_model_ids(pairs=None):
    """Bare model ids the registry calls dead, with the provider ignored.

    The catalog lists a withdrawn model under whatever slug resells it - gemini-2.5-pro sits
    under `vertex-ai-express`, not `gemini` - so a provider-scoped match removes nothing. The
    model itself is withdrawn wherever it is fronted, so the id is the rule.
    """
    pairs = dead_ids() if pairs is None else pairs
    ids = set()
    for _prov, model in pairs:
        ids.add(model)
        ids.add(str(model).split("/")[-1])
    return ids


def filter_catalog(raw, pairs, ids=None):
    """Drop every model the registry calls dead. Returns (catalog, removed list)."""
    ids = dead_model_ids(pairs) if ids is None else ids
    removed = []
    for prov in raw.get("providers") or []:
        slug = prov.get("slug")
        keep = []
        for m in prov.get("models") or []:
            mid = m.get("id")
            if not mid:
                continue
            bare = str(mid).split("/")[-1]
            if (slug, mid) in pairs or (slug, bare) in pairs or mid in ids or bare in ids:
                removed.append("%s/%s" % (slug, mid))
                continue
            keep.append(m)
        prov["models"] = keep
    return raw, removed


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--home", default=None)
    ap.add_argument("--port", type=int, default=int(os.environ.get("FREE_LLM_CATALOG_PORT", "4012")))
    ap.add_argument("--no-serve", action="store_true")
    args = ap.parse_args(argv)

    home = args.home or home_dir()
    os.makedirs(home, exist_ok=True)
    pairs = dead_ids()

    raw = None
    source = None
    errors = []
    for url in (LIVE_URL, MIRROR_URL):
        try:
            raw = fetch(url)
            source = "live %s" % url
            break
        except Exception as e:  # noqa: BLE001 - try the next source, never abort
            errors.append("%s: %s" % (url, e))
    if raw is None:
        snap = bundled_snapshot()
        if not snap:
            print("free-llm catalog: NOT FILTERED (no source: %s)" % "; ".join(errors))
            return 0
        with open(snap, encoding="utf-8") as f:
            raw = json.load(f)
        source = "bundled %s (network failed: %s)" % (snap, "; ".join(errors))

    raw, removed = filter_catalog(raw, pairs)
    cache = os.path.join(home, "catalog.json")
    with open(cache, "w", encoding="utf-8") as f:
        json.dump(raw, f)
    os.utime(cache, None)

    # refresh_hours is clamped to 168 by the net; the cache mtime is fresh, so no refresh is
    # due inside a session, and a manual refresh reads our local copy instead of the live one.
    cfg_path = os.path.join(home, "config.json")
    cfg = {}
    if os.path.exists(cfg_path):
        try:
            with open(cfg_path, encoding="utf-8") as f:
                cfg = json.load(f) or {}
        except Exception:  # noqa: BLE001
            cfg = {}
    url = "http://127.0.0.1:%d/catalog.json" % args.port
    cfg["catalog"] = {"url": url, "refresh_hours": 168}
    with open(cfg_path, "w", encoding="utf-8") as f:
        json.dump(cfg, f)

    if not args.no_serve:
        import threading
        from functools import partial
        from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

        handler = partial(SimpleHTTPRequestHandler, directory=home)
        srv = ThreadingHTTPServer(("127.0.0.1", args.port), handler)
        srv.daemon_threads = True
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        print("free-llm catalog: serving %s at %s (pid %d)" % (cache, url, os.getpid()))

    print("free-llm catalog: source=%s models_removed=%d (%s) cache=%s url=%s"
          % (source, len(removed), ", ".join(sorted(removed)[:6]) or "none",
             cache, url))
    return 0


if __name__ == "__main__":
    sys.exit(main())
