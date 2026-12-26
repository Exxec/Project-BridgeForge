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
