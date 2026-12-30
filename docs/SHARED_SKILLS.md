# Suite skills

Run commands from the BridgeForge checkout with Python 3.15. Open that checkout as the project
for repository skill discovery. Reload your agent session after adding an entry.

Edit the instructions in `.claude/skills/<name>/SKILL.md`. Use one-line name and description fields,
in that order, inside the frontmatter. Use a JSON double-quoted string for descriptions containing
YAML punctuation. Keep scripts beside the source. Run `python tools/sync_skills.py --write`, review
the generated `.agents/skills` diff and commit both sides. Running without the flag checks drift.
An independent entry or orphan requires manual review. The generator never removes files.

Run `bridgeforge suite-skills` on each workstation: it finds the clones of the seven projects as
`suite-sync` does and lists their skills and the machine's own ones. A machine skill that is MISSING or
INCOMPLETE means that step remains unverified there. Keep host details, memory, private configuration
and credentials out of Git. TWO SOURCES means both sides were written by hand: compare them before
adopting this layout. The command modifies nothing.
