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
import sys
import time

from litellm.integrations.custom_logger import CustomLogger

def _load_registry_module():
    """Import model_registry from the repo's config/ dir.

    build_router.py copies this callback to /tmp, so a plain `import model_registry` fails
    there (the ModuleNotFoundError in the ledger line). Look for config/model_registry.py
    under REPO_DIR, the checkout and this file's own directory instead.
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


YAML_FILE = os.environ.get("ROUTER_YAML", "/tmp/dynamic_router.yaml")
_yaml_cache = {"at": 0.0, "map": {}}


def _yaml_steps():
    """model_name -> {provider, model, env_key} read straight from the generated router yaml.

    build_router.py also writes STEPS_FILE, but when that write is missing or a group is not
    in it every line printed provider=? key=?, which hides the key behind a failure and stops
    the ledger from sidelining it. The yaml is the same source of truth and sits next to this
    callback, so it is the fallback.
    """
    try:
        mtime = os.path.getmtime(YAML_FILE)
    except OSError:
        return {}
    if _yaml_cache["map"] and _yaml_cache["at"] == mtime:
        return _yaml_cache["map"]
    out = {}
    name = None
    try:
        with open(YAML_FILE, "r", encoding="utf-8") as fh:
            for raw in fh:
                line = raw.strip()
                if line.startswith("- model_name:"):
                    name = line.split(":", 1)[1].strip()
                    out.setdefault(name, {})
                elif name and line.startswith("model:"):
                    out[name]["model"] = line.split(":", 1)[1].strip()
                elif name and line.startswith("api_key:"):
                    val = line.split(":", 1)[1].strip()
                    if val.startswith("os.environ/"):
                        out[name]["env_key"] = val.split("/", 1)[1].strip()
    except OSError:
        return {}
    for info in out.values():
        if info.get("model"):
            info["provider"] = info["model"].split("/")[0]
    _yaml_cache["at"] = mtime
    _yaml_cache["map"] = out
    return out


def _steps():
    data = {}
    try:
        with open(STEPS_FILE, "r", encoding="utf-8") as fh:
            loaded = json.load(fh)
        if isinstance(loaded, dict):
            data = loaded
    except Exception:
        data = {}
    for name, info in _yaml_steps().items():
        if name not in data or not (data.get(name) or {}).get("env_key"):
            data[name] = info
    return data


def _group(kwargs):
    md = (kwargs.get("litellm_params") or {}).get("metadata") or {}
    return md.get("model_group") or kwargs.get("model") or "?"


def _req_id(kwargs):
    return kwargs.get("litellm_call_id") or "-"


_TIMINGS_PATH = [None]


def _timings_file():
    """The timeline file, resolved on the machine that is writing it.

    Owner via main 2026-12-17: the router runs on the runner, where the container's own path
    /opt/data/workspace does not exist, so every router line failed to write and only printed
    "router-timings: cannot write". Gateway turns DO go through this router (the container's
    config.yaml points at http://127.0.0.1:4000/v1 with light/fast/heavy aliases), so the file
    was missing the whole request half of the timeline. Candidates in order, first writable wins,
    and the choice is printed once so the log says where it went.
    """
    if _TIMINGS_PATH[0]:
        return _TIMINGS_PATH[0]
    cands = []
    env = os.environ.get("TOOL_TIMINGS_LOG")
    if env:
        cands.append(env)
    for base in (os.environ.get("REPO_DIR"), os.getcwd(), "/opt/data/workspace"):
        if base:
            cands.append(os.path.join(base, ".hermes-memory", "logs", "tool-timings.log"))
    chosen = None
    for c in cands:
        try:
            os.makedirs(os.path.dirname(c), exist_ok=True)
        except Exception:
            continue
        if os.path.isdir(os.path.dirname(c)):
            chosen = c
            break
    _TIMINGS_PATH[0] = chosen or (cands[0] if cands else "/tmp/tool-timings.log")
    print("router-timings: log=%s" % _TIMINGS_PATH[0], flush=True)
    return _TIMINGS_PATH[0]


def _to_timings(line):
    """Append the same line to the timings file the tool hooks write to.

    Owner via main 2026-12-17: the console line was only readable inside the run log, so a
    stalled provider read and a slow tool call could not be put on one timeline. One file,
    one clock, both sides. Never raises.
    """
    try:
        path = _timings_file()
        with open(path, "a", encoding="utf-8") as fh:
            fh.write("%s %s\n" % (time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), line))
    except Exception as exc:
        print("router-timings: cannot write %s: %r" % (_timings_file(), exc), file=sys.stderr, flush=True)


def _iso(value):
    """A logging-event timestamp as UTC ISO. Unknown shapes print '-', never a guess."""
    try:
        if value is None:
            return "-"
        if isinstance(value, (int, float)):
            return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(value))
        if hasattr(value, "utctimetuple"):
            return time.strftime("%Y-%m-%dT%H:%M:%SZ", value.utctimetuple())
        return str(value)
    except Exception:
        return "?"


def _line(kind, group, extra):
    info = _steps().get(group, {})
    line = "router-fallback: %s group=%s provider=%s key=%s %s" % (
        kind, group, info.get("provider", "?"), info.get("env_key", "?"), extra)
    print(line, flush=True)
    _to_timings(line)


def _tier_cap(group):
    """The first-token cap this group's tier gets, or None where nothing is enforced.

    last-resort is a deployment with no timeout at all, so returning a number for it produced a
    line that read as a limit existing (2026-12-17T22:53:18Z: "OVERCAP group=last-resort ...
    ttft=43.6s cap=30s"). A reported number that nothing enforces is the same class of untruth as
    a counter with no call site, so an uncapped group gets None and the line says so.
    """
    name = str(group or "")
    if name.startswith("last-resort"):
        return None
    tier = "heavy" if name.startswith("heavy") else "light" if name.startswith("light") else "fast"
    defaults = {"light": 30, "fast": 30, "heavy": 45}
    try:
        return int(os.environ.get("ROUTER_TIMEOUT_%s" % tier.upper(), defaults[tier]))
    except Exception:
        return defaults[tier]


def _deployment_of(response_obj):
    """Best-effort name of the deployment that answered. Never raises, never guesses.

    Post-call we have the response, not the router's bookkeeping. litellm exposes the answering
    deployment on the response in some shapes (_hidden_params / model). If none of those is there
    this returns "-", because a made-up identity in a log line is worse than an absent one.
    """
    try:
        for attr in ("_hidden_params", "hidden_params"):
            hp = getattr(response_obj, attr, None) or (response_obj.get(attr) if isinstance(response_obj, dict) else None)
            if isinstance(hp, dict):
                for k in ("model_id", "deployment", "api_base", "model_name"):
                    if hp.get(k):
                        return str(hp[k])[:80]
        for attr in ("model",):
            val = getattr(response_obj, attr, None) or (response_obj.get(attr) if isinstance(response_obj, dict) else None)
            if val:
                return str(val)[:80]
    except Exception:
        pass
    return "-"


def _empty_completion(response_obj):
    """True when a 200 carries no content at all.

    Owner via main 2026-12-17: the vision scenario failed with "http=200 ... reply= verdict=bot
    broken (HTTP 200, empty answer)" from nvidia/nemotron-3.5-super-vl. A completion with no
    content is not an answer, so the router must treat it as a failed rung and move on - the same
    way it treats a 429 or a 400 - instead of handing the caller an empty string and counting the
    deployment as healthy. Written against the response shapes litellm actually returns
    (choices[0].message.content, or a dict with the same keys); anything it cannot read is NOT
    called empty, so an unusual shape can never fail a good rung.
    """
    try:
        choices = None
        if isinstance(response_obj, dict):
            choices = response_obj.get("choices")
        else:
            choices = getattr(response_obj, "choices", None)
        if not choices:
            return False
        first = choices[0]
        msg = first.get("message") if isinstance(first, dict) else getattr(first, "message", None)
        content = None
        if isinstance(msg, dict):
            content = msg.get("content")
        elif msg is not None:
            content = getattr(msg, "content", None)
        if content is None:
            text = first.get("text") if isinstance(first, dict) else getattr(first, "text", None)
            content = text
        if content is None:
            return False
        if isinstance(content, str):
            return content.strip() == ""
        if isinstance(content, list):
            return all((c.get("text") or "").strip() == "" for c in content if isinstance(c, dict))
        return False
    except Exception:
        return False


class FallbackLog(CustomLogger):
    async def async_post_call_success_hook(self, data, user_api_key_dict, response):
        """Turn an empty 200 into a failure the router can act on.

        This is the only place a response can be inspected before the caller sees it. It writes
        the FAIL line (so the empty answer is visible with its group and key), asks the router to
        cool the deployment when that API is reachable, and raises so the request does not come
        back as a successful empty string. The raise is what the proxy's own error path sees;
        whether that path walks to the next rung is what the next boot measures - I am not going
        to claim failover works until a log shows it.
        """
        try:
            if not _empty_completion(response):
                return response
        except Exception:
            return response
        try:
            group = "?"
            try:
                group = (data or {}).get("model") or "?"
            except Exception:
                pass
            deployment = _deployment_of(response)
            # scope=group, and it says so (owner via main 2026-12-17). The auditor's point: an
            # empty answer from ONE deployment says nothing about its siblings behind the same
            # alias, so benching the alias is blunt. This build's Router exposes
            # cooldown_deployment(model_name=...) and we have not found a per-deployment lever in
            # it; rather than keep a shadow cooldown table of our own - a second mechanism that
            # can disagree with the proxy - the group bench stands and its cost is written down
            # here: every key behind this alias is out for the cooldown window after one empty
            # answer. The line names the deployment that actually answered empty, so the record
            # shows which one it was even though the bench is wider than the fault.
            line = ("router-req: EMPTY scope=group group=%s deployment=%s benched=%s "
                    "cooldown=%ss status=ok-but-empty reason=empty-completion"
                    % (group, deployment, group,
                       int(os.environ.get("ROUTER_COOLDOWN_SECS", "120") or 120)))
            print(line, flush=True)
            _to_timings(line)
            try:
                from litellm.proxy.proxy_server import llm_router as _router  # noqa
                deployments = getattr(_router, "get_model_list", lambda: [])() or []
                for d in deployments:
                    if (d.get("model_name") or "") == group:
                        _router.cooldown_deployment(model_name=group)
                        break
            except Exception as exc:
                print("router-req: cooldown for empty answer unavailable (%r)" % (exc,), flush=True)
            from litellm.exceptions import APIError as _APIError  # noqa
            raise _APIError(status_code=502, message="empty completion from %s" % group,
                            llm_provider="router", model=group)
        except Exception as exc:
            if type(exc).__name__ == "APIError":
                raise
            print("router-req: empty-check hook error %r" % (exc,), flush=True)
        return response

    async def async_pre_call_hook(self, user_api_key_dict, cache, data, call_type):
        """The request leaving.

        Owner via main 2026-12-17: the OK/FAIL line only exists once a request finishes, so a
        request that never comes back wrote nothing at all and the timeline had a hole where the
        stall was. This line is written before the provider is called; a START with no OK or FAIL
        under it is a request that never returned. It returns data unchanged: a logger that edits
        the payload is a feature, and this is a probe.
        """
        try:
            model = str((data or {}).get("model") or "?") if isinstance(data, dict) else "?"
            line = "router-req: START model=%s call=%s" % (model, call_type or "?")
            print(line, flush=True)
            _to_timings(line)
        except Exception as exc:
            print("router-req: hook error %r" % (exc,), flush=True)
        return data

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
            extra = "status=%s err=%s secs=%.1f start=%s first_token=%s end=%s" % (
                status, type(exc).__name__, (end_time - start_time).total_seconds(),
                _iso(start_time), _iso(kwargs.get("completion_start_time")), _iso(end_time))
            if str(status) == "429":
                # Visibility for the cooldown (owner via main 2026-12-17): the cooling is
                # LiteLLM's own router setting (allowed_fails_policy + cooldown_time), not a
                # second mechanism here. What was missing is a line saying which key is out and
                # for how long, so this names the key, the reason and the expiry the config
                # implies - and the window expiring is what brings the key back.
                try:
                    secs_out = int(os.environ.get("ROUTER_COOLDOWN_SECS", "120"))
                except Exception:
                    secs_out = 120
                # scope= is not decoration (owner via main 2026-12-17): the 429 bench is per KEY
                # and the empty-answer bench is per GROUP, and two lines that look alike get read
                # as the same kind of event. This one says which.
                extra += " scope=key key=%s cooldown=%ss until=%s reason=429" % (
                    _steps().get(_group(kwargs), {}).get("env_key", "?"),
                    secs_out,
                    time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + secs_out)))
            _line("FAIL", _group(kwargs), extra)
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
            # One line per provider request with its duration, success included (QA, via main
            # 2026-12-17): without it a stalled provider read and a slow tool call look the same
            # in the log, and the difference is the whole diagnosis.
            secs = (end_time - start_time).total_seconds()
            # start / first_token / end on one line (owner via main 2026-12-17): "where did the
            # request spend its time" is answerable only if the file carries all three, and
            # completion_start_time is what separates a slow provider read from a slow generation.
            _line("OK", _group(kwargs), "status=ok secs=%.1f start=%s first_token=%s end=%s" % (
                secs, _iso(start_time), _iso(kwargs.get("completion_start_time")), _iso(end_time)))
            # First-token cap check (owner via main 2026-12-17): a light attempt took 79.5 s to
            # its first token with the caps configured at 45, so the config alone is not proof
            # that anything fired. This measures it from the same two timestamps and says so,
            # naming the deployment and the cap it broke. It does not pretend to have cut the
            # stream - the proxy owns that - but a cap that is never reported as broken is how we
            # ended up believing it worked.
            try:
                _cap = _tier_cap(_group(kwargs))
                _cs = kwargs.get("completion_start_time")
                if _cs is not None:
                    _ttft = (_cs - start_time).total_seconds() if hasattr(_cs, "timestamp") else None
                    # On a group with no timeout there is no cap to break, so the line names the
                    # slow first token and says cap=uncapped rather than borrowing a tier's
                    # number. The 30 s threshold there is only when a slow read is worth a line.
                    _limit = _cap if _cap else 30
                    if _ttft is not None and _ttft > _limit:
                        if _cap:
                            _msg = ("router-req: OVERCAP group=%s deployment=%s ttft=%.1fs cap=%ss "
                                    "status=ok reason=first-token-over-cap"
                                    % (_group(kwargs), _deployment_of(response_obj), _ttft, _cap))
                        else:
                            _msg = ("router-req: SLOW group=%s deployment=%s ttft=%.1fs cap=uncapped "
                                    "status=ok reason=slow-first-token-no-cap"
                                    % (_group(kwargs), _deployment_of(response_obj), _ttft))
                        print(_msg, flush=True)
                        _to_timings(_msg)
            except Exception as exc:
                print("router-req: cap check error %r" % (exc,), flush=True)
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
