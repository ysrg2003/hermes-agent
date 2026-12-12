#!/usr/bin/env bash
# Repo skills are the source of truth; the runtime copy is only a fallback.
#
# Boot order used to lose repo skill edits (verifier 2026-12-13): the workflow
# copies custom_skills into .hermes-memory/skills, then the private vault is
# rsynced over .hermes-memory, so last run's older copy replaced the new repo
# file while the repo still looked fixed. This script is called again AFTER the
# vault restore, so the repo version wins, and it records every file whose
# runtime copy differed instead of overwriting it silently. The save loop then
# pushes the merged .hermes-memory back to the vault, so the vault converges.
#
# Safe to run twice, safe on a first boot with no vault, never destructive: it
# only ever writes files that exist under custom_skills/.
set -u
SRC=custom_skills
DEST=.hermes-memory/skills
REPORT=.hermes-memory/session-logs/skills_sync.log

if [ ! -d "$SRC" ]; then
  echo "skills_sync: no $SRC in this checkout, nothing to do"
  exit 0
fi
mkdir -p "$DEST" .hermes-memory/session-logs

copied=0
diverged=0
while IFS= read -r f; do
  rel=${f#"$SRC"/}
  tgt="$DEST/$rel"
  if [ -f "$tgt" ] && ! cmp -s "$f" "$tgt"; then
    diverged=$((diverged + 1))
    printf '%s | DIVERGED | %s | repo=%sB runtime=%sB | repo wins\n' \
      "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$rel" \
      "$(wc -c <"$f")" "$(wc -c <"$tgt")" >>"$REPORT"
  fi
  mkdir -p "$(dirname "$tgt")"
  cp -f "$f" "$tgt" && copied=$((copied + 1))
done < <(find "$SRC" -type f | sort)

echo "skills_sync: $copied repo skill file(s) applied, $diverged differed from the runtime copy (repo won)"
if [ "$diverged" -gt 0 ]; then
  echo "::warning::skills_sync: $diverged skill file(s) differed from the runtime copy; repo version applied (see $REPORT)"
fi
if [ -n "${GITHUB_STEP_SUMMARY:-}" ]; then
  echo "skills_sync: $copied applied, $diverged diverged from the runtime copy" >>"$GITHUB_STEP_SUMMARY"
fi
exit 0
