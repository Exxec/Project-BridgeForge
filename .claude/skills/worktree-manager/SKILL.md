---
name: worktree-manager
description: "Audit BridgeForge or the seven-project suite for registered, detached, missing, locked and unmerged worktrees or reserve a locked task checkout on explicit request."
---

Run `python -m tools.worktree_inventory --suite --summary` from the BridgeForge root. Omit --summary for details,
or --suite for only this clone. Read outside_base as a count of commits outside the cached origin/HEAD.
Zero means reachable. It provides no evidence about active users, ignored files or permission to remove anything.

List primary, dirty, locked, detached, missing and unknown entries separately. Preserve all worktrees.
Before suggesting any retirement verify the remote base is fresh, open PRs and active jobs have been checked,
and unique commits, ignored evidence and untracked work are accounted for. Report any gaps and leave affected
trees protected. This audit never removes, prunes, unlocks or relocates worktrees.

## Task allocation and retirement

From the BridgeForge root use `python -m tools.task_worktrees allocate 122.1 --owner NAME` to preview the
sibling directory, branch and cached origin/HEAD commit. Verify the base includes the required work before
adding `--apply --expected FULL_SHA` to an authorized allocation. A failed Git command may leave a directory for inspection.
The lock records ownership and prevents automatic pruning. It does not prevent edits.

Run `python -m tools.task_worktrees preview 122.1` again immediately before any retirement decision.
The JSON blockers include checks that require current external evidence. The preview never unlocks or removes a tree.
