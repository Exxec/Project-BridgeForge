---
name: suite-finish
description: "Close a BridgeForge work session or task so that the next one can go on without guessing: name the open ends of every worktree, compare the work with its task, and write a handoff that suite-start checks. Use it when a task is done, before a long break or a context that is about to end, when the owner says \"wrap up\" or \"stop here\", and before handing work to another session or PC."
---

# Finishing a session

1. Compare what was built with the item's task (`bridgeforge roadmap-next ITEM` prints it). What is missing goes into the item's text and its Status note.
2. `bridgeforge suite-finish --next "..." [--evidence "..."] [--pending "..."]`. Repeat `--evidence` for what was *seen* (the suite's own line, a pull request,
   a run's id) and `--pending` for jobs still running and questions still open. `--known F-...` or `--known RC8-57` names a record the
   work rests on (`bridgeforge knowledge WORDS` finds it); it is shown how that record stands, and suite-start says whether it still does. No secrets, no names, no whole logs.
3. It names the open ends per worktree, the main checkout among them: files not committed, commits on this machine only, code no reviewer has read as it is
   now, a review finding still open, a suite that has not run on this commit; and a stale board or roadmap, and a branch without a folder that was not pushed.
   Stashes are not looked at. "To be looked at" lines name what another project reads of the changed files: run the checks they name. Close what can be closed (`bridgeforge-pr`), then run it again; exit 0 means none is left.
4. The handoff is written with open ends too: an interrupted session needs it most. It lies in `bridgeforge-state/handoffs/` on this machine; for the other
   PC copy it with `memory-mirror`'s way of copying, and push the branches first: a commit on this machine only cannot be gone on with there.
