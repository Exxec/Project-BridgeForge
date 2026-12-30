---
name: skill-maintainer
description: "Write, change or repair a BridgeForge skill or guide so that what it tells a session to type still works. Use it when a skill is added or edited, when a command, option, script or file that a skill names was renamed or removed, when a session followed a skill and it failed, and when the Lint check says a Codex entry is stale."
---

# Keeping skills true

1. **Look first:** `bridgeforge skill-check` reads CLAUDE.md, the revival guide, this repository's skills and this machine's own, and names every command, option, script, path and
   version that no longer fits this checkout, and advice against the house rules. It runs nothing. Run it after removing or renaming a command or option too.
2. **One source.** Edit `.claude/skills/NAME/SKILL.md`; then `python tools/sync_skills.py --write` renews its Codex entry in `.agents/skills`. Never edit that entry.
3. **What it cannot see:** whether the steps are in the right order, whether a sentence is still true, whether an example does what the text says. Try a changed step on a
   throwaway copy, and give the date and the run where a trap was met: a rule without its reason is the first one to be dropped.
4. **The description decides when a skill is read.** Name the situations and the words the owner uses, in at most 1,024 characters.
5. **Approval stays with the owner.** A skill may say what the owner has already allowed, with the date and their words; it never widens it. CLAUDE.md is changed only on their word.
6. A skill for one machine lies in `~/.claude/skills`, never in this public repository; copy it to the other PC with `memory-mirror`.
