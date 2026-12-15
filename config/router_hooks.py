"""LiteLLM callback: one log line per failed attempt and one per fallback success.

Loaded by the router through litellm_settings.callbacks (build_router.py copies this
file next to /tmp/dynamic_router.yaml). It logs the provider, the NAME of the env key
(which carries the key index, for example GEMINI_KEY_3) and the HTTP status. It never
prints a key value: the step map only holds env var names.

Line format, easy to grep in the gateway/router log:
  router-fallback: FAIL group=<step> provider=<p> key=<ENV_NAME> status=<code> err=<Type>
  router-fallback: SERVED group=<step> provider=<p> key=<ENV_NAME> (after N failed attempts)
"""
import json
import os
import time

from litellm.integrations.custom_logger import CustomLogger

STEPS_FILE = os.environ.get("ROUTER_STEPS_JSON", "/tmp/router_steps.json")
_fails = {}
_logged = {}   # request id -> groups already printed as FAIL by the failure event

# LiteLLM does not call the failure hook for retried errors (429, 5xx, timeouts), but it records
# every failed attempt in metadata["previous_models"] (model_group, exception_type). When the
# request finally succeeds we print the missing FAIL lines from there. Status comes from the
# exception class name only; the exception text is never printed (it could echo key material).
_STATUS_BY_EXC = {
    "RateLimitError": 429, "RouterRateLimitError": 429, "InternalServerError": 500, "ServiceUnavailableError": 503,
    "AuthenticationError": 401, "PermissionDeniedError": 403, "NotFoundError": 404,
    "BadRequestError": 400, "Timeout": 408, "APIConnectionError": "conn", "BadGatewayError": 502,
}


def _steps():
    try:
        with open(STEPS_FILE, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return {}


def _group(kwargs):
    md = (kwargs.get("litellm_params") or {}).get("metadata") or {}
    return md.get("model_group") or kwargs.get("model") or "?"


def _req_id(kwargs):
    return kwargs.get("litellm_call_id") or "-"


def _line(kind, group, extra):
    info = _steps().get(group, {})
    print("router-fallback: %s group=%s provider=%s key=%s %s" % (
        kind, group, info.get("provider", "?"), info.get("env_key", "?"), extra), flush=True)



Loaded by the router through litellm_settings.callbacks (build_router.py copies this
file next to /tmp/dynamic_router.yaml). It logs the provider, the NAME of the env key
(which carries the key index, for example GEMINI_KEY_3) and the HTTP status. It never
prints a key value: the step map only holds env var names.

Line format, easy to grep in the gateway/router log:
  router-fallback: FAIL group=<step> provider=<p> key=<ENV_NAME> status=<code> err=<Type>
  router-fallback: SERVED group=<step> provider=<p> key=<ENV_NAME> (after N failed attempts)
"""
import json
import os
import sys
import time

from litellm.integrations.custom_logger import CustomLogger

def _load_registry_module():
    """Import model_registry from the repo's config/ dir.

    build_router.py copies this callback to /tmp, so /tmp is the only sys.path entry that
    matters and the plain `import model_registry` fails there (ModuleNotFoundError in the
    ledger line). Look for config/model_registry.py under REPO_DIR, the checkout and this
    file's own directory instead, and return the module or None.
    """
    try:
        import model_registry as _mod
        return _mod
    except Exception:
        pass
    here = os.path.dirname(os.path.abspath(__file__))
    cands = []
    for base in (os.environ.get("REPO_DIR"), "/opt/data/workspace", here, os.getcwd()):
        if base:
            cands.append(os.path.join(base, "config"))
    cands.append(here)
    for c in cands:
        if c in sys.path or not os.path.isfile(os.path.join(c, "model_registry.py")):
            continue
        sys.path.insert(0, c)
        try:
            import model_registry as _mod
            return _mod
        except Exception:
            sys.path.remove(c)
    return None


STEPS_FILE = os.environ.get("ROUTER_STEPS_JSON", "/tmp/router_steps.json")
_fails = {}
_logged = {}   # request id -> groups already printed as FAIL by the failure event

# LiteLLM does not call the failure hook for retried errors (429, 5xx, timeouts), but it records
# every failed attempt in metadata["previous_models"] (model_group, exception_type). When the
# request finally succeeds we print the missing FAIL lines from there. Status comes from the
# exception class name only; the exception text is never printed (it could echo key material).
_STATUS_BY_EXC = {
    "RateLimitError": 429, "RouterRateLimitError": 429, "InternalServerError": 500, "ServiceUnavailableError": 503,
    "AuthenticationError": 401, "PermissionDeniedError": 403, "NotFoundError": 404,
    "BadRequestError": 400, "Timeout": 408, "APIConnectionError": "conn", "BadGatewayError": 502,
}


def _steps():
    try:
        with open(STEPS_FILE, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return {}


def _group(kwargs):
    md = (kwargs.get("litellm_params") or {}).get("metadata") or {}
    return md.get("model_group") or kwargs.get("model") or "?"


def _req_id(kwargs):
    return kwargs.get("litellm_call_id") or "-"


def _line(kind, group, extra):
    info = _steps().get(group, {})
    print("router-fallback: %s group=%s provider=%s key=%s %s" % (
        kind, group, info.get("provider", "?"), info.get("env_key", "?"), extra), flush=True)


class FallbackLog(CustomLogger):
    async def async_log_failure_event(self, kwargs, response_obj, start_time, end_time):
        try:
            exc = kwargs.get("exception")
            status = getattr(exc, "status_code", None) or getattr(exc, "code", None) or "none"
            rid = _req_id(kwargs)
            _fails[rid] = _fails.get(rid, 0) + 1
            _logged.setdefault(rid, set()).add(_group(kwargs))
            if len(_fails) > 500:
                _fails.clear()
            _record("failed", _group(kwargs), status, _fails.get(rid, 0), kwargs, None, start_time, end_time)
            _note_key_failure(_group(kwargs), status, exc)
            _line("FAIL", _group(kwargs), "status=%s err=%s secs=%.1f" % (
                status, type(exc).__name__, (end_time - start_time).total_seconds()))
        except Exception as e:
            print("router-fallback: hook error %r" % (e,), flush=True)

    async def async_log_success_event(self, kwargs, response_obj, start_time, end_time):
        try:
            rid = _req_id(kwargs)
            n = _fails.pop(rid, 0)
            seen = _logged.pop(rid, set())
            md = (kwargs.get("litellm_params") or {}).get("metadata") or {}
            for pm in (md.get("previous_models") or []):
                g = pm.get("model_group") or "?"
                if g in seen:
                    continue
                seen.add(g)
                et = str(pm.get("exception_type") or "?")
                n += 1
                _line("FAIL", g, "status=%s err=%s (from previous_models)" % (_STATUS_BY_EXC.get(et, "none"), et))
            if len(_logged) > 500:
                _logged.clear()
            _record("served", _group(kwargs), "ok", n, kwargs, response_obj, start_time, end_time)
            if n:
                _line("SERVED", _group(kwargs), "(after %d failed attempts)" % n)
        except Exception as e:
            print("router-fallback: hook error %r" % (e,), flush=True)


# --- runtime truth -------------------------------------------------------------------------
# The router is the only component that knows which model and which key actually answered.
# It records that here, so /status and any "which model are you on" answer can read the truth
# instead of the configuration. A file write, no network call, nothing added to any prompt.
def _runtime_dir():
    for base in ("/opt/data", os.environ.get("HERMES_HOME") or "", os.getcwd()):
        if not base:
            continue
        for cand in (os.path.join(base, "runtime"), os.path.join(base, ".hermes-memory", "runtime")):
            try:
                os.makedirs(cand, exist_ok=True)
                return cand
            except Exception:
                continue
    return "/tmp"


def _tokens(response_obj):
    try:
        u = getattr(response_obj, "usage", None)
        if u is None and isinstance(response_obj, dict):
            u = response_obj.get("usage")
        if u is None:
            return None, None
        get = (lambda k: getattr(u, k, None)) if not isinstance(u, dict) else (lambda k: u.get(k))
        return get("prompt_tokens"), get("completion_tokens")
    except Exception:
        return None, None


def _record(kind, group, status, attempts, kwargs, response_obj, start_time, end_time):
    try:
        info = _steps().get(group, {})
        ptok, ctok = _tokens(response_obj)
        rec = {
            "ts": round(time.time(), 3), "kind": kind, "group": group,
            "provider": info.get("provider"), "model": info.get("model") or group,
            "key": info.get("env_key"), "status": status, "attempts": attempts,
            "secs": round((end_time - start_time).total_seconds(), 2),
            "prompt_tokens": ptok, "completion_tokens": ctok,
        }
        d = _runtime_dir()
        with open(os.path.join(d, "usage-%s.jsonl" % time.strftime("%Y-%m-%d")), "a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
        if kind == "served":
            head = _steps().get("build-model") or {}
            hm, hp = head.get("model"), head.get("provider")
            rec["configured_head"] = hm or "build-model"
            rec["configured_head_provider"] = hp
            # Fallback is decided by the RUNG, not by comparing model names: a served rung that
            # is not the build-model head means the head did not answer, whatever it was named.
            # (The selftest proved the old name comparison wrong: it reported fallback_from=none
            # after two failed attempts, because the stub step map carries no model names.)
            rec["fallback_from"] = None
            if group not in ("build-model",) and rec["configured_head"]:
                rec["fallback_from"] = "%s (%s)" % (rec["configured_head"], hp or "?")
            tmp = os.path.join(d, "last_served.json.tmp")
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(rec, fh, ensure_ascii=False)
            os.replace(tmp, os.path.join(d, "last_served.json"))
            # One grep-able line per served response, so the proof lives in the run log itself
            # and not only in a file that syncs later. Key NAME only, never a value.
            print("router-usage: SERVED model=%s provider=%s key=%s group=%s fallback_from=%s tokens=%s/%s ledger=%s" % (
                rec.get("model"), rec.get("provider"), rec.get("key"), group,
                rec.get("fallback_from") or "none", ptok, ctok,
                os.path.join(d, "last_served.json")), flush=True)
    except Exception as e:
        print("router-usage: hook error %r" % (e,), flush=True)


def _note_key_failure(group, status, exc):
    """Sideline the KEY behind a failed rung, so the next build puts it at the tail.

    Only a boolean is derived from the exception text (does it say quota?) and only that
    boolean is used; the text itself is never stored or printed, because provider errors can
    echo request material.
    """
    try:
        _R = _load_registry_module()
        if _R is None:
            raise ImportError("model_registry.py not found under REPO_DIR/config")
        info = _steps().get(group) or {}
        prov = info.get("provider") or "?"
        key = info.get("env_key") or "?"
        hint = "quota" if "quota" in ("%s" % (exc,)).lower() else ""
        reg = _R.load()
        kind = _R.record_key_failure(reg, prov, key, status, hint)
        if kind:
            _R.save(reg)
            print("router-usage: KEY_SIDELINED key=%s provider=%s kind=%s" % (key, prov, kind), flush=True)
    except Exception as e:
        print("router-usage: key note failed %r" % (e,), flush=True)


proxy_handler_instance = FallbackLog()
