---
name: bridgeforge-new-check
description: Add or change a BridgeForge scanner check the way that holds up, from a crash or defect seen in a live run to a merged check. Covers the evidence (dialog text, stack trace, javap of the target core), the rule and its false alarms, tests that fail first, a one-minute sweep of the check over every workspace's original and live-tested copy, and the registries a new finding id needs. Use it whenever a live run stops on something "every check passed", when a roadmap item says "wanted: a check that ...", when a finding turns out to be a false alarm, or when the user asks for a new scan rule, detector or finding id.
---

# A new scanner check, or a corrected one

Built from the six checks of 2026-12-28 (ROADMAP-3 104.39, 104.41). Their tests all passed while the rules still had four kinds of
false alarm; only the sweep in step 4 showed them.

## 1. The evidence

- The run's dialog: `logs/<TESTID>.windows.txt`. The stack trace: `logs/<TESTID>.stdout.log`, from `ERROR`.
- What the game does, by `javap -p -c` on the target core: does it throw, return null or ignore? Look at the exception table too.
  RC10's `getSpriteName` throws for a key its category lacks but returns null for a category nothing has: two severities, not one.
- Record a proven fact as a row of `docs/RC8_BEHAVIOUR.md`.

## 2. The rule

- The mod's untouched `In operation/<Mod>/original/` is the positive case. `working/` is already fixed.
- Before writing it, look for a reader that exists: `scan_classfile`, `scan_javatext`, `scan_references._dependency_roots`,
  `genome/literal_sinks.sink_of` (which argument of which call a literal reaches, in a jar).
- Ask each of these; each one was a real false alarm:
  - Is the text commented out (`#` in the game's JSON and CSV, `//` in Java)?
  - Does the game read this file at all? (`factions.csv` and `economy.json` list the ones it does.)
  - Can the id hold spaces?
  - Does the mod define it itself, or a declared dependency, or a file of the same path in the game?
  - Is it behind `isModEnabled` (`_blank_mod_guarded_blocks`)?
  - Does the same call take another pair of strings further on?
  - Did we already port it (a helper that calls the new API)?
- With no game folder, or an unreadable file, report nothing: absence cannot be shown.
- One module per subject, under 800 lines. `REVIEW` unless the fix is certain. `MEDIUM` when a declared dependency may supply it.

## 3. Tests first

One test per answer above, plus the positive case with its exact evidence. A jar case compiles a small class with
`javac -encoding UTF-8 -proc:none`. Watch each fail before the rule exists.

## 4. The sweep (about a minute)

```bash
export BRIDGEFORGE_DATA_ROOT="<main checkout>"     # from a worktree
python .claude/skills/bridgeforge-new-check/scripts/sweep_check.py <scratch>/a.json scan_named_lookups:_scan_named_lookups
```

- The mod that crashed must be listed under `original`.
- Read **every** line under `working`: that mod passed a live run, so the finding is a false alarm, code that never runs, or a
  defect the run did not reach. Look at the source each time and say which.
- After a change to the rule, run it again with `--compare <scratch>/a.json` and explain each GONE and NEW line.
- Not while a live run is going.

## 5. The registries

A new finding id goes in `bridgeforge/automation_tiers.json` (its tier; `decision` when a person must choose) and
`bridgeforge/check_dates.json` (today). Then `python -m bridgeforge docs-index`. Ship it with the `bridgeforge-pr` skill; its section
"A change to a scanner check" has the slower whole-archive comparison, for a change to a check that archives already carry.
