#!/usr/bin/env python3
"""Guards for config/session_main.sh: one-shots a revert can quietly undo.

A boot that runs to its end cannot tell a reverted one-shot from a correct one. On 2026-12-18
head c71680b carried the old stuck-session block again (it was built from a copy taken before
7e7f930). That block asks [y/N] on a non-interactive stdin, gets no answer, changes nothing,
exits 0, prints "delete finished rc=0" from the pipeline's tee, and writes the done-marker - so
the one-shot is marked done while the admission stays blocked. Boot 497 is the evidence for the
first half: the prompt, "nothing was changed", and no rc line at all.

Run this before pushing session_main.sh:

    python3 config/check_session_main.py [path]
"""
import os
import shutil
import subprocess
import sys
import tempfile

DEFAULT = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    'config', 'session_main.sh',
)


def _stuck_block(lines):
    """The STUCK_MARK one-shot, from its assignment to its closing fi."""
    start = next(i for i, l in enumerate(lines) if l.startswith('STUCK_MARK='))
    end = next(i for i, l in enumerate(lines) if i > start and l == 'fi')
    return lines[start:end + 1]


def _run_block(path, tmpdir, docker_rc):
    lines = open(path, encoding='utf-8').read().split('\n')
    markers = os.path.join(tmpdir, 'markers.log')
    script = '\n'.join([
        'set -e -o pipefail',
        'BOOT_MARKERS=%s' % markers,
        'docker() { return %d; }' % docker_rc,
        'timeout() { shift; "$@"; }',
    ] + _stuck_block(lines) + ['wait'])
    proc = subprocess.run(['bash', '-c', script], cwd=tmpdir, capture_output=True, text=True)
    out = ''
    if os.path.exists(markers):
        out = open(markers, encoding='utf-8', errors='replace').read()
    done = os.path.join(tmpdir, '.hermes-memory', 'stuck-session-discarded.done')
    return out, os.path.exists(done), proc


def run_delete_block(path, tmpdir):
    """Run the real block twice: docker failing, then docker succeeding.

    A grep cannot see that the assignment above the rc capture kills the shell, and a single run
    cannot see that the block stops in the right place. So: with docker failing it must name
    discard as the step that failed, must not attempt the delete, and must leave no marker; with
    docker succeeding it must report both rcs as 0 and write the marker.
    """
    problems = []
    out, done, proc = _run_block(path, tmpdir, 1)
    if 'stuck-session: discard finished rc=1' not in out:
        problems.append('with docker failing, the block did not report "discard finished rc=1"; '
                        'markers held %r, stderr %r' % (out[-200:], (proc.stderr or '')[-160:]))
    if 'stopped after discard' not in out:
        problems.append('with docker failing, the block did not say it stopped after discard')
    if done:
        problems.append('the done-marker was written although the delete failed')
    sub = os.path.join(tmpdir, 'ok')
    os.makedirs(os.path.join(sub, '.hermes-memory'), exist_ok=True)
    out2, done2, proc2 = _run_block(path, sub, 0)
    if 'stuck-session: delete finished rc=0' not in out2:
        problems.append('with docker succeeding, the block did not report "delete finished rc=0"; '
                        'markers held %r, stderr %r' % (out2[-200:], (proc2.stderr or '')[-160:]))
    if not done2:
        problems.append('with docker succeeding, the done-marker was not written')
    return problems

WORKFLOW = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    '.github', 'workflows', 'hermes.yml',
)


def check_workflow_invariants():
    """The shutdown block in hermes.yml must never message the chat.

    Owner via main 2026-12-18: he asked why the errors exist at all, and a count he cannot act
    on is noise that makes a working bot look broken. The block now writes the count and the
    component names to .hermes-memory/logs/errors-summary.log and sends nothing to Telegram.
    That fix was reverted twice in one evening by pushes built from a stale copy (dca7b63 was
    lost, then 5fcd682), so the invariant is checked here instead of trusted: an empty grep in
    CI is the proof, a matching hash is not.
    """
    if not os.path.exists(WORKFLOW):
        return ['%s does not exist' % WORKFLOW]
    text = open(WORKFLOW, encoding='utf-8').read()
    out = []
    if 'sendMessage' in text:
        out.append('hermes.yml sends a Telegram message (sendMessage): the shutdown block must '
                   'write to .hermes-memory/logs/errors-summary.log, never to the chat')
    if 'error line(s)' in text:
        out.append('hermes.yml still carries the "error line(s)" count message text')
    if 'errors-summary' not in text:
        out.append('hermes.yml has no errors-summary line: the error count has nowhere to go')
    return out


def main(path=None):
    if path is None:
        path = sys.argv[1] if len(sys.argv) > 1 else DEFAULT
    if not os.path.exists(path):
        print('FAIL: %s does not exist' % path)
        return 1
    lines = open(path, encoding='utf-8').read().split('\n')
    problems = []

    problems.extend(check_workflow_invariants())

    delete = [l for l in lines if 'hermes sessions delete' in l]
    if not delete:
        problems.append('no `hermes sessions delete` line: the stuck-admission one-shot is gone')
    else:
        if not any('hermes sessions delete --yes' in l for l in delete):
            problems.append('the delete line has no --yes: with no stdin it asks [y/N], changes '
                            'nothing and exits 0 (boot 497, 13:22Z)')
        if not any('_stuck_rc=$?' in l for l in lines):
            problems.append('no `_stuck_rc=$?`: the status would come from the pipeline (tee), '
                            'not from the delete, so rc=0 is printed either way')
        if not any('if [ "$_stuck_rc" -eq 0 ]' in l for l in lines):
            problems.append('the done-marker is not gated on a real rc=0')

    first_use = next((n for n, l in enumerate(lines) if 'ctx-probe cap_flat' in l), None)
    assign = next((n for n, l in enumerate(lines) if l.startswith('BOOT_MARKERS=')), None)
    if assign is None:
        problems.append('BOOT_MARKERS is never assigned')
    elif first_use is not None and assign > first_use:
        problems.append('BOOT_MARKERS is assigned at line %d, after its first use at line %d: '
                        'the earlier lines reach boot.log only, which keeps 400 lines'
                        % (assign + 1, first_use + 1))

    tmpdir = tempfile.mkdtemp(prefix='stuck-block-')
    try:
        problems.extend(run_delete_block(path, tmpdir))
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)

    if problems:
        print('session_main.sh NOT SAFE:')
        for p in problems:
            print(' - ' + p)
        return 1
    print('session_main.sh: delete passes --yes, status captured before the pipe, marker gated on rc=0')
    return 0


if __name__ == '__main__':
    sys.exit(main())
