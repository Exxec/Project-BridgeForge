#!/usr/bin/env bash
# Wait for a pull request's CI to settle, then merge it only when GitHub says CLEAN, by the head commit CI saw.
# Usage: merge_when_clean.sh PR [--no-merge] [--timeout SECONDS]
#   --no-merge   only wait and report (exit 0 when CLEAN)
# The head SHA is read again on every poll, so a push during the wait restarts the wait for the new head instead of
# merging (or reporting) a stale one. A run counts as settled only once its last job has passed (LAST_JOB below): GitHub creates that job
# after the last test shard ends, and in the second between them nothing is pending and every check is green (106.3 area 9). UNSTABLE means a red check: it is never merged (#185 was, by mistake, 2026-11-19).
# Exit: 0 merged (or CLEAN with --no-merge); 1 settled but not CLEAN; 124 timeout; 2 usage.
set -euo pipefail
PR="${1:?PR number}"; shift
[[ "$PR" =~ ^[0-9]+$ ]] || { echo "PR must be a number" >&2; exit 2; }
MERGE=1; TIMEOUT=5400
while [ $# -gt 0 ]; do
    case "$1" in
        --no-merge) MERGE=0 ;;
        --timeout) TIMEOUT="${2:?seconds}"; shift ;;
        *) echo "unknown option: $1" >&2; exit 2 ;;
    esac
    shift
done
POLL=30; waited=0; head=""
# The last job of this repository's CI: Coverage, or for a change of documents only the Documentation tests (tests/test_merge_train.py keeps
# the names equal to the workflow's and merge-train's). Run from another repository there is no such job to wait for.
LAST_JOB='^(Coverage \(ubuntu / Python 3\.15\)|Documentation tests)'$'\t''pass'$'\t'
top="$(git rev-parse --show-toplevel 2>/dev/null || echo .)"
if ! grep -q 'name: Coverage (ubuntu / Python 3.15)' "$top/.github/workflows/ci.yml" 2>/dev/null; then
    echo "this repository's last CI job is not known: waiting for the listed checks only"; LAST_JOB='.'
fi
# gh prints a multi-line "hint: ... gh event listen" on stderr at every call (seen 2026-11-20, PR #194: ten copies). Keep
# stderr out of the log and show it only when a call fails.
errors="$(mktemp)"; trap 'rm -f "$errors"' EXIT
gh() { command gh "$@" 2>"$errors" || { cat "$errors" >&2; return 1; }; }
sleep 15  # checks register a few seconds after a push; an empty list must not read as "settled"
while [ "$waited" -lt "$TIMEOUT" ]; do
    now="$(gh pr view "$PR" --json headRefOid,mergeStateStatus,state -q '.headRefOid + " " + .mergeStateStatus + " " + .state')"
    read -r sha status state <<<"$now"
    if [ "$state" = "MERGED" ]; then echo "PR #$PR is already merged"; exit 0; fi
    if [ "$state" != "OPEN" ]; then echo "PR #$PR is $state" >&2; exit 1; fi
    if [ -n "$head" ] && [ "$sha" != "$head" ]; then echo "head moved $head -> $sha: waiting for the new head's CI"; fi
    head="$sha"
    checks="$(gh pr checks "$PR" 2>/dev/null || true)"
    total="$(printf '%s\n' "$checks" | grep -c . || true)"
    pending="$(printf '%s\n' "$checks" | grep -c -E $'\t(pending|queued|in_progress)\t' || true)"
    if [ "$total" -gt 0 ] && [ "$pending" -eq 0 ] && [ "$status" != "UNKNOWN" ] && [ "$status" != "BLOCKED" ]; then
        failing="$(printf '%s\n' "$checks" | grep -v -E $'\t(pass|skipping)\t' || true)"
        if [ -z "$failing" ] && ! printf '%s\n' "$checks" | grep -q -E "$LAST_JOB"; then  # its last job is still to come
            sleep "$POLL"; waited=$((waited + POLL)); continue
        fi
        # GitHub's merge state can lag the last check: #195 read UNSTABLE with every check green, then CLEAN a minute
        # later (2026-11-20). Not CLEAN with nothing failing is read again before it is believed.
        if [ "$status" != "CLEAN" ] && [ -z "$failing" ] && [ "${relooks:-0}" -lt 4 ]; then
            relooks=$(( ${relooks:-0} + 1 )); sleep "$POLL"; waited=$((waited + POLL)); continue
        fi
        [ -n "$failing" ] && printf '%s\n' "$failing"
        echo "STATUS $status $head"
        if [ -n "$failing" ]; then echo "a check is red: not merging, whatever GitHub's state says" >&2; exit 1; fi
        if [ "$status" != "CLEAN" ]; then echo "not CLEAN: not merging" >&2; exit 1; fi
        [ "$MERGE" -eq 0 ] && exit 0
        gh pr merge "$PR" --merge --match-head-commit "$head"
        gh pr view "$PR" --json state -q .state
        exit 0
    fi
    sleep "$POLL"; waited=$((waited + POLL))
done
echo "TIMEOUT after ${TIMEOUT}s; last status ${status:-?} at ${head:-?}" >&2
exit 124
