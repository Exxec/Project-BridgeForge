---
name: suite-finish
description: "Close out a BridgeForge suite task with evidence, open decisions and a resumable handoff."
---

From BridgeForge, run `python -m tools.suite_session` and inspect each touched checkout's status and diff.
Compare the task acceptance criteria to observed test results, independent review and live evidence.
Run `python -m bridgeforge roadmap-lint` and `python -m bridgeforge docs-index --check` in the project environment.
Reconcile board entries with GitHub when applicable. Check downstream contracts and note incomplete checks.
Use the owning project's publication workflow only within the user's request.

Return a handoff with checkout, branch, exact commit, uncommitted files, PRs, verification commands and outcomes,
owner decisions, pending jobs and the next safe step. Include relevant job IDs and evidence paths without secrets.
On resumption recheck HEAD, status and job results before relying on the handoff.
