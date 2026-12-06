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
            if len(_fails) > 500:
                _fails.clear()
            _line("FAIL", _group(kwargs), "status=%s err=%s secs=%.1f" % (
                status, type(exc).__name__, (end_time - start_time).total_seconds()))
        except Exception as e:
            print("router-fallback: hook error %r" % (e,), flush=True)

    async def async_log_success_event(self, kwargs, response_obj, start_time, end_time):
        try:
            rid = _req_id(kwargs)
            n = _fails.pop(rid, 0)
            if n:
                _line("SERVED", _group(kwargs), "(after %d failed attempts)" % n)
        except Exception as e:
            print("router-fallback: hook error %r" % (e,), flush=True)


proxy_handler_instance = FallbackLog()
