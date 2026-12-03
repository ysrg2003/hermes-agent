#!/usr/bin/env bash
# Deterministic pre-DONE check for any coding task (Gemini convo turn 52:
# the poor-man's substitute for Claude Code's PostToolUse/Stop hooks).
# Run inside the project directory. Exit non-zero = NOT done.
set -e

if [ -f "package.json" ]; then
  if [ -f "tsconfig.json" ]; then
    npx --yes tsc --noEmit
  fi
  if jq -e '.scripts.build' package.json >/dev/null 2>&1; then
    npm run build
  fi
  if jq -e '.scripts.test' package.json >/dev/null 2>&1; then
    npm test -- --watchAll=false 2>/dev/null || npm test
  fi
elif [ -f "pyproject.toml" ] || [ -f "requirements.txt" ]; then
  if command -v pytest >/dev/null 2>&1 && ls tests test 2>/dev/null | grep -q .; then
    pytest -q
  else
    python3 -m py_compile $(find . -name "*.py" -not -path "./.venv/*" -not -path "./venv/*")
  fi
elif [ -f "go.mod" ]; then
  go build ./... && go vet ./...
elif [ -f "Cargo.toml" ]; then
  cargo check
else
  echo "No known project type detected; skipping automated checks."
fi

echo "ALL CHECKS PASSED"
