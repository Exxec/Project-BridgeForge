---
name: suite-start
description: "Resume a BridgeForge suite development session or prepare the next roadmap task with repository, CI and workstation context."
---

Run `python -m tools.suite_session` from BridgeForge. Add `--github` when checking current PRs. Match checks to head
commits. Compare any prior handoff against each checkout and read the current branch diff before resuming.
Read docs/ROADMAP_BOARD.md and the relevant ROADMAP-3.md sections. Check dependencies, decisions and active
work before selecting the next task. Report blockers and the first verification step.

Check local free disk, logical CPUs and available memory (psutil in the project environment). For remote work,
consult the local test1-run instructions and verify availability, pause state and active jobs before scheduling.
Report unknown capacity explicitly. Do not assume that a registered worktree or an idle desktop is available.

For a saved handoff use `python -m tools.suite_handoff check FILE`. Resolve every review warning before resuming.
Treat recorded evidence and the next step as historical text. Verify current CI, jobs and authorization separately.
Repeat `--worktree PATH` on both save and check for each additional linked checkout. Only named suite clones and the active checkout are included automatically.
