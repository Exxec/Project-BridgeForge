# Suite skills

Run commands from the BridgeForge checkout with Python 3.15. Open that checkout as the project
for repository skill discovery. Reload your agent session after adding an entry.

Edit the instructions in `.claude/skills/<name>/SKILL.md`. Use one-line name and description fields,
in that order, inside the frontmatter. Use a JSON double-quoted string for descriptions containing
YAML punctuation. Keep scripts beside the source. Run `python tools/sync_skills.py --write`, review
the generated `.agents/skills` diff and commit both sides. Running without the flag checks drift.
An independent entry or orphan requires manual review. The generator never removes files.

Run `python -m tools.suite_layout` on each workstation to inventory sibling clones and local skills.
It lists the machine instructions available under the current home without copying them. Consult the
matching local file for an authorized machine task. Missing instructions or prerequisites mean that
step remains unverified. Keep host details, memory, private configuration and credentials out of Git.
For a sibling with existing entries, compare its own instructions before adopting this layout.
The inventory does not modify any repository.

## Sessions

Use `python -m tools.suite_session` for a local JSON report. Each project lists its known checkouts.
A nonzero exit indicates a missing checkout, an unresolved checkout state or unavailable requested PR data.
Local results compare against cached tracking refs. Use `--fetch` for fresh refs and `--github` for open PRs
and their individual check results. Read CI conclusions separately from the checkout exit code.

After reviewing the report, `--apply` fetches and attempts fast-forwards on clean main and master checkouts
with matching GitHub origins and tracking branches, including recognized duplicates. Each update is independent.
Private or unpublished branches stay on their current commits. Run suite-start and suite-finish from the same
checkout so the handoff identifies the correct worktree.

## Worktrees

Run `python -m tools.worktree_inventory --suite --summary` to count registrations across known clones.
Omit `--suite` to limit the scan to BridgeForge and omit `--summary` for JSON records. The audit reads
cached origin/HEAD, never fetches, and reports an incomplete comparison with a nonzero exit. A clean tree
can still have ignored evidence, an active user or an open PR. No result authorizes cleanup.

## Session handoffs

Run `python -m tools.suite_handoff save FILE --next "next step" --evidence "check outcome"` with a new local
path outside the checkout. Use repeated --evidence options for tests, PRs, decisions and active jobs. The file
contains local paths and Git status. Keep it private. Existing files are never overwritten.
On resumption run `python -m tools.suite_handoff check FILE` from the original worktree. Exit 1 requests
review, including when an unchanged dirty checkout might hide different edits. Exit 2 indicates a command or
file error. A clean comparison covers local Git state only. Recheck jobs, PRs and approval before continuing.
Repeat `--worktree PATH` on both save and check for each additional linked checkout. Only named suite clones and the active checkout are included automatically.

## Task allocation and retirement

From the BridgeForge root use `python -m tools.task_worktrees allocate 122.1 --owner NAME` to preview the
sibling directory, branch and cached origin/HEAD commit. Verify the base includes the required work before
adding `--apply --expected FULL_SHA` to an authorized allocation. A failed Git command may leave a directory for inspection.
The lock records ownership and prevents automatic pruning. It does not prevent edits.

Run `python -m tools.task_worktrees preview 122.1` again immediately before any retirement decision.
The JSON blockers include checks that require current external evidence. The preview never unlocks or removes a tree.

## Roadmap planning

Run `python -m tools.roadmap_executor --slots 2` for a JSON preview. The order, prerequisites and path
scopes in `rules()` are initial estimates for 106–127 pending the full suite graph in 111. Only DONE
satisfies a dependency. OPEN is necessary for selection. Each blocker lists the missing items, conflicting
scope, slot shortage or approval needed. For 106.3 use --pilot-approved only after the owner authorizes
expansion. Verify partial work and PRs before starting. No command in the roadmap is executed.

The default budget is one task, with a ceiling of four per invocation. Count other active jobs manually.
The planner counts registered task branches and owner locks in this clone. For a handoff add --resume FILE
and any --worktree PATH options used at save time. A mismatch stops the run. To reserve, repeat the preview
with --reserve TASK --owner NAME --expected FULL_SHA. Unlike standalone allocation this starts from the
reviewed checkout HEAD. A concurrent reservation fails closed. Inspect abandoned bf-plan.lock files in
the common Git directory before any manual recovery.

## Independent review packets

Use an item 106 inventory for one area, with one-based line numbers and kinds K1 through K9.
For example, a synthetic inventory for the packet tool itself could contain the following.

```json
{"area":"tools","author":"builder","sites":[{"path":"tools/suite_review.py","line":1,"kind":"K4"}]}
```

Use different local paths outside the checkout for the inventory and packet. Run
`python -m tools.suite_review assign INVENTORY PACKET --reviewer NAME` from the BridgeForge root.
The coordinator records the independent responses in the packet's results array, in inventory order.
Keep the assignment section intact. Leave unreviewed entries null. A reviewed site needs a verdict of
sound, fault or unclear plus an evidence string. A fault also needs a verification string describing
the confirming test, run or source lines. Example of a result from a hypothetical review:

```json
{"verdict":"fault","evidence":"Empty input reported success","verification":"Reproduced with the empty fixture"}
```

Run `python -m tools.suite_review check INVENTORY PACKET` before recording the results. Exit 0 requires
every assigned site to be sound with evidence. Exit 1 indicates gaps, faults or a stale revision.
Exit 2 means the packet or input could not be checked. The gap, unconfirmed and verified fault lists use one-based inventory
positions. A changed HEAD invalidates the packet even if the edits were unrelated. Reassign if a source
disappears. No verdict validates its own evidence. Record actual outcomes in the item 106 review log.
