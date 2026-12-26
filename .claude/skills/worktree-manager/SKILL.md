---
name: worktree-manager
description: "Audit BridgeForge or the seven-project suite for registered, detached, missing, locked and unmerged worktrees without changing them."
---

Run `python -m tools.worktree_inventory --suite --summary` from the BridgeForge root. Omit --summary for details,
or --suite for only this clone. Read outside_base as a count of commits outside the cached origin/HEAD.
Zero means reachable. It provides no evidence about active users, ignored files or permission to remove anything.

List primary, dirty, locked, detached, missing and unknown entries separately. Preserve all worktrees.
Before suggesting any retirement verify the remote base is fresh, open PRs and active jobs have been checked,
and unique commits, ignored evidence and untracked work are accounted for. Report any gaps and leave affected
trees protected. This audit never removes, prunes, unlocks or relocates worktrees.
