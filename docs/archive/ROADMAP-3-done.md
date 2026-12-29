# ROADMAP-3-done: finished items moved out of ROADMAP-3.md

Moved here verbatim by `bridgeforge roadmap-archive-done --apply` (ROADMAP-3 item 101); ROADMAP-3.md keeps a one-line pointer for each.

**103. Lift the 2026-11-22 hold on 95.11, 96.11 and 95.2 (owner approved 2026-12-18).** The owner held
these "until after the G series" (2026-11-22) because they pay off at the next game build. Two builds have landed since (RC9
2026-11-25, RC10 2026-12-17), and each cost hand work these items remove:
- 226 workspaces were retargeted to RC10 with no live check (100.7). 95.11 (targeted re-validation: smoke everything, full live
  runs only where the catalogue is not CLEAN) is the only step that turns "retargeted" into "known to load".
- Every RC10 break (Station Augments, Wide Horizons, CTB) was relinked by hand outside revive (100.8). 96.11 wires the gated and
  rename relink fixers (100.2, #291) into revive.
- Item 95.2 labels findings the previous build shares, so the owner's decision sheets list only what the build changed.
- 103.1 **The decision.** Proposed order after 101: 102 (merge train), 95.11 with 93.3's one-command rig, 96.11, 95.2, then
  94.G5. 94.G4's BridgeForge part (gene-scope target-impact, read-only RC7 -> RC10 over the gene bank) can run alongside, as it
  needs no rig. Limits: one machine for suites and live runs, and file overlap with open PRs (96.11 waits on #292 and #296;
  95.11 on #297; 95.2 is checked against #295 first). This changes the strategic order, so it needs the owner's explicit yes.
  **Owner 2026-12-18: "yes approve 103, proceed with that order".** The hold on 95.11, 96.11 and 95.2 is lifted.
  Status: DONE 2026-12-18 (owner: "yes approve 103, proceed with that order")

**102. A merge train for the open pull requests (owner approved 2026-12-18, item 103's order).** 23 PRs are open, some stacked; the CI break (100.15),
the duplicate #298 and the RC8 row-id collisions (100.18) all came from that backlog. `merge-train` exists (80.1).
- 102.1 **One ordered, green list.** Keep every open PR rebased on its base and its CI green, and post one ordered list ("merge
  these N in this order, each is green") with stacks and file conflicts resolved ahead, so a merge session is a list of clicks.
  Flag two open PRs naming the same item (with 101.2's check).
  Status: DONE 2026-12-18 (#301)

**91. Side by side: the old and the new build together (owner 2026-11-15: "for the side to side ideas, go ahead and implement. apply same process for other repos").**
- 91.1 **Done 2026-11-15.** `vanilla-migration OLD_CORE NEW_CORE [--write DIR]`: for every member `api-diff` lists as removed and every
  same-signature parameter rename, vanilla's call sites in both builds' `starfarer.api.zip`, paired by file, with what the new code
  passes in the new positions, and each gated fixer rule checked against it (BACKED / DIFFERS / NO_VANILLA_CALLS). `target-bump`
  writes it into `targets/<build>/`. RC8 -> 0.98.5a: BACKED 3, DIFFERS 3 (vanilla passes the ship it has where `ShipAIConfig(null)`
  keeps RC8's defaults), NO_VANILLA_CALLS 1. It showed `pickPortraitPreferNonDuplicate(f, g)` -> `(f, g, null)` is exact: 0.98.5a's
  body is RC8's plus `if (random != null) return picker.pick(random)`, and vanilla's `PromoteOfficerIntel` passes null. New gated
  rule in `signature_rewrites.TARGET_RULES` and `jar_call_rewrites.RULES` (INVOKESTATIC): Kadur Remnant (both copies) is now
  fixers-only. `reportSuccess(int)` stays a hand port: the int changes the result and vanilla passes the bounty's level.
  Status: DONE 2026-11-15
- 91.2 **Done 2026-11-15.** `target-impact` records `touches` (changed API classes a mod uses: references, descriptors, supertypes,
  imports; and calls to a changed name). The catalogue's "Live-test order for CLEAN mods" ranks them: 61 CLEAN mods touch changed
  classes (most: `DModManager.addDMods`, `BaseIndustry.getSupply`).
  Status: DONE 2026-11-15
- 91.3 **Done 2026-11-15.** `new-vanilla-id-collision` (REVIEW): a content id the mod defines that the new vanilla defines for the
  first time (the mod's row silently replaces vanilla's new content). Found YunruCore's `low_maintenance` hull mod (3 copies).
  `resolved_on_new`: links that fail on the old core and resolve on the new.
  Status: DONE 2026-11-15
- 91.4 **Done 2026-11-15.** `vanilla-now-provides` (information only): a static helper whose name and arity match a method the new
  API added under a new name; 3 leads (Exotica `getWidth/getHeight`, Void-Tec `getScript`, likely name coincidences).
  Status: DONE 2026-11-15
- Real run RC8 -> 0.98.5a (471 folders): BREAKS 35, RELINK 4, REVIEW 4, CLEAN 428; fixers alone clear 25 of 43.
- Sister repos, same idea (agents, 2026-11-15): Salvor PR #13 `salvor version-check SAVE --core NEW` (classes a save names that
  the new core lacks; an RC8 save: none vanilla, 64 mod classes unresolved -> UNKNOWN); VoidSmith PR #15 `vanilla-diff` (39 hulls,
  21 weapons, 9 hull mods changed; 977 generated files name a changed id); Project Go PR #13 `string-diff` (94 added, 2 removed, 308
  changed of 5,822 strings; carry-over of a translation pack). RevenantLib: nothing to add (its dual-build check is 90.4).
- Tests: `tests/test_target_delta.py` (7), `test_signature_rewrites` (portrait rule), existing target tests.

**89. 0.98.5a-RC3 as the target (owner 2026-11-15: "check against api of latest starsector ... find conflict with current mods and revive mods ... adding new automation, checks and fixers"; then "for now target the newer version unless possible to refactor so they can target both with a simple mod_info version change").**
The owner installed 0.98.5a-RC3 at `C:\Games\Starsector-0.98.5a-RC3` (Java 17, Zulu 17.0.10; its `jre\bin` has `javac`/`javap`).
A dual target through `mod_info.json` alone is not possible for mods that break: a class compiled for 0.98.5a's
`ShipAIConfig(ShipAPI)` cannot link on RC8. Outputs of the measurements below are in `bridgeforge-state/api-diff/` and
`bridgeforge-state/target-impact/0.98.5a-RC3/` (local, gitignored).
- 89.1 Measured: `api-diff` RC8 -> 0.98.5a-RC3: 3076 -> 3172 classes, none removed, 20 methods and 2 fields removed; `ShipAPI`
  gained six methods, `CampaignTerrainPlugin`, `WeaponAPI`, `MissileAPI` more. One same-descriptor meaning change, found by
  comparing parameter names in the two `starfarer.api.zip` sources: `Misc.getOfficerSalary(PersonAPI, boolean)` was `mercenary`,
  is `checkIfInPopulatedSystem`. Content: no hull, weapon, wing, hull mod or ship system removed; 115 story and dev `rules.csv`
  ids removed; new `ship_data.csv` columns `parts/dmod`, `salary`, `salMult`; `settings.json` drops
  `factionCommissionStipendPerLevel` and gains a `rules` list of rule files and about 180 `ext_*` keys.
  **Done (verified 2026-11-23):** the measurement is recorded above and `api-diff` (`bridgeforge/api_diff.py`, registered in `cli_commands.py`) is built; the output files are local and were not re-read.
  Status: DONE 2026-11-23
- 89.2 Built `target-impact OLD_CORE NEW_CORE [roots] --write DIR`: per mod, what fails on the new core and not the old (jar
  linkage, interface contracts, dropped call forms; data: rule ids a mod overrides that were removed, replaced CSVs lacking new
  columns, settings keys read and removed), with progress and a checkpoint. First run (471 mod folders in `Done/` and
  `In operation/`, before the data layer): BREAKS 36, RELINK 4, CLEAN 431; `Done/` archives: 10 break, 2 need a relink.
  `tests/test_target_impact.py`.
  **Done (verified 2026-11-23):** `target-impact` is built (`bridgeforge/target_impact.py`; `tests/test_target_impact.py`).
  Status: DONE 2026-11-23
- 89.3 Gated rules (applied only when the target core's own API jar lacks the old member and has the new one):
  `new ShipAIConfig()` -> `(null)` (RC8's defaults exactly, both sources), `isBeingIgnored()` -> `(false)`,
  `Misc.getOfficerSalary(p)` -> `(p, Misc.isMercenary(p), false, false)` and `(p, b)` -> `(p, b, false, false)`; the
  `rc8-signature-changed` check and fixer pass the core (`TargetGatedRewriteTests`).
  **Done (verified 2026-11-23):** the target-gated rules are built, `TargetGatedRewriteTests` in `tests/test_signature_rewrites.py` (`test_newer_target_flags_and_rewrites_each_dropped_form`, `test_rc8_target_leaves_the_old_forms_alone`, `test_no_target_core_means_no_gated_rule`).
  Status: DONE 2026-11-23
- 89.4 Finding `jar-call-signature-changed` (auto, REVIEW) and fixer: the same calls rewritten in jar bytecode (ASM
  `append-constant-argument`, a fresh constant pool so no stale Methodref remains for linkage); `jar-linkage-unresolved` no longer
  repeats them. Polaris Prime's and RevenantLib's jars rewrite as expected (dry run); the test runs the rewritten class with
  `-Xverify:all` (`tests/test_jar_call_rewrites.py`).
  **Done (verified 2026-11-23):** finding `jar-call-signature-changed` and its jar-bytecode fixer exist (`bridgeforge/jar_call_rewrites.py`, ASM `append-constant-argument`); `tests/test_jar_call_rewrites.py` `test_scan_fix_rescan_and_run_on_the_new_core` rewrites and runs the class.
  Status: DONE 2026-11-23
- 89.5 Finding `forwarding-class-method-missing` (auto, REVIEW) and fixer: a class implementing a game interface by forwarding to
  one field gets forwards for the methods the target added and loses `@Override` on methods no supertype has any more. RevenantLib's
  `dl_DroneAPI` compiles against 0.98.5a after it and 89.3 (6 forwards, 1 call, 1 `@Override`; scratch copy, working copy untouched)
  (`tests/test_forwarding_methods.py`).
  **Done (verified 2026-11-23):** finding `forwarding-class-method-missing` and its fixer exist (`bridgeforge/forwarding_methods.py`); `tests/test_forwarding_methods.py` `test_scan_fix_and_compile_on_the_new_core` compiles the result on the new core.
  Status: DONE 2026-11-23
- 89.6 Fixes: `linkage._resolve` walked a constructor up to `Object.<init>()V`, so a removed no-argument constructor was never
  reported; `linkage` reads jar entries with `zipsafe.read_limited` and indexes `txw2-3.0.2.jar`; `compile-check` built the full
  provider index for every mod with dependencies (74 of AI-War's 130 s), now ids map to folders from `mod_info.json`, cached;
  `finding-stats` scans `Done/` archives (shipped copy, `workspace/baseline.json`, `_` folders skipped); eight test files use
  `tests.support.javac_path()` so JDK tests run where the only JDK is the rig's.
  Status: DONE 2026-11-15 (item 89's date; the entry gives none)
- 89.7 Open: the archive-wide `finding-stats --scan` against 0.98.5a (running after this merge); revival of the breaking mods
  (fixers above, then `patch-jar-class --vanilla-core <0.98.5a core>` where source exists); hand ports for
  `PersonBountyEventData.reportSuccess(int)` and `pickPortraitPreferNonDuplicate(..., Random)`; obfuscated internals in Station
  Augments and Neutrino 1.8.9; a 0.98.5a rig and live runs; whether a `rules.csv` row overriding a vanilla id behaves as on RC8
  under the new `rules` list (live). Proposed: a target profile so finding text says "the target" instead of "RC8".
  **Owner 2026-11-22:** closed ("For everything else I will follow your recommendations."): its RC3 leftovers were superseded
  by the RC7 target.
  Status: CLOSED (RC3 leftovers superseded by the RC7 target, owner 2026-11-22)
- 89.8 **Done 2026-11-15.** Same signature, other meaning: `api_sources.parameter_renames` compares parameter names of every
  public/protected method in the two `starfarer.api.zip` bundles; `api-diff` adds `parameters_renamed` to its catalogue (and
  prints them) whenever both zips sit beside the jars, as the game ships them; `target-impact` reports a mod calling such a
  member (jar reference by owner, name and arity; source call by name and arity in a file naming the class) as
  `parameter-meaning-changed` (REVIEW). RC8 -> 0.98.5a-RC3 gives exactly the one 89.1 found by hand, `getOfficerSalary`.
  `tests/test_api_sources.py`.
  Status: DONE 2026-11-15
- 89.9 **Done 2026-11-15.** `revive --target` defaults to the `--vanilla-core`'s own version (`game_version.core_game_version`, the newest
  version string in its `starfarer_obf.jar`: 0.98.5a-RC3 there, 0.98a-RC8 in RC8), else 0.98a-RC8; reviving against 0.98.5a no longer
  writes RC8 into `mod_info.json`. With 89.3-89.5 the gated fixers run inside `revive --vanilla-core <0.98.5a core>` (approval as
  for any fixer). `tests/test_game_version.py`.
  Status: DONE 2026-11-15
- 89.10 Measured 2026-11-15: a replaced CSV missing columns is tolerated. Ironclads replaces three data CSVs lacking 13-17 of RC8's
  columns each and was LIVE_VALIDATED on RC8, so `target-impact` lists `replace-lacks-new-columns` as information (no REVIEW verdict
  by itself) and no blank-column fixer was added (it would change nothing).
  **Done (verified 2026-11-23):** `bridgeforge/target_impact.py` lists `replace-lacks-new-columns` in `INFORMATIONAL` (no verdict by itself) and no fixer exists, as decided (`tests/test_target_impact.py`).
  Status: DONE 2026-11-23
- 89.11 **Done 2026-11-15.** `target-impact` writes a worklist: per mod that breaks, the next steps in order (the gated `fix`
  commands with the new core, a relink through `jar-packets`/`patch-jar-class`, a hand port, a review) and `fixers_only` when the
  gated fixers alone clear it, with a count in the report. Also fixed: the ASM and AST helpers were cached by source hash only, so a
  helper compiled by the rig's Java 25 failed under the game's Java 17 (UnsupportedClassVersionError); they are now compiled
  with `--release 17` and cached by that. `tests/test_target_impact.py`.
  Status: DONE 2026-11-15
- 89.12 **Done 2026-11-15.** The forwarding check's declaration pattern backtracked for 1,000 s of CPU on Angry Periphery 4 and stalled
  the archive scan; types now match without free spaces or commas, and a generic method's `<T>` is allowed.
  Status: DONE 2026-11-15
- 89.13 **Done 2026-11-15.** Guards: with no JDK found, `helper_java_tools` falls back to bare names and their FileNotFoundError
  ended a whole scan; the AST and ASM helper launches now raise `AstUnavailable`/`BytecodeUnavailable` (the scan reports
  `source-ast-unavailable`). `tests/test_scan_robustness.py` also gives the whole scanner a time budget on a mod with very long
  lines, with and without a core, so a backtracking pattern fails the suite (it fails with 89.12's old pattern).
  Status: DONE 2026-11-15

**86. Re-check the archive across environments and against AoTD (owner 2026-10-22; after item 83, uses 85.1).** Everything
archived was live-validated on Java 25 direct, alone or in small groups. Scope (Done/ 2026-10-22): 112 archives carry code (jars
or loose scripts) and are re-checked; 42 are data-only (portraits, sprites, CSV) and are skipped, since launcher, Java and the
pre-patcher only change how code loads and runs. Runs are grouped (`probe-group regress` grouping: no shared mod or content
ids, dependencies present), about 15-25 groups per environment; a failing group is split with `probe-group bisect`. Order:
- 86.1 Forecast first, offline: `atlas sweep aotd` over every indexed archive (Mod Atlas, item 67's first use) ranks each mod's
  predicted conflicts with Ashes of the Domain (Vaults of Knowledge, Theory of Toolbox fork, Building Menu Overhaul, Ashlib)
  and refreshes the census. Done when every code archive has a forecast and a risk rank.
  **Closed 2026-11-19 (roadmap review): culled.** AoTD passes; owner 2026-11-17: AoTD is under an overhaul and can be ignored for now.
  Status: CLOSED (culled, 2026-11-19)
- 86.2 AoTD alone: the `aotd` set with the probe on the pre-patcher launchers (AoTD's Toolbox fork needs the Prepatcher
  javaagent), Java 25 direct-prep and FR Java 28 prep. Its own FAIL lines become the AoTD baseline, so later group runs only
  report what a revived mod adds. Done when the AoTD baseline is recorded.
  **Closed 2026-11-19 (roadmap review): culled.** AoTD passes; owner 2026-11-17: AoTD is under an overhaul and can be ignored for now.
  Status: CLOSED (culled, 2026-11-19)
- 86.3 Environment pass 1, Java 28 direct (furthest from the original validation), code archives in groups, no AoTD. Done when
  every group is PASS or bisected to named mods.
  **Closed 2026-11-19 (roadmap review): superseded by 95.11 and 93.42.**
  Status: CLOSED (superseded by 95.11 and 93.42, 2026-11-19)
- 86.4 Environment pass 2, FR Java 28, same groups.
  **Closed 2026-11-19 (roadmap review): superseded by 95.11 and 93.42.**
  Status: CLOSED (superseded by 95.11 and 93.42, 2026-11-19)
- 86.5 AoTD pass: the code archives grouped with `--also-enable aotd` on Java 25 direct-prep; mods 86.1 ranks high-risk run
  first, in small groups (2-3), the rest in normal groups. Then FR Java 28 prep for the groups that passed. Done when every
  code archive has an AoTD verdict (PASS, FAIL with a named cause, or an accepted incompatibility recorded in its workspace).
  **Closed 2026-11-19 (roadmap review): culled.** AoTD passes; owner 2026-11-17: AoTD is under an overhaul and can be ignored for now.
  Status: CLOSED (culled, 2026-11-19)
- 86.6 Pre-patcher variants of passes 1-2 only for archives that patch game classes or depend on the Prepatcher.
  **Closed 2026-11-19 (roadmap review): superseded by 95.11 and 93.42.**
  Status: CLOSED (superseded by 95.11 and 93.42, 2026-11-19)
- Results go into each workspace's live record and gates.json; an archive is re-archived (`revise`) only when a fix is needed.
  New and revised mods are not part of this item: they get the `standard` bundle before archiving (85.1).

**85. Automation and fewer tokens per task (owner-approved 2026-10-22).** From this session's hand work. Nothing below is
built yet; LIVE TEST NOT PERFORMED.
- 85.1 Live-batch command: `live-batch plan` turns LIVE_PENDING gates (`gates.json` needs, `board --live-pending` blocks) into
  a run plan; `live-batch run` performs it unattended (rig-up, probe-group live with the gate's launcher, report); `live-batch
  summary` writes a compact per-run verdict file with the next `record` / `baseline-accept` / `revise finalize` commands, and
  can notify when done. Replaces hand-written PowerShell runners (the 2026-10-22 runner skipped every run through a
  return-value bug). Done when the 2026-10-22 batch can be reproduced from gates.json alone.
  Environment bundles (owner 2026-10-22: "going forward we will need to bundle the various environments in live testing"):
  a named bundle is a list of launch environments (launcher, Java, pre-patcher on/off), e.g. `standard` = FR Java 25, FR Java
  28 and direct Java 28, each with and without the pre-patcher (the six-launch Ironclads matrix of 2026-10-22). A gate names
  a bundle instead of one launcher; `live-batch plan` expands it, stages each candidate once and runs it through every
  environment before moving on, and records the gate PASS only when every environment passes (per-environment results kept
  in the run records). Archive-eligible runs use the `standard` bundle unless the gate says otherwise.
  **Closed 2026-11-19 (roadmap review): superseded by 95.3.**
  Status: CLOSED (superseded by 95.3, 2026-11-19)
- 85.2 Refactor-review evidence: one command that produces item 83 section 6's evidence for a PR as JSON (test counts
  before/after, skips, coverage, CLI golden hash, rename similarity, wheel file list, Salvor suite against the branch). Done
  when a refactor PR's review reads that one file.
  **Closed 2026-11-19 (roadmap review): culled.** Evidence tooling for item 83's refactor, which is finished.
  Status: CLOSED (culled, 2026-11-19)
- 85.3 Workspace brief: one page per workspace (versions, changed files, open findings, accepted baselines, past live runs,
  earlier reviews and decisions such as reports/ASTRA_LIVE_REVIEW.md), printed before any investigation. Done when the EPTA
  Alicerce/narcepolis question would have been answered from the brief.
  **Closed 2026-11-23 (owner, roadmap reassessment: "Cull low-value"): culled.** A convenience page over records that already exist one by one.
  Status: CLOSED (culled, 2026-11-23)
- 85.4 Crash intake: given a player's starsector.log and enabled_mods.json, name the failing mod and stack, match it to a
  workspace and propose the gate that reproduces it. Done when a recorded crash log is matched to its workspace and gate.
  **Closed 2026-11-23 (owner, roadmap reassessment: "Cull low-value"): culled.** `log-triage` already sorts a Starsector log into FATAL, MOD-ERROR and known noise.
  Status: CLOSED (culled, 2026-11-23)
- Harness fixes from the same batch: BUGS.md LIVE-001 (report attribution), LIVE-002 (total conversions and the combat
  stage), LIVE-003 (pre-patcher drift), LIVE-004 (stale extras in rig copies).

**84. Feature tracing and transplanting (owner-approved 2026-10-22; long term).** Goal: BridgeForge can pick a mod apart and
trace every feature end to end (data ids, assets, code, hooks, runtime behaviour), and can transplant a named feature from one
mod into another with its dependencies, id remapping, conflict and save checks, live validation and recorded provenance. Design
note: [docs/FEATURE_TRANSPLANT_PLAN.md](docs/FEATURE_TRANSPLANT_PLAN.md). Rules: bytecode stays authoritative and decompiled
code is a reading aid; no research finding becomes a migration or transplant rule automatically (item 82's sequence: finding ->
validated pattern -> candidate -> approved rule); a gate is never upgraded without recorded evidence; starts after item 83's
refactor (B3 at least), because T0 depends on the package layout. Nothing below is built; LIVE TEST NOT PERFORMED.
- T0 Feature graph. Builds one queryable per-mod graph joining every id (hull, weapon, hullmod, ship system, faction, market,
  rules.csv entry, sprite, sound, string) to the code that creates, reads or registers it, and to what calls that code.
  Reuses Atlas (census, classfile, exemplars), the D-series (archaeology, behavior-map) and scanner facts, merged per concept
  as item 82.2's reconciliation decides; the 82.8 method map. Done when `research report` answers questions from the graph
  instead of by re-scanning.
- T1 Feature boundaries. Builds the named-feature record: its files, classes, ids, memory keys, scripts, listeners and hook
  points, produced by `research report` and stored as a reviewable record. Reuses T0, `research report` (82.1), REMOVALS
  records. Done when the Templar Crusade and SEEKER station modules each have a boundary record a person agrees with.
- T2 Runtime trace. Builds probe stages that confirm a feature's entry points and hooks fire, with the evidence linked back
  into the graph (STATIC -> OBSERVED). Reuses the probe mod, `probe-group live`, live records, gates.json scheduling and
  `board --live-pending`. Done when one feature's hooks are OBSERVED in a recorded run.
- T3 Data-only transplant. Builds dependency closure (assets, CSV rows, settings keys, library dependencies), id and
  namespace remap, a collision check against the target, and install into a target workspace through `revise`. Reuses
  scanner id indexes, content parity, `revise prepare/finalize`, the archive gate. Done when one EPTA ship line moves into a
  test mod, then builds, boots and passes a live gate.
- T4 Code transplant planning. Builds the plan for code-backed features: decompile the feature's classes, remap packages,
  list the hook points to adapt (ModPlugin onNewGame/onGameLoad, listeners, rules.csv, economy) and rebuild against the
  target's classpath. Reuses `decompile-jar`, 82.7-82.9 (readable code, method map, `research diff`), `rebuild-jar`,
  `bytecode-inspect`. Adapting the hooks is human or agent work that BridgeForge checks; never automatic. Done when one
  code-backed feature is transplanted into a test mod and passes a live gate.
- T5 Save safety. Builds the answer to what an existing save needs when a feature is added or removed. Reuses the save tools
  (save-doctor, save compatibility, fingerprints), migration packs (docs/MIGRATION_PACK_CONTRACT.md), REMOVALS and
  `revise migration`. Done when adding and removing the T4 feature both load an existing save cleanly in a live run.
- T6 Provenance and permission. Builds a provenance record for every transplanted file: source mod, version, file hash,
  author and licence. Reuses release_policy.json and the archive gate; without the author's permission the result stays
  LOCAL_ONLY. Done when the archive gate refuses a transplant with missing provenance.

**Closed 2026-11-23 (owner, roadmap reassessment: "Close superseded/obsolete").** Superseded by item 94, the feature genome track (G1-G7), which carries the same goal with proofs.
  Status: CLOSED (superseded by item 94, the feature genome track)

**83. Structural refactor across the repos (owner-approved 2026-10-22).** Reorganisation only, no behaviour change: BridgeForge's
flat 291-module package into subpackages, `fixers.py` split, docs/roadmaps consolidated, command audit and grouping with aliases,
test-speed split; Project Go GUI shell split; optional VoidSmith splits; Salvor import updates. Plan, rules and review evidence:
[docs/REFACTOR_PLAN_2026-10.md](docs/REFACTOR_PLAN_2026-10.md). Executed by a separate agent; each PR reviewed against its section 6.

B0 implementation checkpoint 2026-10-22 (merged in PR #64, `f252b033`): recursive source inventories, package-relative
audit/fingerprint identities and nested test selection are implemented. Covered by
[tests/test_source_paths.py](tests/test_source_paths.py) and the existing audit/registry/merge-train tests;
2,602 tests, OK (12 skips unchanged), hermeticity PASS, coverage 83.06% (baseline 82.46%).
CLI golden/generated docs unchanged. Search inventory, fingerprint refresh and later move obligations:
[docs/REFACTOR_B0_AUDIT.md](docs/REFACTOR_B0_AUDIT.md). B1 onward remains pending; LIVE TEST NOT PERFORMED.

B1 implementation checkpoint 2026-10-22 (owner-approved after review fixes; merge pending CI): earlier roadmap pages and the completed October 18
audit moved to [docs/archive/](docs/archive/README.md); ROADMAP-3 is the active backlog. Archive navigation and current
entry points are repaired; the still-cited architecture assessment stays current. Legacy roadmap-lint paths still check
all 336 item keys with the unchanged evidence baseline, covered by tests/test_roadmap_lint.py.
Validation: 2,603 tests, OK (12 skips unchanged), hermeticity PASS; coverage 83.07%; gates lint has zero contradictions.
Companion citation PRs: [VoidSmith #13](https://github.com/Exxec/Project-VoidSmith/pull/13),
[Salvor #12](https://github.com/Exxec/Project-Salvor/pull/12), [Go #10](https://github.com/Exxec/Project-Go/pull/10).
Review fix: root numbering resumes after the archived page count, preserving future ROADMAP-4.md and later pages;
the relocation test detects an unevidenced Done claim on page 4. Companion follow-ups use the stable hardening plan
and merge after B1 (the original citation PRs were already merged).
No pending owner/live/research gate is closed by this archive step.

B3 checkpoint 2026-10-23: research independently rechecked (78 tests); Atlas continued in an isolated
review worktree, 2612 tests, 12 unchanged skips, coverage 83.1088957%, hermeticity PASS.
See [Atlas evidence](docs/REFACTOR_B3_ATLAS_AUDIT.md) and [stack](docs/REFACTOR_STACK.md).
Review/merge and remaining B3 families are pending; LIVE TEST NOT PERFORMED.

B3 corpus checkpoint 2026-10-23: six modules moved with import-only AST changes, 2612 tests,
12 unchanged skips, coverage 83.1088957%, hermeticity PASS; Salvor 208 tests (4 unchanged skips).
See [corpus evidence](docs/REFACTOR_B3_CORPUS_AUDIT.md). Local dependent branch only; escalation
is the next family. B3 and owner review/merge remain open; LIVE TEST NOT PERFORMED.

**B3 implementation checkpoint 2026-10-23:** all planned families now live in subpackages on the local stacked branches,
with consumer facades and preserved history. Full per-family suites, coverage, CLI, wheel and installed Salvor checks pass.
See [completion evidence](docs/REFACTOR_B3_COMPLETION.md) and [stack](docs/REFACTOR_STACK.md).
Owner review/merge, B4-B6 and all live gates remain open; LIVE TEST NOT PERFORMED.

B4/B5 checkpoint 2026-10-23: owner chose to retain the current CLI; grouping/deprecations declined. B5 fast/slow unittest CI partitions implemented and locally validated; [evidence](docs/REFACTOR_B5_TEST_SPEED.md). Owner review/merge, hosted CI and B6 remain open.
**Done (verified 2026-11-23):** BridgeForge phases B0-B6 are on `main`: the package is split into subpackages (`bridgeforge/atlas/`, `escalation/`, `genome/`, `probe/`, `research/`, `save/`, `scan/` and others), `ARCHITECTURE.md` and `docs/REFACTOR_B6_CLOSEOUT.md` exist, and the "Owner review/merge ... remain open" lines above were written before the merges; the Project Go GUI split (Project-Go #11) and the VoidSmith split (Project-VoidSmith #14) are merged; Salvor's S1 import update was not re-checked here.
  Status: DONE 2026-11-23

**80. Less hand work across the projects (owner 2026-10-21: "work them all in your preferred order").** Order: 80.1, then
80.2 with 80.6, 80.3, 80.5, 80.4, 80.7, 80.8.
- 80.1 **Built offline, merged (#41, #47, #51, #53); live pending where it needs the rig.** Merge-friendly changes: `changelog.d/` fragments assembled at release (no PR edits CHANGELOG.md); generated files
  (CLI golden, COMMANDS.md, CHECKS.md) regenerated on conflict or by CI; pre-push runs the cross-cutting tests (probe
  contract, safeio ratchet, docs index, CLI golden) plus the tests of touched modules; a `merge-train` command.
  **Done (verified 2026-11-23):** changelog fragments (`changelog.d/`), `bridgeforge/merge_train.py` (`merge-train`) and the merge driver for generated files exist (`tests/test_merge_train.py`); the live part stays as written above.
  Status: DONE 2026-11-23
- 80.2 **Built offline, merged (#43); live pending where it needs the rig.** Rig-session planner: `board --live-pending` gathers pending live gates from every repo, groups them by rig
  configuration and prints one session plan with commands; results are written back as PASS/FAIL/NOT_TESTED (with 79.7).
  **Done (verified 2026-11-23):** `board --live-pending` is built (`bridgeforge/gates.py` `live_pending_plan`, `cmd_archive.py`; `tests/test_gates.py`).
  Status: DONE 2026-11-23
- 80.3 **Built offline, merged (#45); live pending where it needs the rig.** Archive gate wired: `archive` and `revise finalize` run dropped-features, content parity and the orphaned-backup
  check and refuse unexplained drops; a passing live run with probe 0.3.x offers `archive --refresh`.
  **Done (verified 2026-11-23):** `bridgeforge/archive_checks.py` (`pre_archive_checks`) runs the dropped-feature sweep, content parity and the orphaned-backup check from `archive` and `revise finalize`, and `archive --refresh` exists.
  Status: DONE 2026-11-23
- 80.4 **Built offline, merged (#44); live pending where it needs the rig.** `decision apply DRAFT` (77.20): ticked boxes become baseline keys, REMOVALS entries, roadmap lines and rig steps.
  **Done (verified 2026-11-23):** `bridgeforge/decision.py` `apply_draft` applies ticked boxes (accept findings, record removals, schedule a roadmap line, add a rig step); `tests/test_decision.py`.
  Status: DONE 2026-11-23
- 80.5 **Built in Salvor, merged (Project-Salvor PR #7); first nightly pin PR not yet observed.** Pin autopilot: Salvor tests nightly against BridgeForge main and opens a pin-bump PR when green; shared-fixture
  drift with Project Go turns blocking once Project Go updates.
  **Done (verified 2026-11-23):** Salvor's pin autopilot has run: the Salvor repository merged bot-opened pin-bump PRs from branch `bot/bridgeforge-pin` (#23 on 2026-11-19, #24 on 2026-11-23) after fixing the workflow (#22, #28); the "not yet observed" in the header above is out of date.
  Status: DONE 2026-11-23
- 80.6 **Built offline, merged (#43); live pending where it needs the rig.** Status generated from `gates.json` per repo (R7): status tables and the rig plan come from it; a lint fails CI when
  a status doc contradicts it.
  **Done (verified 2026-11-23):** status generated from `gates.json` and a lint for contradictions are built (`bridgeforge/gates.py` `lint_gates`; `tests/test_gates.py`).
  Status: DONE 2026-11-23
- 80.7 **Built offline, merged (#46); live pending where it needs the rig.** Review triage: VoidSmith's 726 calibration rows and BridgeForge's escalation packets grouped by the reason they
  wait, so one decision clears a group.
  **Done (verified 2026-11-23):** `escalation triage` is built (`bridgeforge/escalation/escalation_triage.py` `triage`; `tests/test_escalation_triage.py`).
  Status: DONE 2026-11-23
- 80.8 **Built offline, merged (#48); live pending where it needs the rig.** Agent hygiene preflight (77.13): untracked code, unexpected edits to tracked files and broken builds listed before an
  agent session ends or a commit is made.
  **Done (verified 2026-11-23):** `hygiene` is built (`bridgeforge/hygiene.py`; `tests/test_hygiene.py`).
  Status: DONE 2026-11-23
- 80.9 **Built (PR pending merge, pairs with Project Go H3); hosted CI proof is this PR's own run.** Real-manifest contract check (2026-10-22): next to the shared-fixture comparison, CI imports
  an actual coverage manifest exported by Project Go from a fixture mod, so a producer change that breaks the consumer
  fails CI instead of being found by hand.
  **Done (merged as #60); closed 2026-11-19.** Found by the live-pending sweep: the PR this line waited for is merged, and its
  CI run was the hosted proof.
  Status: DONE 2026-11-19 (#60)

**81. Dissection: research from current mods (owner 2026-10-21: "throw current mods at bridgeforge and see if we can
glean more research").** Read-only over the player's installed mods and any folder given, built on `atlas`, `api-diff`,
`corpus-index` and `provider-index`; every result is labelled STATIC (what code references, not what runs).
- 81.1 **Built offline, merged (#42); live pending where it needs the rig.** API usage census: which RC8 API classes/methods each mod's jars and loose scripts call; `api how SYMBOL` links an
  `api-diff` removal to the replacements working mods use, with example files.
  **Done (verified 2026-11-23):** `atlas api-usage` and `api how` are built (`bridgeforge/atlas/atlas_census.py`, `bridgeforge/api_how.py`; `tests/test_atlas_census.py`).
  Status: DONE 2026-11-23
- 81.2 **Built offline, merged (#50); live pending where it needs the rig.** Migration mining: where two versions of a mod exist, cluster the API replacements between them into candidate
  rewrite rules with a count of independent mods (R4 needs three before a ruling).
  **Done (verified 2026-11-23):** `atlas migrations` is built (`bridgeforge/atlas/atlas_migrations.py`; `tests/test_atlas_migrations.py`).
  Status: DONE 2026-11-23
- 81.3 **Built offline, merged (#42); live pending where it needs the rig.** Save-risk census: persistent-data keys, scripts added on every load (duplicate-script risk), readResolve, transient
  fields, per mod.
  **Done (verified 2026-11-23):** `atlas save-risk` is built (`bridgeforge/atlas/atlas_census_save.py`; `tests/test_atlas_census.py`).
  Status: DONE 2026-11-23
- 81.4 **Built offline, merged (#42); live pending where it needs the rig.** Library census: LazyLib, MagicLib, GraphicsLib and other library calls and the versions they need.
  **Done (verified 2026-11-23):** `atlas libraries` is built (`bridgeforge/atlas/atlas_census_libs.py`; `tests/test_atlas_census.py`).
  Status: DONE 2026-11-23
- 81.5 **Built offline, merged (#50); live pending where it needs the rig.** Feature exemplar index: working implementations of raids/FGIs, intel, custom entities, rings, station modules,
  for recreation work.
  **Done (verified 2026-11-23):** `atlas exemplars` is built (`bridgeforge/atlas/atlas_exemplars.py`; `tests/test_atlas_census.py`).
  Status: DONE 2026-11-23

**78. Probe enhancements (owner 2026-10-20: "add and work them all").** The probe proves boot, id resolution and
combat, but missed a whole missing rules.csv (FIX-001), never proves a save reloads (R6 has no emitter, Project Go's
SAVE_RELOAD stays NOT_TESTED) and needs hand-written hooks per feature. In work 2026-10-20, offline (LIVE TEST NOT
PERFORMED until the next rig session):
- 78.1 Manifest id echo: the probe logs the run manifest id first; the evaluator refuses a mismatch (R1 trust).
  **Closed 2026-11-19 (roadmap review): already built.** the probe echoes the run's manifest id first (`graceful_exit.py`, `probe-mod`).
  Status: DONE 2026-11-19 (closed as already built)
- 78.2 Save-and-reload fingerprint: per-mod sector fingerprint before `cmdSave()` and after reload, compared; sets
  `milestones.reload_after_save` only when observed equal; becomes R6's in-game evidence emitter and covers SEEKER SK-6c
  and part of Salvor R4.
  **Closed 2026-11-19 (roadmap review): already built.** `save/save_fingerprint.py`; `reload_after_save` in `probe/cmd_probe_group.py`.
  Status: DONE 2026-11-19 (closed as already built)
- 78.3 Live content parity (77.17): per-mod loaded counts against counts taken from the candidate before launch.
  **Closed 2026-11-19 (roadmap review): already built.** `live/live_content_parity.py`.
  Status: DONE 2026-11-19 (closed as already built)
- 78.4 Declarative per-mod scenarios: `reports/PROBE_SCENARIO.json` (settings for the rig copy, steps, expected log
  lines with deadlines), so rig steps 13-15 and future recreations need no probe code.
  **Closed 2026-11-19 (roadmap review): already built.** `probe/probe_scenario.py` (`reports/PROBE_SCENARIO.json`).
  Status: DONE 2026-11-19 (closed as already built)
- 78.5 One probe: fold Salvor's `salvor_rig_probe` load/save/day stages into this probe as a `salvor` profile (after
  78.2 lands); Salvor's `rig-build-probe` builds that profile.
  **Closed 2026-11-19 (roadmap review): already built.** `probe/probe_salvor_profile.py` and the probe's `SalvorProfile`.
  Status: DONE 2026-11-19 (closed as already built)
- 78.6 Clean exit: the probe writes a done marker; the harness closes the window and records a natural exit by default.
  **Closed 2026-11-19 (roadmap review): already built.** `graceful_exit.py`: done marker, then WM_CLOSE, natural exit recorded.
  **Note 2026-12-29 (106.3 area 9): the last part is wrong.** No automated run ever recorded a natural exit: all 350 exit files of `_rig-0985a` and all 18 of `_rig-genes`
  say KILLED, 347 of the 350 after the full 60 s. The game's window ignores WM_CLOSE (RC8-112). A finished run's verdict never rested on it. The other request waits for one
  live run (`docs/LOCAL_HANDOFF.md`, 0b).
  Status: DONE 2026-11-19 (closed as already built)
- 78.7 "What was exercised" per mod; a mod with nothing exercised is flagged HOLLOW.
  **Closed 2026-11-19 (roadmap review): already built.** `exercised.py` (HOLLOW).
  Status: DONE 2026-11-19 (closed as already built)
- 78.8 Campaign frame time under load per day (`campaign_perf`), for the Crusade and SPW.
  **Closed 2026-11-19 (roadmap review): already built.** `campaign_perf.py`.
  Status: DONE 2026-11-19 (closed as already built)

**101. Roadmap status that tools can read, and a board generated from it (owner 2026-12-18: "If this is a significant
benefit add and schedule it shortly after roadmap status update/check with advisor").** Found 2026-12-18: status is free prose
in a 6500-line file ("Done", "Built", "Fixed", "awaiting merge", "being built"), nothing checks it against GitHub, and #298
duplicated #287 unnoticed. Scheduled after the whole-roadmap status review of 2026-12-18 (an agent's classification of items
79-99, checked with the advisor), which supplies the first statuses.
- 101.1 **One status line per sub-item.** `Status: OPEN | PR #N | NEEDS-LIVE | NEEDS-OWNER (<what>) | DONE <date> (#N) |
  CLOSED (<why or superseding item>)`, directly under the sub-item's first line. The prose stays the record of evidence and
  decisions. `roadmap-lint` refuses a sub-item without a valid status (existing items converted in one pass from the review).
  Status: DONE 2026-12-18 (#299)
- 101.2 **`bridgeforge roadmap-board`.** Writes `docs/ROADMAP_BOARD.md`: one column per status, each card linking to its
  entry, and a "decisions needed" list of the NEEDS-OWNER items at the top. With `gh` it also flags a `PR #N` item whose PR
  merged or closed, an open PR no item names, and two open PRs naming the same item. Optionally mirrors one way to a GitHub
  Project; the roadmap stays the only place a status is changed.
  Status: DONE 2026-12-18 (#299, #306)
- 101.3 **Finished items move out.** A top-level item whose sub-items are all DONE or CLOSED moves to
  `docs/archive/ROADMAP-3-done.md`, as pages 1 and 2 were archived; links to it keep working.
  Status: DONE 2026-12-19 (#300)
