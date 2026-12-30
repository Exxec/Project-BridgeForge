#!/usr/bin/env bash
# Pre-commit checks for a BridgeForge change, run from the checkout root (bridgeforge-pr skill, step 3).
# Fast (about a minute); the full suite still has to run before the commit.
# Usage: bash .claude/skills/bridgeforge-pr/scripts/checks.sh [path-to-python]
set -u
PY="${1:-.venv/Scripts/python.exe}"
[ -x "$PY" ] || PY="$(git rev-parse --show-toplevel 2>/dev/null)/.venv/Scripts/python.exe"
failed=0
step() { printf '\n== %s\n' "$1"; }

# The tests that hold a limit read every module, so no changed file points at them; CI failed on one three times for #406 and #408
# (ROADMAP-3 104.63). They run beside the steps below, each in its own process.
LIMIT_TESTS="test_module_size test_silent_handlers test_duplication_audit test_safeio_ratchet test_source_paths test_fixers_package test_refactor_imports test_ci_setup test_walk_order test_jsonl_readers test_csv_reader_ratchet test_game_json_reader_ratchet"
LIMIT_LOGS="$(mktemp -d)"
limit_pids=""
for name in $LIMIT_TESTS; do
    "$PY" -m unittest "tests.$name" > "$LIMIT_LOGS/$name.txt" 2>&1 &
    limit_pids="$limit_pids $name:$!"
done

step "ruff"
RUFF_PIN="$(sed -n 's/^required-version = "==\(.*\)"$/\1/p' pyproject.toml)"
uvx "ruff@${RUFF_PIN:-latest}" check . || failed=1

step "type check (no file may gain type errors; 105.4)"
"$PY" tools/type-check.py || failed=1

step "roadmap-lint"
"$PY" -m bridgeforge roadmap-lint || failed=1

step "roadmap board (regenerates docs/ROADMAP_BOARD.md when stale; item 101)"
"$PY" -m bridgeforge roadmap-board --write docs/ROADMAP_BOARD.md || failed=1

step "docs index (regenerates docs/CHECKS.md and docs/COMMANDS.md when stale)"
"$PY" -m bridgeforge docs-index || failed=1

step "generated files and release notes"
"$PY" -m unittest tests.test_cli_golden tests.test_checks_index tests.test_roadmap_lint tests.test_roadmap_status tests.test_roadmap_board tests.test_release_notes 2>&1 | tail -3
[ "${PIPESTATUS[0]}" -eq 0 ] || failed=1

step "limit tests"
for entry in $limit_pids; do
    name="${entry%%:*}"
    if wait "${entry##*:}"; then echo "ok   $name"; else echo "FAIL $name"; tail -n 25 "$LIMIT_LOGS/$name.txt"; failed=1; fi
done
rm -r "$LIMIT_LOGS"

step "changes"
git status --short
if git status --short | grep -q '^.. bridgeforge/' && ! git status --short | grep -q 'changelog.d/'; then
    echo "NOTE: code changed but no changelog.d/ fragment is staged or new"
fi

if [ "$failed" -ne 0 ]; then
    echo; echo "CHECKS FAILED"; exit 1
fi
echo; echo "checks passed; now run the full suite (step 4)"
