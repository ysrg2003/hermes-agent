"""Fixture replay for the archive plugin: the decision, without a live turn.

Run it as `python3 config/plugins/archive/replay.py`. It uses a temporary HOME, so it never
touches the real identity map or the real notebook, and it prints one line per case. This is the
proof that the plugin composes a payload the gate can judge, and that it refuses - with a reason -
when the identity is missing. Whether Hermes actually supplies a chat id on pre_llm_call is a
question for the first real turn, and the plugin's own console line answers it.
"""
import importlib.util
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))


def load(home):
    os.environ["HERMES_HOME"] = home
    os.environ.setdefault("REPO_DIR", os.path.dirname(os.path.dirname(HERE)))
    spec = importlib.util.spec_from_file_location("archive_plugin_%d" % len(home),
                                                  os.path.join(HERE, "__init__.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


CASES = []


def case(fn):
    CASES.append(fn)
    return fn


def main():
    home = tempfile.mkdtemp(prefix="archive-replay-")
    plug = load(home)
    handed = []
    plug.hand_over = lambda payload: handed.append(payload) or True

    def c1():
        plug.remember(session_id="s-1", chat_id="9250975826", platform="telegram")
        ident = plug._load_state().get("sessions", {}).get("s-1", {})
        return ident.get("chat") == "9250975826", "identity recorded: %r" % (ident,)

    def c2():
        handed.clear()
        plug.decide(session_id="s-1", user_message="hello", assistant_response="hi")
        ok = bool(handed) and handed[0]["extra"]["chat_id"] == "9250975826" \
            and handed[0]["extra"]["platform"] == "telegram"
        return ok, "composed payload: %r" % (handed[0] if handed else None,)

    def c3():
        handed.clear()
        payload, reason = plug.build_payload({"session_id": "unknown-session"})
        return payload is None and reason == "no-chat-identity", "unknown session -> %r" % reason

    def c4():
        plug.remember(session_id="s-2", chat_id="9250975826", platform="telegram",
                      task_id="cron-42")
        handed.clear()
        plug.decide(session_id="s-2", user_message="x", assistant_response="y")
        ok = bool(handed) and handed[0]["extra"].get("task_id") == "cron-42"
        return ok, "task turn keeps task_id for the gate: %r" % (
            handed[0]["extra"] if handed else None,)

    def c5():
        payload, reason = plug.build_payload({"user_message": "no session here"})
        return payload is None and reason == "no-session-id", "no session -> %r" % reason

    def c6():
        # A session with no identity must never produce a payload, even at decision time.
        payload, reason = plug.build_payload({"session_id": "s-3"})
        return payload is None and reason == "no-chat-identity", "no identity -> %r" % reason

    bad = 0
    for fn in (c1, c2, c3, c4, c5, c6):
        try:
            ok, detail = fn()
        except Exception as exc:
            ok, detail = False, "raised %r" % (exc,)
        print("%s %s %s" % ("PASS" if ok else "FAIL", fn.__name__, detail))
        bad += 0 if ok else 1
    total = 6
    print("SUMMARY replay passed=%d failed=%d total=%d" % (total - bad, bad, total))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
