#!/usr/bin/env python3
"""Guard for .github/workflows/hermes.yml (learning log 10).

GitHub parses each step's `run:` script as one template and refuses the whole
workflow file above 21,000 characters, with the misleading message
"Invalid workflow file: Exceeded max expression length 21000". The live-session
run block sits close to that ceiling, so an innocent three-line addition can
take the entire agent offline: no schedule, no chain relay, no briefing.

Run this before every workflow edit is pushed:

    python3 config/check_workflow.py

Exit code 0 = safe to push. Anything else = fix it first (move long inline
code into a file under config/ and call it in one line).
"""
import os
import re
import subprocess
import sys

HARD_LIMIT = 21000   # GitHub's own ceiling
GUARD_LIMIT = 20000  # what we allow ourselves, leaving room to grow

DEFAULT = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    '.github', 'workflows', 'hermes.yml',
)


def run_blocks(text):
    """Return [(line_number, script_text)] for every `run: |` block."""
    lines = text.split('\n')
    blocks = []
    i = 0
    while i < len(lines):
        m = re.match(r'^(\s*)run:\s*\|[-+]?\s*$', lines[i])
        if not m:
            i += 1
            continue
        indent = len(m.group(1))
        body = []
        j = i + 1
        while j < len(lines):
            line = lines[j]
            if line.strip() and (len(line) - len(line.lstrip())) <= indent:
                break
            body.append(line)
            j += 1
        script = '\n'.join(body)
        # strip the block's own indentation, which GitHub does not count
        script = '\n'.join(
            l[indent + 2:] if l.startswith(' ' * (indent + 2)) else l.lstrip()
            for l in script.split('\n')
        )
        blocks.append((i + 1, script))
        i = j
    return blocks



def container_scripts(text):
    """[(line_number, script)] for every single-quoted `-lc '...'` container command.

    The live-session step runs the whole gateway inside `bash -lc '<script>'`. That script is
    a single-quoted YAML string, so ONE apostrophe anywhere inside it - including in a comment -
    closes the string and the container dies at start with
    "-c: line N: syntax error: unexpected end of file" (2026-12-15, an "chat's" in a comment,
    six minutes of a dark bot). YAML parses fine; only the shell sees it. So the shell is what
    we ask.
    """
    out = []
    lines = text.split('\n')
    i = 0
    while i < len(lines):
        if "-lc '" in lines[i]:
            body = []
            j = i + 1
            while j < len(lines) and lines[j].strip() not in ("' &", "'"):
                body.append(lines[j])
                j += 1
            out.append((i + 1, '\n'.join(body)))
            i = j
        i += 1
    return out


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else DEFAULT
    if not os.path.exists(path):
        print('FAIL: %s does not exist' % path)
        return 1
    text = open(path, encoding='utf-8').read()
    problems = []

    # Session-script invariants (learning log: on 2026-12-18 a reverted one-shot passed every
    # harness we had, because a boot that runs to its end looks the same either way).
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import check_session_main
    if check_session_main.main(check_session_main.DEFAULT):
        problems.append('config/session_main.sh failed its invariants (see the lines above)')

    if '\t' in text:
        problems.append('file contains a tab character; YAML forbids tabs for indentation')

    # YAML parse, when PyYAML is available on this machine
    try:
        import yaml
        try:
            yaml.safe_load(text)
            print('yaml: parses')
        except Exception as exc:  # noqa: BLE001
            problems.append('yaml does not parse: %s' % exc)
    except ImportError:
        print('yaml: skipped (PyYAML not installed here)')

    for line_no, script in container_scripts(text):
        if "'" in script:
            bad = next(l for l in script.split('\n') if "'" in l)
            problems.append(
                "container command at line %d contains a single quote, which closes the "
                "quoted string and kills the container at start: %s" % (line_no, bad.strip()[:90]))
            continue
        proc = subprocess.run(['bash', '-n'], input=script, text=True,
                              capture_output=True)
        if proc.returncode != 0:
            problems.append('container command at line %d is not valid shell:\n%s'
                            % (line_no, (proc.stderr or proc.stdout).strip()[:400]))
        else:
            print('container command line %d: bash -n clean' % line_no)

    blocks = run_blocks(text)
    if not blocks:
        problems.append('no run: blocks found; is this the right file?')
    worst = 0
    for line_no, script in blocks:
        size = len(script)
        worst = max(worst, size)
        flag = ''
        if size > HARD_LIMIT:
            flag = '  <-- OVER GITHUB LIMIT'
            problems.append('run block at line %d is %d chars, over GitHub\'s %d'
                            % (line_no, size, HARD_LIMIT))
        elif size > GUARD_LIMIT:
            flag = '  <-- over our %d guard' % GUARD_LIMIT
            problems.append('run block at line %d is %d chars, over the %d guard'
                            % (line_no, size, GUARD_LIMIT))
        print('run block line %-5d %6d chars%s' % (line_no, size, flag))

    print('largest run block: %d chars (guard %d, GitHub %d)'
          % (worst, GUARD_LIMIT, HARD_LIMIT))

    # actionlint catches expression and shell problems GitHub also rejects
    lint = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'actionlint')
    lint = os.path.normpath(lint)
    if os.path.exists(lint):
        proc = subprocess.run([lint, '-no-color', path], capture_output=True, text=True)
        if proc.returncode != 0:
            problems.append('actionlint failed:\n%s' % (proc.stdout + proc.stderr).strip())
        else:
            print('actionlint: clean')

    if problems:
        print('\nNOT SAFE TO PUSH:')
        for p in problems:
            print(' - ' + p)
        print('\nFix: move long inline shell/python into a file under config/ and '
              'call it in one line from the workflow.')
        return 1
    print('\nOK to push.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
