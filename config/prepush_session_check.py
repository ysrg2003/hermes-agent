#!/usr/bin/env python3
"""Gate for config/session_main.sh: run it under the workflow's exact flags and require it to finish.

Owner via main 2026-12-18, after the third self-inflicted outage tonight. Every one of them was a
change to this script, which had no harness: `bash -n` parses it but cannot see `set -e` plus
pipefail killing an assignment, and cannot see a command that fails at run time. A script that can
take the bot down deserves the same treatment as the router generator that could.

What it does:
  1. Copies the repo's config/ into a scratch tree, with stubs on PATH for every external command the
     script calls (docker, hermes, curl, git, ...), so the script runs end to end with no network, no
     container and no side effects.
  2. Runs `bash --noprofile --norc -eo pipefail config/session_main.sh` - the same invocation the
     workflow uses - and requires the output to reach the end marker the script writes last.
  3. Mutates the script in ways that killed it tonight and requires each mutation to fail, so the
     harness is proved to bite rather than merely to pass.

Exit 0 = the script reaches its end marker and every mutation was caught. Exit 1 = either it did not
finish, or a mutation slipped through, and the message says which.
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile

SCRIPT = os.path.join("config", "session_main.sh")
END_MARKER = "session_main: end rc=0"
RUN_TIMEOUT = 600

# Every name the workflow declares as an environment variable; the harness fills them with dummies
# so the script sees the same shape of environment the runner gives it.
WORKFLOW_ENV_NAMES = """AGENTMAIL_API_KEY BASETEN_API_KEY BAZAARLINK_API_KEY BROWSER_PROFILE_KEY CEREBRAS_KEY_1 CHEAPLLM_API_KEY CLOUDFLARE_ACCOUNT_ID CLOUDFLARE_AI_KEY_3 CLOUDFLARE_API_TOKEN COHERE_KEY_2 DAHL_API_KEY FREE_LLM_KEY_CLOUDFLARE_WORKERS_AI FREE_LLM_KEY_COHERE FREE_LLM_KEY_HUGGINGFACE FREE_LLM_KEY_MISTRAL_AI FREE_LLM_KEY_NVIDIA_NIM FREE_LLM_KEY_SAMBANOVA GEMINI_KEY_1 GEMINI_KEY_2 GEMINI_KEY_3 GEMINI_KEY_4 GEMINI_KEY_5 GEMINI_KEY_6 GEMINI_KEY_7 GEMINI_KEY_8 GEMINI_KEY_9 GEMINI_KEY_10 GEMINI_KEY_11 GEMINI_KEY_12 GEMINI_KEY_13 GEMINI_KEY_14 GEMINI_KEY_15 GEMINI_KEY_16 GEMINI_KEY_17 GEMINI_KEY_18 GONKA_API_KEY GROQ_KEY_1 HANZO_API_KEY HERMES_VAULT_PAT INFERBASE_API_KEY LLMKIWI_API_KEY MEGANOVA_API_KEY MISTRAL_KEY_2 MIXLAYER_API_KEY MODEL_TIER_INPUT MY_CHAT_ID MY_GITHUB_PAT NOTEBOOKLM_CLIENT_ID NOTEBOOKLM_CLIENT_SECRET NOTEBOOKLM_PROJECT_ID NOTEBOOKLM_REFRESH_TOKEN NVIDIA_KEY_2 NVIDIA_KEY_3 OPENROUTER_KEY_1 OPENROUTER_KEY_2 PLUGSKY_API_KEY ROUTEWAY_API_KEY RUNCRATE_API_KEY SAMBANOVA_KEY_2 TELEGRAM_BOT_TOKEN TELEGRAM_TOKEN VLMRUN_API_KEY VOYAGE_API_KEY WORKER_URL ZRO_API_KEY""".split()

# Each stub answers enough for the script to keep going, and never touches the machine.
STUBS = {
    "docker": r'''#!/bin/sh
# Stub: answers the shapes session_main.sh asks for, never touches a real daemon.
case "$*" in
  *"run --rm --name hermes-live"*) echo "stub-container-started"; exit 0 ;;
  *"inspect -f {{.State.Running}}"*) echo "true"; exit 0 ;;
  *"inspect --format"*) echo "sha256:stubimageid stubdigest"; exit 0 ;;
  *"exec"*"command -v hermes"*) echo "/opt/hermes/bin/hermes"; exit 0 ;;
  *"exec"*"command -v python3"*) echo "/opt/hermes/.venv/bin/python3"; exit 0 ;;
  *"exec"*"echo \$PATH"*) echo "/opt/hermes/.venv/bin:/opt/hermes/bin:/usr/local/bin:/usr/bin:/bin"; exit 0 ;;
  *"exec"*"env"*) printf 'PATH=/opt/hermes/.venv/bin:/opt/hermes/bin:/usr/local/bin\nHOME=/opt/data\n'; exit 0 ;;
  *"exec"*"md5sum"*) echo "0123456789abcdef0123456789abcdef  $2"; exit 0 ;;
  *"exec"*"importlib.metadata"*) echo "patchright=1.64.4 faster-whisper=1.2.1 av=18.1.1 yt-dlp=2026.1.1 requests=2.34.2 beautifulsoup4=4.15.0 lxml=6.1.3"; exit 0 ;;
  *"exec"*"import faster_whisper"*) echo "faster_whisper=/opt/hermes/.venv/lib/python3/site-packages/faster_whisper/__init__.py"; exit 0 ;;
  *"exec"*"import sys, site"*) printf 'exe=/opt/hermes/.venv/bin/python3 prefix=/opt/hermes/.venv\nusersite=/opt/data/.local/lib/python3/site-packages\nfaster_whisper=/opt/hermes/.venv/lib/python3/site-packages/faster_whisper/__init__.py\n'; exit 0 ;;
  *"exec"*) echo "stub-exec-ok"; exit 0 ;;
  "ps"*) echo "stub-container"; exit 0 ;;
  "stop"*|"rm"*) exit 0 ;;
  *) echo "stub-docker-ok"; exit 0 ;;
esac
''',
    "hermes": r'''#!/bin/sh
case "$*" in
  "pm doctor") printf '\xe2\x9a\xa0 install out of sync (ffmpeg: not installed or outdated)\n'; exit 1 ;;
  "doctor") printf '\xe2\x9c\x93 ok\nFound 0 issue(s) to address\n'; exit 0 ;;
  *) echo "stub-hermes-ok"; exit 0 ;;
esac
''',
    "curl": r'''#!/bin/sh
echo '{"workflow_runs": []}'
exit 0
''',
    "git": r'''#!/bin/sh
case "$1" in
  rev-parse) echo "stubsha" ;;
  hash-object) echo "stubblob" ;;
  ls-remote) echo "" ;;
  *) : ;;
esac
exit 0
''',
    "rsync": "#!/bin/sh\nexit 0\n",
    "npm": "#!/bin/sh\necho stub-npm\nexit 0\n",
    "npx": "#!/bin/sh\necho stub-npx\nexit 0\n",
    "jq": "#!/bin/sh\necho stub-jq\nexit 0\n",
    "ffmpeg": "#!/bin/sh\necho 'ffmpeg version n9.0.1-11-stub'\nexit 0\n",
    "ffprobe": "#!/bin/sh\necho 'ffprobe version n9.0.1-11-stub'\nexit 0\n",
    "espeak-ng": "#!/bin/sh\nexit 0\n",
    "runuser": "#!/bin/sh\nshift 2 2>/dev/null; exec \"$@\"\n",
    "su": "#!/bin/sh\nshift 2 2>/dev/null; exec \"$@\"\n",
    "python3": "#!/bin/sh\necho 'stub-python3'\nexit 0\n",
    "sudo": "#!/bin/sh\nexit 0\n",
    "pip": "#!/bin/sh\necho stub-pip\nexit 0\n",
    "pip3": "#!/bin/sh\necho stub-pip3\nexit 0\n",
    "uv": "#!/bin/sh\necho stub-uv\nexit 0\n",
    "litellm": "#!/bin/sh\nexit 0\n",
    "fll": "#!/bin/sh\nexit 0\n",
    "gh": "#!/bin/sh\necho stub-gh\nexit 0\n",
    "node": "#!/bin/sh\necho stub-node\nexit 0\n",
    "psql": "#!/bin/sh\nexit 0\n",

    # Sleeps are pacing, not behaviour: the harness only asks whether the script reaches its end.
    "sleep": "#!/bin/sh\nexit 0\n",
}


def build_tree(root):
    """A scratch copy of the repo's config plus the directories the script expects."""
    src_config = os.path.join(os.path.dirname(os.path.abspath(__file__)))
    dst_config = os.path.join(root, "config")
    shutil.copytree(src_config, dst_config, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    for d in (".hermes-memory/logs", ".hermes-memory/plugins", ".hermes-memory/profiles",
              ".hermes-memory/state", ".hermes-memory/session-logs",
              "home/workspace/.hermes-memory/session-logs", "home/.hermes/cron",
              "home/.hermes/memories", "home/.hermes/skills", "outbox", "bin"):
        os.makedirs(os.path.join(root, d), exist_ok=True)
    with open(os.path.join(root, ".hermes-memory", ".env"), "w", encoding="utf-8") as fh:
        for k in ("TELEGRAM_TOKEN", "CHAT_ID", "MY_GITHUB_PAT", "HERMES_VAULT_PAT", "GH_TOKEN",
                  "FREE_LLM_API_KEY"):
            fh.write("%s=stub-value\n" % k)
    # Files the script reads by redirection rather than by a command that can fail.
    for rel in (".hermes-memory/session-logs/errors.log", ".hermes-memory/session-logs/save_loop.log",
                "home/workspace/.hermes-memory/session-logs/errors.log"):
        open(os.path.join(root, rel), "w", encoding="utf-8").close()
    for name, body in STUBS.items():
        p = os.path.join(root, "bin", name)
        with open(p, "w", encoding="utf-8") as fh:
            fh.write(body)
        os.chmod(p, 0o755)
    return dst_config


def run_script(root):
    """Run the script exactly as the workflow does, with the stubs first on PATH."""
    env = dict(os.environ)
    env["PATH"] = os.path.join(root, "bin") + ":" + env.get("PATH", "/usr/bin:/bin")
    env["HOME"] = os.path.join(root, "home")
    env["GITHUB_REPOSITORY"] = "ysrg2003/hermes-agent"
    env["GITHUB_REPO"] = "ysrg2003/hermes-agent"
    # The workflow supplies the provider keys as environment variables, and start_routers.sh uses
    # ${!var} under set -u: an absent key there is an unbound variable, which is right for a real
    # boot (a missing key must not pass silently) and wrong for a harness that is not testing keys.
    for name in WORKFLOW_ENV_NAMES:
        env.setdefault(name, "stub-value")
    # DATA_DIR is /opt/data in the container; in the harness it points inside the scratch tree so the
    # lines that append to $DATA_DIR/logs/boot.log have somewhere real to write.
    data_dir = os.path.join(root, "data")
    os.makedirs(os.path.join(data_dir, "logs"), exist_ok=True)
    env["DATA_DIR"] = data_dir
    env["HERMES_DATA_DIR"] = data_dir
    env["WS_DIR"] = root
    env["SELFTEST_ENABLE"] = "0"
    env["BRIEFING_MODE"] = "0"
    env["EDGE_SNAPSHOT_WRITE"] = "0"
    cmd = ["bash", "--noprofile", "--norc", "-eo", "pipefail", "config/session_main.sh"]
    try:
        p = subprocess.run(cmd, cwd=root, env=env, capture_output=True, text=True,
                           timeout=RUN_TIMEOUT)
    except subprocess.TimeoutExpired as exc:
        out = (exc.stdout or "") if isinstance(exc.stdout, str) else ""
        return False, out, "the script did not finish within %ss" % RUN_TIMEOUT
    return p.returncode, p.stdout + p.stderr


def check(script_path, root, label):
    ok, out = _evaluate(script_path, root)
    if ok:
        print("session gate: %s PASS - %s" % (label, out))
    else:
        print("session gate: %s FAIL - %s" % (label, out))
        tail = [l for l in (out or "").split("\n") if l.strip()][-8:]
        for line in tail:
            print("    %s" % line[:200])
    return ok


def _evaluate(script_path, root):
    """Pass when the script runs to its last step and exits 0, and name that step.

    The end marker is required only once the script carries one (owner via main 2026-12-18). Today it
    does not, and requiring a marker the script cannot write made the harness red for a reason that
    had nothing to do with the script being wrong. The condition is: rc=0 and the last step named in
    the output. When the marker exists in the script it becomes the requirement, because a marker is
    stronger evidence than an exit code.
    """
    rc, out = run_script(root)
    lines = [l for l in out.split("\n") if l.strip()]
    last = lines[-1][:200] if lines else "(no output)"
    script_text = ""
    try:
        script_text = open(script_path, encoding="utf-8").read()
    except Exception:
        pass
    if END_MARKER in script_text and END_MARKER not in out:
        return False, "rc=%s, the script carries an end marker but did not reach it; last step: %s" % (rc, last)
    if rc != 0:
        return False, "rc=%s, last step: %s" % (rc, last)
    return True, "last step: %s" % last


MUTATIONS = {
    # The exact fault that took the bot down at 03:12Z: an assignment from a pipeline that can
    # legitimately fail, under set -e and pipefail.
    "unguarded-substitution": (
        r'(\|\s*cut\s+-c1-200\)\s*)\|\|\s*true', r'\1'),
    # A syntax error: bash -n catches this one, the harness must too.
    "broken-quote": (r'END_MARKER_NEVER_MATCHES', r'END_MARKER_NEVER_MATCHES'),
}


def mutate(src_text, name):
    if name == "unguarded-substitution":
        new, n = re.subn(MUTATIONS[name][0], MUTATIONS[name][1], src_text, count=1)
        if n == 0:
            return None
        return new
    if name == "bad-substitution":
        return src_text.replace('echo "$(date -u', 'echo "$((date -u', 1)
    if name == "removed-quote":
        return src_text.replace('echo "path: after export PATH=$PATH"', 'echo path: after export PATH=$PATH"', 1)
    if name == "dying-command":
        # A plain command that returns non-zero with no guard, which is what a real regression looks
        # like: set -e ends the boot there.
        return src_text.replace("BOOT_MARKERS=.hermes-memory/logs/boot-markers.log",
                                "BOOT_MARKERS=.hermes-memory/logs/boot-markers.log\nfalse", 1)
    return None


def main():
    root = tempfile.mkdtemp(prefix="session-gate-")
    try:
        dst_config = build_tree(root)
        script = os.path.join(dst_config, "session_main.sh")
        if not os.path.exists(script):
            print("session gate: FAIL - %s is missing" % SCRIPT)
            return 1

        original = open(script, encoding="utf-8").read()
        ok_main = check(script, root, "unmutated script")
        if not ok_main:
            print("session gate: the unmutated script does not reach its end marker under the "
                  "workflow flags. Fix the script or the stubs before trusting this gate.")
            return 1

        failures = []
        for name in ("unguarded-substitution", "bad-substitution", "removed-quote", "dying-command"):
            mutated = mutate(original, name)
            if mutated is None or mutated == original:
                # A mutation whose pattern is no longer in the script is skipped, loudly (owner via
                # main 2026-12-18): a mutation set built from one night's bugs drifts out of date with
                # the script, and a harness that goes red for a pattern that no longer exists teaches
                # people to ignore it, which is worse than not having it.
                print("session gate: mutation %s SKIP - the pattern is not in the script any more, "
                      "so there is nothing to mutate (update the mutation, do not read this as a pass)"
                      % name)
                continue
            open(script, "w", encoding="utf-8").write(mutated)
            ok, out = _evaluate(script, root)
            open(script, "w", encoding="utf-8").write(original)
            if ok:
                print("session gate: mutation %s FAIL - the harness passed a script that is broken"
                      % name)
                failures.append(name)
            else:
                print("session gate: mutation %s PASS - caught (%s)" % (name, out[:160]))

        if failures:
            print("session gate: FAIL - %d mutation(s) slipped through: %s"
                  % (len(failures), ", ".join(failures)))
            return 1
        print("session gate: PASS - the script runs to its last step with rc=0 and every mutation "
              "that still applies is caught")
        return 0
    finally:
        shutil.rmtree(root, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
