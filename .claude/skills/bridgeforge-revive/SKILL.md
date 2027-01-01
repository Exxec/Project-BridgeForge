---
name: bridgeforge-revive
description: Take one Starsector mod through BridgeForge from intake to an archived, live-validated revival on the current target build (0.98.5a-RC10). Covers intake, revive with approvals, input-tier fixes, jar rebuilds from source, the owner's decision sheet, acceptances with evidence, the report draft, live tests on the Test1 rig, record and archive, and re-archiving a changed mod with a +bf.N bump. Use it whenever the user names a mod to revive, port, retarget or re-test ("revive X next", "port the abandoned ones", "UAF works on RC8, why so many findings?"), even if they don't say "revive".
---

# Reviving one mod

The full command guide is `docs/BRIDGEFORGE_REVIVAL_GUIDE.md`. This is the order that worked, with the traps found
on 2026-11-16/17 (the six-mod batch, United Aurora Federation and Sunrider). The owner decides what is accepted or
archived: present findings with evidence and a recommendation, never accept or archive on their behalf.

## 1. Intake (a copy; the input mod is never edited)

```
bridgeforge intake "<mod folder or zip>" --repo-root "<repo>" --name <Workspace-Name> --strip-junk
```

## 2. Revive

**Several mods at once:** `bridgeforge revive-batch start MOD... --sheet S.csv --vanilla-core <core> --strip-junk` does intake, revive
and one decision sheet; put the sheet to the owner, record their answers in it, then `bridgeforge revive-batch finish S.csv`
(ROADMAP-3 95.3). For one mod, or by hand:

```
bridgeforge revive "In operation/<Name>" --vanilla-core "<target starsector-core>" --apply --draft-report [--approve <fixer-id> ...]
```

- **Name the core path.** `@target` needs `bridgeforge-state/target.json`, which White_Legion does not have. Test1
  has standing approvals in `In operation/AUTOMATION_POLICY.json`; where that file is missing, pass `--approve` per run.
- **Input-tier fixers do not run in revive** (for example `rules-csv-curly-quote-unreadable`). `revive-batch finish` runs those
  answered `fix`; by hand, apply them with
  `bridgeforge fix "In operation/<Name>/working" --finding <id> --apply`.
- **A jar that ships its source** (`jars/src`, `src/`): edit the source and rebuild with
  `bridgeforge src-to-jar "<ws>" --jar jars/X.jar --vanilla-core <core> --source-root jars/src --lib <library jars>`. A proof
  must PASS before it installs. No source: bytecode packets, or an owner-approved patch.
- **Return-type-only linkage** (a call whose game method now returns a value): revive runs `relink` with
  `--approve jar-linkage-unresolved` (or the queue's standing approval); by hand, `bridgeforge relink "<ws>" --vanilla-core <core>`.
- **A call whose game method changed its parameters** (`jar-call-signature-changed`): revive's scan finds it and
  `--approve jar-call-signature-changed` applies it. Check the rewritten call with `javap -c`. Before 96.11 a queue
  neighbour bundling the game's API classes (Salvage Everything) hid the break from the scan (Vayra's Sector, 2026-11-19).
- **Calls into game internals the target renamed** (RC10: Station Augments, Wide Horizons, CTB): revive computes
  `obf-relink`'s plan from the core of the build `working/mod_info.json` declares to the target, and applies it only with
  `--approve obf-relink` named for that run. A standing approval does not cover it. REVIEW the plan in REVIVE.md, then
  live-test. When no installed core reports the declared build, pass `--relink-from <core the jars link against>`. A
  gameVersion fix, same base (RC9 -> RC10) or another (0.97a -> 0.98.5a), waits until every jar is relinked (ROADMAP-3 96.11).
- **The report draft says BLOCKED on javac errors** that are only missing libraries: since 93.36, revive passes its own
  providers; with an older build, run `revival-report-draft <working> --vanilla-core <core> --providers <RC8 mods> --apply`.

## 3. The owner's decisions

Group the findings for the owner:
- **real:** fix now;
- **as authored:** accept, with the evidence;
- **setup-dependent:** for example an optional Nexerelin integration behind an `isModEnabled` guard;
- **already so on the previous build:** say this plainly. A mod that runs on RC8 still lists many findings that are
  identical there (93.34).

Recommend one option per group. After the owner rules, record each finding:

```
bridgeforge escalation accept "In operation/<Name>" <finding-or-packet> --reason "<evidence>; owner <date>: '<their words>'"
```

Quote the owner's words in the reason. Run `revive` again until it ends UNATTENDED_DONE, then check that the report draft
reads READY_FOR_LIVE_TEST; `probe-group plan` requires both.

## 4. Live test on Test1 (the 0.98.5a rig)

- **Copy the workspace to Test1** (the `test1-run` skill), keeping paths relative.
- **Plan and install:**
  `bridgeforge probe-group plan "In operation" --rig "In operation\_rig-0985a" --write <plan>`, then
  `probe-group install N --plan <plan> --rig ...`.
- **Libraries the mod declares** must be in the rig's `mods/`; `probe-group install --libs-from MODS_FOLDER`
  copies in the ones the rig lacks (93.5). Run `rig-doctor` before a run: its `launcher_prefs` check fails when no licence key is stored.
- **Smoke, then live**, as one-off interactive scheduled tasks (`test1-run`). On Test1 start the game directly (95.4):
  `probe-group live TESTID --direct --client-top -200 --bat run-j25-frpp.bat` (smoke and `live-queue` take the same options).
  Leave Test1's mouse alone during a live run.
- **`probe-group report <log> --rig ...`** judges the run by the probe config kept beside its manifest (93.29); `--config FILE`
  names another one.
- **Harmless report lines** (orphan CSV rows, conditional content): record the owner's ruling per id in
  `working/reports/probe_accepted.json` as `{"check", "subject": "<kind>:<id>", "reason"}`.
- **Never read, print or copy the licence key.**

## 5. Record and archive

The owner's standing word (2026-12-21): record and archive every live run that passes. A failed or stuck run is triaged, never
recorded. Experiments, compositions, gene and diagnostic runs are never recorded or archived.

```
bridgeforge probe-group record <TESTID> --rig "In operation\_rig-0985a" --accept --archive --note "<the owner's words; what ran>"
```

`record` refuses when the run is not bound to its staged inputs, for example when the probe config changed since the
launch. Re-install that group's config, or run again.

To archive a mod that is already recorded LIVE_VALIDATED, run `bridgeforge archive "In operation/<Mod>"`. Like
`record --archive`, it first records:
- what the files prove (`audit-explain --auto`): the credits file, moved work files, rows only added, and translations whose
  records sit in `scratch/translation/` or a translate-batch work folder;
- the owner's standing LOCAL_ONLY licence decision (2026-09-27), when the mod has none.

If it still refuses, explain each remaining file only from a record that shows why it changed:
- the revival report;
- `reports/ESCALATION_REVIEW.md`;
- a ROADMAP item carrying the owner's decision;
- an earlier `SHIPPED_CHANGES.json`.

Check the diff matches the record before `audit-explain FILE... --reason`, and never guess a reason. A baseline gone stale
through an owner-ordered `+bf.N` bump is re-stamped with `baseline-accept --reason`, naming what carried over.

## 6. A mod changed after archiving

1. `bridgeforge restore-from-done "Done/<Mod>" --queue "In operation"`. It finds the shipped folder even when its name differs
   from the archive's (Station Augments). It refuses when a workspace of that name exists: look at it first.
   - **For a new game build** add `--for-retarget` (ROADMAP-3 96.10): an existing workspace moves to
     `In operation/_stale-<date>/` (never deleted), and the archived report and plan are kept as `*.previous-build.md`, so
     revive drafts the new build's report.
2. Fix it, then `bridgeforge bump-version "In operation/<Mod>" --note "<what changed>"` (`+bf.N`, MOD_CHANGELOG).
3. Revive until UNATTENDED_DONE; check that the report reads READY_FOR_LIVE_TEST. A workspace restored without
   `--for-retarget` keeps the old report, which blocks the draft: `revival-report-draft "<ws>/working" --vanilla-core <core>
   --providers <rig mods> --apply --force`.
4. Live-test it again, then `record --archive --refresh`. The old archive moves to `Done/_replaced-<date>/`.

Never edit Done/ in place.

**A newer upstream version replaces our copy:** compare its `mod_info.json` dependencies with those of the copy it replaces. A
dependency we added (a library the author never declared) is gone in the new download, so add it again before the first run.

**Run `install`, `live` and `record` from one checkout.** `record` compares the run with what was staged; another checkout may hold
another probe or other rules.

## Owner rulings to apply without asking again

- Keep CSV rows that have no file and that nothing uses; ignore their warnings ("keep them and ignore warning if it doesn't
  affect anything").
- Over-budget variants that the reference build shares: accept as authored (ruling option 2).
- A weapon that does not fit its slot, by size or by type (`variant-weapon-slot-mismatch`): accept as authored, never fix
  ("Keep as authored", 2026-11-27, extended to type mismatches the same day). RC9 keeps such a weapon in the loaded variant,
  the built ship and combat, and it fires (RC8-56 sizes, RC8-57 types).
- More wings than the hull's bays (`variant-wings-exceed-bays`): accept as authored ("Keep as authored", 2026-11-27). RC9
  keeps every wing in the variant and launches only as many as there are bays (RC8-58).
- The owner withdrew the 2026-09-29 rule that dropped these weapons and wings. `variant-weapon-slot-missing` (a weapon in a
  slot the hull lacks) was re-approved as a standing fixer the same day ("Re-approve it"): that is a Fatal when the ship is
  drawn (RC8-17).
- Revive applies the two "Keep as authored" rulings itself (98.23 l, `bridgeforge/standing_acceptances.json`): it lists them
  under "Accepted as authored by standing rule" in REVIVE.md and the report draft and never asks. Add a new ruling for every
  mod there, with the owner's words and the RC8 rows, and set its finding's tier to `none`.
- `csv-row-extra-columns` (trailing cells, a space before a quoted field) and `csv-missing-design-type-column`: accept as
  authored. The game ignores cells past the header, reads the quoted field correctly, and shows "Common" without the
  column (RC8-62). Their standing approvals were withdrawn on 2026-11-27 (owner: "I will follow your recommendations").
  Since 2026-12-17 revive accepts `csv-missing-design-type-column` itself (standing table), and the SAFE padding of
  `csv-row-extra-columns` (100.8: an entry may name the `classifications` it covers). A spilled row (MANUAL, content past
  the header) is not covered: it loads into the wrong columns and still comes to the owner.
- `undeclared-library-dependency` is declared only when no file of the mod checks `isModEnabled("<id>")` (100.8). A
  check in another class (CTB's `hasShaderLib` flag guarding its wrapper classes) marks it `guard:present`, and the fixer
  leaves it to the owner: declaring it makes an optional library mandatory.
  `csv-fullwidth-number` stays a standing fix, because full-width digits read as 0 (RC8-61). So does `data-file-not-utf8`:
  in JSON the byte becomes U+FFFD (RC8-60).
- Record each acceptance per workspace with `escalation accept "<ws>" <finding> --reason`, quoting the rule. Do not use the
  queue-wide `escalation rule --accept`: it writes into every escalated mod's baseline.
- Mods that are active upstream are skipped (AoTD, 2026-11-17). Abandoned mods are ported, however hard the port.
- A probe `class-sweep` FAIL whose missing class belongs to another mod is setup-dependent and accepted ("UAF/nex is accepted
  since it initially declares it as required. This can be set rule for everything else.", 2026-11-27) when:
  - that mod was not enabled in the run;
  - the mod under test declares or integrates with it (a `mod_info` dependency, its config, an author note);
  - the class loads in a run where that mod is enabled.

  Record each class and `all-classes` in `working/reports/probe_accepted.json` with `check: class-sweep`, quoting the rule.
- A MagicLib bounty whose `required_mods_id` the run did not enable is conditional, not a failure (owner 2026-12-21, "Yes"
  to making it a standing rule; ROADMAP-3 104.17). The report sets it aside from a config built since; for an older run,
  record it per bounty in `probe_accepted.json` with `check: bounty`, quoting the rule.
- A class-sweep sandbox refusal ("File access and reflection are not allowed to scripts") is a real failure (RC8-40): accept
  it per line only with evidence that the mod's own code never loads that class (104.15; FER's bundled `org.joml`, 2026-12-21).
- Record and archive may run on White_Legion as long as the result is synced to Test1, which holds the main `Done/` ("You can
  keep archives on white legion as long as they get synced to test1", 2026-11-27). Sync the recorded workspace, hash-checked,
  then `archive --refresh` there. Commit any changelog or licence fragment either machine writes (98.20).
- **A `rules.csv` command from another mod.** Example: `Nex_RebellionActions` is a Nexerelin command. A missing command is a
  Fatal at load, and no `isModEnabled` guard in the Java covers it: commands resolve while rules load, before mod code
  runs. Declare that mod a dependency in `mod_info.json` ("For now add nex. to its mod_info.json unless we know more like if
  it has a guard for nex.", owner 2026-12-18, CJY's Toy Box; ROADMAP-3 100.8, check 100.9). Back up the old file in
  `scratch/` and record it.
- **Conditional content the probe misses.** Example: a star system created only from a dialog option (Wide Horizons'
  Hybrasil Echo, javap call chain). Accept it in `probe_accepted.json` with the call chain as evidence (owner 2026-12-18:
  "i'll follow your recommendation").
- **After a live run, change nothing the run staged before you record it.** That includes the rig's library copies.
  `record` refuses when a staged file changed since launch. Put the tested copies back to record, then update (100.8,
  2026-12-18).
- **archive's stale-baseline hint gave a bare name before 100.13.** Pass `baseline-accept` the path:
  `baseline-accept "In operation/<Mod>" --reason "..."`.
