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


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else DEFAULT
    if not os.path.exists(path):
        print('FAIL: %s does not exist' % path)
        return 1
    text = open(path, encoding='utf-8').read()
    problems = []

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
