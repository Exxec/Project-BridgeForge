# Changelog

## 0.4.5 (unreleased)

## 0.4.4 (2027-01-01)

Version 0.4.3 was neither tagged nor published, so this release brings its changes too; they are listed one by one under
[0.4.3](https://github.com/Exxec/Project-BridgeForge/blob/main/CHANGELOG.md). Coming from 0.4.2, this is what you will notice:

- **The target is Starsector 0.98.5a-RC10.** `requalify` says what a new game build still needs, `target-impact` reports more kinds of changed
  game methods, and `obf-relink` maps renamed obfuscated classes.
- **More crashes found before the game starts.** New checks cover, among others, missing start-up files, undefined weapon sounds, factions without
  required fields or without ships in a fleet role, drone systems without a variant, and rules.csv commands no class provides.
- **Fewer false alarms.** Tables, JSON files and folders are read the way the game reads them, and lookups and libraries used only
  behind a check are no longer reported as faults.
- **Accepted findings cover only what they named.** A new missing id or a higher count comes back to you. Findings accepted before 0.4.3 may
  therefore show up once more.
- **Live tests need less attention.** `live run-queue` plays a list of runs, `morning-report` and `owner-inbox` say what happened and what waits for
  you, and a run a person or a crash interrupts is not counted as a pass or a fault of the mod.
- **Saves.** The save tools read compressed saves and no longer call a save safe over something they did not look at.
- **Feature genes (new).** `gene describe`, `prove`, `insert` and `compose` take one feature (a ship, a faction, a star system) out of a mod, prove it
  complete and put it in another mod. Other people's work still needs their licence.
- **New tools.** Among them `minimize-mods` (the smallest set of mods that still shows a fault), `library-users`, `battle-scenario` and
  `failures match`.
- **Faster.** Scans and whole-archive commands check several mods side by side and resume after an interruption.
- **Reviewed.** Independent readers went through the scanner, the fixers, the save tools, the live harness and the gene tools; the faults they found
  are repaired, or recorded in `docs/reviews.d/` where they were left.

The one change since 0.4.3:

- Scanner, second review (ROADMAP-3 106.3): whether a mod can do without a library is now followed from check to use, through early returns, flags, helper methods, `try` blocks and classes only checked code leads to. Only what is proven is accepted without a person, and `fix` declares a library only where a use is surely unchecked. A loose script that names a class of a missing library goes to a person even when it checks first, because the game's own compiler refuses it (RC8-125). A looked-up system or entity counts as null-checked only when every use of it is. An interface fixer writes nothing over a method a base class outside the mod may have. A name or comment that only holds a library's word (`nexerelin`, the mod id) is no use of the library.

## 0.4.3 (2027-01-01)

- Item 100.10: a live run that meets input the harness did not send (a person at the test machine) ends LIVE_INTERRUPTED, an inconclusive result to run again, with the time and cursor of the first and last such input; each action in `<log>.actions.json` now carries the input recorder's tick and its front() taps; `probe-group report` warns and `probe-group record` refuses such a log; `probe-group live-queue` stops at such a group, does not checkpoint it and does not replay it in the same run (the person is likely still there): it says so, and the next `live-queue` run, after the idle gate, plays it under a new run id (`<id>-R2`) and the rest.
- Item 100.11: `revive` writes the target's exact build into `gameVersion` when the mod names an older release candidate of the same base (0.98.5a-RC9 on an RC10 core), under the `mod-info-game-version-inexact` approval; `REVIVE.json` reports it as `build_stamp`, and a stamp not written keeps the run at FIXES_PENDING with a line in REVIVE.md.
- Item 100.14: a wildcard target (`revive --target 0.98.x`) is never written into `gameVersion`; the `mod-info-game-version-inexact` fixer is refused with the reason (rerun with an exact build such as 0.98.5a-RC10), and the declared version stays as the author wrote it.
- Item 100.12: a live launch asks the JVM to write its fatal-error file to the run's logs as `<TESTID>.hs_err_pid<pid>.log` (`-XX:ErrorFile` in the game process's JAVA_TOOL_OPTIONS, relative to `starsector-core`, so nothing lands in the game install); a run that did not pass names the crash's problematic frame and top Java frame, an `hs_err` left in the core is still reported (never moved or deleted), and `log-triage` counts the run's own file.
- archive's hint for a stale accepted-findings baseline names the workspace path (`baseline-accept "In operation/<Mod>"`), which works from any folder; the bare name it printed answered "has no baseline to accept". `baseline-accept` now says when its argument is not a workspace (ROADMAP-3 100.13).
- `probe-group report` and `record` give a group's `campaign-layout` FAIL line naming a system or a body type to the member whose expected content lists it, and a line no member owns (`mod-systems`) to a member that accepted exactly that line, so each member's `probe_accepted.json` applies in a group run (RC10-WHC1-0985a-20261218 read UNCLEAR for both Wide Horizons members; ROADMAP-3 100.16).
- A compiled-helper cache folder that cannot be created or read (a locked, pending-delete `bridgeforge-helpers-*/<kind>/<digest>` on Test1) is now the helper's "unavailable" error, so a scan degrades as it does without a JDK instead of ending (8 suite errors on Test1, 2026-12-18; ROADMAP-3 100.17).
- `done-audit` audits a flat Done/ folder (mod_info.json at its top, no nested mod folder) as its own mod root instead of reporting NO_MOD_ROOT, and does not judge such a folder by `archive`'s zip rule; a folder with both a top-level and a nested mod_info.json stays NO_MOD_ROOT (100.19).
- Item 100.21: `probe-group record --accept` now attributes FAIL lines to members the same way `probe-group report` does (one shared attribution), and gives a summary line such as `class-sweep|all-classes` to the member whose per-item lines it summarises. A member left out for its own lines takes its campaign-layout and summary lines with it, so the other members are recorded instead of the whole group stopping (RC10-WHC1-0985a-20261218, Wide Horizons Core and Content).
- A call that only changed meaning (`Misc.getOfficerSalary(p, b)` on 0.98.5a) is rewritten in source only for a mod made before 0.98.5a, as in jars, and `target-impact` names the fixer when it is a jar's only hit (100.22).
- Item 100.23: `relink` now fixes a class with no source, or whose decompiled source does not compile (FSF ExtendPack's Kotlin hull mods), in its bytecode when the only change is a game method's void return becoming a value. It calls the new descriptor and pops the value, after checking against the target core that the owner, name and parameters are the same and there is exactly one such method. The result is REVIEW under the same `jar-linkage-unresolved` approval.
- `archive`: the note names each changed or added file's recorded reason (fixer, jar patch, escalation, `audit-explain`) and which differing jar has none, instead of always pointing at the revival report; `SHIPPED_CHANGES.json` is kept in the archive's `workspace/`, and `restore-from-done` puts its per-file reasons back where the shipped-copy audit reads them (ROADMAP-3 100.25).
- `bump-version`, `retarget --apply` and `revise prepare` handle a `{"major", "minor", "patch"}` mod_info version: `+bf.N` goes into `patch` as a string (the game reads all three as text and joins them; javap, RC10), only that token changes, an object without a patch is refused, and the version is reported, logged and recorded as `major.minor.patch+bf.N` (100.6).
- `mod-info-game-version-inexact` (and so `retarget`) edits the real `gameVersion` when a commented-out one comes first, as in Vayra-Merged (100.7).
- `revive` no longer rewrites two kinds of author file unattended (100.8): CSV padding (`csv-row-extra-columns`, SAFE only) joins the standing acceptances, so a spilled MANUAL row still comes to the owner; and `undeclared-library-dependency` is marked `guard:present` when any file of the mod checks `isModEnabled("<id>")`, so a library the mod reaches only through a flag-guarded wrapper class (CJY's Toy Box) is not made a hard dependency. An accepted source finding now also covers the jar class compiled from it, instead of that twin surfacing as a new packet.
- Fixed: CJY's Toy Box's harpoon script, which the game builds before there is a battle, no longer counts as a mod error at start-up; it fires without a fault in combat (100.8).
- Item 100.9: new check `rule-command-not-provided` names each rules.csv command that no loaded class provides; on RC10 that is a Fatal at load (RC8-71). A `Nex_*` command in a mod that does not declare Nexerelin is REVIEW, and the finding suggests declaring `nexerelin`. Any other command that does not resolve is MANUAL. While a declared dependency's files were not given to the scan (`--providers`), it is UNKNOWN instead, which is the usual case for mods that declare LazyLib or MagicLib. A command now resolves only as `<package>.<command>` over the merged `ruleCommandPackages`, and only from jars or from loose scripts at that path. A rules.csv that is not UTF-8 is now read. `data-class-reference-missing` no longer reports rule commands.
- `obf-relink WORKSPACE --old-core OLD --new-core NEW [--apply]` maps the obfuscated game classes and members a mod's jars use to their renamed counterparts by structure (a kept class name only backs a structural lead), refuses anything ambiguous or partial, and with `--apply` rewrites only constant-pool names in a workspace's jars with the JDK `jar` tool; `target-impact` names it instead of a hand port when its plan maps every jar. Proposals are REVIEW (100.2).
- The target is 0.98.5a-RC10 (100.1). rig-doctor reports a Prepatcher agent that binds names at start-up (0.23.0 and later) as SKIPPED with its log named, instead of WARN for a missing detector (100.3). `retarget --apply` prints each item's time, not "(from checkpoint)" (100.1).
- Item 101: every ROADMAP-3 sub-item carries one `Status:` line (OPEN, PR, NEEDS-LIVE, NEEDS-OWNER, PARKED, DONE, CLOSED), checked by `roadmap-lint` with a shrink-only baseline; `roadmap-status apply TABLE.json` sets them, `roadmap-board` writes `docs/ROADMAP_BOARD.md` from them (`--check`, and `--gh` to compare with GitHub pull requests), and `roadmap-archive-done` moves finished items to `docs/archive/ROADMAP-3-done.md`. `docs/ROADMAP_STATUS.md` now points to the board.
- `merge-plan`: one read-only, ordered merge list of the open PRs (stacks after their base, green and conflict-free first, oldest first, `--first` to pin), with blocked PRs and their failing checks, file overlaps and duplicate roadmap items (ROADMAP-3 item 102).
- Item 104.1: every whole-corpus command (done-audit, target-impact, target-bump, retarget, finding-stats, dependency-graph, corpus-index build, gene census, gene bank alleles) ends with `coverage: read N of M; skipped K (could not read: ...; by rule: ...)` on stderr and a `coverage` block in its JSON, and (all but retarget, whose only unread item is a failed retarget, still exit 1) exits 3 when the share it could not read passes `--max-unread-share` (default 0.1; skips by rule, such as `_` folders, closed archives and flat Done/ folders a reader does not support yet (100.20), never count). target-impact no longer drops a folder holding no mod without a trace, target-bump does not make a half-read corpus's build the target (it keeps the checkpoint for a rerun), and finding-stats no longer ends the whole run on one locked workspace file.
- Item 104.10: `fullwidth-punctuation-in-text` reads JSON as strings and values: a full-width quote or backslash in a string is written escaped (`\"`, `\'`, `\\`), and a mark that would become JSON syntax outside a string, or a `#` or `//` inside one, leaves the file alone; a fixer that refuses some files while it fixes others now names them (`Refused:` in `fix` output, `refused` in `fix --json`, "Files fixers left alone" in REVIVE.md and `fixer_refusals` in REVIVE.json); the `addNebulaFromPNG` rewrite's null age is checked against RC10 and kept, with the evidence in the code.
- `fullwidth-punctuation-in-text` follows RC10's own JSON comment pass (javap of `LoadingUtils`): it refuses a converted line the game would cut at a `#` other than its comment, and a `//` outside a string, and now converts a `#` or `//` inside a double-quoted string (ROADMAP-3 104.10).
- Item 104.11: `atlas build` no longer stops at a folder it cannot read (a workspace's `working/` that denies listing ended the whole build with exit 2): the folder gets its own progress line, is counted as `unreadable=N`, listed on stderr even with `--quiet` and in `--json` (`unreadable_folders`, with the atlas rows it still holds), and the build exits 0; a mod indexed before keeps its earlier facts, and a mod only partly readable is not re-read. With no roots, vanilla now comes from the target core (`bridgeforge-state/target.json`, as `@target`), not the old rig's RC8 core; the old rig is used only when no target is set, with a note. Vanilla's version in the atlas is the build its core reports (was always "RC8"), and the atlas keeps one vanilla; when the defaulted vanilla core cannot be indexed the build warns, names the vanilla the atlas still holds and exits 1.
- Item 104.12: the live harness reads a main menu whose buttons a UI theme mod recolours (`buttonBgDark` in the mod's `settings.json`, as RemnantPad and S-TechPad set it). It used to find no button on such a menu, take it for "not back at the main menu yet" after leaving the campaign, and send Escape, Exit and OK again, which quit the game (RC10LV-G14-0985a-20261221). The reader now also accepts each enabled mod's own button colour as the game blends it.
- Item 104.13: `probe-group report` and `record` no longer count the start-up lines the owner ruled harmless on 2026-12-20 as mod errors: a submarket plugin built while `Global.getFactory()` is still null (vanilla's own submarket logs the same line), RevenantLib's `dl_FiverDroneSystem` init and Arma Armatura's `armaa_counterShieldScript` init. A passing run with them (RC10LV-G17-0985a-20261221) used to stop with MOD-ERROR=2.
- Item 104.14: `probe-group record --accept` no longer asks a reason for a class-sweep line on `module-info`, a Java module descriptor the sweep lists like a class. A sandbox refusal ("not allowed to scripts") still needs one: the sweep loads through the game's own script loader, so that is the failure a player would meet.
- Items 104.15 and 104.17 (owner 2026-12-21): a class-sweep sandbox refusal ("not allowed to scripts") now fails its member in the group report unless `probe_accepted.json` accepts the line, since the sweep loads through the game's own script loader. A MagicLib bounty whose `required_mods_id` the run did not enable is conditional: the report sets it aside and `record --accept` asks no reason for it.
- Item 104.16: `archive` keeps a junk-named file (for example an author's "- Copy" file that is real content) when `audit-explain WORKSPACE FILE --reason` has recorded why it stays; its refusal message now names that command. Arkgneisis ships `loa_arsstation_core - Copy.ship`, a hull its own ship list uses.
- `json-slash-comment` is now a load failure, not a tolerance: RC10 strips only `#` comments, so a JSON file with `//` outside a string does not load. New finding `json-hash-in-string`: a `#` the game cuts or keeps in the wrong place, for example `'costs #500'`. The full-width punctuation fixer no longer refuses `//` inside a string (104.18).
- `probe-group record --accept` no longer leaves a mod out for a summary line (`mission-fleets|all-missions`,
  `class-sweep|all-classes`, `market-supply|commodities`) when every line the summary counts is accepted (ROADMAP-3 104.19).
- `roadmap-lint`'s Done-evidence check now reads ROADMAP-3's `**NN.**` and `- NN.M` items (it saw 8 of 298); a self-test runs the roadmap lints, the RC8 behaviour register and the baselines over the real files, and `roadmap-board --gh` no longer reports umbrella mentions, separate lettered parts, stacked PRs, or open PRs an item's Status line already names together as disagreements (ROADMAP-3 items 104.2, 104.3).
- New finding and fixer `faction-commander-skill-unregistered`: a faction's `commanderSkills` or `officerSkills` naming a skill the game does not register, which stops the game at load or, for `fighter_doctrine`, when a new fleet's commander takes it (ROADMAP-3 104.20).
- New finding and fixer `drone-system-variant-missing`: a drone system whose `droneVariant` is no variant, which stops the game in combat when a ship launches the drones; the fixer handles a wing id written in its place (ROADMAP-3 104.21).
- `probe-group record` no longer refuses every run of a mod that replaces the mission list: the probe mission's row, which `probe-group install` itself adds to the rig copy, is recognised byte for byte and named in the evidence. A refused run now says which files or members caused it (104.22).
- New checks for what 0.98.5a asks of a mod's player faction and bounty settings: no New Game portraits (`player-new-game-portraits-missing`) or respawn fleets (`player-respawn-fleet-missing`) in a replaced `player.faction`, a bounty, pirate base or mission minimum above its maximum (`event-minimum-above-maximum`), and player portraits New Game no longer offers (`player-portraits-not-at-new-game`). Gated fixers copy the mod's own lists and fleet (104.23).
- The save tools (`save-doctor`, `save-compat`, `save-inspect` and the rest) read compressed saves: Zstandard, which StarsectorPrepatcher 0.23.0 writes by default, and `campaign.zip`, which the game writes with `compressSaveGameData`. Before, the first read as an empty or truncated save and the second was not found (104.24).
- `save-removal-plan` finds saved objects whose class name holds an underscore or is nested (104.25); before, it listed none of them.
- `archive` and `done-audit --content-parity` no longer count an author's shortcuts, artwork sources and office files (.lnk, .psd, .docx and
  the like) as lost content (104.26).
- The live check of loaded against shipped content now covers hull mods (104.27): it had looked for `hull_mods.csv` in the wrong folder, so no run
  ever checked them.
- Fixed: `bundled-source-stale` no longer reports the bridge methods `javac` writes for a package-private parent class, so a jar built from its own source is not called stale (104.29).
- Added: `special-item-number-missing` reports a `special_items.csv` row without a number in `order` or `stack size`, which stops the game before the main menu (104.30).
- Fixed: `mission-required-file-missing` no longer reports the game's own missions repeated in a mod's list (104.31), and `asset-reference-missing` now checks the pictures named in `planets.json` (104.32).
- Added: `src-to-jar --confirm-built` proves that a jar already holds an edited source and records it, so jars patched before the build record existed are no longer called not rebuilt (104.33).
- Fixed: `star-type-undefined` no longer reports a star type that a mod's code only compares with (104.34).
- Fixed: `hullmod-instance-state` no longer reports a script whose class in the mod's jar, the one that runs, is already free of shared state (104.35).
- Fixed: the New Game fallback of a live run no longer goes round a mod's own menu; a page that comes back gets its next option (104.36).
- Fixed: `hard-coded-campaign-system-reference` and `hard-coded-campaign-entity-reference` no longer report a lookup that is commented out (104.37).
- New check `faction-required-field-missing`: a faction without a field the game requires (`logo`, `displayNameWithArticle` and four more) stops it at start-up (104.38).
- Fixed: a mod that only restyles the game's own planets or stars no longer fails a live run for them (104.40).
- A plain start of the game (`boot-test`, `minimize-mods --boot`) ends within seconds of the game's error dialog instead of waiting for its timeout (ROADMAP-3 104.42).
- The live harness finds a New Game dialog's options by their text colour and clicks them where they stand, so a short option is no longer missed (item 104.43).
- Live tests: the New Game fallback presses a green story-point Confirm instead of the teal Cancel beside it (104.44).
- `content-reference-unresolved` is critical for a missing hull mod in a variant: RC10 stops with a Fatal when a fleet gets that variant (104.45).
- The probe no longer expects a special item whose row the author commented out with `#` (104.46).
- `mission-variant-not-defined` also reads ship names a mission passes through a random picker (104.47).
- New check `weapon-fire-sound-undefined`: a weapon that names a sound neither the mod nor the game defines, where the game stops when it is used: a beam's sounds, a gun's charge-up, a missile launch (104.48).
- New check `faction-ships-without-role`: a faction whose known ships are in no fleet role, so the game builds it empty fleets (104.49).
- `target-impact` reports a mod whose declared jar cannot be read whole (truncated, corrupt, locked) as UNREADABLE with the jar and error, counts it as could-not-read in coverage, and no longer calls it CLEAN (ROADMAP-3 104.5).
- A live run is no longer judged unclear for a script that Fast Rendering's script store cannot build by itself (104.50).
- `legacy-market-condition` also reads the economy files a mod's `economy.json` lists (104.51).
- The probe no longer builds a mod's empty blueprint template, which the game never does (104.52).
- A live run is no longer held back by Unofficial New Game Plus's refused request for its online rule list (104.53).
- Probe 0.3.17: a side whose warships all cost more than its deployment limit gets vanilla ships too, so the battle starts (104.54).
- An archive whose `original/PROVENANCE.txt` says it is not the author's download quotes that text in its note, instead of calling it "the download as received" (104.55).
- Probe 0.3.18: a faction whose import list names none of its own ships is a warning, not a failure: the test patrol now also asks for the faction's own ships (104.56).
- `intake --strip-junk` and `archive-preflight` keep a file with a copy's name (`sound(1).ogg`) when the mod's own data names it (104.57).
- New finding `startup-asset-missing`: a file missing from `sounds.json`, `settings.json` graphics or `planets.json` stops the game at start-up, so it no longer shares an id with missing sprites (104.57).
- The New Game walker no longer takes a map icon for a confirm button (104.58), and answers a hint that pauses a Nexerelin campaign (104.59).
- A run that stalls at New Game leaves a screenshot, `<TESTID>.new-game-stuck.png` (104.59).
- Item 104.6: a jar fixer whose bytecode helper cannot build or run (a locked temp folder) is listed by `revive` under "Fixers that could not run" with its reason and makes it exit 1; `fix` reports it and exits 2 instead of a traceback.
- Items 104.39, 104.41, 104.42, 104.60: four new checks for crashes that every check had passed (`place-name-undefined`, `texture-name-undefined`,
  `ship-role-variant-missing`, `weapon-spec-without-id`), old market conditions handed to a helper are found, a live run ends as soon as the game shows
  its Fatal dialog, `roadmap-status merged N` closes a merged pull request's items, and `descriptions apply` refuses an unknown fourth column
  instead of putting it into the text.
- Item 104.61: fewer false alarms and earlier warnings. The probe (0.3.19) no longer fails planets of mods that put system names together,
  or items whose plugin needs data the probe lacks; `data-class-reference-missing` reads dependencies' loose scripts and their own
  dependencies; `patch-jar-class --install` records the sources it built; `live-queue --archive` names lapsed acceptances before the run; an original
  two folders down is found.
- Item 104.62: `faction-doctrine-not-read` names a faction whose fleets are described in the old `doctrine` block, which the game ignores (RC8-92).
- Item 104.63: the pull request script `checks.sh` also runs the tests that hold a limit over every module, which only CI's full run did.
- Item 104.64: `probe-group install` says when a mod's last passing run had a mod enabled that this one leaves out.
- `descriptions draft` and `sibling-assets` name a workspace they cannot open and go on, instead of stopping (ROADMAP-3 104.66).
- `campaign-fleet-reference-missing` no longer reports `<hull>_Hull`, the empty loadout the game makes of every hull (ROADMAP-3 104.67).
- `translate-apply` and `translate-batch` refuse a translation that renames or reorders a dialogue's options (104.68).
- `requalify` names a locked workspace and goes on instead of stopping. Recording one mod of a group run again keeps the run's other mods in its record; `evidence-audit` no longer calls the ones dropped before that contradictory when the run's manifest names them with the same files (104.69).
- Item 104.7: `baseline-accept` records its reason and the previous version on the baseline's stamp, and `stamp_history` keeps every earlier stamp (with its `carried` note); a re-stamp of a baseline whose keys all had reasons no longer loses the owner's approval. `baseline-audit --json` shows `stamp_reason` and `stamps`; a malformed `stamp_history` no longer breaks the audit, and `carry-records` carries the history with the stamp.
- `done-audit --vanilla-core` compiles each archive's loose scripts with javac and the game's own compiler, instead of leaving a guess, so a script a new build breaks is reported. A missing variant in a mission that no mission list names is a low finding: nobody can start that mission (104.70).
- `done-audit`, `revive` and `patch-jar-class` look for a mod's libraries in the rig that runs the given core before `In operation/_rig`, so an expansion is no longer reported for what its base mod defines. Commented-out fleet spawns that the game's own sector script has too are not reported, and `done-audit` no longer counts a finding the scan itself calls SAFE against an archive (104.71).
- Item 104.8: `fullwidth-punctuation-in-text` reads a CSV as the game does and quotes a field that gains a comma or quote (a full-width quote inside quotes becomes `""`), so no row gains columns; a record whose reading would change (a field with a bare quote, a `#` row) is left for review. `rc8-signature-changed` rewrites a 9-argument `Misc.addNebulaFromPNG` only when the ninth argument is a String (a literal, a `Terrain` id or a name declared `String`), not a `StarAge`-typed variable. `fleet-type-name-missing` writes strict JSON, with no trailing comma. `revival-report-draft` scans for the build its `--vanilla-core` reports, so a mod declaring that build no longer gets a gameVersion review line against 0.98a.
- Item 104.9: the shipped copy (rig staging, archive, release) keeps a nested `reports/` folder such as IndEvo's `graphics/icons/reports/`, whose missing `rep.png` was a Fatal at start-up; only BridgeForge's own top-level `reports/` is left out. Source folders (`src*`) stay out at every depth, and `copy-drift` and `probe-group install --stage-providers` now name any file the copy leaves out that is not code, a build file or OS/VCS litter (`dropped_resources`).
- CI type-checks the package with a pinned mypy (`tools/type-check.py`): no file may gain type errors, and new files must have none (105.4).
- Agent commands pass over a `claude` on PATH that does not start and use the VS Code extension's copy, with a note (105.6).
- The default AI agent for `escalation run`, `translate-batch` and description drafts is held to file tools inside its folder and ignores settings, hooks and `CLAUDE.md` a mod ships; the old default ran such hooks (105.3). Tests now stop new silent or broad exception handlers (105.1), and ruff checks security and blind-except rules (105.2).
- The review pilot of `live/`, `rig/` and `probe/` (106.2): a run whose battle never started no longer counts as having shown combat, a `probe-group record` that stops or leaves a member out no longer opens the archive gate for it, a record of a run not bound to its files no longer says LIVE_VALIDATED, a later FAIL of the same files takes the PASS back, a leftover probe profile no longer replaces a group's setups, and nine smaller faults are fixed.
- Content, removals and carried records after the review of area 7 (ROADMAP-3 106.3). The two total-conversion fixers keep the skins of a hull the
  mod kept, see hulls whose row is commented out, and read a faction list written on one line. `remove` refuses for the id inside a file, a path in
  other letter case, a phase hull's glow and a later animation frame. `carry-records` refuses a record it cannot read instead of overwriting it. The
  forwarding fixer writes into the class itself and leaves a class with a base class to a person. `renamed-ids` takes a commented-out row for gone.
  `preset-check` fails when it read no preset, and follows dependencies all the way. `dropped-features` completes a port's partial old tree from
  `original/`, honours a file's removal record for its class, has a verdict REVIEW for lost files the game has too, and never calls the classes of
  an unreadable jar dropped. `strip-plan` names what still uses a variant it would delete, and every faction list. An interrupted
  `dropped-features --queue` or `dependency-graph` looks again at mods that changed. After a second review: a class that lies only in `src/` or in a jar mod_info.json
  does not list is dropped, and the row says where it lies; a port's old tree is completed file by file, and without an original it is never CLEAN;
  an unreadable jar always stays in the row; a replaced table that cannot be read accuses no faction and the fixers refuse it; `remove` lets a copy
  go whose id another file still gives itself; `carry-records` takes a `!` in a file name for what it is and lists entries it cannot use;
  `preset-check` names presets in another layout; a nested class's method no longer hides a missing forward.
- Review area 7, logs, runs and releases (ROADMAP-3 106.3): `log-triage` counts every Java error class, any exception that leaves the combat loop and uncaught exceptions (FATAL in the game's own threads, elsewhere a caught exception that needs a reason), also from the run's `.stderr.log`, and lists dialogs no rule knows; a run's manifest and record name the game build its log states (a log of another build refuses the run), and a core that changed since stops acceptance and is a reason for `regress --changed-since` to rerun; a member that passed in a stuck group is UNCLEAR there; `content-parity` reports lost and moved graphics and sounds, and names the classes of a jar it cannot read as not compared, not lost; the release gate honours local-only paths and keeps a jar listed in another case; `mass-test` tests flat archives and names what it leaves out, and exits 1 when a mod was refused or never booted; `cross-mod-analyze` tells two `working` folders apart; `MASTER_LOG.md` names the build of the last PASS and a later FAIL of the same files.
- Fix item 106.3 (area 7, texts): translations are cut and written back at the cells the game reads, so a quote inside a cell no longer
  breaks the whole table; `translate-check`, `translate-apply` and `translate-batch` name every file they could not read and are not OK
  then; `translate-apply` writes all files or none; a GB18030 table is written as UTF-8, and a Western one is no longer taken for Chinese. `descriptions apply` copies an author's row
  whole from the file its draft names, and refuses one id with two texts; `sibling-assets` refuses a row with a lost character;
  `value-proposals` stops at a table that is not UTF-8 instead of finding 0 rows.
- Verdicts against a game build (106.3, area 7): `target-impact`, `api-diff` and the jar linkage check see a member that became static, final or closed, a class that became final, abstract, package-private or changed between class and interface, and a removed enum constant; a mod's own copy of a game class hides nothing, and its nested leftovers are judged only when used; `done-audit` no longer says CLEAN over a grave unaccepted finding or without a core (`NO_CORE`); `compile-check` says `JAVAC_ONLY` and the drafted report `PARTIAL` when Janino did not run, and no report is drafted when loose scripts were not compiled at all; `retarget` refuses an impact of another build and skips a workspace changed since or on another build than the impact compared from; `@target` refuses a core whose jars are not the recorded ones.
- Evidence and verdicts after the second review of area 7 (ROADMAP-3 106.3). `case-qualify` reads the build from the bound core and the run, not from the
  policy file's label. `recipe-trial` refuses one mod listed twice, no longer counts changed Java that nobody compiled (`NOT_COMPILED`), and compares
  findings item by item. `behavior-diff` says when nothing or different scenarios were compared and does not use an approval that fails its check;
  `release-behavior-evaluate` names a risks or unknowns file it was not given; `coverage` counts only the revived build. `balance-record` keeps
  every subject and target file of a run apart and does not combine runs with other mods or settings. `test-plan` picks a section by the mod's whole name
  and knows hulls, weapons, wings, missions, config and scripts. `build-input-manifest` sees `import lombok.*` and says NOT_CHECKED without a source root.
  `archaeology` names what it could not read and survives a damaged jar entry. `case-behavior-compare` refuses a run compared with itself and lists
  what else differed. The status board reads risks where the discovery commands write them, counts decided ones as closed and reports a broken
  `snapshot.json`. After an independent review: a changed script the game takes from a jar is `NOT_COMPILED`; `behavior-diff` says when builds cannot be
  put in order or both sides are one build; `release` stops at `NOT_FULLY_CHECKED` or an old diff, and `coverage` counts no diff with problems;
  expected entries of layer `save` match save observations; `test-plan` no longer takes "Armada 2" for "Armada"; Lombok names written in full are seen.
- Rigs and run tools (item 106.3, area 7): `prepare-test --sync`, the raid mod and the capacity mod refuse, before writing anything, a folder whose core is not a link, a rig a run owns, and (sync) another mod's folder. `prepare-test --boot` exits 0 only for a boot that passed, also for a junctioned rig folder, and refuses another rig. `env-check` reads quoted values as cmd and the JVM do, reads mod files as leniently as the game, and says which argument file or mod list it could not read (`argfile-missing`, `mod-list-unread`). A reference rig whose core reports another version is neither registered nor used. The capacity and raid log checks no longer pass a log that shows nothing or a cancelled raid, a rerun no longer keeps the earlier run's exit record, and `bootstrap` refuses two folders with one mod id. `prepare-test --boot` always enables the mod under test, `env-check` follows plain `SET` variables and JDK_JAVA_OPTIONS and says which variable it could not read (`launcher-variable-unread`), a reference rig is also held to its release candidate, and the capacity rules hold only for a complete walk of all three fleets.
- ROADMAP-3 106.3, area 7, second part (report 7C, C1 to C15). An archive's jars are proven by content, not by name: each recorded jar install is kept with its
  SHA-256, and an older patch record is compared with the jar it kept and says "NOT PROVEN BY CONTENT" where that does not settle it. `state-snapshot` takes the
  data folder by default, refuses to mix two data folders in one snapshot (`--new-root`), and records what it could not open and how many files it took;
  `snapshot-restore-check` fails on a missing file and answers RESTORED_INCOMPLETE for folders the snapshot never saw. `build-tag` never touches `original/` and never
  loses an earlier manifest (`--replace-manifest`). `vendor-copy` names shared sounds and styles still to be copied and writes all or nothing; `translate-export` never
  drops a filled translation. `merge-plan`, `suite-health`, `contract-check` and `agent-diff-check` no longer pass what they did not look at, and `relink`,
  `port-interfaces`, `patch-jar-sources`, `validate`, `compile`, `archive-preflight` and `archive` no longer exit 0 after a refusal.
  After the second review: `build-tag` searches only `working/` when there is one; `state-snapshot` also refuses a data folder that lost `In operation/`,
  `bridgeforge-state/` or everything in `Done/`; `archive` and `record --archive` name each jar not proven by content; `vendor-copy KIND ID` names shared entries,
  writes all or nothing, and refuses a plan that leaves the mod or a table with an open quote; `test-plan` warns about a manifest of another folder and reads a kept
  one (`--since r0.earlier-1`); `merge-plan` keeps two runs of one workflow apart.
- The Java code after the review of area 8 (ROADMAP-3 106.3); the probe is 0.3.20. `compile-check` no longer calls a loose script accepted when the
  game's compiler never judged it: one that needs a library that was not given is NOT_LOADED, neither a pass nor a failure, and one whose folder
  does not match its package fails when something asks for it (a data file, a `rules.csv` command, a start-up folder, another script or the jar) and
  makes the mod UNKNOWN otherwise (`loose-script-never-asked-for` in the scan), because a name put together in code cannot be ruled out; `data/` is
  no folder the game looks in, so a package that is only the end of the path does not match. The probe says which configured factions are
  not in the sector, builds the fleets of mods that patch the Persean League or the Remnant, asks the hull mods of every mod of a group for their
  texts, and counts as exercised only what gave an answer. The reload comparison only counts asteroids and orbital junk, warns when
  a count falls sharply, and names every star system that differs, or says that its text was cut; hyperspace is not covered. `probe-group report`
  and `record` show each mod's probe warnings, which do not change its verdict. Campaign performance shows days that were only a freeze and the longest one. A bounty fails when its named
  flagship or a preset ship is missing. A scenario goes on after a reload, and says when it changed nothing. Smaller: no log line is split by a line
  break, a config that cannot be read does not end a run early, gene checks add their ship once, the duel summary uses the whole fight, and
  `build-probe-mod` works beside MagicLib 1.6.3. Logs of older probes are read as before.
- Fix item 106.3, area 9 (tests, CI, hooks, scripts): a crashed test run is no longer quoted as OK and a known failure is matched by its full test id; `merge-train` and `merge_when_clean.sh` wait for CI's last job by name and `merge-train` merges by head commit; `contract-check --allow-unchecked` takes the project it allows (repeatable) and any other unread project exits 2 (Project Go on an older pin excepted); a killed game's `<TESTID>.exit.json` says why (`no-marker`, `no-window`, `still-up`, `java-left`), and the game is closed with the request its window reads, so an automated run ends by itself (`BRIDGEFORGE_GRACEFUL_CLOSE=wm-close` asks the old way); `bf-test.ps1` ends with the exit code of what it ran; the probe's Java is parsed in CI; CI fails without a JDK and below 88% coverage; `report-status-check.py` reads the main checkout's reports from a worktree; actions are pinned by commit.
- Fix item 106.3 (area 6, atlas): the mod atlas reads tables as the game does (one odd byte no longer empties a table, a `#` row is a
  comment), names every table, jar and class it could not read instead of answering "no conflicts found", forgets moved, deleted and
  downgraded mods and replaced archives, sees game methods called through a mod's own class, reads game constants by value, names the
  likely winner by mod name, leaves a gene's ids "not checked" in `gene collisions` where a host's file could not be read, and pairs and dates `migrations` and live runs correctly. An older atlas asks for a rebuild:
  `bridgeforge atlas build`, then `atlas runtime` with the live logs, oldest first.
- Fix item 106.3 (area 4, bytecode tools): `relink`, `port-interfaces`, `patch-jar-sources`, `jar-packets` and `src-to-jar` compare the whole code of every class a source makes with the jar's before they build from it, so an older source, a stale scratch copy or an untranslated decompile no longer gets into a mod's jar; the refusal names the class, the first difference and the next step. The class header (flags, superclass, interfaces) counts too, and a text's blanks at its end. `src-to-jar` keeps a change made only in the jar unless `--allow-overwrite CLASS` names it. `patch-jar-class`, `src-to-jar` and `rebuild-jar` refuse less access, a static change, a class or member made final or abstract, or another superclass unless `--allow-changed NAME` names it, and `rebuild-jar` lists the classes whose code is not the original's. Sources in cp1252 keep their letters, a queue or `java-matrix --skip-known` never reuses an answer from another core, an older copy of the mod or an older loader, and `jar-audit`, `bytecode-diff`, `bytecode-apply` and `obf-relink` report what they passed over in silence.
- Item 106.3 (review area 5): every check that shows only the first items of a list now ends it with `... N more`; about 45 of them stopped without a word, and `gene prove` took a hidden item for the carrier's fault. A finding accepted before this does not reopen for that line alone; one accepted from now on does when more items join the hidden ones.
- `escalation run`, `apply` and `prune` trust only the attempt in front of them (ROADMAP-3 106.3, review area 2). `apply` takes an attempt only when its own newest result is VERIFIED, and waits for a run in progress. An agent stopped at the timeout or ending with an error is never VERIFIED. Verification compares everything a finding lists with a scan taken before the agent started, so one more broken id inside `content-reference-unresolved`, or a higher classification, fails the attempt. `run --apply` leaves a file alone that was edited in `working/` meanwhile, and exits 1. An added settings.json override is judged against the workspace's own baseline. `apply` recognises a jar source in any folder. Accepted findings take part in that comparison, so an acceptance no longer hides what an agent adds to it, and the folder a copy lies in does not (a Janino message names it). An agent's usage limit ends the run without counting failures; a mod's own words about a limit do not. A new run keeps a verified attempt that waits to be applied until it has verified another. Two runs started together can no longer both hold a workspace's lock, and an unreadable lock is refused. `escalation review` scans for the packet's own game version. `prune` keeps the newest verified attempt until it is applied, and everything while a run is going on.
- Accepting a finding now records everything it names, not only the first item: a missing id added later, or a count that rises, brings the finding back and says what is new. Older acceptances keep working; `baseline-audit` says how many are not fully recorded (ROADMAP-3 106.3 B2).
- A gene keeps a mod's changed copy of a vanilla hull or ship system, whose table row is the game's. A gene's proof lists the hulls, skins, weapons, projectiles, systems and stations that share a part it takes along, such as the cloak of two phase hulls. An entity brings the entries its `baseId` leads to. Settings read through LunaLib or MagicLib are no longer taken for missing game texts, and a text nobody defines no longer stops a composition.
- A gene now holds what it left out without a word before: classes reached by a wildcard or static import or by their full name, what a compiled class uses when the mod ships an older source, a phase hull's cloak, a hull's travel drive, a skin's system, station modules, drones, the child projectiles of a missile, weapon and projectile files under `data/shipsystems`, and the files and classes a planet or campaign entity names. Classes come only from the jars the game loads. A class, projectile, text or description it cannot hold is listed as missing, texts from `strings.json` are needs, and a compiled class of the donor that names the gene's id is a dependent. `vendor-plan` follows the same fields.
- ROADMAP-3 106.3, review of the genes' joining, editing and clash checks: `gene insert` and `gene compose` now see ids in every folder the
  game reads, `data/shipsystems/wpn` and `proj` included; `gene collisions` looks up projectile ids, knows variants by their `variantId`
  and skins one folder down, always includes vanilla (also with `--host`), and needs a rebuilt atlas (`bridgeforge atlas build`) for hull,
  variant and projectile ids; a gene edit may not comment a table row out or in; `gene compose` refuses a file it cannot read by name
  instead of ending in a traceback; an interrupted `gene bank alleles` scans a copy again when any file in it changed.
- Item 106.3 (review area 5): `gene prove` and `gene prove-set` compare each unresolved reference with the donor's instead of the finding as a whole, fail when the gene lists a missing part the donor has, and say "PASS, the donor lacks these too: ..." when it lacks it too. `gene prove` now needs `--vanilla-core`. Proofs and boot records name the game core and libraries they were made against (`gene evidence check --vanilla-core --provider-root` compares them) and the hash of the copy they scanned; `gene boot` refuses another copy. `gene impact` reports `vanilla-need-removed` and unreadable bank records, a resumed `gene bank rebuild` puts edited sources again, and `gene bank put`, `list` and `verify` show missing parts. Taking a setting out of `settings.json` no longer takes its neighbour along, and CRLF files stay CRLF. The subtraction proof takes a donor part that correctly uses the gene as its dependent and names it (file and line) instead of failing, and fails when a donor part uses a picture the gene took. Lines that cannot be compared because a list was cut short are listed as "not compared", never as faults, in all three of `gene prove`, `prove-set` and `compose`. A missing part that a declared library really holds (`--provider-root`) reads "from a library", and the carrier and a composition declare that library. A boot record keeps the mods the gene needs apart from the other mods of the run, and says which part of two cores of one build differs.
- A gene now carries a setting its code names through a constant of another class, and says so when a key cannot be read; an industry brings the ones it upgrades to. `gene prove`: a carrier whose parts are not the donor's is refused, a subtraction fails while another file or row still defines the gene's id, and a shared table the gene reads whole stays for the rest of the mod. A static proof made before this has to be made again: it now records the whole mod it was judged by (item 106.3).
- From intake to archive to snapshot (item 106.3): `src-to-jar` refuses a source the author never shipped instead of calling it proved; in a mod pack the copy with the mod's own id is the one compared; `rebuild-jar --install` writes to the jar the game loads and names classes that have no source, installing them only when `--keep-class` names them (a bundled library); `escalation apply --rebuild-jar` refuses a class whose source the attempt removed; `intake` compares a raw folder with its zip byte for byte; `state-snapshot` no longer skips a new archive after a failed file, and records deleted files and source folders so a restore leaves them out unless `--with-deleted`; `archive --json` takes the snapshot too; a resumed `revive-queue` or `done-audit` drops results for another core or an archive replaced since; a failed `revise` or `bump-version` leaves the version as it was; one broken zip no longer ends `done-audit`.
- `who-locks` and `rig-doctor` say that open files could not be read when one process holds millions of handles, instead of ending with a traceback.
- `vendor-copy --plan` says STALE when the game folder the plan was made with is gone; before, it dropped the plan's MISSING styles and sounds (ROADMAP-3 106.3).
- ROADMAP-3 106.3, review of releases, supersession, the corpus index and `corpus-recheck`: releases are ordered by game version first, then by mod version (`version_order.py`). Where the two disagree, `supersession` says UNCLEAR and `corpus releases` lists the two under "order unclear" instead of writing a pair: a person decides. Texts that can be read both ways (1.2 and 1.15, 1.0 and 1.0b2, 05-01-2024) are unclear too. A newer copy inside an archive has its ships, weapons and hull mods compared like one in a folder; when they cannot be read the verdict is NEWER_NOT_COMPARED and asks a person, and a mod of ours whose `mod_info.json` cannot be read is OURS_NOT_READ. `supersession --corpus-index` opens the `.7z` and `.rar` files the index passed over (`.7z` also with 7-Zip when py7zr is missing), names what nobody read, says so beside NO_MATCH and NOT_SUPERSEDED, exits 3 over `--max-unread-share`, and refuses a reference that is not there. `corpus releases` gives a row to nested archives, oversized or damaged members and archives without a mod. `corpus-recheck` is no longer OK when a ready mod does not compile, a scan fails or no compiler could run, and it refuses a folder that is not a core. Interrupted `supersession`, `corpus-recheck` and `corpus releases` runs no longer resume answers for changed mods, cores or tool versions. `corpus-index build` retries what a raised `--max-bytes`, py7zr or a newer reader can now read, keeps the rest of a zip with one bad entry, and searches `.version` files and GBK text.
- Item 106.3 (review area 6): `research report` says "no occurrence" or "dropped" only of a tree it read whole; a damaged jar entry no longer ends the report, and what was not read is listed. A full class name (`data.hullmods.Other`) is found in jars; a class that is gone is no longer hidden by a csv row of the same name (`definition-gone`); a removal record explains only what it names; in a pack the baseline is the mod with the working copy's id. A gate is VALIDATED only when its evidence is found, a run that did not pass is not quoted as "loaded and ran", and counts are all matches, not the lines shown. `research diff` shows changed field values with their constructor, compares class headers, fields, access, constants and loose scripts, picks the same mod of a pack, and has the new statuses `OTHER_CHANGES`, `INCOMPLETE` and `NOTHING_COMPARED` beside `NO_METHOD_CHANGES`. Decompiled classes cached by another Vineflower version are made again. Where the baseline is a partial old tree (a port's code only), the folders it lacks are judged from the other original of the same mod, and the report names the baseline. One removal record or one new class accounts for one lost class or row; the others are listed by full name. A name no longer defined that still stands in a file is `text-only`, not absent. A run that did not pass, or a bare folder, validates no gate; UTF-16 text is listed as unread.
- Item 106.3: faults the whole-repository review found in the code that writes to mods. The `supplies/day` conversion no longer brings commented-out hulls back; new columns, procgen rows and `vendor-copy` rows go under the right column of the mod's own table; a file named `gbk` or `gb18030` is read whole, and refused when a line mixes it with UTF-8; a table row with an unpaired quote is refused; a fix is written completely or not at all; `remove` moves nothing it cannot record and also looks in the mod's jars; translation repeats no JSON key, renames no field or method, and leaves the name of an enum constant as it is everywhere in the mod; `patch-jar-class` refuses a removed overload; and more fixers name the files they left alone.
- A library that a mod uses without checking for it is no longer accepted by the rule for safely checked libraries: each use is followed from where the game starts it, and `unchecked-use:` names those no check leads to. A flag of the mod's own (`LUNALIB_ENABLED`) counts as a check in jars too. Also fixed: `migrate` wrote a wildcard target into `gameVersion`; `export-patch` showed the last apply, not the working copy; a resumed `mods-compat` kept answers for mods changed since; a New Game page in a UI theme's colours had no confirm button; the kit's `BridgeForge.ps1` lost the first word of a command and refused `-o`; LazyLib methods that still exist were reported as removed; a hull mod field that a listener reads, and a script that keeps another fleet, went unreported; `check-impact` and `auto-open` counted findings nobody is asked about (item 106.3).
- The save checks no longer say "loads", "safe", "clean" or "no known problem" about something they did not look at (ROADMAP-3 106.3, review area 4). `save-content` and `save-removal` read ids where the game really writes them (industries, market conditions, cargo, factions, hulls, hull mods under their short names), and `save-removal` answers UNKNOWN with the reason when a part of the mod could not be read. `save-doctor` has two new classes: CLASS_MISSING (blocking; a class an installed mod should have and has not, usually dropped by an update) and NON_FINITE_FIELD (for review; NaN or Infinity in an attribute or a vector, with its line); it prints what it did not check, and works without descriptor.xml. `save-compat` has a new status, LOADS_WITH_LIMITATIONS, lists the class names nothing provides, and takes `--mods`, as do `save-content`, `save-removal`, `release` and `promote`: without it a name that only shares the mod's prefix or package gives REVIEW or a limitation, never WILL_FAIL. Names a mod's plugin registers with XStream are tied to their class, also through helper classes. A release's save corpus is checked for data ids too, and a save that shows nothing about the mod gives REVIEW, not PASS. A migration pack is refused when its save still names a class the revision removes. `save-scripts` finds duplicates on entities and locations and no longer counts two entities as one. `save-snapshot restore --replace` checks the snapshot and moves the old save aside before it swaps, so a failed copy no longer loses the save. `save-removal-plan` marks what a blocked object refers to as blocked. `save-upgrade`, `save-diff`, `save-provenance` and `save-fingerprint` no longer pass on evidence that is absent. `save-content` also reads fitted weapons, variants, terrain, planets, submarkets, abilities, skills and AI cores, and says REVIEW for a dropped one. `save-removal` answers UNSAFE while an enabled mod of the save needs this one, and prints what it never covers. An interrupted restore puts the old save back, and no spelling of `common` is accepted as a save name.
- Save checks, 22 faults of an independent review repaired (106.3): a `campaign.xml` that was cut off is refused by every check instead of reading as a save that needs nothing more; a short class name counts only when a plugin (or its superclass) registers it; class attributes and `<java-class>` texts nobody provides are reported; a hull, weapon or faction exists only with its table row (RC8-123); without a core, a class of the game's packages is called open instead of present; `save-doctor` names doubled mod ids, mods it cannot tell, and what it does not look for; `save-growth`, `save-provenance` and `save-fingerprint --compare` no longer pass when nothing was compared; `save-snapshot` refuses a linked `saves` folder and `save-summary` a file inside the save.
- `live run-queue`: a plan's run can name the text that proves it passed (`pass_says`).
- Scanner: a mod that checks for a library before using it (`if (!hasGraphicsLib) return;`, `if (has) X;`, `a && has`) is no longer called unguarded, which made the automatic fixer require that library, and a check the scan cannot follow is listed for a person (`guard-not-followed`); a `try` that does not catch the error, `synchronized` or an unrelated `isModEnabled` no longer count as a check. Newly reported: missing `beamEffect`, `onExplosionEffect`, travel drive and phase cloak, a wing role in small letters, images a mod's phase system asks of the game's own hulls, and `jar-entry-backslash` (classes Java never finds). No longer reported: second and nested classes of a loose script, spare spec files the game never opens, a second weapon file with the same id, and hull mods a skin only takes away (106.3).
- Item 106.3: the scan's code checks look further. Jar linkage judges a removed or changed game method that a mod's own class inherits and calls on itself, and a class that also implements a JDK interface; interface checks read the whole `implements` list and ignore commented-out methods; shared-state checks follow the mod's own base classes; a removed market condition counts when it goes straight into `addCondition`; a row commented out in a replaced CSV counts as lost (RC8-47); an "optional library" verdict also asks the jar classes that ship without source. A block that runs without another mod is no longer skipped as guarded, and a null check on another method's variable no longer clears a lookup. The probe, too, now checks the variants a mission uses without the other mod.
- Scan: missing names are now found in places the scan did not look (ROADMAP-3 106.3). It reads the classes named in special items, abilities, market conditions, terrain, events and custom entities, and no longer takes a class that exists only as unused source for a present one. New findings name a missing hull style, engine style, phase sprite, wing or module loadout and ship system. Wings in fleet roles, factions laid over a dependency's and missions that are only in a jar are checked too; a hull or skin named as `<hull>_Hull` or by a dependency is no longer called missing.
- The scan now uses the game's own rule for the classes mod code may not use, and only the jars the game loads (item 106.3).
  StringWriter, ByteArrayOutputStream, FileNotFoundException and the rest of `java.io` the game refuses are reported, and
  FileReader, `Path`, `Paths` and InvocationTargetException no longer are, in the scan, `rebuild-jar`, `patch-jar-class` and
  `delegate-method`. Every script under `data/` and every jar source folder is read, wildcard imports included. A bundled library
  no mod code reaches is an information line (`sandbox-forbidden-in-unused-library`). A jar mod_info.json does not list is
  `jar-not-listed` and no longer hides a loose script. A `--vanilla-core` that is not a starsector-core folder is refused, and the
  report says when no core was used. One damaged class no longer hides the rest of its jar or ends the scan; a class that cannot be
  read is `jar-class-not-parsed`; a Janino run that did not finish is `loose-script-janino-not-run`. A stored scan goes stale when
  the port record, the settings baseline, the JDK or the other mods' classes change. `bridgeforge-state/reference-installs.json`
  (`{"folder": "..."}`) says where the older game installs are.
- The scan's second review (item 106.3). Spec files are read from the folders the game lists and no others (RC8-100), the mods a
  dependency itself needs count as present, and `generators.csv` and the `ai` of abilities.csv are among the classes checked. The scan sees an old game method an abstract class
  passes on to its subclasses; the `buttonPressed` fixer no longer replaces an inherited handler; `patch-jar-class` and `rebuild-jar`
  judge only the refused classes a rebuild adds; `jar-audit` uses the game's own rule; a leading slash in mod_info's `jars` is read as
  the game reads it. The probe looks up the ships of missions that are only in a jar.
- `scan` reads a mod's tables the way the game does (ROADMAP-3 106.3, review area 3). A row that starts with `#` no longer counts as
  a defined hull mod, weapon or wing, and one byte that is not UTF-8 no longer switches off every check on its file. New findings for
  faults the game stops for at start-up: `csv-duplicate-key`, `csv-row-without-key`, `csv-quote-left-open`,
  `csv-required-number-missing`, `ship-system-without-row` and `weapon-projectile-undefined`. A `.ship`, `.skin`, `.variant`, `.wpn`,
  `.proj` or `.system` that does not parse is reported too.
- The scanner sorts every folder it walks, so a report lists the same findings in the same order on Windows and Linux.
- `scan-coverage`, `check-impact`, `evidence-audit` and `compile-check` end with 2 when there was nothing to look at; `done-audit`, `preset-check` and `roadmap-lint` say what is missing instead of a traceback. A test runs every checking command on an empty folder (106.4).
- Tests: a module may not add a hand-written CSV read of mod tables; the shared reader drops the rows the game drops (ROADMAP-3 106.4).
- The standing-approval check and the GraphicsLib and AshLib version readers read a commented mod file as the game does; a new strict read of a game file fails a test (106.4).
- Every command that walks a folder sorts it, so results no longer depend on the order the disk lists files in.
- A live run that is killed no longer leaves the owner's launcher resolution, fullscreen and tutorial settings changed: the next run or `rig-reset --apply` gives them back (106.5). `boot-test` and `prepare-test` click Play instead of waiting at the launcher, and an unreadable jar or unchecked bounties are named.
- The identity of BridgeForge's own source, which a case qualification checks several times, is computed about four times faster; its value is unchanged.
- `contract-check`: runs both ends of the contracts between the projects at their current commits, nightly for the public ones (ROADMAP-3 108.1).
- A long command that was killed resumes from every whole checkpoint record, wherever the write was cut; `tests/run_interrupted.py` proves it weekly (ROADMAP-3 108.2).
- `probe-group regress --changed-since` says why each workspace it leaves out is not rerun; `tests/run_cost.py` measures the time, memory and repeated work of the long commands against their own history (ROADMAP-3 108.3).
- A failed interrupt-and-resume round keeps its half-finished state, without this machine's folders, and can be replayed (ROADMAP-3 108.4).
- `suite-health`: one read-only page with the failed, waiting, stopped and unreadable checks of the seven projects (ROADMAP-3 108.5).
- New command `pr-runs PR --repo OWNER/NAME`: every workflow run of a pull request's head commit side by side, with a link to a run that waits for approval and the runs the commit lacks; an older commit's green run never counts (108.6).
- `probe-group followup WORKSPACE TESTID` plans the next battles for the changed systems, weapons and ships a live run did not show working, with the reason for each, and lists what only a person can check; it launches nothing (item 109.1).
- `probe-group followup --run` plays the planned battles within a time and attempt limit, keeps every attempt and lists what a person still has to check; the live harness waits as long as the battle it was given (item 109.2).
- `probe-group followup`: a changed class no battle can show now says what to play instead: the mission by name, or the data file that names the class (ROADMAP-3 109.2).
- `bridgeforge measured-run LOG` writes one played run's frame times, with the mods, Java, launcher and game it had, as a file SPW's new `spw budget` judges against performance budgets (110.2).
- `bridgeforge live run-queue PLAN --write FILE --dry-run` shows what an overnight queue would do without starting it: missing scripts, ids the rig has played, what would stop it, and which runs end inside the free hours (110.7, first part).
- `bridgeforge library-builds LIBRARY [CORE...]` says on which game builds a library mod such as RevenantLib still finds what it calls, and names the fixers, projects and mods that are hit where it does not; a build that is not on this machine is told apart and never counted as fine (110.8).
- `balance-record` turns the played balance battles in a rig log into one versioned record and rates each setting, from weak to beyond overtuned, by a target file a person writes (ROADMAP-3 110.9 a).
- `balance-verdict` records what a person who played a balance setting said about it (too weak, right, too strong) beside its measured rating, and says when the two disagree (ROADMAP-3 110.9 b).
- `suite-graph` shows which of the seven projects uses what of which other one, and names a stale pin, a missing file or test, a link nobody recorded and a cycle (ROADMAP-3 111.1).
- `bridgeforge suite-graph --changed-since COMMIT --run` runs the tests a change reaches in the other projects against the changed code, and tells a test the change breaks from one that failed before (111.2).
- `suite-graph --changed-since COMMIT` (or `--project NAME --changed PATH...`) names the links to other projects a change can reach, also through a third project, with the tests to run and the reason, and says why the rest are spared. What cannot be read counts as reached (item 111.2, first part).
- `suite-bisect` finds the commit of one suite project that first broke a command: it tests the main line in throwaway checkouts while the other projects stay at a snapshot's commits, goes around commits that do not build or answer differently each time, and reports a range when no single commit is proved (item 112.1).
- A boot test that is interrupted gives the rig its own mod list and the launcher its own settings back, and one that was killed is reported instead of its backup being written over (item 112.2).
- `minimize-mods` finds the smallest set of mods that still shows one failure: it takes out groups, then single mods, keeps each library as long as a mod needs it, and calls the set minimal only when no optional mod can go without the failure going too (item 112.2).
- `minimize-mods --boot`: a log that a mod writes into its own folder at every start (Prepatcher) no longer ends the search (ROADMAP-3 112.2).
- `suite-snapshot` records the seven projects as they are now (commits, test runs, links, contracts, game build, Java, libraries, cost) and labels the set KNOWN_GOOD only when nothing failed, is stale or was not checked (item 113.1).
- `suite-snapshot verify`, `compare` and `restore`: check an earlier record again from its own commits, list what differs between two (a file exchanged under the same version is called SUBSTITUTED), and bring the seven projects back as new clones, shown first and done only with `--apply` (item 113.2).
- CI names each command no test runs, each command no test sees fail or work, each test that checks nothing and each refusal no test reaches; what was already so is listed and may only become less (114.1).
- `tests/run_doc_readers.py` finds which tests read a document and compares them with the list a documents-only pull request runs; monthly in CI (114.2).
- The fixer for `forwarding-class-method-missing` forwards to the first declared field when two are called as often; it could pick another one in another run (114.3).
- The type check finds no fault left (106 before, 1,073 in the first count), without an ignore or a looser option. A file may still gain none. Waiting for a process that never started now says so (114.3).
- The type check's list of known errors went from 921 to 300 without a suppression. A case whose bound probe or dependency has no readable `mod_info.json` now says so instead of ending in a Python error (114.3).
- `tools/package_smoke.py --project FOLDER` installs and uses the packages of Salvor, SPW, SpriteForge or VoidSmith in clean environments; weekly for the public ones (115.1).
- `tools/package_smoke.py` installs the wheel and the source package in clean environments and uses them without the checkout; it runs weekly and before a release (115.1).
- `bridgeforge requalify [BUILD]` says for a new game build which proofs are there, failed, outdated, missing or not possible on this machine: the core, the API comparison, the archives, the live runs of the mods the build touches, and migrations on copied saves. Only `--promote` sets a build to QUALIFIED now; `target set --status QUALIFIED` refuses (115.2).
- `failures match LOG` says whether a crash was seen before, on whatever machine or build, what caused it and whether its remedy is proved; `failures add` files one, `failures verify` proves the remedy on throwaway copies, and `log-triage` names what is on file. Five start-up crashes are filed and proved (116.1).
- The first weekly round of small faults found tests missing for run manifests, held rigs and baselines; they are added, and a round started by hand can try a larger share, up to all of them (117.1). Five more test modules run for a pull request of documents (114.2). The weekly suite in reverse order runs in three parts: it had outgrown its 20 minutes.
- A folder below a root that is itself reached through a link can be deleted by the guarded delete again; it was refused. The guards of deletes, writes, bounded archive reads, the idle wait, the pause and accepted findings now have a test for nearly every small fault in them (117.1). The monthly document job shows what a failing test said.
- `tests/run_mutants.py` breaks critical code a little, one place at a time in throwaway clones, and names what no test noticed; the weekly workflow tries another part of them each week, all in 24 weeks (117.1).
- `machine-ready` says whether this machine can take a long job and what earlier ones left behind; `live run-queue` and `test_guard --jobs` do not start on a nearly full disk (118.1).
- `bridgeforge recovery-rehearsal` does once a month what a lost disk or a killed night would ask for: it restores parts of the newest snapshot into a throwaway folder and makes workspaces from them, cuts off a small run queue and lets it go on, names the archives no snapshot holds and the dependencies that have moved on, and lists what stays handwork (118.2).
- `suite-sync`: where the seven projects are cloned on this machine, how each clone stands to GitHub and to its main branch, which are missing or there twice; `--forward` moves only what cannot lose anything (120.1).
- `suite-finish` writes a handoff with the open ends of every worktree, and `suite-start` says whether each is still as it was left, with what is under way, what can start and what waits for the owner (120.2).
- `worktrees` lists every git working folder of a repository, says which can be removed and why the others stay, and removes nothing (121.1).
- `bridgeforge worktree take ITEM --by WHO` gives a task its own working folder and records whose it is; `worktree preview` and `worktree retire --yes` remove finished ones, each judged again just before (121.2).
- `roadmap-next`: which roadmap items can be started, which wait and for what, which are under way in which worktree, and which worktrees change the same file; for one item its task, its open neighbours and the tests of its changed files (122.1).
- `suite-review`: which code an independent reviewer has read and what changed since, the brief for the next review, and the findings nobody has checked yet; reviews are kept in `docs/reviews.d/` (122.2).
- `bridgeforge ci-triage PR` says why a pull request's checks are not green: each failed test once, with its reason and the systems it failed on; `--run-in CHECKOUT` runs them there (123.1).
- `merge-train` takes main into a branch with a merge instead of a rebase and a force-push, merges only the commit named with `--reviewed PR=SHA`, and can bring clean checkouts of main forward afterwards (`--sync`) (123.2).
- `contract-hunt`: when two projects no longer fit, it finds which side's change is enough, which commit it is, proves it by running the two decisive pairs again, and lists who else reads that format; `contract-check --remember` keeps where to start (123.3).
- `bridgeforge evidence-audit` compares what the report, the run line, the run record, the manifest and the log say about each mod's live test, and names what is contradictory, stale, incomplete or not on this machine (124.1).
- `tools/release_preview.py` says whether a commit is ready as a version, refuses packages that are not the ones that were tried, and prints what would be published without doing it; skill `release-manager` (125.4).
- `bridgeforge skill-check` reads the skills and guides as a session would and names the commands, options, scripts, paths and versions in them that no longer fit, and any advice against the house rules, such as rebasing a pushed branch (126.1).
- `bridgeforge knowledge WORDS` finds what the failure records, the facts about the game and the bug classes say, with the build it was seen on and whether its proof still fits. `suite-finish --known ID` puts such a record in the handoff, and `suite-start` says how it stands now (126.2).
- `bridgeforge maintenance` holds nine jobs instead of fourteen: archives and evidence once per game version, shared formats when one changed, a restore every three months at night; `suite-start` names a job that is due (127.2).
- `bridgeforge maintenance` keeps the regular checks in one calendar and says what is due, what is in the way and what the last runs found. It runs only jobs the owner approved, and what follows a session, a task, a pull request or a merge once per event (127.1, 127.2).
- `suite-health` names a project last checked against another game build than the target, read from its `bridgeforge-pins/target-build.json`, and one that does not say; `--target BUILD` asks about another build (ROADMAP-3 128.1).
- `battle-scenario` plays fleet battles a JSON file describes and compares the settings with the first one; what the rig cannot stage is named before a start (128.2).
- `live run-queue PLAN --write FILE` (ROADMAP-3 128.3): plays live runs of any kind one after another, each behind the idle gate. A failure stops only what depends on it, a pause or a person stops everything, the rig is put back after each run, and `--record` runs a pass's record step. `probe-group report`, `live-queue` and `regress` have `--strict`: exit 1 unless everything passed.
- `library-users LIBRARY [--against NEW]`: which archived mods use which classes and methods of a library mod, and which of them a new version of it breaks (ROADMAP-3 128.4).
- `balance-verdict --from-log` records what a person said with a key while playing: one verdict per setting, tied to the build and the mod's exact files (129.1).
- `owner-inbox` lists every question that waits for the owner with a recommendation: open findings of escalated mods, NEEDS-OWNER roadmap items, and questions kept with `owner-inbox ask`. An answer that rests on a file is asked again when the file changes, and `park MOD` leaves a mod out (ROADMAP-3 124.2, 129.2).
- `live run-queue` tells a run that finished with an open question (`NEEDS_PERSON`, exit code 40 from `report --strict` and `followup --run`) from one that failed; a diagnosis can no longer name a record step (129.6).
- `morning-report` puts the last hours on one page: each live run and how it ended, its recorded verdict, run queues, archived mods, the projects' checks, and first of all what needs a person (ROADMAP-3 129.7). `--hours`, `--write FILE` and `--offline`; exit code 1 when somebody is needed.
- `python -m bridgeforge.test_guard --jobs [N]` runs the full suite in N parts at once and records one result (ROADMAP-3 129.8): 10 minutes on a 36-core machine, not over an hour.
- `done-audit --all-findings` gives the explanation of an UNKNOWN finding: without it nothing said why a source could not be parsed (ROADMAP-3 129.8).
- `rig-doctor` compares only the enabled mods with their working copies and says how many it left out; `--all-mods` compares every mod in the rig, which took over five minutes on a full one (ROADMAP-3 129.9).
- Live runs with less handiwork (ROADMAP-3 129.3, 129.5): `live free-hours HH:MM-HH:MM` names hours in which a run needs one minute without input, not ten, and `live wait` waits for that; `probe-group install` enables the mods a member's last pass had, says which, and `--without-last-pass-mods` leaves them out. The queues print the same, `live hold` keeps waiting runs waiting, and `live go-now` lets a run start after 15 quiet seconds.
- A save-reload's second launch is LIVE_DONE only after the game's own load line follows Continue and the game stays up 20 s past the compare line with no new dialog, Fatal line or exit; a Continue that loads no save stops at `continue` (88.19, 88.22).
- `probe-group live-queue --variant NAME=FOLDER` (two or more) plays one planned group once per build of a mod and prints how the runs
  differ (88.4). Each build gets its own rig folder and a probe config made from its own files; the rig is put back afterwards. Such a run is
  never recorded, accepted or archived.
- A javac failure that names no source line is no longer taken for a passed proof (`src-to-jar`) or a PASS (`compile-check`), and mods in folders with non-ASCII names compile (92.25).
- `probe-group fix-coverage WORKSPACE TESTID` says what a live run shows about the things a revival changed (93.10): each changed hull, variant,
  weapon, wing, ship system, hull mod and class as FOUGHT, ABOARD (on a ship that fought), LOADED or NOT_SEEN. A PASS alone never said whether
  the change was looked at.
- Probe 0.3.14 logs which ship systems were switched on in a battle, whether they ran to their end, and which weapons fired; `fix-coverage` shows a
  changed system, weapon or the class it names as USED (93.10). A system's first use is logged at once, so a crash mid-battle still shows it.
- Probe 0.3.13 logs a `combat-modules` line for each ship that carries modules: how many its variant lists, how many the game built, how many were wrecks and how many fought (ROADMAP-3 93.11).
- `escalation run --all --jobs N` runs agent packets side by side, checked but not applied.
- Live runs never capture the screen: the window watcher's screenshots are drawn by the game window or dialog that triggered them (`PrintWindow`), so nothing in front of them shows, and there is no shot when there is no game window (ROADMAP-3 93.24).
- `probe-group report` and `probe-group record` judge a run with the probe config and enabled mod list it started with (each run keeps a copy of its config beside its manifest), not the rig's current ones, which the next `install` replaced: `record` without `--accept` could record the next group. Both say which config they read, refuse when an older run's config is gone, and `report --config FILE` judges with a given config.
- Item 93.3: `rig-create-test --core CORE --name NAME` makes a test rig in one command: `mods/`, `saves/`, `logs/`, `screenshots/`, the `starsector-core` junction, an empty `enabled_mods.json`, libraries from `--libs-from` by `--lib ID` or the declared dependencies of `--deps-of MOD` (dependencies of dependencies followed, the highest version chosen when one id has several folders, each copy hash-checked, a library whose `gameVersion` predates the core's build noted; 93.5), an optional JDK copy with a SHA-256 manifest (`--copy-jdk`), `run-j<major>-direct.bat`, and with `--fast-rendering` the Fast Rendering + Prepatcher `run-j<major>-frpp.bat` (93.42). It records the core's build in `rig_up_state.json` (which `rig-up` now keeps, with a `core_build` of its own), runs rig-doctor (baselines only with `--write-baselines`), and refuses an existing folder of that name, a dangling junction included, and a rig inside the game install. The launcher self-test now treats a `-frpp.bat` as a Prepatcher launcher.
- Probe 0.3.15 also fights the loadouts a mod's own code names for its fleets, such as a hidden faction's hand-built one, that the battle plan
  leaves out (93.30). The group report says how many of them fought.
- Probe 0.3.16: one slow frame no longer ends a battle as a runaway (93.30). A fleet that arrives with hundreds of fighters takes seconds to load
  and then fights normally; three slow frames in a row, or 400 wrecks, still end it.
- `probe-group install` and `rig-up` take `--libs-from MODS_FOLDER`: a library the mods need and the rig lacks is found by id,
  with what it needs in turn, and copied from there. The highest version is taken when the folder holds several, and a library
  whose `gameVersion` predates the game build is flagged. Without the option a missing library now stops the command before the
  rig is changed. `probe-group plan` also takes the higher of two copies in one source (ROADMAP-3 93.5).
- A live run whose game window vanishes ends LIVE_STUCK at the stage in progress with the log's last lines, and `probe-group install` moves the rig's earlier saves aside (`--keep-saves` keeps them) so every run starts the same way (93.50).
- Compiled Java helpers live in a private per-user folder, and a `.bat`/`.cmd` decompiler adapter refuses arguments cmd.exe would act on (93.51).
- Fix: `save-doctor` reports FACTION_LIST_UNDEFINED when a faction's known or priority ship, weapon, fighter or hull mod lists name content no enabled mod defines; RC7 stops loading at the first one (ROADMAP-3 93.56).
- `probe-group report` attributes a MagicLib bounty line to the mod it names, so the mod's own acceptances apply (93.57).
- A live run keeps the display on, so a rig whose power plan darkens the display mid-run still receives the harness's keys and clicks (93.58).
- A live run waits for the probe's save after its checks before leaving the campaign; keys sent during a 20-28 s save were lost and the run stalled (ROADMAP-3 93.59).
- GraphicsLib's `cache/`, which it writes while the game runs, no longer reads as drift of its staged files, so a live run with GraphicsLib can be recorded (ROADMAP-3 93.60).
- `descriptions draft` no longer crashes on a descriptions.csv row with more cells than its header; cells past the header are ignored (ROADMAP-3 93.61).
- The live harness waits for a probe battle's END for the last SPACE retry plus a whole round (255 s, was a flat 240 s), so a round started by the last retry is no longer cut off (ROADMAP-3 93.62).
- After a save-reload run, `probe-group live` names `run-manifest check` (it named a nonexistent `run-manifest evaluate`) and points a lone `systems` fingerprint diff at RC8-41 (ROADMAP-3 93.63).
- `gates.json` has a SUPERSEDED state for a gate whose subject left Done/ for a newer archive; it needs evidence and leaves the live-pending plan (ROADMAP-3 93.64).
- `probe-group report` fails a member the game could not load (`Error loading mod from [...]`) instead of passing it vacuously, and a gene carrier's mod_info carries the `description` RC7 requires (ROADMAP-3 93.65).
- Every ship fights in the probe's combat rounds, hidden or not: a mod's skins now join the deployable hulls, and a hull with no variant file fights unarmed as its empty `<id>_Hull` variant (`hulls_empty_variant` in the probe config) (93.66).
- Probe 0.3.6 (93.67, 93.68): what is still in reserve five seconds after both sides are seen is spawned into the battle (`combat-reserves-spawn`), the end line gives each side's limit, and a ship section no longer takes a fleet slot of its own (`hulls_sections`): it fights with its parent.
- Probe 0.3.5 (93.67): each combat side's deployment limit is raised so reserves deploy before the battle's time runs out, with `combat-deploy-limit` and `combat-reserves` lines; `probe-group report` warns about planned hulls that never deployed.
- Live runs click Deploy again when a battle has begun and the probe has named no ship in it, and keep a picture of the screen (`<TESTID>.round<R>-no-ships-<N>.png`). Before, they only pressed Space, which does not close the game's deployment window (ROADMAP-3 93.69).
- Probe 0.3.13 adds vanilla ships to a side whose only ships are stations: the game keeps Deploy greyed out for such a side, so the battle never began (ROADMAP-3 93.69).
- New check `ship-modules-never-built`: a ship whose variant lists modules, on a hull with neither the `STATION` nor the `SHIP_WITH_MODULES` hint. The game deploys it without them and logs nothing (ROADMAP-3 93.70).
- Rig launchers name a JDK in the rig or beside it relative to themselves (`%RT%..\_rig\jdk-25...`), and `rig-create-test`'s Fast Rendering arguments name `fr.jar` from `starsector-core`, so the rigs' folder can be moved or copied. `env-check` and the run manifest follow `%RT%` and `%~dp0`, so the run's Java version is still recorded (93.9).
- `bridgeforge gene contract` checks or writes `docs/contracts/gene/`: the gene.json JSON Schema, shared fixtures and `CONTRACT.json`, whose SHA-256 sister repositories pin (ROADMAP-3 94.G1 WP2, GR-1).
- `bridgeforge gene describe MOD KIND:ID` writes a feature's gene manifest (`gene.json` schema 1): members with hashes, needs, licence, unknowns and a content-hash identity shared by every copy of the feature (94.G1 WP1).
- `gene.json` schema 2 (ROADMAP-3 94.G1): element shapes for registrations, conditions and persistent state; `derived_from` for adapted genes; the licence ledger's local-only members. Schema 1 is withdrawn before any sister repository pinned it; `gene contract` prints the new pin.
- Licence ledger: a mod with no recorded licence decision counts as releasable for `distribute`, as the release gate already read it (owner 2026-11-19; GD-2 amended). A recorded LOCAL_ONLY decision or a local-only path still refuses.
- `bridgeforge gene trace ID` lists the commits, pull requests, tests and documents that cite a roadmap id, and `bridgeforge gene sisters` checks each sister repository's genome entry and gene contract pin against section 12 (ROADMAP-3 94.G1 WP3, GR-4).
- Licence ledger (ROADMAP-3 94.G1 WP4): `bridgeforge/licence_ledger.py` is the one reader of `release_policy.json`; `release-policy path MOD PREFIX --reason` marks part of a releasable mod local-only, and `vendor-copy` refuses such a path for a releasable target.
- Evidence header (ROADMAP-3 94.G1 WP5): every evidence file about a gene carries `bridgeforge-gene-evidence` schema 1, part of the pinned gene contract; `gene evidence check FILE --gene GENE.json --root DIR` checks it is about that gene and that its inputs are unchanged.
- Duplication audit (ROADMAP-3 94.G1 WP6): `duplication-audit` lists where the package re-implements class indexing, mod identity, save reading or lenient JSON instead of calling the canonical function; `tests/duplication_baseline.json` (185 functions) can only shrink.
- `gene boot evaluate`: a carrier's provided ids read OBSERVED only when the probe's content check ran.
- A gene manifest's `conditions` now records the ids its code only checks for (`hasHullMod`, a `contains`, `hasTag`) as
  `checks-for`, since the gene may act only where that content is present (94.G2 slice 15). Single-gene `gene prove` now
  also FAILs isolation when its carrier does not define what the gene provides.
- `gene describe <mod> faction:<id>` closes a faction gene (94.G2 slice 10): the `.faction` file, its `factions.csv` row
  (keyed by the table's `faction` column, as RC7 reads it) and the logo, crest and portrait files are members; every hull,
  weapon, wing and hull mod its lists name is a gene need, a vanilla need or a missing id; code passing the id to
  `getFaction` is a registration. A core faction id is refused, and `gene prove` refuses factions until their proof slice.
  RC8_BEHAVIOUR RC8-46: an unknown variant in `default_ship_roles.json` is Fatal at load.
- A faction gene now reads every key of its `.faction` file that names content:
  - **Variants and wings:** `shipRoles`, which RC7 looks up at load (RC8_BEHAVIOUR RC8-46); an id ending in `_wing` is a
    wing. Also `variantOverrides`.
  - **Hulls:** `hullFrequency` and `shipSellFrequency`.
  - **Commodities:** `illegalCommodities`, as `commodity:` needs.

  Any other key that is not plain display data (`music`, `voices`, `names`, `custom`, `factionDoctrine`) becomes a suspect
  at its JSON pointer, as does a read key in an unexpected shape, so nothing it may name is dropped.
- `gene boot stage` and `gene boot evaluate` (94.G2 slice 17): stage a proof's half for a live run, then judge the run against the proof (bound to its work copy) and write `boot-<half>-<TESTID>.json` evidence. A subtraction boot whose every Fatal names an id the gene provides through a recorded dependent is BLOCKED_BY_DEPENDENT and passes; `probe-group record` refuses a gene boot workspace.
- `gene prove-set <mod> <anchor> --out <folder> --vanilla-core <core>` builds one carrier for a gene and every gene its needs
  name, in turn (94.G2 slice 11), and writes its static isolation proof, `set-isolation-proof.json`:
  - **Members:** each is written once; one path with two different contents is refused.
  - **Isolation:** unresolved references may name only what the set provides or the core supplies.
  - **What the proof lists:** refused needs, registrations the carrier does not make, suspects by file, and ids that
    nothing carries.

  One progress line per gene; an interrupted walk resumes from a checkpoint.
- `gene prove` lists every file that still names what a gene provides as a dependent, graded `reference` or `mention`, with an evidenced load condition (always, on mission start, with a provider mod, unknown); a finding's sibling lines are context, not unexplained references (ROADMAP-3 94.G2 slice 9).
- `gene describe` names the class the game loads: a loaded jar's class beats its source, a `.java` counts only at its package path, and a source only under `src/` is missing (ROADMAP-3 94.G2).
- A literal put as a key into a map field is now a mention when every load of that field in the mod's loaded code only looks
  entries up (`get`, `containsKey`) or puts into it (94.G2 slice 14; owner ruling 2026-11-20). A map that is iterated,
  stored or passed on keeps its keys as needs. One Eridani hull mod's table no longer bundles 10 hull mods.
- Gene closures now treat a literal that only names another id as a suspect, not a need (94.G2 slice 13; owner ruling
  2026-11-20). In a jar class, each string is followed on the operand stack to the call that takes it:
  - **Mentions:** `hasHullMod` checks, `contains` checks, stat-modifier and status keys, and constants nothing loads. These
    are recorded as suspects.
  - **Needs:** uses, and anything that cannot be followed.

  Vendor-plan no longer reads a string equal to a same-package class name as a use of that class.
- The PR skill's `mutate_check.py` runs the test selector unmutated first and stops unless a test that is not skipped passes, compiles every run from source under an empty bytecode cache (a same-length mutant could run unmutated), reports a mutant that stops the test module loading as INVALID instead of caught, and gives each verdict its own exit code; ROADMAP-3 94.G2 records Project Go P9 item 1 (a gene's strings exported as one unit) and two closure candidates it found (94.G2).
- The mutation claims of 2026-11-17 to 2026-11-22, made with the old `mutate_check.py`, are re-run with the fixed one; the tests a re-run mutant survived are added, `mutate_batch.py` runs and records a spec of mutants, and `mutate_check.py` keeps CRLF in snippet files (94.G2).
- `gene describe`/`prove` close `custom-start:<id>` (94.G2 P4): a Nexerelin start's registration file, its class and what its code names, with `nexerelin` as a need and a `mod-enabled` condition. A jar class now brings its nested and anonymous classes (their literals are followed too), so a gene whose classes have them gains members and a new identity; P3's set carrier lacked seven.
- Gene proofs (ROADMAP-3 94.G2): subtraction also removes a removed class's build source and keeps `reports/`; scanner totals are summaries; `needs.mods` lists only libraries the gene's code references. P2 passes both static proofs.
- RC8_BEHAVIOUR RC8-47's evidence now traces `SpecStore`'s `ship_systems.csv`, `hull_mods.csv` and `descriptions.csv` loads to the same `#`-dropping CSV parser, which backs the vanilla `pdintegration` finding (94.G2).
- `gene prove` cuts a star system's registration (the import and the `new Gen().method(...)` statement) from the subtraction copy's plugin when the source provably compiles to the shipped class and the cut only removes lines, so the subtracted donor can boot; `--provider-root` names library folders (ROADMAP-3 94.G2 slice 8).
- `gene prove` and `gene prove-set` (94.G2 slice 19): a carrier fails isolation when a hull's style is defined nowhere it can load from, or a carried style names a file the carrier and the core lack (`load_gaps`).
- `gene describe`/`prove` (94.G2 slice 20): a hull style the mod defines, and its files, are `needs.donor` (copied into carriers, kept by the subtraction); a custom start's starting ship is a gene it needs, not part of it; the subtraction copy is load-checked against the donor.
- `gene describe`/`prove`, `vendor-plan` (94.G2 slice 21): a phase hull's derived images (`<sprite>_glow1.png`, `_glow2.png`; RC8_BEHAVIOUR RC8-51) are part of its closure, and a gene carrier missing one has the load gap `hull-phase-sprite-missing`.
- `gene describe`/`prove` (94.G2 slice 22): the engine styles a gene's hulls name and the mod sound ids its specs, styles and code name are `needs.donor` (RC8_BEHAVIOUR RC8-52, RC8-53); the carrier check reports `engine-style-undefined`, `hull-style-sound-undefined` and `sound-play-undefined`.
- `gene describe`/`prove-set` (94.G2 slice 23): a faction gene needs its fleet: the donor's `default_ship_roles.json` entries for the hulls and wings it knows are `needs.donor`, and their variants and wings are needed genes; the carrier check reports `ship-role-variant-missing` (RC8-46). RC8_BEHAVIOUR RC8-54.
- `gene describe`/`prove-set` (94.G2 slice 24): a faction's ship and fighter tags are expanded (RC8_BEHAVIOUR RC8-55), so a faction that knows its ships by tag carries its fleet; a tag nothing carries is a suspect.
- `gene.json` schema 3 (ROADMAP-3 94.G2): a `json-entry` member kind; `gene describe` makes the settings keys a gene's scripts read into members and resolves `Commodities.X` against the core into `needs.vanilla`. Schemas 1 and 2 are withdrawn.
- `gene.json` schema 4 (ROADMAP-3 94.G2): every G2 kind named; `combat-plugin:<key>` genes closed from settings.json's plugins map; ids a gene's code names join its closure; proofs handle nested JSON Pointers and write jars fresh.
- `gene prove-set` now FAILs when the built carrier does not define an anchor a carried gene provides or needs, and lists each
  one with the genes naming it (94.G2 slice 12). The scan alone passed P3's set with a weapon, a hull or the whole faction
  knocked out.
- Gene closures read CSV tables as the game does: a row whose line starts with `#` is not there, whatever its id (RC8_BEHAVIOUR RC8-47, javap of RC7 and RC8), through the new `bridgeforge/game_csv.py`; a faction gene carries its FACTION description row. P3's set drops three phantom weapon genes (53, not 56) and vanilla RC7 no longer counts as providing `pdintegration` (94.G2 slice 16).
- `gene prove` proves star-system genes: the plugin's call into the removed generator is the recorded registration, and the carrier gets a generated plugin making that call; every carrier's mod_info lists its jars, and proof rewrites keep non-ASCII text (ROADMAP-3 94.G2 slice 7).
- `gene describe` closes `star-system:<name>` genes: the generator class that passes the name to `createStarSystem`, the campaign rows, graphics keys and classes its code names, vanilla needs typed by table, and a same-mod faction as the new optional `needs.genes` (ROADMAP-3 94.G2 slice 6).
- `gene prove MOD KIND:ID --out DIR` (ROADMAP-3 94.G2): the static halves of a gene's subtraction and isolation proofs as evidence files; references left dangling are sorted into dependents, leaks and unexplained. P1 passes both.
- `gene bank put|verify|rebuild|list` (94.G3 slice 1): a rebuildable, content-addressed gene bank under `<data root>/Genes` (docs/GENE_BANK_DESIGN.md). Manifests are stored by the hash of their bytes, with a record per manifest, source and build, and blobs that re-hash as their members. History is kept outside the ROOT, so a rebuild in place and one into an empty folder on another machine give the same ROOT. `rebuild` deletes nothing.
- `gene bank alleles CORPUS --out PLAN` (94.G3 slice 2a): the allele denominator, plan only. It lists every copy of a mod under the corpus that defines a banked gene anchor, by the describer's own tables and the layouts BridgeForge writes, plus what only mentions one, the zips, skipped copies and anything unreadable. `iter_class_files_in_jars` now skips and lists a Deflate64 or encrypted class entry instead of ending the walk.
- `gene bank put-plan PLAN --vanilla-core CORE --report OUT` (94.G3 slice 2b): puts every pilot copy an alleles plan names. Describe's refusal of an anchor is recorded as a sources line and an entries row with the scrubbed reason, which verify accepts and rebuild reproduces; one bank holds one build; the report counts the alleles (manifests) and identities per pilot.
- Item 94.G3 slice 3a: `gene bank lineage --out OUT [--vanilla-core CORE]` lists member blobs that two or more mod ids' current records hold, with trivial values, donor-only overlaps and vanilla files counted apart; `gene bank licences --out OUT` lists each current gene's licence, the genes a local-only path narrows, and drift from today's ledger. Both are read-only and refuse an output path inside the bank.
- `gene impact OLD_CORE NEW_CORE` (94.G4): target-impact at gene scope over the gene bank, read-only. Each banked gene is rebuilt from its own member blobs and judged with target-impact's checks (BREAKS / RELINK / REVIEW / CLEAN, UNREADABLE for a bad blob), plus table columns the new core removed or added and the gated fixers that apply; `--write DIR` writes GENE_IMPACT.json and .md, resumable.
- ROADMAP-3 94.G4 records Project Go's `gene-carry` report (slice 1) and P3's results, including that the set carrier writes LF inside multi-line CSV cells, which the game reads as the same text (94.G4).
- `gene collisions` now checks a banked gene's classes too: each jar class and loose script, by binary name (nested classes joined on their outer class), against the classes another mod or vanilla defines. The atlas now indexes vanilla's class names and the class entries it cannot read; rebuild it to use the check (94.G5 slice 3).
- Item 94.G5: `gene collisions GENE [--host MOD]` joins a banked gene to the Mod Atlas, read-only: for its anchor, every id in its closure and its top-level settings keys, it lists the other mods (or the one host) that define, read or mutate that id, so an insertion sees its id collisions before anything is written. Ids of kinds the atlas does not index (combat plugins, star systems, custom starts, nested settings pointers) are listed as not checked. The atlas is opened read-only and the bank only read; exit 1 when an id collides.
- `bridgeforge gene rename-class MOD --class OLD=NEW --out DIR` renames a class in a new copy of a mod and registers the old name with the game, so saves made before still load; `--save` checks one against the copy (94.G5).
- `gene insert GENE --host MOD --out DIR --vanilla-core CORE --carrier-boot FILE` copies a host mod to a new folder and adds one banked gene to it: loose files, table rows under the host's own header, and top-level JSON keys. It needs the gene's passing carrier boot on the bank's build, refuses anything the host or vanilla already has, and proves the result by describing the gene again from the copy. The host is only read (94.G5 slice 6).
- `gene collisions` also reports the rows and keys a gene adds to shared files (descriptions, factions, hull and engine styles, sounds, ship roles) that another mod or vanilla already has (94.G5 slice 5).
- `gene collisions` also reports files a gene carries that another mod or vanilla ships at the same path (94.G5 slice 4).
- Item 94.G5: `gene collisions` now checks combat-plugin, star-system and custom-start anchors and nested settings keys. The Mod Atlas indexes `setting-path` facts (`/plugins/<key>`, `/graphics/<category>/<key>`), `star-system` facts (the name a jar or loose script passes to `createStarSystem`, vanilla's loose scripts and API jar included) and `custom-start` facts (Nexerelin's `customStarts.json` ids). A `combat-plugin:<key>` gene joins as `/plugins/<key>`. An id stays "not checked", with a reason, against an atlas built before these facts, and a star-system id against a mod that creates systems under names the scan cannot read. `atlas build` no longer takes a partial folder named `starsector-core` (no `data/config/settings.json`) for vanilla. Run `bridgeforge atlas build` once to index the new facts.
- `gene boot stage` and `evaluate` now ask whether a carried gene works in play, not only whether it loads (94.G6, probe 0.3.7): a star system, an industry, a hull mod and a combat plugin each have a check, and the result is recorded apart from the boot's verdict.
- `gene compose` builds one new mod from genes of several mods and the changes a design asks for, or from a recipe with blanks (94.G7). Every change beyond the authors' work is recorded, each author is credited, and the result stays local until a decision is recorded. `gene verify-edit` judges an edited gene from two game runs, with and without the edit.
- Gene census (ROADMAP-3 94.G1 GR-2): `gene census CORPUS --write OUT` counts feature kinds per mod and, per plugin hook, how many features it sets up together; resumable, one progress line per mod.
- `probe-group class-rule TESTID [--apply]` settles class-sweep FAIL lines by the owner's standing rule: another mod's class, that mod not enabled, an optional integration, nothing else in the mod naming the class, and the class loaded in the newest run of the same mod files with that mod enabled. The acceptance stops applying when that mod is enabled or the error changes. Anything else is left for a person (ROADMAP-3 95.1).
- `revalidate-plan` now lists every provider a group runs against: one the rig already holds is named with its folder and version (never staged), and without `--rig` the sources' providers are listed instead of none (95.11 follow-up).
- Item 95.11: `revalidate-plan` starts with done-audit, restores only queue copies that differ from their archive by evidence (a `check:` step otherwise), exempts groups already live-validated on the target build, stages the providers `probe-group plan` would find, and retargets CLEAN members before their smoke run.
- Item 95.11: `revalidate-plan` smokes a queue copy at a later, unarchived version as it is ("newer than archive: archive after it passes") instead of restoring over it, takes providers from Done/'s live-validated archives after the queue, and retargets with `retarget --build <the plan's target build>` (new option); `revive` exits 1 for a fixer that could not run only when `--apply` would have run it.
- `probe-group links` checks that the mods a run enables link against each other: a field or method another mod of the set references but does not declare, or declares private (the RetroLib 1.1.1 `IllegalAccessError` of RC10 group 30). `revalidate-plan` lists it per group, after install, without gating the smoke (95.11 follow-up).
- Item 95.11: `bridgeforge revalidate-plan --impact TARGET_IMPACT.json [--done DIR] [--queue DIR] [--rig DIR] [--write FILE]` plans re-validation on a new build without running anything. Every archived group (the mods live-validated under one test id, read from the archive's revival report) gets a smoke run; a group gets a full live run as well when any member's target-impact verdict is not CLEAN, or the report has no verdict for the member's current id and version. Each member lists its prerequisites: target-impact's `next` steps, a `restore-from-done` when the queue has no workspace for it, or a fresh `target-impact` run. A group whose prerequisites include more than a restore is marked blocked. The plan is a `probe-group` plan, so `probe-group install N` / `smoke` and `probe-group live-queue --group N` take it as it is. Closed archives, `_` folders and flat folders (100.20, parked) are skipped by rule and listed by name (a flat folder with its verdict). The plan ends with a coverage line.
- `jar-call-signature-changed` rewrites RC8's `PersonBountyEventData.reportSuccess()` to RC7's `reportSuccess(getLevel() + 1)`, keeping RC8's progression; Vayra's Sector ports through the fixer (95.14).
- `conversion-faction-names-missing-content` and `conversion-faction-names-removed-hull` now build on the copy the other wrote, so a vanilla faction both apply to (Ironclads' `diktat_achilles.faction` on 0.98.5a-RC10) is fixed by running them in turn; their headers name the core's build instead of "RC8" (ROADMAP-3 95.16).
- Item 95.2: `revive` rescans the working copy against the previous build the target registry names (its core checked against the recorded fingerprint) and labels each finding INTRODUCED, CHANGED, PRE_EXISTING or UNKNOWN. REVIVE.md lists what the target build introduces or changes first, then what is not established (UNKNOWN), then what was already so on the previous build. Each escalation packet gets an "On the previous build" section. `escalation sheet` gets `previous_build` and `check_newer` columns and puts the target build's rows first. The drafted revival report labels its review and accepted items. A finding whose check id first appeared in BridgeForge after the mod's last live validation says so, with both dates (`bridgeforge/check_dates.json`, written by `tools/check-dates.py` from the mainline history). Without a previous core every finding stays UNKNOWN, with the reason.
- `bridgeforge probe-group live-queue --plan P` installs, plays and reports a plan's groups in order; with `--archive` it records and archives the PASS members of each finished group and lists everything else, including a PASS left unarchived, for a person to look at (ROADMAP-3 95.3).
- `revive-batch start` and `finish` take a batch of mods from intake to report draft with one decision sheet, which also covers fixes that need a person's word (95.3). `intake --strip-junk` reuses the identical `-clean.zip` an interrupted intake left.
- `probe-group live|smoke|live-queue --direct [--resolution WxH] [--client-top Y]` start the game without its launcher and place its window, which the `live-wrappers` scripts used to patch in at run time (ROADMAP-3 95.4).
- `probe-group live --save-reload --direct` works: the reload's second start is direct too (ROADMAP-3 95.4).
- A live run's manifest, release and evaluation reuse file hashes from `<rig>/rig_hash_cache.json` while a file's size and modification time are unchanged, and hash the rest in parallel (ROADMAP-3 95.5 / 93.27).
- Scans are about a quarter faster: what several checks ask (the provider mods, the hull, skin and weapon files) is worked out once per scan (95.7). 355 archives give the same 11,686 findings in 302 seconds instead of 400.
- `atlas version-impact OLD_CORE NEW_CORE` lists, in seconds and without reading the mods, which indexed mods use a class or member that a new game version removed or changed (95.8). An atlas built before this needs `atlas build` once.
- `done-audit`, `corpus-recheck`, `finding-stats` (when it scans) and `check-impact` scan several mods at once (`--jobs`; by default half the CPUs, up to 16), and `target-impact` uses the same default (95.9). On 48 archives this took 83 seconds instead of 548, with the same result.
- `restore-from-done` finds a shipped folder named otherwise than its archive (Station Augments), and `--for-retarget` moves an existing workspace to `_stale-<date>/` and keeps the archived report as the previous build's; `target-impact` no longer acts in place on such an archive (ROADMAP-3 96.10).
- Item 96.11: another mod's bundled copy of a game class no longer hides a jar's broken call to that class (Salvage Everything's 3000 API classes hid Vayra's Sector's `reportSuccess()` break, so `revive --approve jar-call-signature-changed` changed nothing); `revive` now runs `obf-relink` for calls into game internals the target renamed, from the core of the build `working/mod_info.json` declares (or `--relink-from CORE`), applying it only with `--approve obf-relink` named for the run and otherwise reporting the plan, and holds every gameVersion fix (the RC9 -> RC10 stamp, and another base such as 0.97a -> 0.98.5a) until every such jar is relinked; a bytecode helper that cannot build is a refused fixer, not a crashed revive.
- Syncing a mod into the rig moves a file the working copy no longer ships into `<rig>/_stale-staged/<time>/`, never deleting it, so a passing run is no longer refused at record for stale staged files (96.12).
- Probe 0.3.4 writes a battle's END lines when the game ends combat itself or one side is wiped out, with a `combat-end` line naming the reason and the ships still alive; `probe-group report` shows a battle that ended early (96.13). Item 93.49 is closed: its stall was the harness's short combat wait, fixed by 93.62.
- `state-snapshot` walks a checkpointed source again when its saved result carries errors, so an old error no longer repeats on every run (ROADMAP-3 96.15).
- `snapshot-restore-check` reads mod copies kept under `bridgeforge-state` the way the game does, so a trailing comma or comment there no longer fails the status check (ROADMAP-3 96.17).
- One module, `bridgeforge/file_hash.py`, hashes a file or a tree of files; 28 private copies in 27 modules now use it (96.5 A10).
- `hygiene`'s installed-package check no longer mistakes build metadata left in the checkout for the installed copy (96.5 A2 follow-up).
- One resolver for where things are: `bridgeforge.paths` (`checkout_root`, `data_root`); `BRIDGEFORGE_DATA_ROOT` points the data defaults (In operation, Done, bridgeforge-state) at another folder, and `hygiene` reports a stale installed copy of bridgeforge (96.5 A2).
- One module, `bridgeforge/mod_files.py`, finds a mod's folder and reads its mod_info.json; nine copies in nine modules now use it (96.5 A4).
- The ten longest `run_cli` if-chains are dispatch tables with one handler per command, and a test stops any new function growing past 200 lines (96.5 A5).
- The four modules over 1,000 lines (behavior_discovery, probe_group, translation, dossier) are split along their seams, and a test keeps every module under 800 lines unless it is listed with a cap (96.5 A6).
- MOD_CHANGELOG entries and licence decisions are written as fragments (`mod-changelog.d/`, `bridgeforge/release_policy.d/`), so the two machines never edit the same lines; `release-notes assemble` folds them (96.5 A7).
- CI runs the tests in four time-balanced shards per system; the Ubuntu shards collect coverage, which one job combines and checks against the floor (96.5 C2).
- Tests share one fixture writer, `tests/support.write_text` (LF, parent folders made), in place of 48 per-module copies (96.5 C9).
- `target-impact --jobs N` checks mods in worker processes (default up to 4) with the same result and a resumable checkpoint (96.5 P10).
- A scan parses each JSON file and jar class once and resolves each Java source once: 17-27% faster on Sunrider and UAF with identical findings (96.5 P5/P8).
- The Java AST helper's results are kept per process (keyed by the sources' bytes), so repeated scans of the same sources skip the JVM; the suite's AST time fell from 122 s to 70 s (96.5 P9).
- BridgeForge 0.4.2 is published on GitHub as a full release marked Latest; `docs/RELEASE_0_4_2.md` records its source, checks and asset hashes (ROADMAP-3 96.8).
- A live run checks the screen for the main menu after leaving the campaign, retries the exit once, and stops at `leave-campaign` instead of clicking blind; a stuck run writes its keys and clicks with the log size at each to `<log>.actions.json` (ROADMAP-3 96.9).
- Roadmap review: 42 open items closed in place with their reasons (15 already built, 14 superseded, 13 culled) (97.5).
- `retarget --apply` compares each workspace with its last `Done/` archive (the files `archive` ships) before writing, and its revival-report and MOD_CHANGELOG line names the files changed since then ("`target-impact` found nothing left to change") instead of claiming it found no change; with no archive it says so. When files changed, the accepted-findings baseline is no longer carried to the new version.
- Every live run keeps a picture of the main menu it read before clicking Missions, `<TESTID>.main-menu.png` (ROADMAP-3 98.11).
- Item 98.11: the live harness refuses to click a main-menu button when a steady reading looks like the menu but has the wrong number of buttons (anything but eight, or nine with Continue). `probe-group live` then ends LIVE_STUCK with a screenshot and its actions, the save-reload run with a screenshot, and `probe-group duel` with the reason, instead of a click that, in RC9NC-LIVE3, opened Load Game and loaded a save. The menu helpers moved to `bridgeforge/live/main_menu.py`.
- The live harness names a main-menu button only when the rows are spaced as Starsector's menu is (98.11). Eight buttons with a stray band
  under them count as nine, and nine that lost one count as eight; both used to shift "Missions" onto a neighbour. Such a run now stops
  without a click.
- The live harness no longer clicks "Missions" or a menu button blind when the game's window is there but cannot be read (98.11): the run
  stops, with a picture when one can be taken. A window that is gone is still reported as gone.
- Live runs stop when the game window will not come to the front: `Hands.front()` now returns whether it did, and a second failure in a row stops the run instead of clicking into another window. The live run notes each failure in its actions log; the live and save-reload runs end LIVE_STUCK with a screenshot of what covers the game; the duel run reports it as its problem.
- Every `probe-group live` run keeps `<log>.actions.json`, a passing one and the save-reload's second launch too, and every launch keeps a `<log>.input.csv`: about once a second, whose window was in front (the game's, another, none, or no game process), the cursor position and the last-input tick (no screenshot, no window title). Each result carries a `desktop` summary, and `probe-group live` prints it: the game not in front while it ran means a person or a dialog had the desktop.
- `probe-group install` and `rig-up` enable LunaLib automatically whenever an enabled GraphicsLib's listed jar references `lunalib/lunaSettings/` (RC8-25), not only for GraphicsLib 1.12.1: GraphicsLib 1.12.3 also needs it, and a Neutrino run without it died at start-up.
- `bridgeforge live pause [--reason]`, `live resume` and `live status` keep a pause flag, `live-paused.json`, in the user's local application data (`%LOCALAPPDATA%\BridgeForge`), so every checkout and data root on the machine reads the same one. While it is set, no live, save-reload, duel, smoke, gene boot, java-matrix or `runtime-smoke --execute` run starts on that machine, `live-queue` stops before the next group and keeps its checkpoint, and a refused java-matrix variant stays out of the ledger: a gate left polling in the background cannot launch a game during a pause.
- `rig-doctor` checks StarsectorPrepatcher against the rig's build (`prepatcher_namespace`): it replays the agent's table detection offline and FAILs when the table the agent will load names classes the core lacks (stock 0.18.9 on RC9, which crashed at start-up), and WARNs when the detector would throw, matches no table or several. Each run's manifest records the agent jar's SHA-256; a run launched before that key existed is not read as drifted.
- `probe-group live`, `live-queue` and the duel run: each result carries a `prepatcher` summary when the launcher loads StarsectorPrepatcher's agent: its version, patches applied and on how many classes, warnings, errors, rollbacks and fail-opens, from the log lines written since that launch began (the reload of a save-reload run has its own). NO_LOG means the agent wrote nothing during the run; NOT_LOADED means the mod is enabled but the launcher's java line does not load the agent.
- New `findings-diff BEFORE.json AFTER.json [--id ID]`: compares two per-archive finding lists (`done-audit`'s `DONE_AUDIT.json`, one run with each checkout's code, or a plain archive-to-findings map) and prints, per archive, the findings dropped and the new ones, counted one by one; an archive one run could not audit is listed as not compared, and two inputs from the same code are refused. `done-audit --all-findings` lists every finding per archive for it, and done-audit's result records the checkout and git HEAD that ran. The `bridgeforge-pr` skill runs it over Test1's `Done/` for any change to a scanner check.
- A live run gives back every game preference it changed in the store all installs share (the owner's last save among them), not only the ones it pins; the licence key is never read (ROADMAP-3 98.23 a).
- `carry-records FROM TO [--apply]` carries an earlier workspace's probe acceptances, baseline keys and shipped-copy audit records (fixer backups, jar-patch and work-file records, REVIVE/ledger entries, SHIPPED_CHANGES) to a newer workspace of the same mod, each only where every file it names is byte-identical; `restore-from-done --for-retarget` runs it from the `_stale-<date>/` folder it makes (98.23 d).
- `bump-version` moves a name's `[BF rN]` tag with `+bf.N`, and `revive --draft-report` after a bump keeps the old report and plan as `REVIVAL_*.<old version>.md` and redrafts; `escalation revoke --fixer FIXER_ID` withdraws a fixer approval recorded without a ruling id, keeping a dated policy backup and logging a `revokes_fixer` line (98.23 e, h).
- 98.23 (j): `probe-group duel` treats the main menu as up on the menu music line too, as live runs do, so a rig whose `continue` names no save no longer reads as stuck before the menu.
- `revive` applies the owner's standing "Keep as authored" rule itself: `variant-weapon-slot-mismatch` (size and type), `variant-wings-exceed-bays` and `csv-missing-design-type-column` are tier `none`, never become questions or fixer runs, and are listed in REVIVE.md and the report draft as accepted as authored with the ruling and RC8-56/57/58/59/62 (`bridgeforge/standing_acceptances.json`); one a change introduces still fails verification, the withdrawn fixers stay for `fix` by hand, and `variant-weapon-slot-missing` and `csv-row-extra-columns` are unchanged (98.23 l).
- `probe-group record --accept` records the covered members of a group and names each member left out with the probe line or caught exception no acceptance covers, exiting 1, instead of refusing the whole group; a line no single member owns still stops it (98.23 m).
- Item 98.7: `target-impact`, the scanner's `jar-linkage-unresolved` and `relink` now report a mod class whose game interface (or superclass) the core lacks: "extends or implements `<class>`, which the new core lacks". Before, such a class read as fine although it cannot load: Station Augments' shield-AI wrapper implements an interface 0.98.5a-RC9 renamed.
- `settings-key-missing` no longer reports a key the mod writes itself with `SettingsAPI.setFloat`/`setBoolean` (in a jar, proven from the stack, or in a loose script the game runs), or a jar read whose exception, as the JVM handles it, ends in a handler that returns (Wide Horizons 1.5.1b: 15 keys, none missing).
- `data-class-reference-missing` resolves a `rules.csv` command in a declared dependency's jar under any package that vanilla's, the mod's or a dependency's `ruleCommandPackages` lists, as the game looks it up (Wide Horizons Content 1.5.1b: 4 commands in Wide Horizons Core's jar).
- 0.98.5a-RC9, the 0.98.5a hotfix, is the revival target (ROADMAP-3 item 98): RC7 -> RC9 leaves 346 of 350 archives CLEAN; four that call renamed obfuscated game internals are queued for a hand port.
- The withdrawn slot rule reversed in 15 archived mods (ROADMAP-3 99.2): the authors' variants restored, retargeted to RC9, live-validated and re-archived; the mod changelog fragments of both machines are committed.
- Docs: ROADMAP-3 99.3 settles the six code fixers by evidence (RC8-65 to RC8-70, javap plus one rig-only boot on RC9): `jar-call-signature-changed` and the loose-script interface fix are needed; the jar interface fix only for called methods; the Nexerelin import fix only for compiled scripts; a missing library declaration never fails the game; the campaign lookups return null. Four owner questions are recorded.
- Fix: `mod-info-game-version-inexact` now tells a different major game version (the launcher refuses the mod; `high`) from another version of the same major (`0.98a` on 0.98.5a: the launcher only warns; `low`, a label), as proven live in RC8-64. The fix and its tier are unchanged.
- RC8-63 and RC8-64 (ROADMAP-3 99.4): live evidence that `data-file-not-utf8` is needed for CSV files too, and that the launcher drops a mod only on a major gameVersion mismatch.
- Data-format fixers tested against RC9 (ROADMAP-3 99.3): full-width digits read as 0 and CP-1252 bytes in JSON as U+FFFD, so those fixes stay; extra CSV cells, a space before a quote and a missing design-type column change nothing the game reads (RC8-60 to RC8-62).
- Standing rules reassessed against live evidence (ROADMAP-3 item 99): RC9 keeps and fires weapons that do not fit their slot, keeps extra wings, and the campaign refits NPC fleets itself (RC8-57 to RC8-59); slot mismatches and extra wings are now kept as authored, and LOA-VAR-01 is corrected.
- Save checks know which class an old name stands for when a mod registers it with `Class.forName("...")`, as the plugin that
  `gene rename-class` generates does. Before, only that the name was registered was known, so a missing class went unseen (94.G5).
- A gene file whose member path holds half a character is refused with a reason; before, checking it ended in a traceback.
- `battle-scenario from-variants REPORT... --rig RIG --to FILE` turns VoidSmith's generated ship variants into a battle scenario: each of the best fits, and the benchmark's own ship, against the same fleets. The fleets come from a versioned benchmark that never changes under its name (`probe-mod/battle-mod/benchmarks/vanilla-1.json`). In a scenario file a setting may now name a `ship`, `variants` may bring ship variants no mod has, and unequal deployment points are said beside a result (item 110.1).
- The guides, the strategy pages, the probe's README and the skills say what is true on 2027-01-01: the target is 0.98.5a-RC10, finished work is no longer listed as open, and `docs/LOCAL_HANDOFF.md` holds only what is still to run.
- Docs: the public repository describes Eridani Combine by counts only (owner 2026-11-23); mod content ids in roadmap entries, code comments, a changelog fragment and test comments are now neutral roles.
- Docs: ROADMAP-3 items verified as built are marked Done or Partly built (reassessment 2026-11-23); ROADMAP_STATUS, LOCAL_HANDOFF, NEXT_MILESTONE, FEATURE_GENOME_ROADMAP and BUGS carry dated corrections.
- `done-audit` over this machine's own `Done/` judges against the recorded target build when no core is named. Without one it now says on the screen that the checks against the game do not run; before, archives simply read `NO_CORE`.
- `probe-group duel` confirms that each battle starts: it clicks Continue until the mission list is back, retries a battle that did not begin once, and stops with a picture instead of waiting out the battle time (ROADMAP-3 104.65).
- ROADMAP-3: 94.G2 marked Done (2026-11-23): all four pilots proven on both boot halves; 18 of 18 evidence files pass `gene evidence check`.
- New `gene bank lineage-scan PLAN --out OUT --vanilla-core CORE` (94.G3 slice 3b): for each root of an alleles plan that defines a banked anchor under another mod id, describes it in memory and lists its member blobs the bank also holds, with slice 3a's exclusions counted apart. Read-only; resumable; the report stays on the machine.
- Describing a gene builds each index of the mod and the game once instead of about 20 times, `gene bank rebuild --jobs N` describes several sources at once with the same result, and commands with `--jobs` take fewer workers by default while the machine is busy (110.6).
- Several scans building BridgeForge's Java helper at the same time no longer give up when Windows holds a class file for a moment:
  the read is tried again, as every other write is. One full suite in several failed on it (95.9).
- Item 100.22: `jar-call-signature-changed` rewrites RC8's `Misc.getOfficerSalary(person)` and `(person, mercenary)` to RC10's four-argument form with RC8's values (the second only when the target's API source renamed its boolean), and 0.9.1a's static `BaseSalvageSpecial.setExtraSalvage(cargo, memory, expire)` to `addExtraSalvage`; `relink` renames take descriptor-keyed entries.
- A folder Windows has locked no longer ends `target-impact`, `dependency-graph` or `check-impact` for the whole queue: it is named, counted as
  not read, and the rest goes on. `target-impact` calls a mod UNREADABLE, not CLEAN, when some of its files could not be read (106.3).
  A scan refuses a mod with a folder it cannot list: with `data/` locked it had no findings.
- Fix: `who-locks` and `rig-doctor`'s `path_locks` check run the process cwd/open-file scan in a child interpreter, so a native crash in psutil's `open_files()` (seen on Test1 on an `msedgewebview2.exe` process) becomes a stated limitation instead of killing `rig-doctor` and `bf-test`'s launch gate with it.
- The probe looks up every mission ship the scanner reads: missions under `src/`, ships drawn from a random picker, and wings whose id does not end in `_wing`; a mission no list names is left out. A run with a battle round that never started is no complete pass for `--strict`, `live run-queue`, `live-queue` and `regress`. Revoking a ruling leaves what a person accepted anew. `research report` calls a gate VALIDATED only on the latest record of a run and never beside a failed one (item 106.3).
- `undeclared-library-dependency` no longer asks about a library the mod uses only behind a check that it is installed (104.72), and `maintenance` measures speed and memory of the long commands once for each new game version (108.3).
- Two checks report less that is not a fault (106.3). `saved-object-holds-market-ref` leaves out a script added to the one fleet it keeps
  (`fleet.addScript(new X(fleet))`), as the game's own code does. `declared-library-unreferenced` counts a filled file that MagicLib loads from every
  mod by itself (bounties, trails, paint jobs, achievements) as a use of MagicLib.
- New project skill `bridgeforge-parallel-items`: several roadmap items at once in worktrees, each reviewed independently and its findings sent back to the builder before the PR.
- `gene rename-class` accepts a mod whose plugin class is final, as every plain Kotlin class is: the class is opened in the copy, and
  the report says so. Such mods were refused before (94.G5).
- Repeat runs no longer trust old results. An interrupted `target-impact` checks a mod again when the mod, a library it depends on, a core or the checks themselves changed since. `probe-group regress --changed-since` notices changes to the live harness again: it was still watching the files the harness had moved out of. An interrupted `probe-group regress` or `gene-impact` no longer keeps results made with other files either. `perf-gate` reads SPW's real report (execution samples per mod) and answers `NOT_MEASURED`, exit code 3, when a metric with a limit is missing, unclear or in another unit; before, it passed.
- An independent review of nine more root files found 14 faults, all fixed (106.3). `requalify` calls an archive played only when the files that
  were played are the archive's own, tells a changed archive by its files, and asks for a run where the comparison started from another
  build; a `DONE_AUDIT.json` or `TARGET_IMPACT.json` of before today has to be made again for it. `docs-index` gives the same page on both PCs.
  `hygiene --build` ends a build at its time limit. `translate-export` finds Chinese without quotes. `supersession` reports a folder that cannot
  be opened and goes on, and keeps the result before it as `SUPERSESSION.previous.json`.
- An independent review of eleven more root files found 13 faults, all fixed (106.3). `battle-scenario play` no longer ends in an error after its last
  battle; `probe-group duel` writes nothing into a rig it may not use and takes its mod out of the list again; a stalled battle is given up also
  when no evidence could be taken, and one that goes on is not. `scenario check` answers NOT_CHECKED (exit 3) when nothing was looked at.
  `library-builds --users` needs a `LIBRARY_USERS.json` made from today on: a mod changed since is NOT CHECKED. The dossier counts what factions
  of the present format know, and repeated log lines are counted once.
- An independent review of thirteen more root files found 12 faults, all fixed (106.3). `rebuild-jar` no longer passes a class that stopped being
  public, and refuses to install over a jar that holds something the new one would drop. `morning-report` tells a failure recorded now also when its
  run is older or in another rig, and `suite-start --github` names the repositories it could not read (exit 2). `decision apply` tries every
  ticked action before the first write and refuses two boxes with one text. `linkage` sees class literals and arrays of a class the game closed.
  `archive --refresh` also renews the copy of the zip that lies directly in `Done/`; the old one moves to `_replaced-<date>/`.
- An independent review of seventeen more root files found 13 faults, all fixed (106.3). A rig's running game is now found by the folder it runs in,
  so a launcher that uses another rig's JDK no longer hides it, and `_rig` no longer claims the game of `_rig-0985a`. A run deletes the logs an
  earlier run of its name left before the game starts: a boot could pass on them. The game is stopped and the rig given back whatever goes wrong
  between start and stop. `suite-graph --run` keeps its time limit and calls a crash after `OK` a failure. `vendor-copy` quotes a row that
  starts with `#`, which the game would drop. The launcher self-test names a launcher whose java is gone.
- An independent review of twenty-three more root files found 17 faults, all fixed (106.3). `descriptions sheet` keeps the texts already filled in,
  and `descriptions apply` refuses a draft row it cannot read instead of leaving it out. `dropped-features`, `content-parity` and the archive checks
  name the rows a table lost (a weapon, a rule): this asks for a review and does not refuse an archive. A method no longer reads as changed because its
  source was laid out anew. Janino checks a mod with hundreds of scripts, which did not fit on a Windows command line. `target-impact` finds a removed
  setting that only a jar reads. A run that found nothing to read fails instead of passing. The live harness does not scroll another window.
- An independent review of thirty-three more root files found 18 faults, all fixed (106.3). `check-impact` scans as `revive` does (it called unfixed
  compile errors CLEARED), says NOT_CHECKED for a check that did not run and INCREASED for more findings than before. `runtime-smoke` judges only what
  the run itself wrote to its log, and a timeout ends the game that a .bat started. The version a mod was made for is read from its own folder of a pack.
  A suite in parts leaves nothing running when it is stopped. `measured-run` refuses a log of another run. A resumed `mass-test` with another Java
  tests every mod on it. `baseline-accept-finding --vanilla-core` can name what the compile check found.
- A second reader of the last repairs and of fifty-six root files found 14 faults, and preparing two mods one more, all fixed (106.3).
  `runtime-smoke` waits for a game whose launcher returns at once; it had passed such a run after ending the game. `check-impact` counts a finding that
  shares a packet, and scans a changed workspace again. `decompile-jar` refuses a folder that holds other sources. `release-evaluate` counts findings
  instead of kinds. `decision apply` takes `--vanilla-core`. Kept copies are never written over. `hullmod-instance-state` no longer reports, and
  `port-hullmod-state` refuses, a counter used in `applyEffectsAfterShipCreation` alone: the game has just built that ship, so a counter kept on it never
  counts (RC8-118).
- An independent review of eight root files found 16 faults, all fixed (106.3). `supersession` reads ships, weapons and hull mods as the
  game does, so rows an author commented out are no longer content the newer copy "keeps"; a table without ids asks a person.
  `library-users --against` sees what a script reaches through the mod's own jar. A dossier says what the scan could not check, lists MANUAL
  findings that have a fixer, and never writes outside its folder. `merge-train` no longer calls a finished merge failed.
- ROADMAP-3: the owner's 2026-11-23 roadmap reassessment recorded (closed, culled, parked, merged; 93.29 reopened).
- Add the `bridgeforge-rule-experiment` skill: settle whether a fixer is needed (ROADMAP-3 item 99) by javap first, then one gated rig-only scratch-mod boot, with scripts that install and restore scratch mods behind a backup, run the idle gate and one direct smoke boot, and read the prefixed result lines.
- Rulings and their revocations: a revocation names every mod it could not reach and is finished by running it again (`escalation revoke --renamed OLD=NEW` for a renamed workspace, `--also NAME` for a copy); a decision sheet's answer reaches only the finding it was given for; an accepted caught exception covers that exception and not any equal number; an accept that reaches no mod is refused; translation and description agents are stopped at their timeout with everything they started (ROADMAP-3 106.3).
- A report or state file another program holds for a moment (a virus scanner) is written after a short wait instead of failing with "used by another process".
- `requalify` judges a new game build by our own archives only and names the other mods it finds in `Done/`; the new `set-aside` moves those to
  `Done/_not-ours/`, which no command walks (owner 2026-12-31; nothing is deleted, `--back NAME` undoes one, and the gene bank still finds its sources there).
  `corpus-index build` opens a zip on the disk instead of reading it whole into memory, no longer waits for the disk after every file, and looks for newly readable file types in one pass.
- The project's skills are offered to Codex too: `tools/sync_skills.py` keeps `.agents/skills/` in step with `.claude/skills/`, checked in CI; `suite-skills` lists what each project and this machine offer (119).
- `merge_when_clean.sh` keeps `gh`'s per-call hint text out of its output and shows stderr only when a call fails.
- `merge_when_clean.sh` reads a not-CLEAN merge state again (up to four polls) when no check failed, since GitHub's state can lag the last check.
- `bridgeforge-pr` skill: `scripts/merge_when_clean.sh <N>` waits for CI and merges only when the pull request is CLEAN, by the head commit CI saw, re-reading the head on every poll.
- `bridgeforge-pr` skill: `scripts/mutate_batch.py` reuses a CAUGHT or MISSED verdict only at the commit it ran at, so a test committed since is used.
- `intake` takes `.7z` and `.rar` downloads (88.5). The scan names sound files the game cannot play (93.31). `probe-group` refuses to run a rig whose game build is not the target without `--other-build REASON`, and `rig-doctor` shows the build (93.4).
- Accepting one finding no longer renews a mod's whole accepted list: older entries stay stale until `baseline-accept` settles them (95.17). `hygiene` lists archive records no commit holds (98.20), `roadmap-lint` finds a behaviour id used twice (100.18), `test_guard` stops at once when a dependency is missing (88.7), and `delegate-method` and `patch-jar-class` refuse new classes the game's script sandbox would refuse (88.14).
- A repair agent is told when the source it edits is compiled into a jar and which fields it may move (93.16), and `escalation run --apply` rebuilds that jar as soon as the fix verifies, or says why the game still runs the old class (93.15).
- Probe 0.3.11: `fleet-presence` no longer warns about a faction whose fleets are waiting on routes, and `faction-known-lists` warns
  about no known fighters only when the faction knows a hull with fighter bays (ROADMAP-3 88.23). Finding texts name the game core
  they checked instead of "RC8" (92.9), and an archive note no longer says the owner recorded a reason someone else wrote (88.22).
- The menu reader and stall screenshots have the game's window draw itself instead of copying that part of the screen, so a window
  over the game is never in the picture; `bf-test.ps1`'s unused whole-screen capture is gone (ROADMAP-3 98.23 k). `probe-group
  live-queue` takes `--libs-from` (93.5). Installing the probe from a fresh clone takes the mission
  icon from the rig's core, without which the game stops at startup (98.23 b).
- `rig-up --vanilla` stages the probe alone for a clean run of the game itself, and forgets the last staging's targets. `revive`, `done-audit` and `patch-jar-class` find the libraries of a queue whose rig is not named `_rig`, and `revive --providers` reaches the scan. `escalation run --watch-dir` no longer blames the agent for what another program wrote. An agent's fix is verified against the same library folders revive scanned with, so a correct one is no longer refused for content found in a library.
- Live commands (`probe-group live`, `smoke`, `regress`, `live-queue`) start the rig's Fast Rendering + Prepatcher launcher by default when the rig has one and enables Prepatcher; each live run keeps a picture of the mission list; a CSV row with only a space before an opening quote is no longer reported, because the game reads it as written.
- `scan-coverage` shows which files of a mod a scan opened and which none did; mission briefings are now read by the language and encoding checks. The probe's battles include ships that carry modules (every one was left out before), and probe 0.3.12 logs which AI flew the ships. A live run confirms that the mission list is on screen before it clicks in it.
- Item 100.24: `src-to-jar`'s proof no longer refuses a jar because an older javac laid out the constant pool differently (`ldc_w`, shifted offsets); it still compares every opcode, constant, reference and branch.
- Two skills: `variant-benchmark` (from an inserted gene to ranked fits and battles against a fixed benchmark) and `suite-tools` (which sister project's check answers which question, and what its answer does not prove) (items 125.1 to 125.3).
- `contract-check` and `suite-graph` know VoidSmith as a reader of the gene contract, and a project that keeps its package below `src/` has its own tests run with it (110.1). Four facts of the game recorded: what a `.variant` file needs (RC8-114), how `core_clearArray` empties a merged list (RC8-115), how fleet roles combine (RC8-116) and how flux per second is worked out (RC8-117).
- The translation jar rewrite no longer depends on the Python version: entries start from clear flags (CPython 3.15.2 kept the source flag bits, so the shared conformance fixture failed on CI).

## 0.4.2 (2026-11-18)

- Records: Bultach Coalition 1.1.7 (SR8-LIVE-0985a-20261117) and United Aurora Federation 0.8.4c (UAFR2-LIVE-0985a-20261117)
  passed their live re-runs and are archived (live validated, LOCAL_ONLY). Bultach finishes the six-mod 0.98.5a batch.
  MOD_CHANGELOG and `release_policy.json` carry the entries the records wrote on Test1.
- Roadmap: the day's last live runs and the security review's remaining leads (ROADMAP-3 93.49-93.51).
  - SR6's probe battle stalled, so its round never ended.
  - In SR7 the newest save loaded during New Game and the window closed, and the harness raised instead of giving a verdict.
  - Two lower-risk leads from the review are recorded but not fixed.
- Fix: `save-doctor` (and `installed_mods`, the provider Salvor imports) no longer reports VERSION_CHANGED when a mod writes
  its version as `{"major", "minor", "patch"}` and the save recorded the same version dotted (ROADMAP-3 93.52). On Test1's
  rig saves 32 of 43 such findings were false; the 11 left are real.
- Fix: `save-doctor` resolves the XStream aliases a mod's plugin registers (Star Lords' `faction.LawProposal`, `ai.LordAI`)
  and the classes of loose `.java` scripts, which read as unresolved classes and made loadable saves WILL_LIKELY_FAIL
  (ROADMAP-3 93.53). Three of the owner's seven RC8 saves now read NO_KNOWN_PROBLEM.
- Fix: the main menu reader no longer counts a button twice where its text cuts the fill. At 1920x1080 (0.98.5a-RC7) it
  read 11 rows instead of nine, and a Continue click opened Missions (ROADMAP-3 93.54).
- Fix: `save-doctor` reports FACTION_UNDEFINED when a save holds a faction that neither the core nor an enabled mod
  defines. The game stops loading such a save in `Faction.readResolve`; a Templars save with Templars removed had read
  NO_KNOWN_PROBLEM (ROADMAP-3 93.55).
- Roadmap: the feature-genome G series (94.G1's WP1-WP3 onward) is queued, not started, on the owner's word (2026-11-17).
  96.5's small items, Salvor's rig runs and live testing come first.
- `escalation run --all`, `auto-open` and `atlas migrations --write` print one progress line per item (`--quiet` turns it
  off) and resume from a checkpoint after an interruption (ROADMAP-3 96.5 A3). A changed input starts the run afresh:
  a packet that `revive` wrote again, another run option, a workspace revived or rescanned in between, one more approved
  fixer, or other API jars. A test now requires every command that offers `--quiet` to follow the long-running rule.
- `rig-doctor` and `dependency-substitutes` judge mods against the core's own build (0.98.5a on RC7) instead of a fixed `0.98a`, and eleven `--help` texts call the core the target, not RC8 (96.5 A8).
- The pre-push report check uses the shared status list (it lacked NOT_REVIVABLE), and two retired `tools/` scripts that `master_log` and `archive` replaced are removed (96.5 A9).
- The git hooks are tracked in `tools/githooks/` and run once enabled with `git config core.hooksPath tools/githooks`
  (ROADMAP-3 96.5 C1). Before, they lived in an ignored folder and never ran. The pre-commit check also refuses a stale
  `docs/CHECKS.md` or `docs/COMMANDS.md`, and `bridgeforge hygiene` reports hooks that are off.
- CI: a pull request that changes only documents runs Lint and the six test modules that read a document
  (`tests/doc_tests.json`, measured over the whole suite), not the whole suite on every runner; a push to main still runs
  everything (ROADMAP-3 96.5 C3). Every check name still reports, and a failed scope decision runs everything.
- The test suite refuses any Windows registry access outside a test key unless the test patches it; this found the rig-doctor tests reading the machine's LongPathsEnabled setting (96.5 C4).
- Tooling: the pre-push hook lints the branch's changed Python files and checks the generated docs first, then runs the tests
  that import a changed module as well as those named after it, leaving the measured slow tests and a central module's
  many importers to CI (ROADMAP-3 96.5 C5).
- CI and local test runs use the same JDK: `.java-version` (25) drives every setup-java step and the JDK the tests pick, and every test javac passes `-encoding UTF-8` (96.5 C6).
- CI jobs share one setup action and carry timeouts, test runners buffer output, CPU-bound test budgets use CPU time, and ruff is pinned once in `pyproject.toml` for CI, the hooks and the PR checks (96.5 C7, C8).
- Faster scans: the settings-key and procgen-argument checks start javap once per jar, not once per class (ROADMAP-3 96.5
  P1). On United Aurora Federation's three jars that is 5 launches instead of 252, and about 2 s instead of 49.5 s, with the
  same findings.
- Faster scans with provider roots: each scan step that looks a dependency's provider up now reads only that provider's
  mod_info.json, not its CSVs, specs, jars and sources (ROADMAP-3 96.5 P2). One scan used to build the full provider index
  five times.
- `revive --apply` registers the scan it decided on, dependency providers included, instead of scanning the finished tree a
  second time without them; compile-check compiles the core's loose scripts and the Janino harness once per process, not on
  every scan (about 1.8 s a scan on RC7) (ROADMAP-3 96.5 P3).
- Performance: a scan blanks each Java file's comments once, not once per source check. A Sunrider scan spent 5.1 s there and
  now spends 0.5 s, with the same findings (ROADMAP-3 96.5 P4).
- Faster batch scans: the vanilla core's API classes, loose scripts and faction ids are read once per process, not twice per
  scan (ROADMAP-3 96.5 P7). About 1.2 s saved per scan after the first, about 4 minutes over a 184-archive `done-audit`.
- BridgeForge 0.4.1, the security release, is published on GitHub and, on the owner's word, is the first full release,
  marked Latest (ROADMAP-3 96.7). `docs/RELEASE_0_4_1.md` records its source commit, the suite and CI results it was tagged
  on, the asset hashes, checked again after download, and the promotion. v0.4.0's release page now names its four security
  problems and links 0.4.1.

## 0.4.1 (2026-11-17)

- Security: a mod's jar can no longer put options on javap's command line through a class entry's name (ROADMAP-3 93.45).
  The settings-key and procgen-argument checks gave javap each class as named in the jar, and javap's launcher reads an
  argument starting with `-J` as a JVM option. They now pass only plain binary class names (`zipsafe.javap_class_name`)
  and skip any other entry. v0.4.0 has the problem; v0.2.0 does not.
- Security: a mod can no longer make compile-check run its own code (ROADMAP-3 93.46). A mod_info.json "jars" entry with
  line breaks reached javac's argument file, where a line break ends a token even inside quotes. That put `-proc:full`
  after `-proc:none`, so javac ran an annotation processor from the mod's jar. Fixes:
  - argument-file lines refuse line breaks;
  - jar paths holding control characters are left off the classpath;
  - `build` and the probe build now pass `-proc:none` too.
- Security: a mod's id can no longer reach cmd.exe or a PowerShell script (ROADMAP-3 93.47).
  - The mass test named its logs after the mod's id. That name went into the raw cmd.exe launch line and into a quoted
    screenshot path in PowerShell.
  - Log names now keep only ASCII letters, digits, `.`, `_` and `-`.
  - The launch line refuses a path holding `"`, `%`, `!` or a control character.
  - Screenshot paths reach PowerShell in an environment variable.
- Security: `src-to-jar` no longer writes a jar entry outside its scratch folder (ROADMAP-3 93.48). An entry stored as
  `pkg/Name$\..\..\x.class` compiled fine for javac but was a path out of the folder to Python's zipfile on Windows, so
  the proof overwrote an existing file with the mod's bytes. Only plain class names are read now, and a write must stay in
  the folder.
- BridgeForge 0.4.0 is published as a GitHub pre-release (ROADMAP-3 96.4). `docs/RELEASE_0_4_0.md` records its source commit,
  the suite and CI results it was tagged on, and the asset hashes, checked again after download. Also recorded: JDK 27 on the
  test rig (93.43; set up, not yet the default) and the owner's decision to keep Eridani's and Scrapyard's archives (93.39).

## 0.4.0 (2026-11-17)

- One launcher path (ROADMAP-3 79.7): `bridgeforge/launch.py` is the single implementation of the rig launch (bat, stdout/stderr logs), run manifest prepare/release, launch watchdog, launcher Play click, exit observation (NATURAL/KILLED), graceful close and process stop; `probe-group live` and `boot-test` both use it, and `tools/bf-test.ps1 launch` now calls `probe-group live` (or `boot-test` with `-BootOnly`) instead of launching the game itself.
- Interactive launch and window watcher in the one launcher path (ROADMAP-3 79.7): `bridgeforge/window_watch.py` records new game windows and Fatal dialog text to `<TESTID>.windows.txt` (plus window and no-main-menu screenshots) for every launch; `probe-group live --interactive` / `bf-test.ps1 launch -Interactive` start the game with manifest, watcher and exit observation without driving the mouse or keyboard.
- Added `gates.json` (schema 1, per repo) with `gates check|lint|record`, and `board --live-pending --repos DIR... [--write FILE]`, which groups open rig gates into the fewest launch configurations and prints one session plan (ROADMAP-3 80.6, 80.2); BridgeForge ships its own `gates.json` from LOCAL_HANDOFF 0b and the item 75 rows.
- `archive` and `revise finalize` run the dropped-feature sweep and the content-parity audit before writing anything: DROPS_UNEXPLAINED and LOSS_SUSPECTED refuse (UNDETERMINED warns), `--allow-unexplained REASON` (20+ characters) archives past them and records the reason in ARCHIVE_NOTE.md; `probe-group record --accept` on probe 0.3.0+ offers the archive command for each passing workspace (ROADMAP-3 80.3).
- `decision apply DRAFT [--dry-run] [--json]` runs the actions of ticked checkboxes in an owner decision draft (a fenced `bf-decision` JSON block: `accept_findings`, `record_removals`, `schedule`, `rig_step`), refuses a draft whose action names a missing box, is idempotent and appends an "Applied <date>" section; `decision template port-dropped-feature` prints a starter draft (ROADMAP 80.4).
- `escalation triage QUEUE [--write DIR] [--json]` (ROADMAP 80.7): open decision packets across a queue grouped by (finding, file pattern, normalized evidence); per group the mods it settles (decision-only and cleared), shared evidence, near-matching standing rulings, and ready-to-run `escalation accept`/`rule` commands printed for the owner, never run.
- **Agent hygiene preflight (ROADMAP-3 items 77.13, 80.8):** `bridgeforge hygiene [REPO_DIR] [--json] [--build CMD]` reports, read-only, tracked files changed against HEAD (a source file that shrank by more than half or lost public functions or classes is flagged), untracked code files, ignored evidence folders (names only), interpreter and ruff availability, ruff over the tracked Python files and over the whole folder (reported separately), mis-saved names with private-use characters, and an optional build command. Exit 0 clean, 1 findings, 2 cannot check (unavailable checks report INCOMPLETE).
- ROADMAP-3 80.9: the `shared-fixtures` CI job imports the coverage manifest Project Go exports for its fixture mod (`fixtures/coverage-manifest/`) with `localization_coverage.observe`, so a producer change the consumer cannot accept fails CI; deliberate-break tests included. MATCH still claims identity only.
- Migration mining (ROADMAP-3 81.2): new `atlas migrations OLD_DIR NEW_DIR` and `atlas migrations --pairs-from QUEUE` (each workspace's `original/` vs `working/`, and `Done/` originals vs shipped zips) list, per matched class, the API symbols referenced only in the old or only in the new version, then cluster "old -> new" replacements across pairs (same owner, same name, or api-diff candidates with `--old-api/--new-api`). Each candidate rule shows the independent-mod count (mod_info author family counted once), examples on both sides and whether api-diff calls it a pure rename; three or more independent mods marks it R4-eligible. `--write DIR` writes MIGRATIONS.md/.json. STATIC proposals only; nothing is applied.
- Feature exemplars (81.5): new `atlas exemplars FEATURE` (raid-fgi, intel, custom-entities, rings-orbits, station-modules, market-industries, rules-commands, combat-plugins) or `--symbols a,b,c` ranks indexed mods by how many of the feature's API symbols they reference and lists the classes/files that do. STATIC.
- `atlas migrations --pairs-installed QUEUE --installed MODS_DIR` pairs each queue/Done original with the installed mod of the same id when the version strings differ (real upstream evolution, both versions recorded per pair); `--stem` names the `--write` files. STATIC proposals only.
- Atlas census (ROADMAP-3 81.1): `atlas build` now records, per mod, the `com.fs.*` API classes, methods and fields referenced by its jars (constant pool) and loose scripts (imports and static calls) with counts. New `atlas api-usage SYMBOL_PREFIX` lists the mods using a symbol, how widely, with an example file; new `api how OLD_SYMBOL --old-api JAR --new-api JAR` runs api-diff for a removed symbol and shows which indexed mods use each same-name candidate. STATIC evidence only.
- Save-risk census (81.3): the same pass records persistent-data and memory keys, `onGameLoad` scripts/listeners added without a hasScript/remove guard, `readResolve`/`writeReplace` classes and transient fields of saved classes. New `atlas save-risk [MOD]` prints the leaders, or one mod in detail. STATIC heuristics.
- Library census (81.4): calls into LazyLib, MagicLib, GraphicsLib, Nexerelin, LunaLib and other packages (named by prefix) are recorded per mod. New `atlas libraries` lists per library the functions used, the mods using them and the dependency versions declared in mod_info.json, and the declared-dependency version spread. STATIC.
- Research report (ROADMAP-3 82.1, 82.2): new `research report FEATURE --case WORKSPACE --question TEXT [--write DIR]`, read-only (never edits a workspace, never runs the game; the atlas database is opened read-only). It answers a stated question about a feature across the case's working, original and old trees and the Atlas-indexed mods: what the feature is, who implements it and how, which differences are supported, which conclusions stay hypotheses, and which existing gate (`gates.json`) or command settles each unknown. Every claim carries STATIC, OBSERVED (recorded live runs, captured baselines) or VALIDATED (a gate that is PASS with evidence) and its evidence location; labels are only ever combined to the weakest. Evidence reconciliation tabulates per concept where Atlas and the D-series (archaeology, behaviour map, baselines) both detect, detect alone, or detect and differ; the counts are output, disagreements stay as rows. Also reads REMOVALS.json, dropped-features, `Done/CONTENT_PARITY.json` and `_live` records; a missing input is listed with the command that produces it. Markdown and JSON (schema_version 1) are written atomically; the stdout summary shows the counts.
- Release inventory (82.10): new `corpus releases ROOT... [--write DIR]` scans folders and .zip/.7z/.rar archives for mod_info.json (read in memory, size-capped, never extracted; .rar through 7z.exe when found) and writes releases.csv, RELEASES.md (copies, versions, game versions, forum and repo links per mod id; revival targets marked) and pairs.json, which the new `atlas migrations --pairs-json FILE` mines. Replaces the 2026-10-22 one-off script.
- Research report inputs (ROADMAP-3 82.7, 82.11, pilot fixes): `research report` now decompiles only the jar classes the feature terms touch (Vineflower, including inner classes; `--max-classes`, default 12; `--no-decompile`), caches them by jar sha256 under `DIR/decompiled/` with the Vineflower and JDK versions, and quotes the methods naming a term, labelled STATIC (a derived reading aid, never evidence of behaviour, never written into a workspace); a missing Vineflower or JDK is listed as a missing input with how to get it. It also reads the author's changelogs (CHANGELOG*, changes*.txt, release notes, README sections titled changelog), splits them by version heading and quotes the lines naming a term with file and line, labelled AUTHOR CLAIM (weaker than STATIC, a hint to confirm in code, never combined upward). New `--peer WS` (repeatable) compares sibling case workspaces' own trees, and a jar class found in several trees is one row listing them. JSON `schema_version` is now 2 (new `jar_classes`, `decompiled`, `changelogs`, `peer_workspaces`).
- Method link and readable version diffs (ROADMAP-3 82.8, 82.9): `research report` now decompiles with Vineflower's bytecode-source mapping (`-bsm=1 -dcl=1`, through a temporary archive because the mapping is only dumped into archive entries) and stores `<class>.lines.json` (Vineflower's pairs) and `<class>.methods.json` (each bytecode method as `a/b/C#name descriptor` with its decompiled line range, or UNMAPPED with the reason) beside the cached `.java`, keyed by jar sha256; each quoted method lists its bytecode identity. New `research diff OLD NEW [--classes TERMS] [--max-methods N] [--max-lines N] [--write DIR] [--repo CHECKOUT] [--json]` compares two versions (a jar, a mod folder or a folder holding one): the bytecode helper decides which methods changed (a per-method digest of opcodes and operands, never line numbers; `bytecode_diff.changed_methods`), then only those methods' decompiled text is shown as a unified diff, labelled STATIC, bounded, with methods that cannot be placed reported UNMAPPED. It is a `research` subcommand because it shares the decompiler cache, toolchain lookup and `--write` rules with `research report`. The bytecode helper now also reports per-method line numbers and body digests (separate `method_details` key; `bytecode-diff` output is unchanged) and prints UTF-8 with every control character escaped (a constant holding a non-ASCII character made `bytecode-inspect` crash on Windows).
- ROADMAP-3 82.7–82.12: readable (decompiled) code in research reports, method links, readable version diffs, a release-inventory command, author changelogs as hints, and old game API diffs.
- Make source audits, fingerprints and touched-module test selection recursive before the item 83 package moves; preserve package-relative identities and exclude interpreter caches.
- Archive the first two roadmap pages and the completed October 18 audit, repair navigation, and preserve roadmap-lint's full historical and future-page evidence checks and CLI surface. B0 also includes nested rule/pack JSON files in scan fingerprints, so edits invalidate stored scans; refresh with `finding-stats --rescan-stale`.
- ROADMAP-3 83 and docs/REFACTOR_PLAN_2026-10.md: cross-repo structural refactor plan.
- ROADMAP-3 84 and docs/FEATURE_TRANSPLANT_PLAN.md: feature tracing and transplanting (long term, not built).
- ROADMAP-3 85 (live-batch command, refactor-review evidence, workspace brief, crash intake) and BUGS.md LIVE-001..003 from the 2026-10-22 live batch.
- ROADMAP-3 86: re-check the 112 code-bearing archives across environments and against AoTD (forecast, AoTD baseline, J28 direct, FR J28, AoTD groups, pre-patcher variants), after item 83.
- Item 87: `delegate-method` replaces chosen method bodies of a jar (e.g. Kotlin, whose decompiled source does not rebuild) with a call into a compiled helper, checked by bytecode; `decompile-jar` counts Kotlin sources; Java helpers run on the JDK that compiled them; `patch-jar-class` accepts the loss of IntelliJ `$$$reportNull$$$`; RC8-37/38 on module variant identity; `intake` waits about a minute for an antivirus lock on its publish rename; new `csv-field-bare-quote` stops reporting rows RC8 reads whole (bare quotes inside a quoted field, RC8-39) as MANUAL spills.
- `java-matrix` leaves `--enable-preview` out of every generated JDK 28+ launcher and records the drop: on jdk-28+13 it corrupts save loads (RC8-42). Stock files are only read.
- Item 89.11: `target-impact` adds a per-mod worklist (gated fixer commands, relinks, hand ports, reviews) and counts the mods the fixers alone clear; the ASM/AST helpers are compiled with `--release 17`, so a helper built by a newer JDK no longer fails under Java 17.
- Item 89.12-89.13: the forwarding check no longer backtracks on long lines; a scan with no JDK reports `source-ast-unavailable` instead of crashing; `tests/test_scan_robustness.py` gives the scanner a time budget on very long lines.
- Item 89.8: `api-diff` lists methods whose signature survived but whose parameters were renamed (from the two `starfarer.api.zip` source bundles; RC8 -> 0.98.5a: `Misc.getOfficerSalary` boolean `mercenary` -> `checkIfInPopulatedSystem`), and `target-impact` reports mods calling them as `parameter-meaning-changed`.
- Item 89.9: `revive --target` defaults to the version of the `--vanilla-core` it is given (read from its `starfarer_obf.jar`), so reviving against 0.98.5a writes 0.98.5a into `mod_info.json`.
- Item 89: 0.98.5a-RC3 as the target. `target-impact OLD_CORE NEW_CORE` lists what breaks on a newer game version and not the old (jar linkage, interface contracts, dropped call forms, rule/CSV/settings data); gated fixers `rc8-signature-changed` (target rules), `jar-call-signature-changed` (bytecode) and `forwarding-class-method-missing`; linkage reports removed no-argument constructors; `finding-stats` scans `Done/` archives; compile-check no longer rebuilds the provider index per mod.
- `target`, `target-bump` and `retarget` (ROADMAP-3 item 90): a game-build registry in `bridgeforge-state/`, `--vanilla-core @target`, a new build diffed, catalogued and made the target in one resumable run, and CLEAN workspaces moved to it in bulk.
- `vanilla-migration` and side-by-side `target-impact` (ROADMAP-3 item 91): vanilla's own call migration checks each gated fixer rule, a live-test order for CLEAN mods, new-vanilla content id collisions, and a gated `pickPortraitPreferNonDuplicate(..., null)` rule.
- Six-mod 0.98.5a batch fixes (ROADMAP-3 item 92): `revive` scans with its resolved target so `gameVersion` is bumped (92.13/92.21), resolves the reference core from the mod's declared version, refuses `variant-op-over-budget` trims without one and reports the reference comparison (92.17/92.23), lists what blocks UNATTENDED_DONE (92.11) and points to ready fixer diffs (92.6), and gives one packet per class for jar + src copies (92.3); new `src-to-jar` command and `jar-source-not-rebuilt` check carry `src/` edits into the jar after proving the author's source reproduces the original jar (92.25/92.33), `patch-jar-class --lib` and Java-release-matched compiles (92.26), library classes resolve through provider roots and the reference install's mods (92.35); `escalation prune` drops finished agent sandboxes (92.36); `intake --strip-junk`, several sources per call and `--from-mods` name matching (92.4/92.5); new `fullwidth-punctuation-in-text` check and SAFE fixer (92.32); `translate-apply` mirrors translated jar strings into `src/` (92.33); crafted descriptions get spec facts and a contradiction check (92.15/92.30); acceptances survive moved lines (92.29); `board` flags empty workspace skeletons and revived work with no backup (92.24/92.37); `target show` prints the build the core reports (92.9/92.38); `escalation run --agent` has a default (92.8); `baseline-accept-finding --vanilla-core` (92.22); `fix` rescans with its own target (92.14); fewer false positives in `description-missing`, `csv-vanilla-row-override`, `star-type-undefined`, `system-generation-unguarded`, `player-text-non-english`, `hullmod-instance-state` evidence and root readme JSON files (92.1/92.10/92.28/92.31/92.34); paired « » are CP-1252 typography (92.19); no 0-byte backup for an empty removed work file (92.18); a missing dependency is named instead of a traceback (92.12); credits name the revived game version (92.16).
- Item 93.25: two stale notes corrected. The smoke boot's bat shows the launcher, which the boot clicks. The gated
  `ShipAIConfig()` rewrite applies to 0.98.5a-RC3 only, because RC7 restored that constructor; a new test pins RC7's shape.
- Item 93.28: `probe-group live` pins the Java preference canSkipTutorial for the run and restores it, so New Game's "Skip it"
  works on a machine where no game was played. `rig-doctor` gains `launcher_prefs`: FAIL with no licence key (checked for
  presence only, never read), WARN when no controls are stored (the key-configuration dialog).
- Item 93.33: every zip and jar entry the package reads now goes through `zipsafe.read_limited` or the streamed
  `zipsafe.entry_sha256`; there were 35 unbounded reads in 25 modules. `test_safeio_ratchet` fails on any new unbounded
  `ZipFile.read`, and the scanner's jar walk names the class entries it skipped.
- Item 93.36: `revive --draft-report` checks the compile against the same libraries as revive's own scan, including the reference
  install's `mods/`, plus the `--providers` folders. A mod whose only "errors" were missing libraries is no longer drafted BLOCKED.
- Item 93.38: `probe-group record` describes the save the run's own log says it wrote ("Saving to ..\saves/save_X..."), not the rig's
  newest save, so a group recorded after a later run no longer lists that run's mods. A run that saved nothing records no save.
- Probe 0.3.3: every combat round now fights its own hulls (ROADMAP-3 93.39). The mission definition only reads the round counter,
  and a battle's end advances it. 0.3.2 advanced the counter on every definition, and the game defines the mission again after
  each battle. With two rounds, the second battle therefore fought round 1's hulls again and round 2's never fought (G1-LIVE3, G2,
  G2B-LIVE-0985a-20261117).
- `probe-group report` adds `combat_rounds` (the rounds that started a battle and the ones missing, with their hull ranges) and
  prints a WARN for a round that never fought.
- The live harness confirms that each battle started (93.37, 95.12(a)). A restart whose clicks start nothing gets a screenshot
  beside the log and one retry, and two misses end as LIVE_STUCK naming the retry. After a battle, Continue waits for the game to
  define the mission again.
- The live harness saves `<TESTID>.round<N>-no-end.png` beside the log when a probe battle starts and never logs its END,
  and names it in the LIVE_STUCK detail (ROADMAP-3 93.40). A game that exits mid-battle is named as such.
- ROADMAP-3 records the 2026-11-17 live results:
  - Probe 0.3.3 fought both combat rounds of two groups: G1R (Eridani, Musashi, Scrapyard) and SR5 (Bultach).
  - New items: 93.41 (a run under Prepatcher records as UNBOUND because Prepatcher writes its log into its own mod folder),
    93.42 (Fast Rendering and Prepatcher in every live test, set up rig-locally by hand; Prepatcher 0.18.8 does not know
    RC7), 93.43 (JDK 27 for the rig), and 93.44 (Bultach's unexplained `star_gen_data.csv`).
- A live run under StarsectorPrepatcher no longer reads as drifted (ROADMAP-3 93.41). The agent writes
  `logs/prepatcher.log` into its own mod folder while the game runs; that folder now stays out of the mod's staged hash
  (`run_manifest.RUNTIME_OUTPUT_DIRS`). Every other mod hashes exactly as before.
- The shipped-copy audit reads a fixer run's `files` in the escalation ledger (ROADMAP-3 93.44). Bultach's
  `star_gen_data.csv`, added by the `procgen-star-row-missing` fixer, had stayed unexplained. Ledger lines that are not
  objects are skipped instead of raising.
- Item 93.26 (extended): `probe-group record --accept` now carries a content-parity FAIL line when every missing id it lists is
  accepted per `<kind>:<id>` in the mod's `probe_accepted.json` and no list was capped. Roadmap 93.36-93.37 record the report-draft
  library gap and the harness's missed mission-list click.
- Item 93.26: owner acceptances in `probe_accepted.json` now cover content-parity lines (`"subject": "<kind>:<id>"`, one id
  each), and expected content ids skip CSV rows whose first cell starts with `#`, as the game does. Roadmap 93.27-93.35 record the
  2026-11-17 live-test findings; item 94 records the ultracode assessment.
- Library dependencies (ROADMAP-3 item 93): a jar class whose bytecode references nothing of a library no longer counts its unused imports as use, and a Nexerelin custom start registered in `customStarts.json` counts as guarded, so optional integrations are SAFE notes instead of agent packets (93.1); BoxUtil and AshLib are known libraries (93.2); acceptance keys drop machine-specific core paths so they travel between machines (92.39); CLAUDE.md corrected about Test1's RC3 install (92.40).
- Feature genome track approved (ROADMAP-3 item 94, `docs/FEATURE_GENOME_ROADMAP.md`): extract and insert features across mods and builds in phases 94.G1-94.G7, with owner decisions GD-1-GD-5, refinements GR-1-GR-6, pilots P1-P4, an effort estimate, and each sister repository's portion recorded in its own roadmap.
- The feature genome roadmap records the 2026-11-17 suite-architecture review and the owner's decisions D1-D4 (section 14),
  with the order of work packages WP0-WP7: 94.G1 starts after ROADMAP-3 item 96; no GUI or multi-game platform; sister
  conformance tests when their phase starts; BridgeForge stays Salvor's save-diagnosis provider.
- Item 95.10: `retarget --apply` carries a current accepted-findings baseline to the new version (`stamp.carried` records it).
  The owner no longer re-justifies findings a retarget cannot have changed. A baseline already stale before the retarget stays
  stale.
- Items 95.13 and 95.12(i): `target-impact` next steps use `bridgeforge relink` for return-type-only calls and restore an archived mod
  (`restore-from-done`) before fixing it, instead of fixing the Done/ copy in place. `TARGET_IMPACT.md` shortens very long member
  names; the JSON keeps them whole.
- Item 95.15: `close` can mark a `Done/<Mod>` archive SUPERSEDED or NOT_REVIVABLE; done-audit and target-impact then list it by
  status instead of checking it.
- Documentation for the 0.98.5a-RC7 target (ROADMAP-3 96.3). The revival guide gained these sections:
  - intake to archive in order (0a);
  - `src-to-jar` and `relink` (2c);
  - group live runs on the 0.98.5a rig with `probe_accepted.json` and `accept` (6b);
  - archive, refresh, restore, `bump-version` and `close` for `Done/` archives (12c);
  - `target-impact`, `target-bump` and `retarget` for a new game build (12d).

  README, LOCAL_HANDOFF, ROADMAP_STATUS and CLAUDE.md now name RC7 as the target and RC8 as the reference, and record items
  89-96. ROADMAP-3 records the owner's doubt about the S series (2026-11-17) with a proposal to park S4.
- Records name the real game build (ROADMAP-3 96.5 A1). Every record used to say "RC8", also for mods revived against
  0.98.5a-RC7 on an RC7 rig: archive notes, MOD_CHANGELOG lines, credits files, the master log, live-run headings and report
  drafts. They now name the build each mod was revived for, from its `gameVersion` or its last revive's target, and the build
  each rig's core reports.
- Group records no longer credit the owner with runs the harness played.
- Help texts that called RC8 the core (`revive --vanilla-core`, `close --reason`, `relink`, `scan --compile-check`,
  `compile-check`, `content-diff`, `rebuild-from-reference`) now name the target or the given core.
- CI runs once per pull-request commit (ROADMAP-3 96.5 C3). It runs on `pull_request`, and on `push` only to `main`; before,
  both triggers fired for every branch push.
- Finding the non-UTF-8 bytes of a data file takes one pass instead of re-decoding the rest after every bad byte (ROADMAP-3
  96.5 P6). The offsets are unchanged. The suite's slowest test, a large CP-1252 rules.csv, went from 37.6 s to under
  0.75 s.
- `archive` first does what `probe-group record --archive` does (ROADMAP-3 96.6). It records what the files prove
  (`audit-explain --auto`), and a refusal lists what it proved. For a live-validated mod with no licence decision it
  applies the owner's standing local-only decision, and writes it to `release_policy.json` only once the archive is
  written. A waived live result gets no automatic decision.
- The translation proof checks each file. It applies only to CSV and JSON-like files, and only when every difference
  replaces Chinese display text. `audit-explain --auto` also sees a `translate-batch` work folder's records.
- Release-policy decisions are written with LF line endings.
- The owner parked S4 and stopped treating S2 and S3 as gates (2026-11-17). Their remaining work is queued as ordinary
  items in ROADMAP-3 item 97: the copied-save upgrade pilot, the owner's look at one `data-file-not-utf8` recipe case,
  scenario families and maintained qualification (with 93.30 and 95.11), and measured review time only for speed-up
  claims.
- Reorganize fixers into family modules while preserving the existing fixer API, supported findings, and dispatch order. Stored scan fingerprints become stale; refresh with `finding-stats --rescan-stale`.
- Reorganize Atlas modules into a subpackage, preserving commands, payloads and resource locations.
- Move the bytecode family into a subpackage, preserving command behavior, consumer compatibility and packaged resources.
- Reorganize corpus analysis, indexing, inventory and command modules into a subpackage without changing behavior.
- Move the escalation family into a subpackage, preserving command behavior, consumer compatibility and packaged resources.
- Move the live family into a subpackage, preserving command behavior, consumer compatibility and packaged resources.
- Move the probe family into a subpackage, preserving command behavior, consumer compatibility and packaged resources.
- Move research implementation and command modules into `bridgeforge/research/` while preserving CLI behavior and test selection. Stored scan fingerprints become stale; refresh with `finding-stats --rescan-stale`.
- Move the rig family into a subpackage, preserving command behavior, consumer compatibility and packaged resources.
- Move the save family into a subpackage, preserving command behavior, consumer compatibility and packaged resources.
- Move the scan family into a subpackage, preserving command behavior, consumer compatibility and packaged resources.
- Document all 267 current command paths and bounded static references across BridgeForge, sibling repositories and local rig scripts for B4 owner review; command grouping and deprecation remain undecided.
- Split the Windows/Ubuntu CI test matrix into measured fast/slow unittest partitions, preserving every test, the full coverage job and hermeticity checks; retain the current CLI per owner decision.
- Refresh the B-series architecture map, module placement and consumer-shim retirement rules; update CLAUDE paths and record remaining review/merge gates without marking item 83 complete.
- Documentation refresh 2026-10-21: README quick checks and a list of the new commands, revival guide section 12b (archive gate, REMOVALS, gates.json, merge-train, hygiene, atlas research), ROADMAP-3 and ROADMAP_STATUS marks for merged items 79.7 and 80-81, version lines 0.4.0 / probe 0.3.1, remaining Python 3.14 references.
- gates.json: Ironclads launcher matrix (FR Java 25, FR Java 28, Java 28 direct; each with and without the pre-patcher), EPTA 2.1.3+bf.2 and Zorg V18+bf.10 live gates.
- **Merge-friendly workflow (ROADMAP-3 item 80.1):** changes add `changelog.d/<slug>.md` fragments that `release-notes assemble` moves under the unreleased heading (`--check` lists pending ones); generated files (`tests/cli_help_golden.json`, `docs/COMMANDS.md`, `docs/CHECKS.md`) carry `merge=bfregen` with the opt-in driver `tools/merge-regen.py` (take theirs, record) and `tools/regen-generated.py`; `tools/prepush-check.ps1` also runs the fast cross-cutting tests and the tests of touched modules; `merge-train PR...` merges PRs in order via `gh`, rebasing each next branch (CHANGELOG.md keeps both sides, generated files regenerate, other conflicts stop), testing and force-pushing with lease.
- `merge-train` regenerates the generated files after every rebase, not only after a conflict: two PRs that each add a command rebase cleanly yet left the CLI golden listing one side's commands.
- `merge-train` also rebases the first PR when its worktree is given, so a PR pushed before main moved no longer fails to merge with a conflict.
- `merge-train` skips a PR that is already merged (for example merged by hand while the train ran) instead of waiting for a head that never appears.
- Proposal `docs/MULTI_VERSION_COMPAT_DESIGN.md`: a game-build registry and per-build fact states so BridgeForge, Salvor, VoidSmith, Project Go and RevenantLib follow a new Starsector build without hard-coded version strings.
- Fix setuptools discovery to package only bridgeforge and its actual subpackages. Ignored bridgeforge-state environments and similarly named directories must never enter a wheel. Add a real-backend packaging regression and require a complete wheel-content allowlist. Prior local S-series wheel checks missed extra top-level Python copies; corrected artifacts supersede those local wheels.
- Probe 0.3.2: `bounty` stage spawns each MagicLib bounty a mod defines (ids from its magicBounty_data.json) and confirms faction, flagship, presets and fleet points, then despawns it; `entity-state` stage checks owner-approved entity and custom-entity-spec state from the workspace's PROBE_EXPECTATIONS.json (discoverable, sensor profile, market, sprite). Replaces visual checks for Zorg's Zeta planets and EPTA's Proelefsi sprite, and exercises EPTA's narcepolis faction through its real use.
- Python 3.15 is now required (`requires-python >=3.15`); CI and the weekly run use 3.15 only.
- gates.json: R1/R5 use All the Domain Drones as the candidate; G1 uses Vacuum, the only other total conversion in the corpus.
- `revive` no longer applies a standing fixer approval to a MANUAL or UNKNOWN finding; `revive --approve FIXER` still does, and `auto-open` reports such a finding as NOT_APPROVED (owner decision 2026-11-01).
- S1: add a read-only, content-bound local-new-game qualification evaluator and isolated scan/compile worker. Missing evidence stays incomplete; generic PASS receipts, unavailable Janino, unbound providers, legacy logs and post-test mutation cannot qualify. Existing commands and release/archive policies remain unchanged. Synthetic tests only; LIVE TEST NOT PERFORMED.
- S1: add local case prepare/run/finalize library operations with frozen normalized inputs, fresh qualification, existing archive gates, exact ZIP/original checks, preserved partial attempts and recoverable one-time publication. Existing CLI/caller policies remain unchanged. Synthetic tests only; LIVE TEST NOT PERFORMED.
- S1: add opt-in case commands and a resumable operator guide for capture/status, fresh qualification, preparation, live-harness run binding and local finalization. Historical checkpoints do not imply current qualification. Existing commands remain unchanged; real pilot acceptance is pending.
- Add S1 content-bound case/candidate/receipt persistence, resume revalidation and immutable retry/lock safeguards; supplied receipt outcomes remain unverified observations and do not change acceptance policy.
- Fix automated live-run readiness on fresh rigs without saved campaigns: accept the shared actual main-menu playback marker while retaining legacy save-descriptor recognition. Preload-only and unrelated music remain insufficient. Derived from a real isolated S1 pilot; profile qualification and natural-exit gates remain separate.
- Add explicit campaign_checks START/END observations and rc8-local-new-game/v2 for actual new-game scenarios. Preserve historical v1 campaign-load requirements and saved-load/save/reload semantics. The unattended new-game driver and case run adapter share the new expected campaign milestone; exact context and whole-log refusal gates remain.
- Start S1 with a read-only, validated view over manifest and convention/intake workspaces and synthetic boundary tests; record the S1-S4 implementation plan while preserving existing CLI and qualification policies.
- `recipe-trial` (S2.3, `docs/S2_RECIPE_GOVERNANCE.md`): tries each fixer on private copies of a named training/holdout cohort, checks idempotence, new findings and compile where Java changed, and reports a promotion gate. It writes no input, policy or ruling, and approves nothing.
- Probe system expectations follow reachability: a `createStarSystem` in a jar class nothing reaches from the mod plugin, the engine-loaded classes, rule commands, missions or names in data files and loadable scripts is no longer expected in the sector (written as `mod_systems_unreached` instead). Unloadable `src/` copies no longer count when the mod ships jars. Ends the false campaign-layout FAIL for EPTA's retired Alicerce; over 470 corpus mods, 13 change, all dead or stale generators (DME legacy_systems, Junk Pirates York, Shadow Light Uripsin, prv Brand, template systems, stale Tyrador/Neutrino sources).

- S3 real-game control evidence records a passing single-action generation fixture, detected duplicate-action fixture, and refusal to reuse the historical positive after owned rule drift. Primary files/saves preserved; scope remains narrow control evidence, with no save-upgrade or real-mod equivalence claim.

- Case-specific S3 scenario catalogs can now be selected explicitly and remain bound to exact candidate rule files. The live-run library forwards an optional named scenario to R1 preparation; existing catalog and launch defaults stay unchanged.

- S3 candidate scenario observations now require current case/plan identity, a bound nonempty named definition and matching R1 live evidence; empty assertions, stale/altered plans, drift and unsupported save/setup scope refuse. Matching assertions remain separate from feature equivalence and whole-case acceptance.

- S3 initial read-only behavior obligation planning binds D-series hypotheses to current S1 candidate/context identities, retains missing/original-only features and unavailable runtime references, and emits conservative scenario obligations and residual human tests. Static plans grant no qualification, deviation or save-upgrade authority.

- **Probe 0.3.1:** adds the Salvor profile (ROADMAP 78.5); jars rebuilt deterministically (sha256 prefix `1c22736f9e238244`). LIVE TEST NOT PERFORMED.

- **Probe 0.3.0 (ROADMAP item 78):** one release carrying the manifest id echo, save-and-reload fingerprint, live content parity, declarative scenarios, graceful exit marker, exercised report and campaign frame time; jars rebuilt deterministically (sha256 prefix `493158aa15ba9d03`). LIVE TEST NOT PERFORMED.
- **Probe `salvor` profile (ROADMAP-3 item 78.5, one probe):** Salvor's `salvor_rig_probe` load/day/save/reload stages are folded into the probe as a profile. It is selected only by a marker file `data/config/bf_probe_profile.json` (`{"profile":"salvor"}`) in the built mod folder, which Salvor's `rig-build-probe` adds (`bridgeforge/probe_salvor_profile.py`); when selected, every BridgeForge check is skipped and the probe logs Salvor's exact `salvor-rig|INFO|load|days|save|session` lines, reading Salvor's `-Dsalvor.rig.mode/days` JVM properties. The day counting is shared with the save-and-reload fingerprint (`DayCountScript`). No config key and no version change; compiled only, never run live.

- **Offline save fingerprint (ROADMAP-3 item 79.2):** `save-fingerprint SAVE_DIR [--json] [--compare FILE_OR_LOG]` computes the probe's fingerprint sections from a save folder without the game (`bridgeforge/save_fingerprint_offline.py`, streamed and bounded, read-only; 64-bit FNV-1a over UTF-16 code units and float hundredths ported exactly and cross-checked against the Java on fixed strings). Comparable offline: `markets` and `cargo`; `systems`, `rings`, `fleets`, `player`, `mod` and `totals` are listed as not comparable with the reason, never faked. `--compare` takes another offline fingerprint JSON or a probe log and prints per section equal / differ / not-comparable (exit 1 on a difference). Public `offline_fingerprint` and `compare_fingerprints` for Salvor.

- Probe save-and-reload fingerprint (R6 evidence emitter, opt-in `save_reload: {after_days, slot_note}` in the probe config; `probe-group install --save-reload-after-days N`): at day N the probe logs `fingerprint|phase=before` section digests (markets, systems, rings, fleets per faction, player fleet with module hull fractions, cargo mC/mF/mP, the target mod's own markets/systems/fleets, totals; 64-bit FNV-1a), calls `cmdSave()` (RC8-30) and stores the fingerprint in `bf_probe_fingerprint`; the next load of that save logs `phase=after` and `fingerprint|compare|equal=...;diff=<sections>`. New `bridgeforge/save_fingerprint.py` parses it without trusting the probe's own `equal`; `run-manifest` evaluation gains `milestones.reload_after_save` (true only when the compare line was observed) and a `fingerprint` block; `probe-group live --save-reload` runs the second launch (Continue, RC8-29) in `bridgeforge/save_reload_run.py`; `save-upgrade evaluate --fingerprint-record` counts an observed, equal, manifest-bound record as serialization evidence for `reload_saved` (a differing one FAILs; unbound ones change nothing). Not live-run yet.

- **Campaign frame time under load (ROADMAP item 77.17b, Templar Crusade plan section 4 point 4):** a new probe script logs one `campaign-perf|INFO|day=N|frames,mean_ms,p95_ms,max_ms,gaps,fleets_here,fleets_busiest,busiest` line per in-game day (wall-clock gap between campaign `advance` calls; pauses over 2 s are counted as `gaps`). `probe-group record` folds them into the run record as `campaign_perf` (`bridgeforge/campaign_perf.py`); an optional `campaign_perf_p95_ms` in the probe config (default 0, off) makes a slower day log WARN and list in `slow_days`. Information only, never a verdict. Needs a live run.
- **Live content parity (ROADMAP item 77.17):** the probe's new `content-parity` stage looks up, per mod, every id its own working copy defines (`rules.csv` rows through `getMergedSpreadsheetData`; hulls, weapons, wings, hull mods, industries, market conditions through the per-id spec getters; submarkets, star systems and planet types from the spec lists) and logs `content-parity|INFO|mod=ID|rules=12/12,hulls=3/4,...,src_hulls=N` plus a FAIL line per kind that lists the missing ids (`src_*` counts specs whose `getSourceMod()` is the mod, so excess is shown as information). `probe-config` and `probe-group` write the expectations (`content_parity`, new `live_content_parity.py`) before launch and `group_report` fails the member on any shortfall, so a run with a whole `rules.csv` missing (FIX-001) can no longer read PASS. Needs a live run to confirm the game-side lookups.
- **Probe scenarios (`working/reports/PROBE_SCENARIO.json`, schema 1; `docs/PROBE_SCENARIOS.md`):** a per-mod declarative file with `settings` (edits staged into the rig copy only, never `working/`), a closed set of `steps` the probe runs through the public API (`advance_days`, `damage_player_module`, `destroy_player_module`, `log_player_modules`; new `ScenarioRunner`, logging `BF-PROBE|<ver>|scenario|...`), log `expect`ations (`within_days`/`within_seconds`, `count_min`, `after`) and `pass_requires`. `probe-group install` and `probe-config` stage it; `probe-group record` evaluates each expectation (PASS/FAIL/NOT_OBSERVED with the matching line) into a `scenario` block of the run record, and a failed required expectation fails the member. Loader in `bridgeforge/probe_scenario.py` refuses unknown keys and steps. Example scenarios for Templar Crusade, SEEKER SK-6c and All the Domain Drones are test fixtures; not yet run live (probe version not bumped; the rebuilt jar is not committed).

- **What was exercised (ROADMAP item 75 R1):** the probe tallies per mod id how many items each stage touched (hulls built, variants and wings resolved, planets, rings, markets, submarkets, missions, fleets, classes, hull mods, combat ships) and logs one `BF-PROBE|<ver>|exercised|mod=<id>|stage=count,...` line per mod. `probe-group record` parses them into the run record (`exercised`) and warns `HOLLOW` for a member whose counts are all zero (a warning, not a failure). Systems, planets and rings of a group are counted for `(group)`, not per member. New `bridgeforge/exercised.py`, `ProbeExercised.java`, `tests/test_exercised.py`. Needs a live run.
- **Clean exit when the probe is done (ROADMAP item 75 R1, exit evidence):** when the campaign checks and the last combat round have ended the probe writes the `bf_probe_done` common file (manifest id, stages) and logs `BF-PROBE|<ver>|done|manifest_id=<id>|stages=campaign,combat`. `probe-group live` now waits for that marker (only one naming this run's manifest counts), posts WM_CLOSE to the game window and records `<TESTID>.exit.json` as NATURAL with the return code, or KILLED when the marker never came, the window was not found or the game stayed up (then it is stopped as before). `--natural-exit` still means wait for the operator; `--no-graceful-close` restores the plain stop. New `bridgeforge/graceful_exit.py`, `tests/test_graceful_exit.py`. Needs a live run (whether RC8 closes on WM_CLOSE without a prompt is unproven).
- **Probe echoes the run's manifest id (ROADMAP item 75 R1):** the pre-launch manifest also writes `saves/common/bf_probe_run.data`; the probe logs `BF-PROBE|<ver>|run|manifest_id=<id>` right after the rig gate and `evaluate_run` reports `MANIFEST_MISMATCH` (another run's log) or `MANIFEST_NOT_ECHOED` (no id found) as problems, with `manifest_echo` in the evidence. A log without the line (older probe) is `LEGACY`, not a failure. New `bridgeforge/manifest_echo.py`, `tests/test_manifest_echo.py`. Needs a live run.
- **Archive content parity (ROADMAP item 77.18):** `done-audit --content-parity [--write DIR]` compares each shipped zip in `Done/` (read in place, bounded like `archive-preflight`) with its `original/` mod root (picked by mod id) and classes every missing `data/` file as MISSING, SHADOW_REMOVAL, RENAMED, JUNK or SOURCE_OMITTED; verdicts LOSS_SUSPECTED, REVIEW, UNDETERMINED, CLEAN, written to `CONTENT_PARITY.md/.json` (to DIR with `--write`, else `Done/`), with progress lines and a resumable checkpoint. `archive-preflight` and `archive` now refuse junk members (copy-of files, `.old`, `~`, `desktop.ini`); `archive-preflight --original DIR` and `archive` warn about missing `data/` files that `REMOVALS.json` does not explain.
- **Reference-rig lookup is injectable (ROADMAP item 77.26):** the `vanilla-path-shadowing` fixer takes an optional `repo_root` option for locating `bridgeforge-state/reference-rigs/`, so tests no longer read the owner's local rig manifests. The shadow-triage test now passes a temporary root and proves a fake manifest there cannot change the result.

- **Post-write verification for backing-up writers (ROADMAP item 77.24):** `safeio.verify_written` and `verify_removed` re-read a file after it is written or removed and raise `WriteVerificationError` on a short, missing or leftover file. `apply_fix`, the interface port copy-back, `patch-jar-class`, translation writes (`translate-apply`), `revise finalize`'s archive copy and archive staging all check their writes now; the backups are kept when a check fails.

- **File-level drops and hand removals leave a record (ROADMAP items 77.19 extension and 77.27):** `REMOVALS.json` gains a `files` category (item = path below `working/`, or a glob); `dropped-features` now reports files under `data/` the older tree had and `working/` lacks, except paths that exist in the vanilla core (`--vanilla-core`, else the registered reference rig; without a core the row is marked unfiltered) and `.java` sources whose class ships in a jar. `remove WORKSPACE PATH... --reason TEXT [--source ...] [--force-dangling]` moves files to `scratch/removed/<date>/`, writes the `files` entries and refuses while other files still reference the id or path. New MANUAL scanner finding `removed-without-record` for any `scratch/removed/` file with no entry.
- **Accept named findings into a baseline (ROADMAP item 77.14):** `baseline-accept-finding WORKSPACE SELECTOR... --reason TEXT` accepts the findings a `FINDING_ID[:FILE_PART[:EVIDENCE_PART]]` selector names (not escalation packets only) into the workspace baseline, keeping its stamp; the reason and keys go to `reports/ESCALATION_REVIEW.md`. A selector that matches nothing or a reason under 20 characters is refused; re-running adds nothing.
- **Dropped-feature sweep as a command (ROADMAP items 77.16 and 77.19):** `dropped-features WORKSPACE` and `--queue DIR [--write DIR] [--json]` list what the older tree had that `working/` lacks. The old tree is PORT_SOURCE.json's `old_tree`, else the `original/` mod root whose `mod_info.json` id matches (so a multi-mod pack is never compared whole), else the only mod in `original/`, else UNDETERMINED. `working/reports/REMOVALS.json` (`removals.py`: validated, reason required) records deliberate removals; covered drops count as explained. Verdicts: DROPS_UNEXPLAINED, UNDETERMINED, EXPLAINED, CLEAN. Read-only; no new scanner finding.

- Public `save_doctor.installed_mods` provider function for Salvor (`_installed` remains as an alias).

- **Natural-exit observation for live runs (offline; live pending):** `probe-group live --natural-exit [--exit-wait]` waits for
  the operator to quit the game and records its return code, or KILLED with no code; `probe-group record --observe-exit`
  writes `process_exit_code` and `process_exit_observed` into the run record. Default behaviour and record shape unchanged.

- **Lock-test reliability (ROADMAP item 77.3):** isolate native process queries with a 30-second deadline, query fixture
  PIDs only, and bound fixture-child cleanup. Production lock diagnostics and package version remain unchanged.

- **Less hand work and trust gates (ROADMAP items 73 and 75, offline; live runs pending):** scan registry with content
  fingerprints (`scan-registry.json`, CURRENT/STALE/UNKNOWN/INCOMPLETE); run manifests binding acceptance to the staged rig
  inputs (`run-manifest`, `accept --rig`); `revise prepare|finalize` with a journal; `rig-up`; `probe-group regress
  --changed-since` and `record --accept`; `auto-open`; `finding-stats --promotion`; `value-proposals`; `escalation sheet`
  with semantic-predicate standing rulings; report-only auto-accept eligibility (`--auto-accept` refuses until R1/R2/R4 are
  proven); `descriptions draft`; translation-memory reuse; `shadow-triage`; `substitution-proposals`; `save-upgrade plan|evaluate`;
  `snapshot-restore-check`; new fixers (generation and orbit guards, preset field merge, evidenced weapon rows,
  content-reference substitute) that refuse anything they cannot prove; new checks `market-on-hyperspace-entity`,
  `mission-map-reference-missing`, `mission-variant-not-defined`, `port-dropped-feature`, `obfuscated-internal-api-resolved`,
  compiled saved-object references and provider renames for hull mods, commodities and conditions; generic New Game
  fallback and the `bf_raid` test mod. DOC-001 fixed: `archive --refresh` keeps the old archive.

- **Documentation and proposed long-term strategy (ROADMAP item 75):** reconcile the README, architecture and operator
  guides with implemented behavior; add a documentation index and S1-S4 planning documents. S1 starts with a
  reproducible revival case and shared qualification contracts. DOC-001's archive preservation fix is implemented
  offline; its first real archive refresh remains pending. Source version was 0.3.0 at that audit (now 0.4.0, see above); the latest
  published tool release remains the separate v0.2.0 pre-release. No new runtime release is implied.

- **`java-matrix mass --bundle` and the `miko` launchers (ROADMAP item 62 addendum):** unrelated mods boot together while screening and split only on a failure; `miko`/`miko-noprep` copy the owner's `Miko_Simple.txt` (with and without Prepatcher); fixed 4 GB heap per instance. Migration plan in `docs/MIGRATION_PLAN.md` (item 64).
- **`java-matrix mass` (ROADMAP item 62):** tests each archived mod with its dependencies through the Java/launcher variants, screening first, and reports environment-sensitive mods. Launchers now drop flags the JDK refuses (JDK 28 rejects `-noverify`); AoTD / Toolbox compatibility plan in `docs/AOTD_COMPAT_PLAN.md` (item 63).
- **`java-matrix` (ROADMAP item 61):** boot one mod set through every Java version and launcher (direct or Fast Rendering) in a rig, with a pass rate per variant; set up, not yet run live.
- **`jar-interface-method-missing` and `port-interfaces`:** jar classes missing a method RC8's interfaces require
  (an AbstractMethodError as shipped) are found from the class files and ported where the change is mechanical; 85
  classes in 9 mods on the first run. Relink also handles Lombok sources, Kotlin classes, same-name overloads and
  renamed methods.
- **Scratch scripts as commands (ROADMAP P15 item 33):** `relink` (queue-wide, resumable; Object-owner noise and
  decompile re-declarations handled; revive runs it when approved), `patch-jar-sources`, `bump-version`,
  `restore-from-done` and `revive-review`.
- **Less hand work in escalation (ROADMAP P15 item 32):** `escalation review` sheets with flags, `--watch-dir`, one
  agent packet per file, a per-workspace run lock, `jar-packets`, `ready-list`, a campaign lookup guard fixer,
  faction known lists from 0.6-era `fleetCompositions`, and a quieter `hullmod-instance-state` (fields never written
  are dropped; arrays, objects and non-private fields stay).
- **`jar-linkage-unresolved`:** a new check resolves every call a declared jar makes into a game class against RC8's
  core jars. It found Too Much Information's `beginTable(...)V` (RC8 returns `UIPanelAPI`) and the same break for
  `addImageWithText` in four live-validated mods; recompiling the class fixes it. `jar-packets` decompiles a jar with
  no source (Vineflower) and treats a return-type relink as faithful.
- **Unattended defaults for two approved fixers:** the design-type column is added blank; a missing procgen row copies
  the nearest vanilla row by name with frequency 0.
- **`patch-jar-class`:** recompile a few edited classes against RC8 and swap them into a jar, compared with javap
  first. **RC8-20:** `getEntityById` falls back to a case-insensitive scan.

- **Escalation harness, from the 2026-09-29 pilots:**
  - The agent writes its note inside the sandbox (`BF_NOTE.md`), since Claude Code agents are confined to their
    working directory. A literal `$BF_NOTE` file, or a stray `NOTE.md` the mod does not ship, is also taken as the
    note.
  - The prompt is also written inside the sandbox (`BF_PROMPT.md`), and a `claude -p` agent gets a short argument
    naming it, because stdin raced ("no stdin data received in 3s").
  - Every agent fix is reviewed before it is applied. One that passed the verifier still changed behaviour (Vesperon
    Combine's reload-safe random sequence), and it was not applied.
- **Descriptions:** 465 drafted descriptions applied across 61 mods, credited, with author-only copies. Rows are
  keyed by id and type. A mod with no `descriptions.csv` gets one with RC8's header. `description-missing` skips rows
  the game never shows.
- **Archive:** the author-only descriptions copy is rebuilt from the current working copy.
- **New fixers** for variant fit (wings over bays, mismatched and missing slots), as standing approvals.
- **Broken Star r2:** a guard for markets in hyperspace, a New Game crash in the owner's full mod list.

- **Workflow (ROADMAP item 31, all 13 parts):** `probe-group record TESTID --archive` marks a run's passing mods
  LIVE_VALIDATED and archives them; `plan --solo/--exclude` and auto-solo for large campaign mods; `revive-queue`
  (checkpointed) and `check-impact`; `descriptions sheet|apply` with credits and an author-only descriptions copy;
  escalation rulings recorded in `ESCALATION_RULINGS.jsonl`; `supersession` reads the Downloads archive through the
  corpus index; one status reader (`report_status.py`); `docs/RC8_BEHAVIOUR.md` records proven runtime behaviour.
- **Probe 0.2.9-0.2.11:** fleets for vanilla factions a mod patches; no false FAILs for fleetless factions or a
  Nexerelin random sector (detected without reflection, which the script sandbox forbids); the report file is capped
  at 256 KB, since a common file over 1 MB is a Fatal (EXI08-VANILLA).
- **Dependency fixes:** `undeclared-library-dependency` never declares a guarded (optional) library; a
  `loadClass`/`forName` probe or a Nexerelin custom start (`customStarts.json`) counts as optional. 70 wrongly added
  entries were reverted across 104 local mods. Class and content references resolve against declared dependencies,
  in `revive` and now in the report draft too.
- **False positives fixed:** a commented CSV header row (`description-missing`), constructor-only hull mod fields,
  commented placeholder throws, `sounds.json` music entries; `settings.json` graphics paths are now checked.

## 0.3.0 (2026-09-27)

194 commits since 0.2.0. Highlights of the last live session, then the full list:

- **Live-testing loop:** `probe-group plan|install|report` probes several finished mods in one session; probe 0.2.8
  adds campaign-layout, faction fleet generation (`faction-fleet-gen`) and a vanilla filler so every combat mission
  has a fight. Groups 1-7 plus solo runs validated 60+ mods; `archive` packages each into `Done/`.
- **Revival at queue scale:** `revive` batch runs, standing approvals in AUTOMATION_POLICY.json (now including
  `undeclared-library-dependency`), `escalation queue` (what the escalated mods wait on), `supersession` (queued
  mods with a newer release by their author), `finding-stats` deltas.
- **New checks and fixers:** `optional-library-integration`, `settings-json-override-accepted` with a per-mod
  baseline (owner's 25-value rule), `fleet-type-name-missing` for vanilla factions, `procgen-mod-body-leak`,
  `loose-script-janino-compile-error` (RC8's own Janino), `variant-op-over-budget` trimming (only what RC8's costs
  pushed over; `fix --reference-core`), S-mods no longer counted against OP.
- **Rig and copy tooling:** the shipped copy is every root file and top-level folder (two Fatal crashes came from
  allowlists); `copy-drift --sync/--prune` (first copy too); probe groups enable dependencies of dependencies;
  `log-triage --last-sessions` for relaunches; named encodings persist (`NAMED_ENCODINGS.json`).
- **Progress and resume rule** for every command that walks a whole queue (`progress.py`).

- `vendor-copy` (and `--plan`) may copy from a local-only mod into a target that is itself local-only, such as RevenantLib, and says the target must stay local-only; into a releasable mod it is still refused (ROADMAP P15 item 11).
- Hygiene (ROADMAP P15 item 10): duplicate roadmap entries from the local/cloud merge are merged and this session's P14 items 29-36 renumbered 47-54; `docs/LOCAL_HANDOFF.md` rewritten for the kept commands; `revive` no longer makes each fixer rescan the whole mod.
- **Decisions come with their options (ROADMAP P15 items 7-9).** `vendor-copy --plan FILE --to DIR` copies everything a `vendor-plan` lists (any kind, not just hull mods), re-checked against the provider, with SHA-256s for PROVENANCE.md. `revive --draft-report` drafts REVIVAL_REPORT.md/REVIVAL_PLAN.md when a run leaves nothing to do. Missing-content packets now show the substitute strategy, a vendor plan and a strip plan side by side, with the commands to act on each. `revival-report-draft` honours the mod's accepted-findings baseline.
- **One command per job (ROADMAP P15 items 5-6).** The local/GitHub merge left two versions of seven commands; the `-local` variants, `archive-index`/`archive-search` and `provider-index-update` are removed in favour of `strip-plan`, `diff-data`, `verify-shadow`, `dependency-graph`, `rebuild-from-reference`, `corpus-index` and `provider-index build`. `vendor-plan` and `vendor-copy` both stay. An existing folder-format provider cache still loads. `revive` now runs the `rules-firebest-populate-options`, `personality-id-unknown` and `shiproles-wing-id` fixers (with approval, as before), and `revive`/`finding-stats` skip findings a mod's baseline accepts.
- **`corpus-recheck` now honours a mod's own accepted-findings baseline (ROADMAP P14 item 46).** The mechanism existed on both ends already — `scan --write-baseline` writes the file, `scan --baseline` reads it — but the corpus recheck ignored it, so deliberately accepting a reviewed finding did nothing: the mod kept reporting as a `REGRESSION` on every sweep forever. `_recheck_one` now picks up `working/reports/baseline*.json`, reporting `baselined_findings` and the baseline path so the suppression is visible rather than silent; a corrupt or unreadable baseline is ignored and its findings still count, because a broken file must never hide a real regression. Found while acting on an instruction to baseline Xenoargh-FX-Example's intentional preset overrides — writing the baseline *looked* like it worked while the recheck would have gone on flagging the mod. Verified on the real mod: 19 findings baselined, MANUAL 3 → 0.
- **Better-Deserving-Smods first revival pass, and a 0.95.1a reference rig registered (ROADMAP P14 item 45).** Findings 12 → 4; `compile-check` PASS (0 errors, 50 loose scripts — its 2023 code compiles clean on RC8 with no API drift). **Fixed 7 Janino launch blockers (10 instances):** BDS ships no jar and no core jar supplies any `data/hullmods` class, so all 50 loose scripts are Janino-compiled at startup; 10 typed for-eaches over generic collections rewritten as raw `Iterator` with explicit casts (every one over a real collection — an array for-each is fine under Janino and has no `.iterator()`, so rewriting one would break it). Second mod in two days where `loose-script-janino-risk` caught a live, unshadowed blocker. **Registered 0.95.1a as a reference rig** — the highest-value one in the set, since **255 corpus mods declare a 0.95.x base** against 40 already on 0.98a. With it, BDS's core defect is now measured exactly instead of inferred: it **silently reverts 260 lines** of vanilla's own post-0.95.1a hullmod changes while deliberately removing only 10. A first pass using the 0.9a rig as a proxy reported 255/1 and was described as an upper bound; it was actually an **under-count**, because it silently skipped files with no 0.9a counterpart — a concrete argument for era-matched references over near-miss proxies.
- **Maelstrom Interstellar Imperium Unofficial Expansion closed out (ROADMAP P14 item 44): ESCALATIONS E8 resolved, `READY_WITH_REVIEW_ITEMS`.** Its long-standing "compile FAIL, 42 errors" was a classpath artifact — base Interstellar Imperium is installed only in the real game install, outside both default provider roots; with `--providers` pointed there it is PASS, 0 errors. Verified the one genuinely open risk from E8 addendum 2: the expansion's 8 `rules.csv` override row ids were enumerated against base II 2.5.2, but 2.6.9 is installed, and a drifted id fails **silently** — all 8 still match, every base row referencing `II_TitanStrike` covered. **Also found and fixed a real latent launch blocker:** pre-existing `imperiumVectorThruster.java` used a typed for-each over a generic collection, which Janino 2.7.8 cannot compile (Fatal before the main menu); confirmed genuinely exposed (base II's jar does not supply that class, unlike the two Titan scripts) and rewritten as a raw `Iterator` with an explicit cast — the first live, unshadowed instance `loose-script-janino-risk` has caught in this corpus.
- **`replace`-array hygiene, identical-copy detection, and cross-mod row-id collisions (ROADMAP P14 item 43).** Four new checks, all mechanical: **`replace-entry-ignored`** (a `replace` entry ending in `settings.json` — RC8's `ModManager` silently drops exactly those, so the declaration never takes effect and the author is never told); **`replace-entry-stale`** (naming a file the mod does not ship; Rebal has 5); **`settings-json-override-breadth`** (how many vanilla settings keys a mod overrides — since settings.json can only ever merge, each one silently wins over the current game's value; Rebal's 29-of-616 is a deliberate tuning set, a few hundred would be a stale wholesale copy); and **`vanilla-file-identical-copy`** (a file byte-identical to vanilla's at the same path, which overrides vanilla with vanilla and changes nothing — **613 across 13 mods** corpus-wide; collected inside the existing shadow walk rather than a second pass, after item 42's O(n²) lesson). Plus cross-mod **`merge_table_row_collisions`**: two mods shipping the same `hull_mods.csv` row id is last-loaded-wins too, and is exactly what a file-path collision becomes once both mods repoint off vanilla's path — without it, acting on item 42's advice would have hidden the conflict from our own tooling. **Also fixed a real defect in item 42's `vanilla-script-shadow-repointable`:** it did not skip byte-identical files, so it advised repointing 14 no-op copies when the right advice is to drop them.
- **Two new checks for the vanilla-script-shadow pattern, from a design pass on Xenoargh-Rebal and Maelstrom II Unofficial Expansion (ROADMAP P14 item 42).** **`vanilla-script-shadow-repointable`** (scanner, REVIEW): a mod replacing a vanilla *script* at vanilla's own path usually need not - the class is resolved by a CSV row's `script` column (or a `.system` `statsScript` key) and those CSVs merge by row id, so renaming the class and repointing the mod's own row gives identical behaviour with no shadow, and survives the next vanilla update instead of silently reverting it (49 repointable instances across 3 mods; all 50 of Rebal's). **`vanilla_script_shadow_collisions`** (`cross-mod-analyze --vanilla-core`): two mods shadowing the *same* vanilla script is a conflict, not duplication - load order picks a winner silently. Rebal and Better-Deserving-Smods collide on 22 hullmod scripts; the check reports whether the collision can be folded into a shared library (`REPOINT_TO_SHARED_LIBRARY`) or needs a CSV row first. Also established by bytecode: **`"replace"` in mod_info.json is live in RC8** (`ModManager` -> `ModSpec.getFullOverrides()`), and it **silently skips any entry ending in `settings.json`**, so that file can never be fully replaced by a mod. Maelstrom's long-standing "42 compile errors" turned out to be a classpath artifact - base Interstellar Imperium is installed only in the real Starsector install, and pointing `--providers` at it gives PASS with 0 errors.
- **Thule-Legacy triage: 37 MANUAL findings -> 0, `compile-check` FAIL (65 errors) -> PASS (ROADMAP P14 item 41).** LazyLib declared as a real hard dependency (the mod's own code throws if it's missing); Nexerelin deliberately left undeclared as a real soft one (guarded by `isModEnabled`, matching real corpus precedent for keeping optional integrations undeclared) - verified its code still compiles clean via a one-off classpath check. RC8's six new `ShipSystemStatsScript` `*Override` methods and `OnHitEffectPlugin.onHit`'s new parameter fixed via the existing fixer (`--allow-shadowed-edit`, since this mod's whole loose-script tree is jar-shadowed); hand-fixed `FakeEntity`'s 8 missing `CombatEntityAPI` methods and two changed/removed `AddMarketplace.java` calls. **New scanner check `removed-market-condition-id`**, a genuine corpus-wide gap: RC8's colony overhaul turned four 0.8-era `Conditions` ids (`MILITARY_BASE`/`ORBITAL_STATION`/`TRADE_CENTER`/`HEADQUARTERS`) into buildable `Industries` instead - a different API, not a rename; real precedent for the mapping already existed in Exigency's own code, also found live in 3 Tore-Up-Plenty files (noted for later). Rebuilt the shipped jar surgically (9 already-shipped classes recompiled and byte-replaced, not a whole-tree `rebuild-jar --install`, after that full rebuild's own comparison flagged 4 separate judgment calls about newly-added classes that deserved a deliberate decision rather than a side effect). **Fixed a real tooling gap along the way: `compile_loose_scripts` now separates a jar-shadowed loose script's compile errors (which can never block the game) from the blocking status**, found because this mod's correctly-unedited, jar-shadowed `TLPlugin.java` was causing a `compile-check` FAIL it could never actually cause in game.
- **Corpus-wide check on `mod-info-jar-missing` prevalence found only two instances total (ROADMAP P14 item 40).** Same prevalence-check discipline item 37 established: only Firestorm-Federation (fixed by hand in item 39) and Covert-Cargoliners carry it, so no generic fixer is warranted. Covert-Cargoliners' `"jars":["jars/example.jar"]` is unedited mod_info.json template boilerplate — no jar or `.java` source exists anywhere in the mod — fixed by removing the key. Also this mod's first full revival pass: drafted `REVIVAL_REPORT.md` via `revival-report-draft --apply` off the post-fix scan (0 MANUAL, 6 REVIEW, compile PASS), `READY_FOR_LIVE_TEST`.
- **New fixer for `shiproles-wing-id`, plus a new `HullModEffect.isSModEffectAPenalty` contract entry (ROADMAP P14 item 39).** 0.98a's `shipRoles` only resolves variant ids; a fighter-wing id there is fatal at load. The fixer renames each flagged key to that wing's own `wing_data.csv` `variant` column value, sharing its surgical rename/merge machinery with `faction-trait-weight-legacy-personality-id`'s own fixer. Applied to Scion-Collective and Firestorm-Federation (both now 0 MANUAL). Also: RC8's `HullModEffect` interface gained `isSModEffectAPenalty()` (in addition to the already-tracked `showInRefitScreenModPickerFor`) since whatever version several old mods were written against; new contract entry + fixer default (`false`, javap-verified against vanilla's `BaseHullMod`). Firestorm-Federation itself was fixed at the root instead - its own `BaseHullMod.java` now extends RC8's real `BaseHullMod` rather than implementing `HullModEffect` directly, inheriting every current and future default. Also fixed on Firestorm-Federation: a stale `mod-info-jar-missing` entry (the mod never shipped a jar) and a genuinely-dead, 0-byte `invalid-csv` file (moved to `scratch/`).
- **Fixed: `external-mod-api-import` no longer fires MANUAL for a dependency `mod_info.json` already declares (ROADMAP P14 item 38).** A declared dependency is hard-required - Starsector refuses to enable the mod without it - so direct API use needs no compatibility shim. New id `external-mod-api-import-declared` (SAFE) for this case (kept separate from the MANUAL id so `cross_mod.py`/`integration_scenarios.py`/`library_api.py` still see every direct external-API use via `dependency_compatibility`). Found on Arkgneisis (MagicLib, declared, its only remaining MANUAL finding); also reclassified a real instance each on Vayra-Merged and Void-Tec while correctly leaving their separate, genuinely-undeclared findings (Console Commands, Industrial Evolution) MANUAL.
- **New fixer for `faction-trait-weight-legacy-personality-id`, applied to 8 real corpus mods (ROADMAP P14 item 37).** A corpus-wide check for the same pattern found the identical `cowardly`/`suicidal`/`fearless`-weight-1 shape (byte-for-byte) in 10 `.faction` files across 8 more mods beyond Zorg18 - a shared template lineage, not a one-off. `fix --finding faction-trait-weight-legacy-personality-id --apply` renames `cowardly`->`timid` and merges `suicidal`+`fearless`'s weights into one `reckless` entry, as a surgical text edit (comments/formatting/key order survive). Applied for real to Antediluvians, Batavia, Cobalt-Arms, Firestorm-Federation, Gekelonians, Independant-Mining-Faction, Qualljom and Renis-Imperium.
- **New scanner check `faction-trait-weight-legacy-personality-id` (ROADMAP P14 item 36).** A `.faction`'s `traits.<role>` block weights personality ids for random officer generation; a 0.6-era id there (`cowardly`/`suicidal`/`fearless`) is the same crash class as `personality-id-unknown` (an officer drawn with it gets a null personality, Fatal dialog on deploy) reached through faction generation instead of a hard-coded `setPersonality()` call. Found reading Zorg18's own report by hand (it had flagged and deferred this exact bug); verified `"traits"` is read by RC8 (`Faction`/`SpecStore` reference the string, javap-confirmed) before treating it as live, not dead, content. Fixed Zorg's own file - `cowardly`→`timid`, and `suicidal`+`fearless` (both map to `reckless`) merged to weight 2 rather than left as a colliding duplicate key. Zorg18 and Leon-Heavy-Industries are both now declared (`READY_WITH_REVIEW_ITEMS` and `READY_FOR_LIVE_TEST` respectively).
- **New command `revival-report-draft`: drafts REVIVAL_REPORT.md/REVIVAL_PLAN.md from real scan+compile evidence for a genuinely clean mod (ROADMAP P14 item 35).** Refuses outright on any MANUAL finding or compile FAIL - never fabricates a PASS - and always records SAVE COMPATIBILITY CHECK/LIVE STARSECTOR TEST as not performed (they're never mechanically checkable), drafting `READY_FOR_LIVE_TEST`. `--apply` writes the pair, refusing to overwrite an existing report without `--force`. Found and fixed a real bug applying it to the corpus: **new scanner check `working-copy-tool-debris`** (MANUAL) catches a mod root that holds a `scratch/` folder - real case, Leon-Heavy-Industries' `working/` copy carried debris from an earlier refused `scan --output` command that a release build would have shipped. Leon-Heavy-Industries and Zorg18 were both re-triaged: Leon is now clean and declared `READY_FOR_LIVE_TEST` (its real hand-authored report gained the formal status line it was missing); Zorg18 was left alone pending two genuine owner decisions already on record in its own report.
- **New fixers `rules-firebest-populate-options`/`personality-id-unknown`: two of the 38 MANUAL findings that had no mechanical fixer at all (ROADMAP P14 item 34).** Found auditing fixer coverage after confirming both BridgeForge and RevenantLib are otherwise clean (RevenantLib `compile-check` PASS, `rebuild-jar` 0 drift, `scan_mod` only 4 low-severity findings). `fix --finding rules-firebest-populate-options` swaps `FireBest PopulateOptions` for `FireAll PopulateOptions` in rules.csv (VAC-DIALOG-01: vanilla's own rules.csv uses `FireAll` 462 times and `FireBest` never). `fix --finding personality-id-unknown` rewrites `setPersonality("cowardly"/"suicidal"/"fearless")` to RC8's own `timid`/`reckless`/`reckless` in loose scripts, refusing a match found only in a jar's bundled source (SK13-1d). The other 34 MANUAL ids stay MANUAL by design (a missing mod_info.json, an unresolved content reference with no known successor, and similar cases genuinely need a human decision, not a guess).
- **`content-reference-unresolved` now says "removed-vanilla-content, not just missing" for a known, catalogued vanilla-content removal, not just "defined nowhere" (ROADMAP P14 item 8).** `dependency_successors.json` already had two real, verified entries' worth of shape but was only consulted by `dependency-substitutes`; a plain `scan` never read it. Added real `thruster_fighter_sm`/`shields_formshield` entries (independently re-confirmed absent from the real RC8 install and present/resolvable in RevenantLib's own files) and wired the scanner's own finding to consult the same catalogue.
- **New commands `strip-plan`/`vendor-copy`: the exact edit list and a real vendoring path for a STRIP_FROM_MOD recommendation (ROADMAP P14 item 4).** `strip-plan` finds every `.variant`/`.ship`/`.skin`/`.faction` file+field that references a genuinely-uncovered id, and for weapons proposes real vanilla substitutes "of the same slot type and size" (reusing the scanner's own slot-fit logic, never invented); `--write-expected` turns each entry into a real `expect` PROPOSED entry. `vendor-copy hullmod <id> <from> <to>` copies a hullmod's CSV row, its declared script, and any same-mod script it directly depends on, refusing a local-only source (the same licence gate item 7 uses) or a conflict; dry-run by default, `--apply` to write. Verified against real data throughout: Zorg18's jar-only `zorg_zetaoverride` (correctly not vendored), Batavia's loose `pb_batavianradar` (full copy verified on disk), and Rebal's real `shields_formshield` (correctly refused — Rebal is genuinely local-only, the item's own worked example).
- **Fixed: `dependency-substitutes` could silently understate what a mod needs, for a mod with more than 25 unresolved content ids or 20 unresolved imports (ROADMAP P14 item 33, found building item 4).** `substitutes.required_from_scan` read only the finding's own evidence line, capped for human readability; it now prefers the full, untruncated lists both checks already store in `migration_context` for exactly this reason.
- **New check: a loose script shadowed by a *declared dependency's* jar, not just the mod's own (ROADMAP P14 item 12).** Extends `loose-script-shadowed-by-jar`'s existing detection (all mod jars share one classloader) across mods: `loose-script-shadowed-by-dependency-jar` (MANUAL) fires when a script's class name is already compiled into a declared dependency's jar, naming the dependency; the false `loose-script-janino-risk` is suppressed the same way the same-mod case already was. Extended `fix`'s shadowed-edit refusal (item 14) to the same case, with a new `fix --providers` flag. **Caught and fixed a real regression before committing:** the first version silently defaulted to scanning this repo's own real ~325-mod `In operation` folder on every scan with declared dependencies (no `provider_roots` given), turning the ~78s test suite into ~518s; fixed by requiring an explicit opt-in, matching `compile-check`'s own convention. Verified against the real, reconstructed Maelstrom Interstellar Imperium Unofficial Expansion bug state this item was written from.
- **`corpus-recheck`/`dependency-graph` gained `--include-intake` (ROADMAP P14 item 8, the Ironclads queue triage pass).** Both commands widen from "mods with a REVIVAL_REPORT.md" to "every mod with a `working/` copy," covering the 265-mod Ironclads intake queue with the exact same scan/compile-check/dependency-graph machinery already built for the revived corpus — no new discovery logic needed, since the intake queue shares the identical `working/` layout.
- **Licence-aware revival: `dependency-substitutes` now flags a REVIVE_DEPENDENCY recommendation as local-only when its licence doesn't allow redistribution (ROADMAP P14 item 7, item 9).** Reuses `release`'s own `_licence_gate` against `release_policy.json` — one licence check, not two — and appends a `[licence: local-only ...]` note to the recommendation text right where it's made, rather than only being discovered later at `release` time. New `dependency-substitutes --policy` flag. Read-only; never changes the recommended strategy itself.
- **New commands `provider-index-update`/`dependency-graph`: a persistent provider cache and a cross-mod dependency graph (ROADMAP P14 item 6, items 2-3).** `bridgeforge provider-index-update` caches every visible mod's "provides" set to `bridgeforge-state/provider-index/` (one JSON file per mod id, matching `novelty.py`'s own corpus-fingerprints convention), so a lookup is instant and survives the mod no longer being installed anywhere live. `bridgeforge dependency-graph` uses that cache to find, for every mod with real revival work recorded, which of its unresolved content needs could be covered by an unrevived provider, ranked by how many mods each would unblock. Verified against the real corpus (317 real providers cached; the graph correctly resolves the exact real Communist-Clouds/Vayra's-Sector case the whole roadmap section was written from).
- **New commands `archive-index`/`archive-search`: a one-time content index of a mod-archive folder, not a live timeout-prone grep (ROADMAP P14 item 18).** `bridgeforge archive-index <root> --output <index.db>` builds a small sqlite3 FTS5 database over every `*.zip` under `root` — every member's filename always, and the text content of small source/data files only (binary assets are filename-only). Incremental (unchanged archives are skipped on re-run). Verified against the real, full 214-archive Downloads folder: `archive-search ... "shieldbypass"` reproduces the exact real case that motivated this item — a `timeout 60 grep -rl` false negative — finding the real file plus 49 other real matches the timeout had silently missed.
- **New command `corpus-recheck`: generalizes item 23's full corpus recheck into a reusable command (ROADMAP P14 item 32).** `bridgeforge corpus-recheck [--vanilla-core] [--write-markdown] [--json]` re-scans every mod with real revival work recorded (discovered via `project_board`'s own tested layout logic — verified to reproduce the exact 40-mod list item 23 built by hand), reports finding counts/compile signal/declared status per mod, flags a `REGRESSION` (exit code 1) when a declared-ready mod now carries a MANUAL finding, and can write the same roll-up table format by itself.
- **Fixed: `board`'s status parser now resolves almost every real report, via a separate best-effort fallback (ROADMAP P14 item 31).** The strict single-final-line pattern `audit_revival` correctly demands for release gating was also the only thing `board` tried, and most real `REVIVAL_REPORT.md` files write the status inline with a trailing explanation, never matching it — only 9 of 40 real reports resolved a status before this fix. New `project_board._best_effort_last_status` takes the last `**STATUS**` bold marker anywhere in the report as a fallback, tagged with a new `declared_completion_status_confidence` field (`EXACT`/`BEST_EFFORT`/`None`) so a consumer can tell a confident read from a best-effort one. `audit_revival`/`release`'s strict gate is unchanged. Resolution on the real corpus went from 9/40 to 32/40.
- **Fixed: `scan_mod` now refuses a workspace root instead of silently scanning into `original/` (ROADMAP P14 item 30).** Found doing item 23's corpus recheck by hand: scanning `In operation/<Mod>/` instead of its own `working/` subfolder meant `scan_mod` walked into the untouched `original/` copy too and misattributed its findings to the live mod — real for two mods in the recheck (`BF-Legacy-Fleets`, `Leon-Heavy-Industries`), both actually clean once scanned correctly. `scan_mod` now raises a clear `ValueError` naming the right path when it detects this exact shape (no `mod_info.json` at the scanned root, but a sibling `original/` and a `working/mod_info.json`).
- **Fixed: `scan --compile-check` couldn't resolve a declared dependency at all (ROADMAP P14 item 29, found during item 23's corpus recheck).** `scanner._scan_compile_check` called `compile_loose_scripts` with no `provider_roots`, unlike the standalone `compile-check` command; a mod whose dependency lives outside even the default provider roots (a base mod only in the real Starsector install, as `Maelstrom-Interstellar-Imperium-Unofficial-Expansion`'s is) got a false compile FAIL under `scan --compile-check` alone. `scan_mod` now takes `provider_roots`, and `scan` has a new `--providers` flag mirroring `compile-check --providers`.
- **Full corpus recheck before live testing (ROADMAP P14 item 23, owner-requested).** Every mod with real revival work recorded (40 total) re-scanned with every fix landed this session. No regression: all 9 mods with a clean declared ready status are still 0 MANUAL findings, compile clean. Real finding: the new preset-whole-entry-replace check (item 15) found 6 previously-unknown, real mod-wide bugs — `Antediluvians`/`Batavia`/`Renis-Imperium`/`Vacuum`/`Xenoargh-EZFaction` downgraded to in-progress pending a fix, `Xenoargh-FX-Example` downgraded pending an owner call on intent. `Firestorm-Federation` (a real `initStar` compile-breaking bug) and `Scion-Collective` got their first full compile-check pass. Full roll-up in the gitignored `In operation/CORPUS_RECHECK_2026-09-21.md`.
- **New command `rebuild-from-reference`: generalizes E11's real Rebal rebuild method (ROADMAP P14 item 21).** `bridgeforge rebuild-from-reference <mod> --reference-core <rig> --current-core <RC8> [--glob] [--apply <dir>]` overlays a mod's own genuine authored changes (found by diffing against a historical reference rig's vanilla copy) onto a fresh copy of current RC8 vanilla, so RC8's own subsequent fixes are kept and only the mod's real edits carry forward — the fix E12 needed after finding 50 of Rebal's files wrongly dropped as "jar-shadowed" instead. A conflict (current vanilla itself diverged from the reference on a path the mod also touched) is surfaced by path, never silently resolved. Read-only by default; `--apply` writes to a separate output directory, never the mod's own working copy. Verified against Rebal's real registered reference rig and RC8's actual vanilla: 82 real `.wpn` files, 76 rebuilt cleanly, 5 genuine conflicts correctly named.
- **New command `diff-data`: value-diff two org.json-dialect files, not a line diff (ROADMAP P14 item 19).** `bridgeforge diff-data <file_a> <file_b>` loads both through `_load_lenient_json_file` and reports only real added/removed/changed field values, recursing into nested dicts and same-length lists — formatting, comment and key-order differences (pretty-printed vs. commented blocks, the exact noise E11's Rebal rebuild had to diff by hand) produce no output at all. Verified on Rebal's real `amblaster.wpn` against RC8 vanilla: exactly 5 true field differences, zero formatting noise.
- **New scanner check: a mod redefining a vanilla preset id silently loses fields game-wide (ROADMAP P14 item 15, `docs/BUG_CLASSES.md` BF-PRESET-01).** `engine_styles.json`/`hull_styles.json`/`custom_entities.json`/`planets.json` are merged by whole-entry replace, not a per-field merge; found on Zorg18 when its `engine_styles.json` silently stripped a colour field from every `LOW_TECH`/`MIDLINE`/`HIGH_TECH`-styled ship in the player's entire game (vanilla and every other enabled mod). New `preset-whole-entry-replace-loses-vanilla-fields` (MANUAL) and `-changes-vanilla-fields` (REVIEW) findings diff a mod's redefined id against vanilla's field by field. `sounds.json` is deliberately not covered — its nested category/list structure has unverified merge semantics.
- **New dev-facing self-check for the BF-SKIN-01 blind spot (ROADMAP P14 item 24).** `tests/test_skin_chain_resolution_audit.py` walks `bridgeforge/scanner.py`'s own AST for every function that builds a hull-id set from `*.ship` files or `_ship_file_index`, and fails if a new one doesn't resolve a `.skin`'s `baseHullId` chain (or isn't on a written exemption list) — so the next instance of item 17's bug is caught at review time instead of by accident in a live mod. Verified against a synthetic offending function to confirm it actually catches a regression.
- **Audited every mod's `scratch/MOVES.log` for a "moved because shadowed" decision made before `verify-shadow` existed (ROADMAP P14 item 27).** 299 logs checked; only two real shadowing-rationale moves found outside Rebal's already-corrected E12 case (Maelstrom-Interstellar-Imperium-Unofficial-Expansion's `II_TitanBombardment.java`/`II_TitanPlugin.java`), and both were independently re-verified SHADOWED against the base mod's real `II.jar` — no further wrong moves found.
- **New command `verify-shadow`: a direct, callable answer to "does this jar set actually supply a compiled class for this loose script?" (ROADMAP P14 item 26).** `bridgeforge verify-shadow <script> --against <jar-or-dir> [--root <root>]` reuses the same real class-file parsing item 14's fixer guard already uses, rather than the `Path.is_file()` path-existence guess that led E12 to wrongly conclude 50 of Rebal's loose `.java` files were jar-shadowed when none were. `--against` can be a single jar or any directory searched recursively for jars, so it answers against an arbitrary jar set, not just a mod's own declared jars.
- **Six more roadmap P14 items landed (2026-09-21), several finding a real bug along the way.**
  - `result.migration_context["unresolved_content_references"]` and `["vanilla_path_shadowing_total_files"]`: the exact per-id file list and a whole-mod grand total for content-reference/vanilla-shadow findings, not just a folder-rollup count — the gap that let Rebal's real ~642-file shadowed scope go uncaught as "~79" for a whole session (items 5's foundation, 20).
  - `campaign-fleet-reference-missing` now resolves a hull literal through a `.skin` chain before flagging it, the same fix BF-SKIN-01 made for mission variants — a second real instance of the same blind spot (item 17).
  - `_scan_variant_validity` now applies a `.skin`'s own `weaponSlotChanges` before checking weapon/slot fit, not just the base `.ship`'s raw slots — fixed a false positive (Rebal's `brawler_tritachyon`) and, on the same real data, correctly *revealed* a genuine mismatch it had been hiding (`falcon_p_Strike` mounts a ballistic weapon in a slot the skin retypes to missile-only) (item 28).
  - New fixer `undeclared-library-dependency`: declares a library (LazyLib/MagicLib/GraphicsLib/LunaLib/Nexerelin) a mod already reaches by package, hand-applied three times earlier this session before this existed. Found and fixed a real bug while building it: `scanner.LIBRARY_DEPENDENCY_IDS` had the wrong case for two libraries (`magiclib`/`shaderlib` instead of the real `MagicLib`/`shaderLib`), confirmed by reading those libraries' own installed `mod_info.json` (item 16).
  - `compute_fix` now refuses to plan an edit to a loose script one of the mod's own jars already shadows — the edit would have no effect, exactly what happened on Thule-Legacy's `MissionDefinition.java` this session (six `setPersonality()` edits, zero in-game effect). New `fix --allow-shadowed-edit` overrides it when the jar is also being rebuilt in the same pass. The real jar-parsing logic was factored out of the scanner's own `loose-script-shadowed-by-jar` check into `scanner.mod_jar_class_names`/`loose_script_jar_shadowed_class` so this reuses it rather than reimplementing it (item 14).
  - `rig-doctor`'s `enabled_mods_resolve` no longer FAILs a freshly registered P10 reference rig just because it has no mods enabled yet (item 22).
- **Unattended revival with verified AI escalation (ROADMAP P15).**
  - `finding-stats` counts findings across workspaces by automation tier: how many mods could be revived unattended today, which finding id would unlock the most mods if automated, and which fixes AI has repeatedly made that should become fixers.
  - `revive` loops scan, permitted fixers and rescan until nothing changes, then writes escalation packets: self-contained prompts for an AI agent (evidence, allowed files, numbered excerpt, rules, the check that decides "done") and questions for the owner (with the dry-run diff of any fixer awaiting approval). Standing approvals live in the queue's `AUTOMATION_POLICY.json`.
  - `escalation run` runs any agent command on a packet in a throwaway copy and keeps the result only if BridgeForge's own rescan verifies it; edits outside the packet are rejected; every attempt is logged. `escalation list|show|verify` cover the rest.
  - New fixers: `csv-fullwidth-number`, `ship-data-missing-fighter-bays-column`, `missing-custom-ui-button-pressed-callback`.
- `verify-shadow` reads the game's own large jars (a higher entry cap for jars in a `starsector-core`; mod jars keep the zip-bomb cap).
- `corpus-index` reads `.7z` archives with the optional `bridgeforge[archives]` extra (`py7zr`), with the same safety checks as zips.
- New `release-policy show|set` records a mod's publishing decision (reason required, date kept).
- **`board` shows dependency evidence (ROADMAP P14 item 3).** `dependency-graph --write` and `dependency-substitutes --write` record their results; `board` shows each mod's dependency strategy and the queue's revival order with the dates they were recorded, and warns when a mod was rescanned since.
- **New `vendor-plan` command (ROADMAP P14 item 4, last slice).** Traces the closure of one piece of an abandoned mod for folding into RevenantLib: files and rows to include, SUSPECT files that mention it but nothing references, missing references, what RevenantLib already has, and the licence decision. Copies nothing. Reproduces RevenantLib's two hand-traced closures exactly.
- `strip-plan --expected FILE --build rN --link ...` adds PROPOSED expected changes for the files a strip deletes, ready for `expect approve` (ROADMAP P14 item 4, second slice).
- **New `provider-index build` and `dependency-graph` (ROADMAP P14 items 2-3).** Save what every visible mod provides so lookups work without the mods installed (`dependency-substitutes --provider-index`), and rank queue-wide which old dependencies to revive first by how many queued mods each unblocks.
- **`dependency-substitutes` is licence-aware (ROADMAP P14 item 9).** Each dependency it would have you revive shows its `release_policy.json` decision (LOCAL_ONLY, RELEASABLE, or UNRECORDED when no one has checked), with a `LICENCE:` note on what that means for shipping.
- **New `strip-plan` command (ROADMAP P14 item 4, first slice).** For content a mod uses but nothing defines, lists every file and field each id sits in (variant slots, hull-mod and wing lists, built-in weapons, faction known-lists), with vanilla weapons that fit each emptied slot. Edits nothing.
- **New finding `loose-script-shadowed-by-dependency-jar` (ROADMAP P14 item 12).** `compile-check` and `scan --compile-check` now detect a loose script whose class a declared dependency's jar already compiles: the game never compiles it, so the mod's edit does nothing. Its javac errors no longer fail the compile check.
- Tests: a self-check (ROADMAP P14 item 24) fails the suite when new code builds a hull-id set from `.ship` files without resolving `.skin` ids (the BF-SKIN-01 blind spot), unless it is an explained exemption.
- **New scanner checks `preset-entry-drops-vanilla-fields` (MANUAL) and `preset-entry-overrides-vanilla` (REVIEW) (ROADMAP P14 item 15).** A mod's `engine_styles`/`hull_styles`/`custom_entities`/`sounds`/`planets.json` entry with a vanilla id replaces vanilla's whole entry game-wide; the scan now names every vanilla field such an entry drops or changes (Zorg18's `contrailCampaignColor`).
- **New `verify-shadow` command (ROADMAP P14 item 26).** Answers "does this jar set really compile the class this loose script defines?" by parsing class files, never by path existence (E12), naming the supplying jar and listing any jar it could not read.
- **New `content-diff` command and `scan --removed-content` (ROADMAP P14 item 8).** Catalogues the content ids an older install defined that RC8 dropped, with same-named RC8 candidates; the scan then reports unresolved references vanilla removed as `content-reference-removed-in-vanilla` instead of a missing dependency.
- **New `corpus-index build|search` (ROADMAP P14 item 18).** Index a large mod archive once (inside zips too) and search file contents or paths in milliseconds; each result states what the index could not read, so an empty result is real evidence of absence.
- **New `rebuild-from-reference` command (ROADMAP P14 item 21).** Ports a mod's edited copies of vanilla `.ship`/`.wpn`/`.variant`/`.skin`/`.system` files to RC8 with a three-way merge (reference vanilla, mod, RC8): RC8's changes kept, the mod's edits applied, overlaps reported as conflicts, unedited copies flagged for removal. Writes only clean merges, to a separate folder; `--class` stages a large mod.
- **New `diff-data` command (ROADMAP P14 item 19).** Compares two data files (JSON dialect or CSV) by value, so key/row/column order, comments, trailing commas and `10` vs `10.0` never count; lists slots by id and reports a reordered list once. The primitive item 21's rebuild-from-reference needs.
- `docs/LOCAL_HANDOFF.md`: work cloud sessions built but could not finish without the game, a rig or Windows.
- **Probe 0.2.2: `content-ids` campaign check (ROADMAP P14 item 49).** The game itself resolves every variant and wing id the mod defines, and builds each of the mod's own ship variants as a fleet member (resolving hull, weapons and hull mods); failures name the id and the game's error. `probe-config` writes the new `content_variants`/`content_wings` keys. Rebuild with `build-probe-mod --install-release` before the next rig run.
- Fixed: `probe-config` picked each hull's variant by file name instead of the declared `variantId` (ROADMAP P14 item 50).
- **New `revenantlib-check` command and `rig-doctor` check `revenantlib_contract` (ROADMAP P14 item 48).** Pins the three `bf.*` methods `fix --finding removed-api-call` rewrites calls to and verifies a RevenantLib jar provides them with the exact signatures, plus that its jar and `src/` agree class for class. RevenantLib 1.2.0+bf.1 passes.
- **New `api-diff` command (ROADMAP P14 item 47): where did a removed API go?** Compares two `starfarer.api.jar`s and catalogues every public class, method and field removed or changed, with same-named candidates (a moved method, a changed overload, a class in a new package). `compile-check --api-diff FILE` prints those leads under the javac errors they explain. javac now runs with `-Xdiags:verbose` so a changed single-overload call names its method and class.
- Fixed: `rebuild-jar` accepts backslash `--jar`/`--sources` paths on POSIX; the compile-check scan finding keeps a relative file key when javac reports the mod root through an alias (Windows 8.3 short name, symlink); `docs/COMMANDS.md` no longer embeds the generating machine's path for `--repo-root`.
- Tooling: ruff lint, `uv.lock` sync check, coverage floor and Python 3.13 in CI; Dependabot for GitHub Actions; rig-safety tests now also run on POSIX (directory symlink in place of a junction).
- Fixed: `mission-local-variant-hull-missing` (and its sibling weapon check) now resolves a variant's hullId through any `.skin` chain before flagging it missing, matching `_scan_variant_validity`. Found on Leon-Heavy-Industries: 4 real, campaign-wired pirate-raider missions were false-flagged (BF-SKIN-01).

- **Xenoargh FX Core folded into RevenantLib (ROADMAP P14 item 10, task A13, owner decision `In operation/ESCALATIONS.md` E9 course A: 2026-09-20).**
  - `bridgeforge fold "In operation/Xenoargh-FX-Core/working" "In operation/RevenantLib"` run for real (dry-run first); its 13-file byte-for-byte copy landed at `original/working/` (the tool names that folder after the literal basename of `source`, which is always `working` under BridgeForge's own workspace layout) and was renamed to `original/Xenoargh-FX-Core/` to match the `original/Vacuum`/`original/Xenoargh-Rebal` naming convention, logged in RevenantLib's `scratch/MOVES.log`.
  - Unlike the Vacuum/Rebal folds, FX Core's package (`data.scripts.fx_Particle`/`fx_SharedLib`/`fx_Trail`/`plugins.FX_Plugin`) was kept exactly as upstream, not renamed to `xenoargh.shared.*`, so Xenoargh-FX-Example's existing imports resolve unchanged. That makes enabling the standalone Xenoargh-FX-Core mod alongside RevenantLib 1.2.0+ a hard class clash, not a soft id collision — documented in `reports/README.md`/`PROVENANCE.md`.
  - **The owner's "make the always-on cost lazy" decision:** `FX_Plugin`'s `public static ExecutorService fx_PluginCommonExecutor` used to be initialized eagerly (`= Executors.newFixedThreadPool(1)`), spinning up a background thread as soon as the class loaded — before any dependent used FX at all. Changed to lazy, thread-safe (double-checked locking) initialisation via a new private `ensureExecutor()`, called from the two internal use sites; the field keeps its name, type and `public static` contract. `AAA_Starsector_FX_mod_ModPlugin` (whose only job is to throw if `lw_lazylib` isn't enabled) was carried across for provenance but not declared as RevenantLib's `modPlugin`, since RevenantLib already hard-declares `lw_lazylib`.
  - `data/config/settings.json`'s `fx_trailCoreSprite` path case was corrected from upstream's `graphics/fx/...` to the actual on-disk `graphics/FX/...` (Windows hid the mismatch; Starsector's asset loader is case-sensitive). The stray, unreferenced `fx_trail_core - Copy.png` was checked (no reference anywhere) and left out of `working/`, kept only in the provenance copy.
  - RevenantLib bumped to `1.2.0+bf.1`; jar rebuilt (`bridgeforge rebuild-jar`: 0 errors, 0 members/classes lost, 0 forbidden sandbox references — REVIEW status only because of the 6 expected additions, which is `rebuild-jar`'s own rule for any addition) and installed by hand (`rebuild-jar --install` refuses on non-PASS).
  - Xenoargh-FX-Example's dependency repointed `xxx_ss_FX_mod_core` -> `revenantlib` via the `revenantlib-fold-conflict` fixer path; rescanned clean (0 MANUAL, same REVIEW/SAFE counts as before), and `compile-check` confirmed RevenantLib.jar now supplies the classes FX Example imports.
- **Fold-in workflow (ROADMAP P14 item 10, owner policy 2026-09-14): a new `fold` command, a fixer, a scanner check and the `dependency_successors.json` entry shape that ties them together.**
  - New command `fold <source> <target>` (`bridgeforge/fold.py`): copies a discontinued library-like mod's entire directory byte-for-byte into `<target>/original/<source folder name>/`, keeping its ids and class names exactly as they are so dependents keep resolving them. `source`/`target` are always explicit arguments — this never hardcodes or touches "In operation" itself. Records a provenance section (source path, mod id, name, author, version, `gameVersion`, a licence-file evidence note, and a SHA-256 per file) in `<target>/reports/PROVENANCE.md`, and writes a `dependency_successors.json` entry (kind `folded-into-revenantlib`) so `dependency-substitutes` proposes the `revenantlib` swap. `--dry-run` writes nothing; an existing `original/<name>/` is refused outright without `--overwrite`; a file that already exists with *different* content is a conflict that stops the whole run — reported, never silently overwritten or deleted. Re-running with unchanged inputs is a no-op. Curating what actually belongs in RevenantLib's own `working/` copy (the "traced closure") stays a coordinator task, not this command's.
  - New scanner check `revenantlib-fold-conflict` (MANUAL): fires when `mod_info.json` declares both `revenantlib` and an id `dependency_successors.json` records as folded into it — enabling both together double-registers the same ids and classes.
  - New fixer `fix <mod> --finding revenantlib-fold-conflict --apply`: drops the redundant original dependency entry/entries (object or bare-string form) and leaves `revenantlib`'s own entry untouched, reusing `_add_revenantlib_dependency` as a safety net; standard `.pre-bf-fix-revenantlib-fold-conflict.bak` backup and rescan-based resolution.
  - **Bug fix, found by that fixer's own test:** `_add_revenantlib_dependency`'s "already declared" check only recognized a `{"id": "revenantlib", ...}` object entry, not a bare `"revenantlib"` string entry (a shape Starsector accepts and `_mod_info_declares_dependency` already handled) — it would double-add a redundant object entry onto a mod_info.json that already declared `revenantlib` as a bare string. Now checks both shapes.
- **`scan --compile-check` (finishes ROADMAP P14 item 11): the javac loose-script compile check is now wired into `scan_mod` itself, opt-in.**
  - `scan_mod` gained `compile_check: bool = False` and the `scan` CLI command a matching `--compile-check` flag; off by default so a plain scan stays fast and hermetic. When enabled with `--vanilla-core`, it calls `bridgeforge.compile_check.compile_loose_scripts` and reports `loose-script-compile-error` (MANUAL, one finding per failing loose script, with up to 5 errors' line/message/symbol as evidence) or `loose-script-compile-unavailable` (UNKNOWN, no JDK or no core available).
  - Same real cases as the standalone `compile-check` command (2026-09-15): Renis-Imperium, AI-War, Argamede-Union and EZFaction were each marked ready by every other check and failed only this one.
  - **Janino version evidence:** RC8's `starsector-core/janino.jar` manifest reads `Implementation-Version: 2.7.8`. Janino's own changelog dates the diamond operator (a test added 3.0.7, 2017-03-22), try-with-resources (implemented 3.0.9, 2018-08-23) and multi-catch/lambda/method-reference parsing (3.0.13, 2019-06-23) all to releases well after 2.7.8; `var` (Java 10) has no earlier claim either. None of `janino_gap_warnings`' flagged constructs are documented as supported in 2.7.8, so every pattern keeps flagging exactly as before, now with that evidence recorded in `bridgeforge/compile_check.py`.
- New scanner check `mod-info-jar-missing` (MANUAL): flags each `mod_info.json` `"jars"` entry that doesn't exist under the mod root — the game is asked to load a jar that isn't there, a launch blocker to verify in game. Evidence: Xenoargh's EZFaction and AI Overhaul originals both declare `jars/LazyLib.jar` and ship neither.
  - `_attribute_library_usage`'s "bundled" check now also verifies the matching jar actually exists on disk (defense in depth: `_loaded_mod_jars`/`_scan_jars` already filtered to existing files, but the check no longer trusts that implicitly). A declared-but-missing `LazyLib.jar` had been masking EZFaction's real, undeclared LazyLib dependency, later surfaced the hard way as 48 javac errors by the compile check above.
- **Carrier-bay fixer (ROADMAP P14 item 6): `fix <mod> --finding carrier-bays-proposal --hull ID=N [--hull ID=N ...] --apply`.**
  - Writes the approved fighter-bay count into `data/hulls/ship_data.csv`'s `fighter bays` column (RC8's own header name, read from the core), adding the column — blank for every hull not named — the same way `wing-data-missing-role-desc-column` adds `role desc`, if the mod's file predates it.
  - `--hull` is repeatable and required; every id must already exist as a ship_data.csv row (an unknown id is refused, not silently skipped) and its count must be 0-6 (vanilla's own maximum, the Astral, read from RC8's own `ship_data.csv`).
  - The `carrier-bays-proposal` scanner check no longer proposes a hull whose `fighter bays` is already set, so a partial approval run correctly narrows what's still proposed on rescan.
- **`build-tag` bug: it tagged the first `"name"`/`"version"` key found anywhere in the file, not the mod's own top-level one.** Batavia, Qualljom and Antediluvians all list `"dependencies":[{"id":"revenantlib","name":"RevenantLib"}]` before their real top-level `"name"`, which the old first-match search would tag instead — caught by `build_tag`'s own round-trip check, so it always refused rather than mistagging silently, but a real revival build couldn't be tagged at all. `bridgeforge/build_tag.py` now does a brace/bracket-depth-aware scan (`_structural_depths`/`_find_top_level_key`, skipping string contents and `#`/`//` comments) and only matches a key sitting directly inside the root object (depth 1); `fixers._fix_mod_info_triage_banner` (which had the identical first-match risk on the same `_NAME_PATTERN`) now uses the same top-level lookup. File formatting outside the two edited value spans is unchanged, as before.
- **`removed-api-call` fixer, CrewXPLevel rule: refuses to rewrite a file that declares a CrewXPLevel-typed variable or parameter** (e.g. `CrewXPLevel level` or `CargoAPI.CrewXPLevel x`), with a message to hand-port it instead. Real case: AI-War's `data/missions/aiw_midnight/MissionDefinition.java` had a helper `addToFleetAndAddSkills(..., CrewXPLevel level, boolean isFlagship)` with a body default (`if (level == null) level = CrewXPLevel.REGULAR;`); the literal call-site-only rewrite would have dropped the argument at call sites while leaving the helper's own (now-unresolvable) parameter type and default-value line untouched, desyncing call-site argument counts from the signature. The owner's task A10 hand-ported this file. The refusal is per-file: a plain, non-wrapper call site elsewhere in the same mod is still rewritten as before.
- **CLI output safety: piped/redirected `--json` output could raise `UnicodeEncodeError` on Windows** (cp1252 console codepage rejecting the non-ASCII text several modules print with `ensure_ascii=False`, or the CJK strings `translate-check` reports). `main()` now calls a new `_reconfigure_streams_for_pipes()` helper first: any of stdout/stderr that exposes `TextIOWrapper.reconfigure` and is not an interactive console (`isatty()` false or absent) is switched to UTF-8 with `errors="replace"`. An interactive console's own encoding is left untouched.
- New command `compile-check <mod>` (ROADMAP P14 item 11): compiles a mod's loose `data/**.java` scripts against RC8 with javac and reports every error (file, line, kind, symbol, location).
  - The classpath is the core jars, the mod's own jars and its declared dependencies' jars, through the new shared `java_toolchain` module. It reports declared dependencies whose jars weren't found.
  - RC8's own loose vanilla scripts (such as `BaseSpawnPoint`) are compiled alongside, so a mod script extending one resolves.
  - It warns about Java 8+ syntax that javac accepts but the game's own compiler (Janino) may reject.
  - First sweep (2026-09-15): four mods marked ready failed (Renis-Imperium, AI-War missions, Argamede-Union, EZFaction). The earlier checks couldn't see these errors.
- New command `rebuild-jar <mod> --sources DIR --jar JAR` (ROADMAP P14 item 7): rebuilds a mod's jar from source and compares it with the original.
  - It reports classes, methods and fields added or removed. Lombok lock fields, synthetic `access$`/`lambda$` members, `synchronized`-only changes and class-file version bumps count as expected compiler differences.
  - It reports forbidden sandbox references in the rebuild.
  - `--install` installs only a PASS rebuild, moving the old jar to `scratch/moved-<date>/` with a MOVES.log line.
- Credit wording (owner, 2026-09-15): BridgeForge's own credit reads "BridgeForge by Exxec", and original authors always come first.

- **BF Legacy Fleets folds into RevenantLib; new `bf.legacyworld.LegacyWorld`; CrewXPLevel dropped; all six spawn-point mods compile clean (2026-09-15, task A8, owner-approved).**
  - **Fold-in.** `bf.legacyfleets.LegacyFleets` (id `bf_legacy_fleets`) is copied unchanged, same fully-qualified name, into `In operation/RevenantLib/working/src/bf/legacyfleets/LegacyFleets.java`; `RevenantLib.jar` is rebuilt with all five classes (`xenoargh.shared.hullmods.FormShield`, `xenoargh.shared.sfx.rearThrusterJet`, `bf.legacyfleets.LegacyFleets`, `bf.legacyworld.LegacyWorld`, `bf.legacyworld.LegacyWorld$StockTransferScript`). RevenantLib bumps to `1.1.0+bf.1`; author becomes `Xenoargh (shields_formshield, thruster_fighter_sm); legacy API functions by BridgeForge by Exxec; assembled for 0.98a by BridgeForge by Exxec`. `In operation/BF-Legacy-Fleets/reports/SUPERSEDED.md` records the retirement and the hard class-clash warning (never enable both). The six mods' `mod_info.json` `"dependencies"` swap `bf_legacy_fleets` → `revenantlib`; no source change needed (same fully-qualified call sites).
  - **New `bf.legacyworld.LegacyWorld`** (RevenantLib, `working/src/bf/legacyworld/LegacyWorld.java`), javap-verified against RC8's `starfarer.api.jar`, no forbidden sandbox API in the compiled classes (`javap -v` constant-pool check).
    - `addPlanet(LocationAPI, SectorEntityToken, String, String, float, float, float, float)`: the removed 0.6 7-argument `LocationAPI.addPlanet` with the old receiver as an explicit first argument. Generates a deterministic id (sanitized location id + sanitized name, numeric suffix on collision, checked against `Global.getSector().getEntityById`) and forwards to RC8's id-first `addPlanet`.
    - `addOrbitalStation(LocationAPI, SectorEntityToken, float, float, float, String, String)`: RC8 has no `addOrbitalStation` at all. Owner decision ("option A"): 0.6 orbital stations become real, dockable RC8 markets. Builds a `station_side00` custom entity (`data/config/custom_entities.json`) in a circular orbit around the focus (`SectorEntityToken.setCircularOrbit`, same trailing 3 numbers the old call took); creates a market (`Global.getFactory().createMarket`), `Conditions.POPULATION_3`, `Industries.POPULATION`/`SPACEPORT`/`ORBITALSTATION`, `Submarkets.SUBMARKET_OPEN`/`SUBMARKET_BLACK`/`SUBMARKET_STORAGE`, and registers it (`EconomyAPI.addMarket(market, true)`) — every call mirrors, call for call, RC8's own `data/scripts/world/systems/Galatia.java` `derinkuyu_station`/`derinkuyu_market` pair. Attaches a one-shot `StockTransferScript` (`EveryFrameScript`) that on the first campaign frame moves whatever the caller put into the station token's own cargo (crew/marines/fuel/supplies via scalar accessors; weapons/fighter wings via itemised `getWeapons`/`getFighters`; everything else via `getStacksCopy`/`addFromStack` with the already-handled kinds skipped; mothballed ships via `FleetDataAPI.getMembersListCopy`/`addFleetMember`, since `CargoAPI$CargoItemType` has no ship/wing constant) into the market's open submarket cargo, then clears the source and reports `isDone()` — cannot duplicate (one-shot completion flag, idempotent-by-clearing, and `addOrbitalStation` itself only runs once per new campaign).
    - Both scanner and fixer had a self-matching bug caught during testing: the rewrite `bf.legacyworld.LegacyWorld.addOrbitalStation(...)` itself matches the receiver pattern `receiver.addOrbitalStation(` (receiver = `LegacyWorld`), which without a guard re-flagged, and would have re-rewritten, the fixer's own output forever. Fixed with an explicit `receiver == "LegacyWorld"` exclusion in both finder functions (addPlanet is incidentally protected by its 7-argument count check, since the rewritten call always has 8; the guard was added to both for consistency).
  - **CrewXPLevel now has a fixer (owner decision, coordinator's recommendation: RC8 has no crew quality — drop the level, keep the counts).** `bridgeforge/scanner.py`'s `CargoAPI.CrewXPLevel` rule now matches three shapes (the now-unresolvable import line; `CrewXPLevel.X` as `addCrew`'s leading argument; a trailing `, CrewXPLevel.X` argument to `MissionDefinitionAPI.addToFleet`) and the fixer deletes all three: `addCrew(CrewXPLevel.X, n)` → `addCrew(n)`; `addToFleet(..., CrewXPLevel.X)` → `addToFleet(...)`; the import is removed. Expected change recorded per mod: "crew quality no longer exists in RC8; crew counts are kept." No `bf.` call is introduced, so this rule never adds a dependency.
  - **New `REMOVED_API_CALLS` entries and rewrites** for the two `LocationAPI` calls above. addPlanet's matcher is a dedicated finder (`_find_legacy_add_planet_calls`, using the existing `_extract_call_arguments_text`/`_split_call_arguments` helpers) that counts top-level arguments and matches only an exact 7 — RC8's own 8-argument id-first form and `MissionDefinitionAPI`'s unrelated 5/6-argument `addPlanet` are never flagged ("be conservative", per task instruction). addOrbitalStation's matcher (`_find_legacy_add_orbital_station_calls`) needs no such count check (RC8 has no method of that name at all). `REMOVED_API_CALLS` entries can now carry either a compiled regex or a plain finder function as their matcher; `_removed_api_call_spans` (scanner) hides the difference for both `_scan_removed_api_calls` and `fixers._fix_removed_api_call`. `createFleet`/`addPlanet`/`addOrbitalStation` all introduce a `bf.` call and add the `revenantlib` dependency once per run (`_add_revenantlib_dependency`, replacing `_add_legacy_fleets_dependency`); `addMessage`/`CrewXPLevel` do not.
  - **Applied to all six mods** (Cobalt-Arms, Gekelonians, Independant-Mining-Faction, Batavia, Qualljom, Antediluvians): every `removed-api-call` finding is resolved (0 MANUAL remaining for this id on all six). `target-interface-method-missing` and `wing-data-missing-role-desc-column` also applied where present (Batavia, Qualljom, Antediluvians). `csv-row-extra-columns` applied where it doesn't refuse (none of the six qualified: Batavia and Antediluvians have real spilled data in `descriptions.csv`/`weapon_data.csv` and the fixer correctly refuses; Qualljom, Cobalt-Arms, Independant-Mining-Faction, Gekelonians had nothing to trim).
  - **Whole-mod compile-check** (every loose script, not just touched files, against RC8 core jars + `RevenantLib.jar`; `-sourcepath` set to both the mod root and the RC8 core root so vanilla loose scripts like `BaseSpawnPoint.java` resolve) found and fixed issues outside the new rules' scope: Gekelonians'/Antediluvians' mission files used the removed `FleetGoal.DEFEND` (RC8 has only `ATTACK`/`ESCAPE`; hand-ported to `ATTACK`, matching the same mission's `ENEMY` fleet); Batavia's `TorpedoLoaderAI.java` contained a misnamed copy of vanilla's own tutorial `FastMissileRacksAI` example (public-class/filename mismatch, fails Janino regardless of the file's own use being commented out; renamed the class to match); nine `data/hullmods/Batavian*.java` files were missing `import com.fs.starfarer.api.combat.BaseHullMod;` entirely; Qualljom's `QualljomHolotisGen.java` needed two more hand-ports outside `LegacyWorld`'s mechanical scope (`initStar` had no evidenced 7-arg-removed → 4-arg-RC8 mapping, since the old call took no star type at all; `createJumpPoint` needs an id argument RC8 added). **All six mods now compile clean.**
  - Tests: `tests/test_fixers.py` (`CrewXPLevelRewriteTests` replaces the old `CrewXPLevelNotRewrittenTests`; new `LegacyWorldRewriteTests`, 6 cases including the RC8-8-arg and MissionDefinitionAPI-5/6-arg false-positive checks and the self-matching-loop regression), `tests/test_batch_lessons.py` (2 new scanner-level cases; the CrewXPLevel case's evidence count updated for the wider match). Full suite: 878 tests, unchanged pass rate (was previously reported at lower counts before A9's concurrent `compile_check`/`java_toolchain`/`rebuild_jar` additions).
- **Correction:** MagicLib attribution now covers only `data.scripts.util.Magic*`, the legacy classes MagicLib 1.5.6 ships, instead of the whole `data.scripts.util` package, and it never counts the mod's own classes.
  - `source-library-dependency-undeclared` had credited AI-War's own `AIWTwig`, `AIW_AnamorphicFlare` and `AIW_StringHelper` to MagicLib (reported by the A6 revival).
  - The own-class list is now one helper, `_local_class_names`, shared with the import checks.

- **New library `In operation/BF-Legacy-Fleets`** (id `bf_legacy_fleets`, no upstream original) restores 0.6's removed `SectorAPI.createFleet(factionId, fleetTypeId)` as `bf.legacyfleets.LegacyFleets.createFleet(...)`.
  - Rebuilds the faction's `fleetCompositions` entry at runtime through `SettingsAPI` only (`getMergedSpreadsheetData`/`getMergedJSON`, no `java.io.File`, no reflection): minimum ship/wing counts first, then random extras up to each entry's max while the fleet stays under `maxFleetPoints`; unresolved variant/wing ids are skipped and logged once. Standalone fighter-wing fleet members were verified valid in RC8 (javap: `FleetMemberType.FIGHTER_WING`, the `...WithFightersCopy` accessors, and vanilla's own `FleetFactoryV3.addCarrierFleetPoints`), so they are added, not skipped.
  - Never returns `null` or an empty fleet: if no composition is found or it yields nothing, it falls back to `FleetFactoryV3.createFleet(FleetParamsV3)` (vanilla's own generator) with `combatPts` near the composition's `maxFleetPoints` or a documented default of 20.
  - Compiled `--release 17 -proc:none` against the RC8 core jars; `javap` on the packaged jar's constant pool confirms no `java.lang.reflect`/`java.nio.file`/`java.io.File*` reference. See `In operation/BF-Legacy-Fleets/reports/README.md` for the full design (including two argument-order ambiguities javap alone can't resolve, documented rather than guessed) and its limits (no supplies/fuel/crew/marines, no officer auto-assignment, and a real gap: Qualljom's `independent`/`pirates` fleet types have no `fleetCompositions` anywhere in RC8).
- New fixer `removed-api-call` (`bridgeforge/fixers.py`): rewrites `getSector().createFleet(`/`Global.getSector().createFleet(` in loose `data/` scripts (same receiver match as the scanner, comments and `disabled_files` ignored; jar-bundled sources are refused, same as `target-interface-method-missing`) to the fully qualified `bf.legacyfleets.LegacyFleets.createFleet(`, and adds `bf_legacy_fleets` to `mod_info.json`'s `dependencies` if not already declared.
  - Applied to all 17 call sites across the six spawn-point mods (Cobalt-Arms, Gekelonians, Independant-Mining-Faction, Batavia, Qualljom, Antediluvians): `removed-api-call` is now clear on all six (rescan MANUAL counts: Cobalt-Arms 1→0, Gekelonians 1→0, Independant-Mining-Faction 1→0, Batavia 34→33, Qualljom 15→14, Antediluvians 20→19). Gekelonians had no other MANUAL finding and moves to `READY_WITH_REVIEW_ITEMS`.
  - **Correction found by this pass's compile-check (not caught by any scanner check): RC8's `SectorAPI` also has no `addMessage(String)` any more, and `CargoAPI` no longer nests a `CrewXPLevel` enum.** Both are used by the `*ConvoySpawnPoint` files in Cobalt-Arms, Independant-Mining-Faction, Batavia, Qualljom and Antediluvians (`addMessage`, all five; `CrewXPLevel` also in Batavia/Qualljom/Antediluvians), so those five files still fail to compile even after the `removed-api-call` fix — a second, independent loose-script blocker. Cobalt-Arms and Independant-Mining-Faction therefore stay `ESCALATION_REQUIRED` rather than `READY_WITH_REVIEW_ITEMS` (their `CAPSCOSpawnPoint.java`/`MineFactionSpawnPoint.java` compile clean; only their convoy spawner does not). Reported per each mod's `reports/REVIVAL_REPORT.md`; not fixed (no scanner/fixer changes for this beyond `removed-api-call` itself).
  - `reports/REVIVAL_PLAN.md`/`REVIVAL_REPORT.md` created for Batavia, Qualljom and Antediluvians (previously missing); all three record only the E6 port, with their pre-existing MANUAL findings listed untouched. Qualljom additionally documents a fleet-type gap: `QuaIndependentSpawnPoint`/`QuaPirateSpawnPoint` request 15 fleet-type ids that exist in no `fleetCompositions` anywhere in RC8 (vanilla `independent.faction`/`pirates.faction` no longer have that key; Qualljom ships no override), so those two spawn points always take BF Legacy Fleets' `FleetFactoryV3` fallback.
  - All six mods' `mod_info.json` `"author"` field now keeps the original author (or `"unknown"` where none was ever recorded, for Batavia and Antediluvians) with `"; 0.98a revival by BridgeForge"` appended, on owner instruction.
- **`removed-api-call` follow-up (2026-09-15): two more removed RC8 APIs, a scanner false positive fixed, and the fixer generalized per-rule.**
  - `bridgeforge/scanner.py` `REMOVED_API_CALLS` gained two entries (javap evidence in-line): `SectorAPI.addMessage(String)` (RC8's `SectorAPI` has no `addMessage`; `SectorAPI.getCampaignUI()` returns `CampaignUIAPI`, which has it) and `CargoAPI.CrewXPLevel` (RC8's `CargoAPI` no longer nests that enum; a jar-wide search of `starfarer.api.jar` finds no `CrewXPLevel`/`XPLevel` anywhere; RC8's plain `addCrew(int)` is *not* a behaviour-equivalent replacement, so this entry is detection-only, no fixer rewrite). The `createFleet` entry's receiver now also matches `Global.getSectorAPI()` (javap-confirmed to also return `SectorAPI`), not just `getSector()`/`Global.getSector()`.
  - Fixed a scanner false positive: `_scan_script_sandbox_forbidden_api`'s loose-source check matched `java.io.File`/`java.nio.file`/`java.lang.reflect` inside comments (a comment merely *naming* what a class avoids read the same as code using it — real case: BF Legacy Fleets' own class Javadoc). It now blanks comments first via `_blank_java_comments`, the same helper `_scan_removed_api_calls` already used.
  - `bridgeforge/fixers.py`'s `removed-api-call` fixer is generalized: each `REMOVED_API_CALLS` rule now has its own rewrite (`_REMOVED_API_CALL_REWRITES`, keyed by signature). `createFleet` keeps its exact prior behaviour (full-span rewrite to `bf.legacyfleets.LegacyFleets.createFleet(`) and is the *only* rule that adds the `bf_legacy_fleets` dependency, and only when it actually rewrote something in that run. The new `addMessage` rule inserts `.getCampaignUI()` immediately before `.addMessage(`, keeping the original receiver text untouched. `CargoAPI.CrewXPLevel` has no rewrite; a file where it's the *only* removed-api-call match now refuses with a clear "no safe mechanical rewrite" message instead of silently doing nothing.
  - Applied to the five convoy-spawner mods (Cobalt-Arms, Independant-Mining-Faction, Batavia, Qualljom, Antediluvians): all ten `*ConvoySpawnPoint.java` `addMessage` calls are fixed and now compile clean against RC8 core jars + the recompiled `BFLegacyFleets.jar`. **Correction to the prior pass's status projection:** compiling `CAPSCOModGen.java` and `MineFactionModGen.java` (found via this pass's new mod-wide `CrewXPLevel` scanner rule, not scoped to the convoy files) shows both **also** use `CargoAPI.CrewXPLevel` (no fixer) plus two unrelated, uncatalogued `LocationAPI.addPlanet`/`StarSystemAPI.addOrbitalStation` signature mismatches — so Cobalt-Arms and Independant-Mining-Faction do **not** reach `READY_WITH_REVIEW_ITEMS` after all; both stay `ESCALATION_REQUIRED`. The same mod-wide rule also found `CrewXPLevel` in `Gen.java`/`ModGen.java`/mission `MissionDefinition.java` files across all five mods (up to 12 files in one mod), previously undercounted by the prior pass's single-file compile-check; Batavia/Qualljom/Antediluvians were already `ESCALATION_REQUIRED` on other findings, so their status is unchanged, but their reports now list the true scope. All five mods' `reports/REVIVAL_REPORT.md`/`REVIVAL_PLAN.md` updated with per-file compile results.
  - Tests: `tests/test_batch_lessons.py` (3 new scanner cases: extended `createFleet` receiver, `addMessage`, `CrewXPLevel`), `tests/test_rc8_bytecode_checks.py` (2 new: comment-only mention not flagged, same-line real use still flagged), `tests/test_fixers.py` (9 new: `addMessage` rewrite incl. bare-receiver form, `createFleet`+`addMessage` together adding the dependency once, `CrewXPLevel`-only refusal, mixed-file partial rewrite). Full suite: 803 tests, unchanged pass rate.
- **BF Legacy Fleets hardening (2026-09-15).** `LegacyFleets.addMember` no longer lets a single bad id abort the whole `fleetCompositions` build: an exception from `SettingsAPI.getFighterWingSpec`/`doesVariantExist` or `FactoryAPI.createFleetMember` (none declares a checked exception, javap-confirmed) is now caught per-call and treated exactly like the documented "not found" signal (skip, log once), instead of propagating out of `buildFleet` and discarding the entire partially-built fleet via `createFleet`'s outer `catch`. The `getMergedSpreadsheetData(idColumn, path)` argument order is now confirmed from real call sites (`javap -c` on 12+ MagicLib/LazyLib/Nexerelin call sites of the sibling `getMergedSpreadsheetDataForMod` overload, plus a LazyLib Kotlin extension function whose compiled `Intrinsics.checkNotNullParameter` calls embed its real parameter names `"id"` then `"path"`) — the order already used was correct; no code change was needed for that part. Recompiled and repackaged `working/jars/BFLegacyFleets.jar`; `javap -v` on the new jar confirms no forbidden sandbox reference.
- **Qualljom fleet-composition gap closed (2026-09-15, owner-approved, balance deferred).** `QuaIndependentSpawnPoint`/`QuaPirateSpawnPoint` request 15 fleet-type ids RC8's vanilla `independent`/`pirates` factions no longer define compositions for. Two new, partial (`fleetCompositions`-only) files, `In operation/Qualljom/working/data/world/factions/{independent,pirates}.faction`, were added at the vanilla paths (Starsector merges same-path faction files across mods) using only real RC8 vanilla variant/wing ids matching each faction's style; all 33 ship/wing references across both files were verified to resolve, and a rescan shows 0 new findings. Content is BridgeForge-authored, credited as such (not Qualljom's). Not yet live-tested: the cross-mod `getMergedJSON` merge this relies on is javap-verified but was previously unexercised by any of the six ported mods.
- New command `dependency-substitutes <mod>`: can a missing or discontinued dependency be replaced?
  - It indexes the hull mods, weapons, wings, hulls and classes (jar and loose) of every visible mod (`In operation` and the rig by default, or `--providers`).
  - It finds the smallest set of mods that provides what the mod needs, from the scanner's `content-reference-unresolved` and `source-import-unresolved` findings.
  - It recommends one course: SWAP, REVIVE_DEPENDENCY (an outdated provider that is a workspace here with 15 MANUAL or fewer), STRIP_FROM_MOD (3 or fewer unprovided ids in 5 or fewer places), or ESCALATE.
  - Queue results: FX Example → revive FX Core; Rebal → declare EZ Damage and Vacuum, revive AI Overhaul and FX Core; Explorer Society → escalate (`shields_formshield`, 14 places, exists only in Rebal); Communist Clouds → escalate (6 `vayra_*` ids; only a local, unrevived 0.95.1a Vayra's Sector 3.2.1 build provides them).
  - `bridgeforge/dependency_successors.json` records renames and dead ends with evidence: MagicLib's legacy `data.scripts.util.Magic*` classes, `BaseSpawnPoint`, `Corvus`, GraphicsLib's `shaderLib`, and the discontinued Vayra's Sector.
  - `docs/DEPENDENCY_STRATEGY.md` explains the courses and when to revive a dependency, strip it, or escalate.
- ROADMAP P14 (planned): dependency intelligence and queue throughput.
- **Correction: `BaseSpawnPoint` and `corvus.Corvus` were never removed.**
  - RC8's `starsector-core` still ships both as loose scripts (`data/scripts/world/BaseSpawnPoint.java`, `.../corvus/Corvus.java`). `BaseSpawnPoint` has the same constructor and abstract `spawnFleet()` that the 0.6 mods extend, and `LocationAPI.addSpawnPoint` still exists (javap).
  - The earlier "removed" evidence had checked only the jars. `LEGACY_VANILLA_CLASSES` is now empty, with a rule that entries need evidence from both the jars and the loose scripts.
  - All 116 of RC8's loose vanilla scripts count as defined classes: 58 hull mods, 23 star systems, 13 ship-system scripts, 18 missions and 4 others. They are listed in the new `bridgeforge/vanilla_loose_scripts_rc8.json`, generated from the core. So they are neither `legacy-vanilla-class-import` nor `source-import-unresolved`; Adjusted Sector imports `data.hullmods.HeavyArmor`.
  - The spawn-point findings on Cobalt-Arms, Gekelonians, Independant-Mining-Faction, Batavia, Qualljom, Antediluvians and Adjusted Sector were false positives for the class.
  - **The real blocker is the new MANUAL finding `removed-api-call`.** Those spawn points build fleets with `getSector().createFleet(faction, fleetType)`, and RC8's `SectorAPI` has no `createFleet` (javap). That's 17 calls in 6 mods.
    - The check matches only receivers whose type is certain (`getSector()`, `Global.getSector()`), and it ignores comments and `disabled_files`.
    - Without it, the three mods escalated for spawn points would have scanned with 0 MANUAL.
- **Packaging:** `pyproject.toml` package data now includes `dependency_successors.json` and `vanilla_loose_scripts_rc8.json`; the former was missing from installed copies.
- `legacy-vanilla-class-import` changes (the machinery is kept for evidenced entries):
  - It now finds a removed class used by simple name from its own package: `data.scripts.world` scripts extend `BaseSpawnPoint` with no import. Antediluvians wasn't flagged before; Batavia and Qualljom were flagged only partly; Cobalt-Arms and Independant-Mining-Faction each had a second, missed spawn-point file.
  - A mod that ships its own copy of the class, such as Vacuum's earlier shim, is no longer flagged.
  - The evidence gives the file count and up to 6 files, instead of silently cutting at 3.
- **Correction:** `dependency-substitutes` no longer offers a total conversion as a provider unless the mod declares it (an add-on). Vacuum defines `thruster_fighter_sm`, but Explorer Society and Rebal can't run beside it, so the earlier advice to declare Vacuum was wrong. The report lists excluded total conversions.
- Lenient JSON now follows RC8's `org.json` on every case found in the Ironclads archive triage. Each case was run through `starsector-core/json.jar` itself, not inferred.
  - **Strings:**
    - Raw tabs and other control characters load, so they're now accepted: new SAFE finding `json-raw-control-char` (Metelson Industries).
    - `\'` reads as an apostrophe: new SAFE finding `json-escaped-apostrophe` (Magellan, Foundation of Borken).
  - **Unquoted values** follow org.json's own rule. The value runs to the next `, : ] } / \ " [ { ; = #` or control character, and trailing spaces are trimmed. So `0b` and `博尔肯基金会（F.O.B）` are text, and a full-width `１.0` stays text, as in the game, where `getDouble` then fails on it.
    - `True`, `TRUE` and `False` are booleans (`equalsIgnoreCase`). 97 values across 31,713 files were previously read as text.
  - **Numbers:** these now read as org.json reads them: `1.`, `0.`, `.0f`, `1.f`, `+5`, `+0.5` and hex `0x1F` (Dassault-Mikoyan, Magellan, SCY, VAO).
  - **Empty array elements** (`["a",,"b"]`, `[,"a"]`) load as null. New REVIEW finding `json-empty-array-element`, since list readers may fail on the null (Valhalla Starworks' Nexerelin start ships).
  - **Result:** compared with the previous parser on 31,713 real files, no value changed except those 97 booleans, and 436 more files now parse. The 5 files that still fail are also rejected by the game's `org.json`:
    - missing commas in Hiigaran Descendants `polaris.json`, Yuri Expedition `vesperon_blueprints.json` and wotani `Wotani04.json`;
    - `::` in Tyrador `blacklist.json`;
    - bare Chinese notes in Mirfak's annotated copy of a `.proj` file.

- **Correction:** RC8's `com.fs.starfarer.api.loading.WingRole` still has ASSAULT (javap on starfarer.api.jar; Vacuum's ASSAULT wings load live, VAC-R003).
  - `fighter-wing-role-invalid` no longer reports ASSAULT.
  - `wing-role-assault-removed` and its fixer, which rewrote ASSAULT to FIGHTER and silently changed wing AI, are retired.
  - BUG_CLASSES SK-10 is updated. SEEKER was not affected: its 5 ASSAULT wings were replaced in its module migration, not rewritten.
- New fixer `target-interface-method-missing`, for loose `data/` scripts only; jar sources are refused, since the jar needs a rebuild. Types are fully qualified, so imports are untouched. It adds:
  - the six `ShipSystemStatsScript` `*Override` methods, with `BaseShipSystemScript`'s defaults (-1f / -1 / null);
  - RC8's `ApplyDamageResultAPI` parameter in `OnHitEffectPlugin.onHit`, before `CombatEngineAPI`;
  - `HullModEffect.showInRefitScreenModPickerFor`, returning `true` (BaseHullMod's default).

  All values were read from RC8's jar. The three API changes cause every `target-interface-method-missing` in the 2026-09-14 batch.
- Scanner, from the owner's carrier question and the queue:
  - `carrier-bays-proposal` (pre-0.8 data only): carriers come from the old `hangar` column or variant wings, and the count from the hull's LAUNCH_BAY slots. Drone-launcher systems get a caution. A description mentioning carriers is not evidence, and CARRIER hints or designations alone get no number.
  - `content-reference-unresolved`: hull mods, wings, weapons or hulls used by hulls, skins and variants that neither the mod nor vanilla defines, with the common id prefix named. It is MANUAL without declared dependencies. Communist Clouds is a Vayra's Sector add-on (`vayra_*`); Explorer Society and Rebal use a `thruster_fighter_sm` defined nowhere.
  - `library-import-unused-in-jar` (SAFE): source mentions a library, but the shipped jar never references it, so no dependency is needed. Examples: Bionic Alteration's unused Nexerelin import, AI-War, Edmunds-Church. `source-library-dependency-undeclared` defers to it.
  - `console-command-optional` (SAFE): Console Commands API used only by classes registered in `data/console/commands.csv`.
  - `source-import-unresolved` (REVIEW): `data.*` imports defined neither in the mod nor in a known library, so another mod is required (FX Example → FX Core; Explorer Society → EZ Damage). `disabled_files/` is ignored.
  - `legacy-vanilla-class-import` (MANUAL): 0.6-era vanilla classes that 0.98a no longer ships (`data.scripts.world.BaseSpawnPoint`, `data.scripts.world.corvus.Corvus`). Five queued mods build their faction fleets on BaseSpawnPoint.
- Fix: the `wing-data-missing-role-desc-column` fixer counted comma-only padding rows as blank and refused Cobalt Arms as if it had a multi-line field.
- New fixer `wing-data-missing-role-desc-column` (`bridgeforge fix --finding wing-data-missing-role-desc-column`). It appends a blank `role desc` column to `wing_data.csv`, padding short rows so the blank lands in the new column. RC8 cannot load the file without it (live bug VAC-R002, Vacuum), and a blank value was shown live to be accepted. It refuses when the column exists or a quoted field spans lines. Applied to four pre-0.8 mods from the 2026-09-14 queue.
- Fix: `mod-info-game-version-inexact` now also runs against a generic target such as the default `0.98.x`, comparing version series (`0.9.1a-RC8` is series 0.9.1, `0.98a-RC7` is series 0.98). It used to return early, so none of the 25 batch mods (0.53a–0.9.1a) was told the launcher would untick them.
- Lessons from the 2026-09-14 batch intake of 25 older mods (0.53a–0.98a). BridgeForge had no crashes; these five fixes came out of it:
  - **org.json separators.** The lenient JSON parser accepts `;` between pairs and elements, and `=` / `=>` between key and value. Starsector's `json.jar` accepts all of them, checked with the rig JDK. New SAFE finding `json-orgjson-separator`. Xenoargh's Rebal `settings.json` (`"baseNumOfficers":45;`) was an UNKNOWN unparsed file.
  - **Better parse errors.** A file that still fails after the lenient rewrites now reports where the rewrite stopped, not just the strict parser's first complaint (which pointed at a harmless `#` comment 26 lines earlier).
  - **Class declarations in strings.** Archaeology and the scanner's class index no longer read class declarations out of string literals, and archaeology rejects Java keywords as class names. A log message `"couldn't find the class for a System"` produced a class `data.scripts.for` (Xenoargh's AI Overhaul). `_blank_java_comments(text, strings=True)` blanks literal contents.
  - **Loose scripts need no jar.** `configured-source-class-missing-from-jar` no longer reports loose `.java` under `data/`: the game compiles those itself (vanilla ships loose `data/hullmods/*.java`; live bug PRB-MISSION-02). They are listed as `loose_scripts` in the scan context instead. 11 of the 25 old mods had a false MANUAL for this.
  - **Grouped shadowing.** `vanilla-path-shadowing` groups a folder with more than 5 shadowed files into one finding (count plus the first 25 files). Xenoargh's Rebal replaces 498 vanilla scripts, which had produced 498 MANUAL findings.

- New `lookup <thing> --mod DIR [--top N]`: a query surface over the mod's existing archaeology graph, not a second database. The saved `architecture.json` is used while its file hashes match the mod; otherwise it is rebuilt in memory with the same builder.
  - For a class, id, file or symbol it joins: definitions; references in and out by relation; related classes; lifecycle hooks and registrations; persistent-state candidates; save and probe baseline observations; source/bytecode status; scanner findings; behavior-map entries and their runtime coverage; external-mod references.
  - A class is queried through its aliases: its source file (imports hang off it), the same-named `symbol:` node (mod_info and data references) and its hook nodes.
  - Every item gets an **inspection priority**, an archaeology priority rather than an error score. Each point carries its reason: source/bytecode divergence (only when the mod has both), persistence (+1 unconfirmed, +3 with save/probe evidence, constants excluded), runtime registration, no known reference, external-mod references, findings (MANUAL/REVIEW), missing runtime coverage.
  - `--top N` ranks a mod's classes into a treasure map. On Flu-X it puts the mod plugin and the two unplayed plugin missions on top.
- New `novelty <mod> [--record]`: compares a mod's fingerprint with the corpus in `bridgeforge-state/corpus-fingerprints/` (gitignored). The fingerprint covers:
  - core API classes (members and constants folded into their class, the mod's own classes excluded even inside vanilla packages);
  - lifecycle hooks and registrations;
  - edge structures, with data files reduced to folder and type and jar resources to their top folder;
  - finding kinds;
  - weak ownership (no known reference, unresolved ownership, missing campaign fleet ids).

  `disabled_files/` is ignored. The report counts patterns already seen, unusual structures (seen in fewer than 2 other mods), and new API usages, lifecycle patterns and finding kinds. First corpus of 14 mods: Zorg18 has 92/92 patterns seen; Mirfak has 47 unusual structures and 18 new API classes.

- New `preset-check <bf-test.ps1>`: checks every test preset against the rig's installed mods. Errors: the preset's own mod or a dependency it declares isn't enabled, an enabled id isn't installed, or the folder has no mod_info. Warning: an enabled library that no enabled non-library mod needs, either through declared dependencies (followed transitively) or by referencing its package in sources or jar classes. That keeps optional LunaLib use quiet when a mod really uses it. First run: the `flux` preset still enabled the LazyLib and MagicLib that Flu-X r3 dropped (fixed); five other presets carry a possibly deliberate extra library.
- New `docs-index` command (with `--check`). It regenerates `docs/CHECKS.md` and a new `docs/COMMANDS.md`, which covers every command and nested subcommand with its arguments, notes and help, taken from the real argument parser. `docs/CHECKS.md` gains a *Bug classes* column linking each finding to the `docs/BUG_CLASSES.md` rows that cite it. A ratchet (`tests/untested_checks_baseline.json`, 23 ids today) fails when a new finding id has no test naming it, and when a baselined id gains one, so the list can only shrink. `docs/CHECKS.md` is built from the source with `ast`:
  - every scan finding id (including table-driven ones like `LEGACY_API_RULES` and computed `bundled-{...}` ids), with its classifications and severities (both branches of a conditional), the `module:function` that emits it, the first sentence of its explanation, and the test modules that name it;
  - every `revival-audit` issue id;
  - an index of `scanner.py`'s private helpers with signatures, to reuse instead of re-deriving.

  `tests/test_checks_index.py` fails when either file is stale, so neither can drift. The first index shows which finding ids no test names; for example, the lenient-JSON findings are only tested through the parser's tolerance list.
- Fix: `revival-audit` no longer reads "NOT PERFORMED" as a completed validation. It had reported `plan-validation-state-stale` for honestly unticked plan items (Zorg18 r1).
- Scanner, from Zorg18:
  - New `campaign-fleet-reference-missing` (MANUAL). Campaign spawners that keep variant and wing ids in arrays and pick one at run time are now checked. In any source that uses `FleetMemberType`, a mod-prefixed `..._wing` literal must be a wing, and a literal starting with one of the mod's hull ids must be a variant. Missions keep their own check.
  - `faction-known-lists-missing` drops to low when the faction has no shipRoles and no market evidence: no econ JSON, no Nexerelin faction config, and no `setFactionId`/`createMarket`/`addMarket` beside the faction id in the sources or in the jar's bytecode. It stays high when compiled code without sources could create markets. First sweep: only helper factions dropped (Exigency `mysterious_contact`, FlowerGod `copyplayer`, Zorg18 `zorg`).
  - New `system-generation-unguarded` (REVIEW): `createStarSystem("X")` with no null check on `getStarSystem("X")` anywhere and no memory-flag check around the generator. It rates medium when the generator is named in a ModPlugin's `onGameLoad` (the system is duplicated on every load) and low otherwise. Total conversions and `SectorGeneratorPlugin` replacements are exempt. Zorg18 r2 now has both guards.
  - New `core-campaign-plugin-reregistered` (REVIEW/low): a mod that registers vanilla's `CoreCampaignPluginImpl`, which vanilla's SectorGen already registers (RC8 `SectorGen.java:168`), so each new game keeps a duplicate core plugin in its save. It's a 0.6-era template line. Total conversions and `SectorGeneratorPlugin` replacements (Vacuum) are exempt. First sweep: Zorg18 only.
  - `hard-coded-campaign-system-reference` is SAFE/low when the lookup is null-checked, inline or through the variable it is assigned to (Flu-X `radikius`, Zorg18 `askonia`, Arkgneisis `Anargaia`, Broken-Star `Danai`). Unguarded lookups stay REVIEW/medium.
- Fix: `translate-apply --out` makes its own copy writable. `copytree` kept the read-only attribute of Mirfak's source files, so writing the translation failed half-way. The source keeps its attributes.
- Scanner (P13), three more checks from the Chinese mods:
  - `non-ascii-identifier` flags spec ids (CSV `id`, `hullId`, `skinHullId`, `variantId`, `.wpn`/`.proj`/`.faction`/`.system` `id`) with non-ASCII characters. Prose spilled into an id column is left to `csv-row-extra-columns`.
  - `non-ascii-file-path` flags shipped file names with non-ASCII characters.
  - `data-file-not-utf8` flags data files that aren't valid UTF-8, with the line and the likely encoding (GB18030 or CP-1252).
  - `csv-fullwidth-number` (SAFE) flags CSV cells that are numbers written with full-width digits or punctuation (`１５００`, `0。5`); prose with Chinese punctuation is ignored.
  - `shippable-work-file` now also lists archives (`.rar`, `.7z`, `.zip`) and Windows shortcuts (`.lnk`, `.url`); Omega-Trauma ships both.

- New `behavior-decide <discovery_dir> <decisions.json>`: applies written decisions (select by risk/unknown/behavior ids, lifecycle, subsystem or entry-point prefix; status, why, evidence, by, on) and writes `risks.decided.json` / `unknowns.decided.json` for `release-behavior-evaluate`. The generated maps are never edited. A decision that selects nothing is refused as stale, so regenerating the maps can't silently drop one. Exit 1 while HIGH risks or unknowns are still open. First used on Flu-X: 38 of 42 unknowns decided; the 4 mission-plugin unknowns and 4 HIGH risks wait for the mission live test.
- Scanner: `rules-condition-merged-lines` flags a rules.csv condition where two lines were glued together (`$faction.id == infected$faction.hostileToPlayer`), so the rule never fires. Vanilla RC8 has 0 such rules in 11,107. `rules-condition-unknown-faction` (needs `--vanilla-core`) flags `$faction.id ==` naming a faction neither vanilla nor the mod defines. Found in the original Flu-X greetings, including one copied from Templars.
- Fix: archaeology no longer reads class declarations out of comments. Flu-X's `// Only class allowed to import exerelin.*` produced a fake class `allowed`. The scanner's own-class index had the same bug.
- Fix: `archaeology --output <discovery>/archaeology` no longer nests a second `archaeology/` folder, which had left the old maps in place and stale (Flu-X). The discovery folder is still the documented argument.
- Scanner: `jar-entry-unreadable` names jar entries that fail their CRC or can't be decompressed, and the rest of the jar is still scanned. Previously a single bad entry turned the whole jar into `unreadable-jar` (the Chinese Nightcross jar). Every entry is now read, so resource files are checked too.
- `revival-audit`: new WARNING `dependency-claim-stale` when the report's DEPENDENCY CHECK calls a library (LazyLib, MagicLib, GraphicsLib, Nexerelin, LunaLib) declared but mod_info.json doesn't declare it. Clauses that call a library optional are ignored. Found on Flu-X after its unused libraries were dropped.
- Releases and copy-drift never include OS/VCS litter: `Thumbs.db`, `desktop.ini`, `.DS_Store`, `__MACOSX/`, `.git/`, `.svn/`, `.idea/`, `.vscode/`. New scanner check `shippable-work-file` (REVIEW) lists editor and work files that would ship (`.psd`, `.xcf`, `.kra`, `.blend`, `.tmp`, `.orig`, `.old`, `.log`, `*~`, `.swp`, `.rej`, `.diff`, `.patch`).
- Scanner (P13): `player-text-non-english` counts CJK text in data files outside comments, per file; `translate-check` also covers jar strings. `design-type-color-duplicate-key`, `design-type-color-unused` and `design-type-without-color` (the last needs `--vanilla-core`) check that designTypeColors keys match the tech/manufacturer text exactly, counting vanilla's keys. Starsector's `#` comments are honoured.

- New `translate-export` / `translate-apply` / `translate-check` commands (`bridgeforge/translation.py`) for mods whose player-visible text isn't English. They read Starsector's own lenient formats directly, with no input normalisation:
  - CSV cells by raw span
  - JSON-like strings and keys, with their paths, through `#` and `//` comments, single quotes and barewords
  - loose Janino `.java` scripts outside `src/`
  - jar string constants (CONSTANT_String → Utf8)
  - prefill from a zh/en translator record (`--record`) or an English copy of the mod (`--reference`: CSV row+column, JSON path, and jar constants when the class layout matches)
  - apply refuses changed sources, checks placeholders (`%s`, `$vars`, `\u0001`), edits only each value's span, and re-verifies CSV shape, JSON parsing and class parsing
  - `translate-check` reports leftover CJK and designTypeColors keys that no tech/manufacturer uses
  - jar entries with bad CRCs are reported, not fatal
  - `translate-tm` writes a translation layer as Project Go (SSMT) translation memory, for `ssmt tm import <db> json <file>`. English recovered from the original author is marked `AUTHOR_LOCALIZATION`; our translations are `AI_TRANSLATED`. Verified on Nightcross: 1,035 entries imported into a Project Go database, passed `tm integrity`, and exported back identical.
  - `$variable` placeholders are ASCII-only. Python's `\w` also matches CJK, so a memory key glued to Chinese text (`$LTHS_Person1标记的NPC…`, Mirfak's rules notes) had swallowed the sentence into one "placeholder" that no translation could keep.
  Built for the 2026-09-13 Chinese intake (Nightcross, Mirfak Parcel Service, Blackrock CN), where Project Go's strict parsers and partial coverage fell short.
- `_parse_json` now accepts the remaining org.json leniencies seen in that intake: leading-zero and leading-dot numbers (`098`, `.7`), and data after the root value, taking the first value as the game does. New findings:
  - `json-lenient-number` (SAFE)
  - `json-trailing-brackets` (SAFE)
  - `json-content-after-root` (REVIEW): keys after an early closing brace never load; Blackrock's `br_consortium.faction` loses its `factionDoctrine`
  All 19 Mirfak and Blackrock files that failed to parse now parse.
- Scanner false positives fixed:
  - `.wpn` / `.variant` / `.ship` specs are keyed by their declared id, not their filename. Nightcross's `naai_mare_center.wpn` declares `naai_mare_deco`, which is registered.
  - `csv-row-extra-columns` now separates spilled content (MANUAL/high) from empty spreadsheet padding (SAFE/low).
  - `undeclared-library-dependency` recognises `isModEnabled` guards in bytecode, for jar-only mods, not just in source.
  - `loose-script-janino-risk` skips loose scripts whose class is also in a loaded jar. The game never compiles those ("already loaded (perhaps from jar file) ... skipping compilation"). They are reported once as the new `loose-script-shadowed-by-jar` (SAFE): Mirfak ships most of its hullmods both ways.
  - With `--vanilla-core`, a local `.wpn` that overrides a vanilla-registered weapon (Blackrock's `blinker_green`) is no longer also reported as `local-weapon-spec-unregistered`; `vanilla-path-shadowing` already reports the override.
  - `external-mod-api-import` ignores imports of the mod's own classes, even in a library-named package. Blackrock ships its own `data.scripts.util.AnamorphicFlare` / `BRDYMulti`, and `data.scripts.util` is MagicLib's legacy prefix.
- `scan --output` help now says it is an output folder.
- Nightcross (English mod shipped as a Chinese re-translation): English fully restored into `working` from the translator's own record, via Project Go plus a finishing pass (861 more strings: 530 jar constants, 331 data values). Its three required libraries are now declared in `mod_info.json`. Build tag Nightcross Armory [BF r1]; synced to the rig. `bf-test.ps1` presets `nightcross` / `nightcross-nex`.

- Live run EX-7c confirmed EXI-EVENT-01 fixed on Exigency [BF r3]. Flying an Exigency destroyer past an Exigency fleet showed the "caught" message and "Relationship with ExigencyCorp reduced by 20 (hostile)". Exigency EX-7 now passes, along with EX-B5 (Nex Corvus, scenario PASS) and EX-B6 (Nex random sector, clean).
- Live run EX-7b confirmed EXI-FLEET-01 fixed. Exigency fleets spawn from the Tasserus anomaly, and probe 0.2.1 counted 21-23 of them.
- Exigency fix for EXI-EVENT-01 (live run EX-7b). The illegal-tech event detected Exigency hardware in the player's fleet but applied its reputation penalty inside a `reportEventStage` delivery script, and that call does nothing in 0.98a. The penalty now runs directly, with a campaign message ("An ExigencyCorp fleet has identified restricted Exigency technology in your fleet."); RC8's reputation plugin posts its own notice of the change. The recompile kept the jar's class names (`$1`/`$2`/`$3`/`$Offense`). Backup `EXI.jar.pre-event-fix.bak`. Build tag Exigency [BF r3].
- New check `legacy-event-report-noop` (MANUAL) flags calls to `SectorAPI.reportEventStage` in jars and source. A sweep found Exigency's event and FlowerGod's `FG_PersonBountyEvent`; FlowerGod's is still to be reviewed.
- Probe 0.2.1: the known-lists and fleet-count checks now include the tested mod's own factions even when they own no markets (PRB-FACTION-01). `probe-config` writes a new `factions` config key, read from the mod's `data/world/factions/*.faction`. Those counts are logged as INFO, because contact or story factions may field no fleets. Market-owning factions keep WARN at 0 fleets. The stock check also skips each market's storage tab, which is always empty for the player (PRB-STORAGE-01).
- Exigency fix for EXI-FLEET-01, "no fleets in Tasserus" (live run EX-7). Exigency's attack and defense fleet managers, and its random missions, build fleets from a bare `createMarket()` market. RC8's `FleetFactoryV3` scales fleet size by that market's combat fleet-size stat, which is 0 on a bare market, so every fleet came out empty and vanished, with no error. The shared revival adapter `exigency_FleetParamsCompat` now gives such markets what vanilla gives its own no-market fallback: fleet-size multiplier 1 and quality 0.5. Real markets such as Avesta are untouched. Only that one class changed in `jars/EXI.jar` (backup `EXI.jar.pre-fleetsize-fix.bak`). Build tag Exigency [BF r2].
- New check `fleet-source-bare-market` (REVIEW) flags fleets built from a bare `createMarket()` source when the same tier (jar or source) never sets the fleet-size multiplier. It flags the pre-fix Exigency jar (4 classes) and passes the fixed one. It also flags FlowerGod's vendored `FleetFactoryV2_FG`, which is still to be reviewed.
- The probe mission's `icon.jpg` is vanilla art (Fractal Softworks), so the public repo no longer carries it. Both copies are gitignored. `build-probe-mod --install-release` copies it from `--core` (`data/missions/afistfulofcredits/icon.jpg`), and without it the release fails with a clear error instead of shipping a mission that Fatals at startup.
- Live run SK13-1e confirmed SEEKER-PERSONALITY-01 fixed on Seeker [BF r3]: triage FATAL=0, MOD-ERROR=0, no `getPersonality` NPE. Live runs FLX-R4b (Nexerelin Corvus: Radikius generated once, Infected fleets normal) and FLX-R5 passed, so Flu-X has now passed FLX-R1..R5.
- `log-triage` now files RC8's own `Weapon [lightmortar_fighter] from weapon_data.csv not found in store` warning as known noise. Vanilla keeps a `#`-named row with no `.wpn` file, so every run logged it and it showed up as an unexplained OTHER event.
- SEEKER fix for SEEKER-PERSONALITY-01, a Fatal on deploy in five SEEKER missions (live run SK13-1d). The missions gave enemy captains the 0.6-era personalities "suicidal"/"fearless", which RC8 lacks, so the personality stayed null and the ship AI crashed. The five `MissionDefinition` classes now use "reckless", changed by a same-length constant-pool edit in `jar/SEEKER.jar` with no recompile; the other 122 jar entries are byte-identical. Build tag Seeker [BF r3].
- New check `personality-id-unknown` (MANUAL) flags `setPersonality` ids RC8 doesn't define, in jars and in source. Ids a mod adds in its own `data/characters/personalities.csv` count as valid (Vacuum). A sweep of every working copy found SEEKER's 5 classes and nothing else. Flu-X's "The infected are fearless" briefing line is correctly ignored.
- `log-triage` names this crash: new FATAL rule "Null officer personality (unknown personality id)".
- `bf-test.ps1` gains a `flux-nex` preset (Flu-X plus Nexerelin) for FLX-R4. Live runs FLX-R1..R3 passed with no issues.

- The probe combat mission no longer deploys wreck-only hulls (PRB-DEBRIS-01): hulls whose `ship_data.csv` designation is Debris, Wreck, Hulk or Fragment. SEEKER's 13 "Debris" hulks were disabled on arrival and pushed real hulls (ART_armor, SKR_clipper, CIV_titanic) out of the battle.
- Live run SK13-1c confirmed SEEKER-DEATH-01 fixed (the Betelgeuse shatters once, with no slowdown) and the pirate spawn sized correctly (12 ships, ~120 FP).

- SEEKER fix for SEEKER-DEATH-01, the Betelgeuse death slowdown (live run SK13-1b). `ART_organicHull` ran its death effect every frame on the persisting wreck, spawning 3 debris ships and 15 projectiles each frame. It now runs once per ship, guarded by the ship's custom data. The class was patched into `jar/SEEKER.jar` the same way as SEEKER-STATIC-01.
- New check `hullmod-instance-state` (REVIEW) flags hull mods that keep mutable instance fields, which are shared across every ship with that hull mod. It works on jars or source.
- Fix the probe's `spawn-fleet` sizing (PRB-FLEET-02). It stops at the requested fleet points via `getFleetPoints()`; before, 120 FP produced a 40-ship fleet.

- Fix `copy_drift` ignoring jars outside `jars/` (BF-DRIFT-01). It now also collects every jar `mod_info.json` declares. SEEKER's `jar/SEEKER.jar` had never been compared or synced, so drift reported PASS while the rig ran an old jar, and a `release` would have shipped SEEKER without its code.

- SEEKER fix for SEEKER-STATIC-01, the first real mod crash found by a live run (SK13-1).
  - `ART_thrusterRotation` and `ART_shockwave_weaponGlow` kept per-weapon state in `static` fields shared across every copy in a battle. Vector-cruiser debris spawned mid-battle overwrote them, and a living cruiser then read a ship with no system, which was a Fatal NPE.
  - The fields are now instance fields, `getSystem()` is null-checked, and the glow effect skips ships lacking their gun or beam.
  - The two classes were recompiled from the jar's own decompiled source and swapped into `jar/SEEKER.jar` surgically; all other entries are unchanged, and the pre-patch jar is kept as `SEEKER.jar.pre-static-fix.bak`.

- Fix the Vacuum bounty-board dialog lock (VAC-DIALOG-01, player report). The revival's station options re-populated the menu with `FireBest PopulateOptions`, so only one options rule ran and Leave could disappear. Both rows now use `FireAll PopulateOptions`, as vanilla does everywhere. Vacuum's build tag is bumped.
  - New check `rules-firebest-populate-options` (MANUAL) flags this in any mod's `rules.csv`; Vacuum was the only mod affected.
- SEEKER and Flu-X pulled back from `Done/` for re-processing (owner, 2026-09-13), logged in `In operation/_REORG_2026-09-13_done-pullback.json`. SEEKER's working copy is now `In operation/SEEKER/working`.

- New check `weapon-effect-static-combat-state` (MANUAL) from live run SK13-1, SEEKER's first real crash found by a live run.
  - It flags per-weapon plugin classes (`EveryFrameWeaponEffectPlugin`, `OnFire`/`OnHit` effects) that keep a ship, weapon, engine controller, system or projectile in a `static` field, in loaded jars or in source.
  - SEEKER's `ART_thrusterRotation` shares `static ShipAPI ship` across every weapon copy, so Vector-cruiser debris spawned mid-battle made a living cruiser read a ship with no system, which is a Fatal NPE.
  - The class-file parser now records the superclass, interfaces and field flags.
- `log-triage` classifies an exception escaping `CombatMain` as FATAL ("Combat loop exception"). It had shown as MOD-ERROR, although the game shows a Fatal dialog.
- Fix the probe's `spawn-fleet` setup (PRB-FLEET-01). It asked factions for role `"combat"`, which doesn't exist, and now tries `combatSmall`/`Medium`/`Large`/`Capital`.

- Fix `save-content` false failures found by live run PRB-2: 50+ false "missing" ids on a healthy Exigency save.
  - Wing ids now come from `wing_data.csv`, not variant file names.
  - Faction relation keys (`exigency_hegemony`…) are skipped.
  - A mod-prefixed string counts as MISSING only inside real data-id lists: known lists, hullmods, wings, fleet-member variants. Elsewhere, for example runtime-created market ids, it goes to a new `unattributed_prefix_matches` list and doesn't fail the check.
- Fix `save-diff campaign.xml campaign.xml.bak` comparing a file with itself. An explicit `campaign.xml*` path is now used as given.

- Fix the probe's planet check reporting every planet as a failure (PRB-PLANET-01). It looked types up with `getSpec(PlanetSpecAPI.class, …)`, which never resolves them. It now checks each planet's type against `getAllPlanetSpecs()`, logs FAIL only for genuinely unresolved types, and ends with one summary line instead of one line per planet.
- First fully working live run (PRB-1c): the campaign checks ran, 12 real Exigency ships deployed with no Nebulas, and the `avesta-near` scenario passed. The clock timestamp was logged as `-55661260032000`, confirming PRB-CAMPAIGN-01's negative-timestamp cause.

- Fix fighter hulls being deployed as ships in the probe combat mission (PRB-FIGHTER-01). Exigency's Tarujan, Azata and Naxos have blank `ship_data.csv` hints, so the probe treated them as ships, and the game swapped in a vanilla Nebula starliner. The probe's hull list now also excludes any hull whose `.ship` file declares `hullSize: FIGHTER`.

- Fix the probe's combat logging (PRB-COMBAT-01). The first successful run logged only START and END: ships spawn after the plugin's `init()`, so the deployment and captain-personality checks saw no ships.
  - Each ship is now logged the first time a combat frame sees it, with a `combat-summary` count at the end.
  - The campaign script logs `campaign-armed` on its first tick, so a log shows whether the check window was ever reached.
- Fix the campaign probe never running its checks (PRB-CAMPAIGN-01). It used `startTimestamp < 0` as "not started", but campaign clock timestamps can be negative, so it re-armed every frame (1,519 `campaign-armed` lines in one session). It now uses a boolean, and the heartbeat records the clock timestamp.

- Fix the third live-run failure (PRB-COMMON-01): the probe stayed switched off because Starsector appends `.data` to common-file names.
  - `probe-config` now writes `bf_probe_rig.data`, `bf_probe_config.data` and `bf_probe_profile.data`.
  - A new test pins each on-disk name to its Java `ProbeFiles` name plus `.data`.

- Fix the second live-run crash (PRB-MISSION-02). The game compiles loose scripts with Janino, which ignores generics, so the probe mission's for-each over `Map.Entry<String, String>` failed as Object → String.
  - The mission now iterates with a raw iterator and explicit casts, the way vanilla loose scripts do.
  - A new scanner check, `loose-script-janino-risk` (REVIEW), flags typed for-each loops, diamonds and lambdas in loose `data/**/*.java` files.
  - `log-triage` now classifies Janino compile errors and `Error loading [class]` failures as FATAL; before, they showed as FATAL=0.

- Fix the first live-run crash (PRB-MISSION-01). The probe's combat mission shipped without `mission_text.txt` and an icon, which is a Fatal dialog before the main menu.
  - The mission now ships all four files every vanilla mission has.
  - A new scanner check, `mission-required-file-missing`, flags any listed mission missing a required file or its declared icon.
- `rig-doctor` no longer compares the revived working copies with a historical reference rig. It had suggested a `prepare-test --sync` that would overwrite the original mod there. By default it now compares only the mods installed in the rig being checked (Vacuum has its own rig), and explicit `--working` entries are still always checked.

## 0.2.0 — 2026-09-12

Everything landed since the `v0.1.0-alpha.1` tag. The tool and
`bridgeforge-probe` report version `0.2.0`. This tool release does not certify
individual mod revivals, historical runtime behavior, or save compatibility.

- Complete P12C Vacuum layout migration with before/after byte and link evidence.
  Retain the earlier modified attempt and pre-carrier ZIP, correct only the rig
  JDK path and working-copy junction, and keep probe/report/live gates explicit.

- Implement P12B dry-run-first guarded `promote`, staged package identity checks,
  per-release reports, recoverable prior-release retention, and publication rollback.
  Preserve declared live-test requirements. Bundle release policy in installed
  packages and fail closed on missing or malformed policies.

- Implement P12A source-preserving ZIP `intake`, deterministic declared-evidence
  `board`, optional generated status files, and read-only rig-doctor layout warnings.
  Intake never replaces existing mod folders or approves a revival plan; unknown
  test/risk evidence remains explicit. Harden portable ZIP paths/collisions and
  retain empty upstream directories. Promotion/release hygiene remain separate.

- Implement P11 tool hygiene: read-only `who-locks` and rig-doctor process-path
  checks, Windows Restart Manager diagnostics, declared psutil dependency, and
  PID/start-time-scoped interruption cleanup in the versioned `tools/bf-test.ps1`.
- Guard the six-job CI suite against checkout/probe-release end-state drift;
  add resolved-temp-path fixtures and move checkout/setup-python to Node24.

- Implement the offline portion of roadmap P10 reference rigs.
  - Add `rig-create` manifests with core/JRE hashes, bundled Java metadata, run command, save location, and an explicit unprovable-isolation limitation.
  - Teach `rig-doctor --reference-manifest` to validate historical rig identity/version while skipping the incompatible RC8 probe.
  - Add five evidence-gated `era-*` compatibility sets; their installer accepts a verified `--reference-manifest` without weakening the normal junction guard. Add `save-baseline` conversion of old-game saves into D2 no-verdict observations.
  - Keep the Exigency and 0.8.1a live pilots separately gated on dedicated-install identity, authoritative dependencies, and observed runtime evidence.

- Implement roadmap P9 v2 stages D0-D6 as an interruption-safe behavior-discovery pipeline.
  - Add deterministic `archaeology`, `behavior-map`/`risk-register`, no-verdict `probe-baseline`, `hypotheses --tests`, `behavior-diff`, `release-behavior-evaluate`, and counts-only `coverage` commands.
  - Add the `expect add|approve|retire|check` decision lifecycle with required RISK/HYP/TEST breadcrumbs and recoverable last-edit backups.
  - Dossier presentation now includes architecture, behavior, risk, unknown, coverage, and recommended-test sections.
  - CLI release packaging now requires D5 behavior evidence and can block on unresolved deltas, open HIGH risks, preserved unknowns, or invalid expected changes; approved changes are grouped by build in release notes.
  - Exigency and SEEKER D0/D1 pilots are kept under ignored artifact storage; they do not modify source mods or completed releases.
  - Align runtime `bridgeforge.__version__` with the `0.2.0` package metadata so generated evidence records the correct tool version.

- Fix the CI failures of the 0.2.0 push.
  - `test_prepare_test` imported the Windows-only `_winapi` unguarded, which broke Linux.
  - The boot-test launch and matrix tests are now Windows-only, since they launch a `.bat`.
  - Five tests now resolve their temp dirs, because GitHub's Windows runners use 8.3 short paths (`RUNNER~1`).
- `test_probe_mod_build` no longer deletes the real `probe-mod/releases/bridgeforge-probe` copy that `probe-config --install` ships. It parks and restores it.
- `rig-doctor` finds working copies by the folder convention (`In operation/<Mod>/working`, then `Done/<Mod>/<release>`) instead of a hard-coded list. The test rig is now `In operation/_rig`.

The probe gained `ProbeSetup` and `ProbeProfile`. Its `BF-PROBE|0.2.0|…` lines
show which probe build produced a log.

- `log-triage --mods-dir <mods>` (with `--all-mods` for a log from another mod list) names the mod whose loaded jar threw each exception.
  - Each exception gets `suspect`, the mod closest to the throw, and `involved`, every mod on the stack. The attribution summary counts exceptions per suspect.
  - Built for the SEEKER/AI Tweaks NPE (SK-13) and for foreign modpack logs.
  - The package fallback uses only a class's own package, only when a single mod owns it, and never the shared `data.*` loose-script packages, which misattributed Exigency frames to SEEKER.
- Add `bootstrap <mod_dir>… --vanilla-core <core>`: writes a scan baseline (`bridgeforge-state/baselines/<mod-id>.json`, kept unless `--overwrite`) and records the current build manifest for each mod, so `test-plan` and `release` work immediately. Nothing is written inside mods.
  - `build-tag --record-only` records the manifest for the current build (`r0` if untagged) without bumping.
- Add editable probe setup profiles (P3c-1): Notepad-friendly `.txt` files.
  - Line forms: `rep F = L`, `credits = N`, `ship V xN`, `spawn F FP`, `jump S` and `apply = once-per-save|every-load`, with `#` comments and a leading `-` to disable a line.
  - Wired as `probe-config --profile NAME|PATH`, with bundled `exigency-rep`, `seeker-betelgeuse` and `flux-basic`.
  - The profile is written to the rig as `saves/common/bf_probe_profile`. The probe re-reads it at every campaign load, and when present it replaces the config's setups.
  - A leftover profile is retired to `bf_probe_profile.prev` when a later `probe-config` has none, so it can't silently override that run's `--setup` list.
  - The probe jar now has 16 classes and remains sandbox-clean.

- Add `rig-doctor <rig>`: pre-flight checks before a test session. Each problem comes with the command that fixes it, and it exits 1 on any FAIL.
  - Checks: the `starsector-core` junction, no rig game running, the probe installed and matching its release copy, every enabled mod resolving (dependencies and base `gameVersion`), and working-copy drift for the 9 known mods (from `default_working_copies`).
  - `--real-install` confirms the real install's saves are untouched, compared with a listing recorded once by `--write-saves-baseline` in the gitignored `bridgeforge-state/`.

- Add `test-plan <mod> --since rN` (P5): lists the features and minimal live tests to re-run for what changed since a build tag.
  - Changed files map to features (markets and fleets, ship systems, new game, refit, combat, scripted, text, launcher) through a data-driven rules table.
  - It returns the matching probe assertions and `LIVE_TEST_INSTRUCTIONS.md` test IDs.
  - `build-tag` and `prepare-test --bump` now record a per-tag file hash manifest by default (`--no-manifest` to skip). Manifests are stored outside the mod, in `bridgeforge-state/build-manifests/` (gitignored).
- Add `perf-gate` (P6): ingests SPW's `performance-report.json` at file level, counts log spam per mod, and gates against owner thresholds. It is report-only until thresholds are set.
- Dossier gains `--save` (runtime footprint: live classes, scripts, factions and markets; P3b-J) and `--perf` / `--perf-mod-prefix`.
- Add `docs/BUG_CLASSES.md` (P7): 14 live-found bug classes, each with its check, probe assertion or test.
  - A registry test fails if a listed check id stops existing.
  - `AGENTS.md` now requires every live finding to close with a check, a probe assertion, a test or a written reason.
- Add `release` (P8, plus the P3b-M save-corpus gate). It is a dry run by default; `--apply` writes only when every gate passes.
  - Gates: no new MANUAL findings against the baseline, jar-audit against the original, a build tag present, copy-drift, a save-corpus re-check and a licence policy (`bridgeforge/release_policy.json`; Exigency is `local_only`).
  - Output: a forward-slash zip and the `Done/` layout, with a release note built from the build manifests.
  - Jars in `jars/` that `mod_info.json` doesn't load are listed (`excluded_unlisted_jars`) and never shipped. This was found in Omega-Trauma, whose `jars/` holds three unloaded `Omega_Psychasthenia_old*.jar` leftovers.

- Add read-only save tools (roadmap P3b A/E/F/G/H/I/L).
  - `save-inspect`/`save-diff`: tracked mod state (e.g. Avesta's `waypoint`/`progress`/`loitering`), known-list sizes and per-mod object counts, compared across two saves. The diff matches objects by path, because XStream's `z=` ids are not stable between saves.
  - `save-scripts`: flags a mod script or listener registered more than once on the same holder.
  - `save-growth`: object and size growth across a save chain.
  - `save-provenance`: which mod versions and BF build tags made a save, compared with the working copies (`STALE_BUILD`).
  - `save-content`: the data ids a save stores as strings, checked against the build plus vanilla.
  - `save-removal`: internal only.
  - `save-summary`: a redacted, shareable summary with no player data.
  - Shared streaming reader: `bridgeforge/save_reader.py`.
  - Validated on real Exigency and SEEKER rig saves.
- Add `save-snapshot {tag,list,restore}` (P3b-D): rig-only save copies with a hash and build-tag manifest. Restore never overwrites without `--replace`, and never touches `saves/common`.
- Add `probe-config --setup` (P3b-C): `rep:`, `credits:`, `ship:`, `spawn-fleet:` and `jump:`.
  - The probe mod's new `ProbeSetup` applies each setup once per save through the public API.
  - RC8 has no public `FleetFactoryV3`, so fleets are built with `createEmptyFleet` plus `pickShipAndAddToFleet`.
  - The probe jar now has 15 classes and remains sandbox-clean.
- Add `scenario {list,plan,check}` (P3b-K), with bundled scenarios `avesta-near`, `betelgeuse-damaged` and `nex-corvus-day1`, each listing its expected probe and save results.

- Correct the `gameVersion` rule. The Starsector launcher matches on the
  **base** version (`0.98a`), not the release candidate: LazyLib, LunaLib
  and Console Commands (`0.98a-RC5`) and MagicLib (`0.98a-RC7`) all loaded
  and ran in an RC8 test rig.
  - `mod-info-game-version-inexact` now fires only when the base version
    differs (e.g. `0.97a` against an RC8 target), at high severity with an
    accurate explanation. An older RC of the same version is no longer
    flagged.
  - `compat-set install`'s gameVersion warning follows the same rule.
  - This replaces the earlier "exact RC match or the launcher silently
    unchecks the mod" assumption.
- Add the standard compatibility pack (roadmap P4).
  - `bridgeforge compat-set install <set> --runtime <rig> --source-mods <dir>
    [--dry-run] [--json]` installs a named mod set from
    `bridgeforge/compat_sets/standard.json` into an isolated rig:
    - `libs`: LazyLib, MagicLib, LunaLib, GraphicsLib (`shaderLib`).
    - `standard`: the libs plus AI Tweaks, Nexerelin (recorded as needing
      MagicLib for new-game generation), Ship/Weapon Pack, Industrial
      Evolution, Unknown Skies and Tahlan Shipworks.

    It copies only missing or drifted files, never copies rig → source, and
    refuses a rig without a junction.
  - `bridgeforge boot-test --mods … --pack standard` runs a two-leg matrix
    (the target with its libs, then the target plus the whole set) through
    `boot_test.run_boot_matrix`. The verdict is `PASS`, `FAIL_ALONE`,
    `FAIL_WITH_PACK_ONLY` (the interaction class behind this week's
    SEEKER/AI Tweaks and Nexerelin/MagicLib crashes) or `SUSPECT_FATAL_DIALOG`.
- Polish `bridgeforge dossier`:
  - `open_questions` leaves out retain-unchanged and informational findings
    (SAFE or info severity, plus a documented noise-id set such as
    `non-strict-json-trailing-comma`), which stay in the parts.
  - A finding id repeated across ≥3 files collapses to one line with a count
    and a file sample.
  - The index Markdown renders as readable prose and tables, not Python
    reprs.
  - `external-mod-api-import` now carries the real importing file and line,
    not "unknown location".
  - Real effect on Legacy of Arkgneisis: index 25.5 KB → 16.0 KB, open
    questions 62 → 21.
- Add `bridgeforge save-compat <save> <mod_dir> [--vanilla-core] [--compare-old
  X --compare-new Y] [--json]` (roadmap P3b-B, `bridgeforge/save_compat.py`).
  It checks whether an existing save's referenced mod classes are present in
  the build's loaded jars (`LOADS`/`WILL_FAIL`/`UNKNOWN`), reading the save as
  a stream. It resolves XStream's forms verified against real rig saves:
  simple-name element tags, outer+inner concatenation for aliased inner
  classes, and dotted FQNs with `_-` or a literal `$`. Vanilla's short `cl=`
  aliases are never attributed to a mod. `compare_builds` narrows
  `jar-audit`'s removed-class list to the classes a specific save needs. On a
  real Exigency save it reports `LOADS` (14 classes referenced, 0 missing).
- Add `bridgeforge-probe` (roadmap P3): a rig-only in-game evidence-tier-T2
  probe mod (`probe-mod/`), public API only, built with SPW's Tick Marker
  recipe (`javac --release 17` against `starfarer.api.jar`). It does nothing
  unless a `bf_probe_rig` common-file marker is present. The campaign probe
  (an `EveryFrameScript` added from both `onGameLoad` and
  `onNewGameAfterTimePass`, first run after ~1 in-game day via
  `CampaignClockAPI.getElapsedDaysSince`, then every `campaign_interval_days`)
  checks ring-band/orbit finiteness, faction known-list emptiness, submarket
  stock after `updateCargoPrePlayerInteraction()`, per-faction fleet
  presence, tracked custom-entity positions, and planet spec resolution
  (`PlanetSpecAPI` — `StarGenDataSpec`/`PlanetGenDataSpec` are not public in
  this build). The combat probe is a mission (`bfprobe_combat`, a loose
  `MissionDefinition.java` compiled by the game like a vanilla mission) that
  deploys the target mod's hulls alternating on both sides up to a cap, logs
  deployment and a captain-personality WARN (the SK-13 class), lets AI fight
  for a configured duration, then calls `CombatEngineAPI.endCombat`. Every
  result is both a `BF-PROBE|<version>|<check>|<status>|<subject>|<detail>`
  log line and a JSON line appended to a `bf_probe_report` common-file; every
  check is wrapped in try/catch(Throwable) so one broken check never stops
  the rest. `bridgeforge/probe_mod_build.py` compiles and packs the jar
  deterministically (fixed-timestamp `zipfile`, no `jar` tool); a jar-audit
  reuse in `tests/test_probe_mod_build.py` proves it references no
  `java.lang.reflect`/`java.io.File`/`java.nio.file` symbol. `bridgeforge
  probe-config <mod_dir> --runtime <rig_dir> [--install]` builds the config
  from the mod's hull/variant inventory and writes it plus the rig marker
  into `<rig_dir>/saves/common/`, refusing unless `starsector-core` is a
  junction/symlink. `log-triage` now parses `BF-PROBE` lines into a `probe`
  section (counts by status/check, plus the FAIL/WARN list). The save-round-trip
  spike found no public API or Console Commands trigger for a save/load;
  that stays `MANUAL`/T3 (see `probe-mod/README.md`).

- Variant checks now honour a weapon's `.wpn` `mountTypeOverride` (e.g. an
  ENERGY weapon with `HYBRID` fits BALLISTIC slots), and count fighter bays
  added by hull mods (`converted_hangar` +1, whether built in or installed by
  the variant). Found by triaging Legacy of Arkgneisis from its dossier: 16
  false slot mismatches (`loa_flashlight`) and 4 false wings-exceed-bays
  (`loamtp_thatcher`) disappeared, leaving the one real bug (a Vulcan in an
  ENERGY slot on `loa_buffalo_ars_basic`).
- Add `bridgeforge dossier <mod_dir>` (roadmap P2): a deterministic,
  size-capped triage packet for a reviewing agent. It writes a small index
  (`dossier.json`/`.md`) with identity and build tag, an inventory (hulls,
  weapons, wings, systems, factions with known-list sizes, custom planet/star
  types, created star systems, jar classes), all open questions, optional
  `jar-audit`/`copy-drift`/`log-triage` summaries, and a manifest. Findings go
  into numbered parts (`dossier.part-NN.json`/`.md`), each under `--max-kb`.
  Parts are ordered MANUAL > REVIEW > UNKNOWN > SAFE, grouped by file, and
  carry context snippets and whether a `bridgeforge fix` fixer exists. The
  size cap **splits, never truncates**; only a single oversized finding's
  snippet is trimmed, and that is recorded. `--baseline` limits the dossier to
  new findings. It refuses to write its default output into `In operation`
  or `Done`.
- Fix `data-class-reference-missing` for `rules.csv` commands: vanilla keeps
  rule commands in `rulecmd` sub-packages too (e.g.
  `rulecmd.salvage.AddBarEvent`), so a bare command now resolves by simple
  name against any vanilla class under a `.rulecmd.` package. Real false
  positive: Legacy of Arkgneisis's `AddBarEvent`.
- Add `bridgeforge/boot_test.py` (`run_boot_test`), a headless boot test for
  an isolated Starsector rig. It refuses when `starsector-core` isn't a
  junction or symlink (save isolation; NTFS junctions are detected via the
  reparse-point attribute), or when a java.exe under the rig is already
  running (matched by executable path, not name). It backs up and restores
  `enabled_mods.json`, launches through a fully quoted `cmd /c` bat path, and
  polls for the main-menu marker. The result is PASS, FAIL, or
  `SUSPECT_FATAL_DIALOG` (process alive, no menu, since Fatal errors show only
  as a modal dialog). It then terminates the process tree and runs
  `log-triage`.
- Add variant validity checks with skin-aware hull resolution, skipping
  fighter-size hulls: `variant-wings-exceed-bays`, `variant-op-over-budget`
  (tolerance `max(3, 5% of OP)`), and `variant-weapon-slot-mismatch`.
- Add `description-missing` (falls back to vanilla's `descriptions.csv`, read
  leniently because it isn't valid UTF-8) and `asset-reference-missing`.
- Fix `data-class-reference-missing` so it resolves vanilla loose scripts
  under all of `data/**` (not only `data/scripts`), using each file's own
  `package` line when present.
- Add `bridgeforge fix <mod_dir> --finding ID [--apply] [--json]`
  (`bridgeforge/fixers.py`): SAFE, mechanical, surgical-text fixers for eight
  finding ids (`wing-role-assault-removed`, `mod-info-game-version-inexact`,
  `csv-row-extra-columns`, `csv-missing-design-type-column`,
  `procgen-planet-row-missing`/`procgen-star-row-missing`,
  `faction-known-lists-missing`, `mod-info-triage-banner`); any other id is
  refused with the supported list. Dry-run (default) prints a unified diff
  per file and never writes; `--apply` writes the change, keeps a
  `<file>.pre-bf-fix-<id>.bak` backup per pre-existing file (numbered instead
  of clobbering an existing backup), then re-runs `scan_mod` and reports
  whether the finding is gone. `csv-row-extra-columns` only drops trailing
  *empty* extra fields and refuses outright if any extra field is non-empty;
  validated read-only against a copy of FlowerGod's real
  `descriptions.csv.pre-row64-trim.bak` (10-field row), which correctly
  refuses. `faction-known-lists-missing` derives `knownShips`/`knownWeapons`/
  `knownFighters` from the faction's own `shipRoles` variant keys and refuses
  if any resolved hull/weapon/wing id doesn't validate against mod+vanilla
  data (never adds `knownHullMods`).
- Add `bridgeforge prepare-test <working_dir> <rig_mod_dir> [--sync] [--bump]
  [--label BF] [--boot RUNTIME_DIR --mods ID...] [--json]`
  (`bridgeforge/prepare_test.py`): detects a same-folder junction/symlink rig
  ("same folder (junction), nothing to sync"); `--bump` runs
  `apply_build_tag` on the working copy first; runs `copy_drift.compare_copies`
  and, with `--sync`, copies only drifted/missing working -> rig files (never
  the reverse, never deletes rig extras -- it lists them), then requires 0
  drift afterward. `--boot` lazily calls `boot_test.run_boot_test` and
  reports "boot-test module unavailable" instead of crashing if that module
  isn't present. Validated read-only against real rigs: `Flu-X-0.98a` vs its
  `Flu-X-rc8-runtime` junction correctly reports "same folder"; `Done/
  SEEKER-0.98a-workspace` vs the `Flu-X-rc8-runtime` SEEKER rig copy compares
  cleanly in no-sync mode.
- Wire `bridgeforge boot-test <runtime_dir> --mods ID [ID...] [--timeout 240]
  [--log-name NAME] [--keep-mods] [--json]` in `cli.py`, calling
  `boot_test.run_boot_test` via a lazy import and printing its status,
  reason, log path, and triage counts.

- Add `data-class-reference-missing` (MANUAL, critical): every fully qualified
  class named in mod data (hull_mods.csv/ship_systems.csv/submarkets.csv
  `script`, industries.csv `plugin`, weapon_data.csv script-like columns,
  `.system` `statsScript`/`aiScript`, `.wpn`/`.proj` `onHitEffect`/
  `everyFrameEffect`/`onFireEffect`, `rules.csv` bare rule commands,
  `settings.json` `plugins`, and `mod_info.json` `modPlugin`) must resolve to
  a class in the mod's own loaded jars/sources or (when `--vanilla-core` is
  supplied) vanilla; a `com.fs.*` reference with no vanilla core supplied is
  reported UNKNOWN ("vanilla class, unverified") rather than guessed missing,
  and a known third-party library package (org.lazywizard, org.magiclib,
  data.scripts.util.Magic*, org.dark, lunalib, exerelin) is reported UNKNOWN
  ("external dependency, unverified") instead of MANUAL. A row/line commented
  out with `#` is skipped. Real validation: Exigency's disabled
  `combat_radar_plugins.csv` row correctly does not fire. Vanilla loose
  scripts anywhere under `data/**` (e.g. `data/shipsystems/scripts/`) resolve
  when `--vanilla-core` is supplied; without it such references are UNKNOWN,
  not MANUAL.
- Add `hardcoded-hyperspace-coordinates` (REVIEW, low): a hyperspace-touching
  class (`getHyperspace()`/`getLocationInHyperspace`/a waypoint-like list)
  hard-coding 3 or more literal `Vector2f`/`getLocation().set(...)` coordinate
  pairs. Real validation: fires once on Exigency's
  `ExipiratedAvestaMovement` (29 waypoints) and once on Legacy of
  Arkgneisis's `loa_anargaia`; does not fire on commented-out coordinates.
- Add `hardcoded-terrain-grid-size` (REVIEW, low): a literal grid size/mask
  used to index or divide near a `getTiles()` call; skipped entirely for a
  class that already calls `getTileCenter`. Real validation: correctly does
  NOT fire on Exigency's `Tasserus.removePNGFromNebula`, which was already
  fixed to use `getTileCenter` instead of the old 260-tile mask.
- Add `bridgeforge scan --baseline FILE` / `--write-baseline FILE`: writes or
  compares accepted finding keys (id + file + first evidence item) so a
  re-scan reports only new findings plus a count of previously accepted
  findings that are now resolved. Default scan output is unchanged when
  neither flag is given.
- Add scanner checks for a second wave of live-RC8 crash classes: a zero or
  unguarded-computed orbit period passed to `addRingBand`/`addAsteroidBelt`/
  `setCircularOrbit*` (`orbit-period-zero`, `orbit-period-computed-unguarded`
  — the next save throws a non-finite-number crash such as
  `RingBand.writeReplace`; real case: Legacy of Arkgneisis's
  `SpawnChampionRing`), a `SHIP_WITH_MODULES` hull or a `spawnShipOrWing`/
  `spawnFleetMember` call spawning a ship variant (not a wing) whose captain
  can have no personality and NPEs in `Ship.getPersonality()`
  (`module-captain-personality-risk`, `spawned-ship-captain-personality-risk`
  — real case: SEEKER's `ART_*_hulk*` debris spawns), and a `mod_info.json`
  name/description/author still carrying a pre-release triage banner
  (`mod-info-triage-banner`).
- Add `bridgeforge build-tag <mod_dir> [--label BF] [--set N] [--dry-run]
  [--json]` to iterate a visible build number in a revived mod's
  `mod_info.json` `name` (` [BF rN]`) and, when `version` is a string,
  `version` (`+bf.N`). Edits only those two string values in place by regex
  (honoring `"`/`'` quoting) and never re-serializes the file, so comments,
  trailing commas, key order, BOM, and line endings survive untouched; `id`
  and `.version` (version-checker) files are never touched. The result is
  re-parsed with the lenient JSON reader before being trusted.
- Source checks for orbit periods and spawned-ship captains now blank out Java
  `//` and `/* */` comments first (string literals preserved, line numbers
  kept), so commented-out code is no longer flagged. Real false positive: a
  disabled `setCircularOrbit` block in Legacy of Arkgneisis's procgen
  generator. `mod-info-triage-banner` now matches only banner forms (all-caps
  `BROKEN`, a parenthesised `(broken`, `BROEKN`, etc.), so an ordinary name
  such as "Broken Star" isn't flagged.
- Fix `jar-audit --original`/rebuilt-jar detection to sniff zip content (a
  `.class`-bearing zip is a jar; otherwise, a zip containing a `.jar` member
  is used) instead of trusting the file extension, so a real revival backup
  named e.g. `al_arkleg.jar.pre-ring-guard.bak` is accepted.
- Add live-RC8-testing static checks to the scanner: missing procgen
  star/planet rows for campaign-placed `planets.json` types
  (`procgen-star-row-missing`/`procgen-planet-row-missing`), factions missing
  `knownShips`/`knownWeapons`/`knownFighters` (`faction-known-lists-missing`),
  the 0.8a carrier-rework gap (`shiproles-wing-id`,
  `shiproles-obsolete-fighter-role`, `ship-data-missing-fighter-bays-column`,
  `wing-data-missing-role-desc-column`, `wing-role-assault-removed`,
  `wing-op-cost-blank`, `carrier-without-bays-or-wings`), black hole star
  types missing `isBlackHole` (`black-hole-type-missing-flag`), an inexact
  `mod_info.json` `gameVersion` against an RC target
  (`mod-info-game-version-inexact`), and mod files shadowing vanilla data at
  the same path with different bytes (`vanilla-path-shadowing`).
- Add an optional `vanilla_core` scan input (`scan_mod(..., vanilla_core=...)`,
  CLI `bridgeforge scan --vanilla-core`) so the new checks can exempt vanilla
  procgen rows, vanilla faction merge-fragments, and diff against vanilla
  data; every new check degrades gracefully (documented in finding evidence)
  when no vanilla core is supplied.
- Legacy-JSON parsing now also accepts a comma after the root object's closing
  brace (Exigency's shipped faction files end with `},`; Starsector loads them).
  A faction file BridgeForge still cannot parse is reported as
  `faction-file-unparsed` (UNKNOWN) instead of being skipped silently, so an
  unchecked file can no longer read as a clean one.
- `vanilla-path-shadowing` is downgraded to REVIEW/low for mods declaring
  `"totalConversion": true`, where vanilla overrides are expected.
- Add bytecode checks from live RC8 testing, built on a real class-file
  constant-pool parser: `script-sandbox-forbidden-api` (java.lang.reflect,
  java.io.File-family or java.nio.file references, which RC8's script
  classloader rejects at runtime, sometimes mid-combat),
  `bundled-library-classes` (GraphicsLib/LazyLib/MagicLib/LunaLib/Nexerelin
  classes compiled into a mod jar), `vanilla-class-duplicated-in-jar` (a mod
  copy of a vanilla class or loose script, MANUAL when it lacks vanilla public
  methods; new `rulecmd` classes are exempt), and `obfuscated-internal-api-use`.
  Also add `csv-missing-design-type-column` and
  `undeclared-library-dependency`, and extend `vanilla-path-shadowing` to
  loose `.java` scripts.
- Bytecode checks read only the jars Starsector loads: `mod_info.json`'s
  `jars` list, or every jar outside `build/`, `out/`, `tmp/` and `target/`.
  Compile-classpath caches and unloaded legacy jars are skipped.
- Legacy-JSON parsing now accepts Starsector's full org.json dialect:
  single-quoted strings, unquoted keys, bareword values, `//` comments and
  Java number suffixes (`0.5f`). Each accepted tolerance is reported as a SAFE
  informational finding.
- Add workflow commands: `bridgeforge log-triage` (classify a Starsector log
  into FATAL / mod errors / known noise, with the top mod stack frame and
  milestones), `bridgeforge copy-drift` (hash-compare a working copy with its
  deployed test-rig copy), and `bridgeforge jar-audit` (compare a rebuilt jar
  with the original: bundled library packages, removed classes, sandbox-banned
  references). `log-triage` counts a campaign load only from RC8's real
  `CampaignGameManager - Loading <path>` line (absolute paths with spaces
  included). Save-menu descriptor reads and startup mission-variant preloads
  are not treated as progress.
- Add a review-gated bytecode inspection, diff, plan, and apply workflow
  bounded to pinned-ASM class/JAR symbolic remaps written to a separate
  output copy (`bytecode-inspect`, `bytecode-diff`, `bytecode-plan`,
  `bytecode-apply`); see `docs/BYTECODE_BOUNDARY.md`.
- Add read-only ZIP archive intake (`archive-preflight`, `archive-stage`)
  that reports traversal, symlink, duplicate-member, and mod-root ambiguity
  evidence before any extraction, and never writes beside the input archive.
- Add read-only, budget-bounded multi-mod corpus auditing (`corpus-audit`)
  and two-directory release comparison (`release-evaluate`).
- Add local, review-only library API inventory/match research tooling
  (`library-api-inventory`, `library-api-match`) and an opt-in local
  library registry (`--library-registry`) that auto-resolves a mod's
  declared dependency IDs to local JARs for compile validation.
- Add deterministic output-copy JAR packaging after a successful compile
  (`package-jar`), with an input/output SHA-256 manifest confirming the
  source JAR was preserved.
- Bytecode rewriting is therefore no longer an alpha-1 limitation: it is
  available as a narrow, review-gated remap of exact same-descriptor
  symbols only. Library API *transformation* and cross-mod dependency
  graphing remain unimplemented; see the roadmap.

## 0.1.0 — Alpha 1 — 2026-08-31

First public alpha of the read-only Bridgeforge compatibility workflow.

- Scan Starsector mod folders without modifying them and emit Markdown plus
  JSON compatibility artifacts.
- Use evidence-aware JSON, encoding, metadata, archive, bytecode, source, and
  dependency findings; `UNKNOWN` is not a breakage verdict.
- Provide explicit working-copy planning, approval-gated application,
  provenance, conflict, compile, validation, save-risk, and review artifacts.
- Include Windows and Ubuntu CI on Python 3.10–3.12 with Java 17.

### Alpha limitations

- Migration packs are scaffolds only; no library API transformation is shipped.
- Runtime launching, decompilation, bytecode rewriting, and cross-mod analysis
  are not part of this alpha release.
- Scanner output is evidence for review, not proof that a mod will load or
  behave correctly.
