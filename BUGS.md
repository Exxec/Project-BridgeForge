# Bridgeforge bug ledger

## Found by the 2026-10-22 live batch (Ironclads, EPTA, Zorg)

### LIVE-001 — `probe-group report` attributes a run's verdicts with the rig's current state

- Impact: wrong attribution. Re-reading EPTA213BF2-20261022 and the six IC-*-20261022 logs after the batch labelled every
  verdict "zorg": the report took group membership from `<rig>/rig_up_state.json`, which the last run of the batch (Zorg)
  had overwritten. A run's own `<TESTID>.manifest.json` already binds its mods and files.
- Fix: read membership from the run's manifest (rig state only when no manifest exists), and say "same findings as accepted
  run X" when a FAIL matches the workspace's accepted baseline (the EPTA comparison with EPTA213-20261013 was done by hand).

### LIVE-002 — A total conversion that replaces `data/missions/mission_list.csv` fails the live driver

- Impact: false FAIL. Ironclads replaces mission_list.csv, so the probe's own `bfprobe_combat` mission is never listed; all six
  Ironclads launches (FR and direct, Java 25 and 28, with and without the pre-patcher) reached the campaign with FATAL 0 and
  `campaign|END`, but `probe-group live` exited 1 because the combat stage could not start.
- Fix: when the enabled mods replace mission_list.csv and the probe mission is absent, record the combat stage NOT_TESTED
  with that reason instead of failing the run.
- See also: ROADMAP-3 item 88.21 describes the same problem (the staged `mission_list.csv` differs from the candidate by the probe's own row); it is proposed, not started, so this entry stays open.

### LIVE-004 — `rig-up` leaves stale files from earlier revisions in the rig copy

- Impact: unrecordable run. Zorg's rig copy still held `data/world/factions/player.faction` from a 2026-09-27 revision that was
  later removed on purpose (package validations record `player_faction_absent: true`). Sync never deletes extras, so the staged
  copy differed from the candidate and `record --accept` refused ZORGBF10B-20261022 ("staged files differ from the candidate
  working copy"). The run still tested the stale file. Moved aside by hand to `_rig/scratch/moved-20261022-stale-extras/`.
- Fix: `rig-up` moves every rig file absent from the candidate into `_rig/scratch/moved-<date>/` (logged, never deleted) before
  staging, so the staged copy always equals the candidate.
- **Fixed:** 96.12 (2026-11-22): `sync_working_copy` (`probe-group install`, `rig-up`) moves each rig file the working copy no longer ships into `<rig>/_stale-staged/<UTC time>/<mod folder>/` and never deletes one (`tests/test_probe_group.py` `SyncStaleFilesTests`).

### LIVE-003 — The pre-patcher edits its own staged files at launch, reported as drift

- Impact: noise. Every `-prep` run's `.completed.json` says `staged files of starsector_prepatcher changed since launch`.
- Fix: exclude the pre-patcher's self-managed files (its cache/patched output) from the run's drift check, keep the rest.
- **Fixed:** 93.41 (2026-11-17): `run_manifest.RUNTIME_OUTPUT_DIRS` keeps the pre-patcher's own `logs` folder out of its staged hash (`tests/test_run_manifest.py` `test_a_mods_own_runtime_log_is_not_drift_but_its_payload_is`).

## Found by the 2026-10-20 dropped-feature sweep

### FIX-001 — A data-file-not-utf8 fix left a backup and no file: All the Domain Drones shipped without rules.csv

- Impact: shipped content loss. `In operation/All-the-Domain-Drones-New-Drones/working/data/campaign/` holds
  `rules.csv.pre-bf-fix-data-file-not-utf8.bak` (1,452,325 bytes, 2026-09-27, byte-identical to the downloaded original,
  sha256 prefix `99016f258998987e`) and no `rules.csv`. Both archived zips in `Done/All-the-Domain-Drones-New-Drones/`
  (0.6 and 0.6-with-readme) have no `rules.csv` either, so every rule the mod defines (14,297 lines: drone interactions and
  dialogue) is missing from the archived revival. The archive says LIVE_VALIDATED (2026-10-05): a boot and campaign load
  does not notice a missing rules.csv, so the live gate passed.
- Source evidence: the original fails UTF-8 at byte 286,759 on an isolated CP-1252 apostrophe (`It\x92s`), which
  `_fix_data_file_not_utf8` accepts and re-encodes; `apply_fix` backed the file up but the re-encoded file is absent.
  An audit of all 867 `.pre-bf-fix-*.bak` files under `In operation/` and `Done/` found this the only backup whose
  working file is missing (six others sit in `scratch/` folders by design).
- Cause (2026-10-20): not code. The fixer ran correctly on 2026-09-27 (ledger `data-file-not-utf8 ... APPLIED`
  2026-09-28T01:24:43Z); the repaired file (1,452,429 bytes, mtime kept 2026-09-27 20:24:38) was moved by hand to
  `scratch/removed/rules.csv` on 2026-10-05 09:02:58, ten minutes before the archive (09:12:55). Re-running the fix gives
  bytes identical to that scratch copy. No BridgeForge code writes `scratch/removed/`. The same hand-made folder exists in
  Aivon-Republic (`special_items.csv`, replaced: `working/` has one) and Yellowjackets-Mining-Conglomerate (`tpc.wpn`, a
  shadow of the vanilla Thermal Pulse Cannon, so its removal is the vanilla-shadowing clean-up; the ships use vanilla's).
- Guards (2026-10-20, regardless of cause): `apply_fix` re-reads every written path and raises with the backups kept
  (`_verify_applied`); new MANUAL finding `fixer-backup-orphaned` (`fixer_backups.py`, scratch backups ignored);
  `archive_mod` refuses a workspace with an orphaned backup; `archive-preflight` marks a ZIP holding one unsafe to stage.
  Tests: `tests/test_fixer_backups.py` (9). Hand removals now have a record format (`reports/REMOVALS.json`, item 77.19).
- Restore (2026-10-20, local): `working/data/campaign/rules.csv` re-created from the backup through the guarded fix;
  valid UTF-8, differs from the original only at 52 re-encoded CP-1252 bytes; rescan `scratch/bf-scan-fix001/` (16
  findings, none `fixer-backup-orphaned`; the new `rules-csv-curly-quote-unreadable` REVIEW needs a look).
- Status: CLOSED 2026-12-22. The file stays out, on the owner's word ("yes to both"): it is an outdated copy of the game's
  whole `rules.csv`, not the mod's rules. Of its 3,462 rows 2,527 equal RC10's and none names the mod's drones; shipping it
  would put old text over about 880 current game rules. The "every rule the mod defines" above was wrong. The reason is in the
  workspace's `REMOVALS.json`; the mod passed live without it (RC10LV-G17-0985a-20261221) and is archived. The guards stay.

## Implementation issues identified during the 2026-10-18 documentation audit

### DOC-001 — Archive refresh contradicts the preservation contract

- Strategic impact: S1 blocker for safe revision finalization; item 75 R5 also requires prior-archive preservation.
- Source evidence: `bridgeforge/archive.py:archive_mod` calls `_remove_previous_archive` when `refresh=True`;
  that helper calls `safe_rmtree(target, [done_dir])`. The CLI help also describes deletion. This is source evidence,
  not a newly performed destructive/live test. The local agent contract requires moving old archives aside, never deletion.
- Affected paths: `archive --refresh` and `probe-group record --archive --refresh`. Do not use them on known-good archives.
  The separate `move_aside=True` path with `refresh=False` does preserve an old archive; it does not make refresh safe.
- Required implementation: preserve the prior archive before replacement, refuse unsafe/conflicting destinations,
  and recover or clearly report failures without losing the old artifact. Test old bytes surviving success and injected
  failure; qualify against the S1 candidate/acceptance contract. Documentation edits do not close this issue.
- Status: FIXED in the commit "Fix item 75 DOC-001: archive refresh moves the previous archive aside" (`git log --grep DOC-001`).
  `archive_mod(refresh=True)` now validates the target (directly inside Done/, holds an ARCHIVE_NOTE.md), moves it to
  `Done/_replaced-<date>/<Mod>[-N]` with the existing move-aside helper (a holder that is a link or a file is refused),
  and `_remove_previous_archive` is gone. If the new write fails part-way, the partial archive is moved to
  `Done/_failed-<date>/`, the earlier archive is moved back, and the ArchiveError states where each one is. CLI help for
  `archive --refresh` and `probe-group record --refresh` no longer says delete. Tests: `tests/test_archive_preserves.py`
  (old bytes survive success and an injected failure, `-N` suffix on a conflicting destination, unsafe targets refused) and
  `tests/test_probe_group.py::test_record_refresh_replaces_an_earlier_archive_only_when_asked` (group path). Not
  live-tested against a real Done/ archive; the S1 candidate/acceptance qualification still applies.

## Resolved in the historical "1.0 hardening" tranche

The tranche name below is historical, not a claim that package version 1.0 has been released. The current package
identifies as 0.4.2; latest published tool release is the 0.2.0 pre-release (checked 2026-10-21). It was the 0.4.0 pre-release
from 2026-11-17 (`docs/RELEASE_0_4_0.md`), then 0.4.1, a full release (`docs/RELEASE_0_4_1.md`),
which fixes the four security problems 0.4.0's receipt lists, and since 2026-11-18 it is 0.4.2, a full release
(`docs/RELEASE_0_4_2.md`).

| ID | Resolution |
| --- | --- |
| BUG-001 | All workspace and migration targets are resolved beneath their permitted root. |
| BUG-002 | Manifest paths and checkpoint restores are containment-checked. |
| BUG-003 | Immutable checkpoints receive deterministic numeric suffixes on repeat runs. |
| BUG-004 | Apply preflights every approved edit and restores originals if a write fails. |
| BUG-005 | Java UTF-16 offsets are converted before Python source slicing. |
| BUG-006 | Subsequent same-file rules are surfaced in plan conflicts instead of omitted silently. |
| BUG-007 | JAR inspection reads bounded headers and rejects archives over entry/uncompressed-size limits. |
| BUG-008 | Save-risk compares identifier values across the union of original and working files. |
| BUG-009 | Compiler paths are normalized relative to the workspace working copy. |
| BUG-010 | AST analysis and javac compilation use argument/source-list files. |
| BUG-011 | MANUAL and UNKNOWN rules cannot be automatically applied. |
| BUG-012 | Explicit empty pack selections no longer fall back to core rules. |

## Original review evidence

### BUG-001 — Migration paths can escape the working copy

- Severity: Critical
- Area: migration planning and apply
- Evidence: `bridgeforge/migrate.py` joins unvalidated `rule.file` and planned `migration["file"]` to the working-copy path.
- Impact: an absolute path or `../` path from an external rule pack or altered plan can modify files outside the workspace, violating the source-safety contract.
- Required fix: resolve each target and require it to remain beneath the working-copy root before reading, planning, or writing.

### BUG-002 — Workspace manifest paths are not contained

- Severity: Critical
- Area: workspace loading, checkpoints, rollback
- Evidence: `bridgeforge/workspace.py` reads `original_reference` and `working_copy` from the manifest and joins them to the workspace without containment validation.
- Impact: a modified manifest can direct checkpoint or rollback operations outside the workspace.
- Required fix: resolve manifest paths and reject any path outside the workspace before every operation.

### BUG-003 — Planning and pipeline runs are not repeatable

- Severity: High
- Area: migration planning and pipeline orchestration
- Evidence: `build_plan()` always creates checkpoint `01-scanned`; a second run fails because the checkpoint already exists. Applied plans similarly reuse `02-approved-fixes`.
- Impact: retrying a failed or revised pipeline requires manual workspace surgery.
- Required fix: make checkpoints immutable but uniquely numbered, or explicitly reuse an equivalent checkpoint only after hash verification.

### BUG-004 — Migration application can leave a partial state

- Severity: High
- Area: migration apply
- Evidence: `apply_plan()` writes each approved file before validating the rest of the plan; an error later in the loop exits before a manifest/checkpoint is written.
- Impact: the working copy can contain undocumented partial changes.
- Required fix: validate all approved targets first, then apply atomically with a recovery manifest/checkpoint.

### BUG-005 — AST method offsets disagree with Python Unicode indexing

- Severity: Medium
- Area: Java AST transformations
- Evidence: javac source positions are UTF-16 offsets, while Python slices Unicode code points using the reported position.
- Impact: source containing non-BMP characters before a matched invocation may skip or misaddress a migration.
- Required fix: exchange byte offsets or UTF-16-aware offsets, with Unicode regression fixtures.

### BUG-006 — Later migration rules for the same file are silently omitted

- Severity: Medium
- Area: migration planning
- Evidence: `planned_files` suppresses every later rule targeting an already planned file.
- Impact: valid independent migrations disappear from the plan without a finding or explanation.
- Required fix: compose non-overlapping edits deterministically; report conflicts explicitly.

### BUG-007 — JAR scanning can decompress unbounded class entries

- Severity: High
- Area: intake scanner
- Evidence: `bridgeforge/scanner.py` uses `archive.read(name)[:8]`; `ZipFile.read()` decompresses the entire entry before slicing it.
- Impact: a malformed or hostile mod JAR can cause excessive memory/time consumption during a supposedly safe scan.
- Required fix: read only the first eight bytes through a bounded archive stream and enforce archive/file limits.

### BUG-008 — Save-risk analysis misses changed identifier values and deleted files

- Severity: High
- Area: save-risk analysis
- Evidence: `bridgeforge/save_risk.py` compares the set of matched field *names*, not their values, and only iterates files still present in the working copy.
- Impact: changing `factionId` from one value to another, or deleting a file containing persistent IDs, can produce no warning.
- Required fix: compare identifier key/value evidence across the union of original and working files, including removals.

### BUG-009 — Compile feedback cannot normally match javac source paths

- Severity: Medium
- Area: compile feedback
- Evidence: javac diagnostics normally begin with an absolute source path; `compile_feedback()` checks whether the relative planned path ends with that absolute path.
- Impact: known planned migrations are omitted from compiler feedback for real builds.
- Required fix: normalize diagnostic paths relative to the working copy before candidate matching.

### BUG-010 — Large source sets can exceed process command-line limits

- Severity: Medium
- Area: AST analysis and compilation
- Evidence: `java_ast.py` and `build.py` pass every Java source path directly on one subprocess command line.
- Impact: large installed mods can exceed Windows command-line limits, causing analysis/compile failures before Java starts.
- Required fix: use javac argument files or bounded batches, with large synthetic-source regression coverage.

### BUG-011 — MANUAL and UNKNOWN migration rules can be applied

- Severity: High
- Area: migration apply policy
- Evidence: `apply_plan()` accepts any migration whose ID is supplied through `--approve`; it does not reject `MANUAL` or `UNKNOWN` classifications.
- Impact: classifications that are supposed to require human resolution can still alter a working copy through the normal automated apply command.
- Required fix: permit automated apply only for `SAFE` and explicitly approved `REVIEW` rules; reject `MANUAL` and `UNKNOWN` rules regardless of CLI approval.

### BUG-012 — Empty selected packs fall back to the default core rule pack

- Severity: Medium
- Area: pack selection
- Evidence: CLI uses `selected or None`; selecting a scaffolded pack with no rules produces an empty list, which `load_rules(None)` converts into the default V0.2 core rules.
- Impact: `--pack java` or another empty pack can plan an unrelated metadata migration.
- Required fix: distinguish “no pack/rule option supplied” from “an explicitly selected pack set resolved to zero rule files.”
