# Whole-repository review log (ROADMAP-3 item 106)

The plan and the nine kinds of fault are in [WHOLE_REPO_REVIEW_PLAN.md](WHOLE_REPO_REVIEW_PLAN.md). One entry per area: the commit reviewed, the
places looked at, the verdicts, and what was **not** looked at. An interrupted review resumes from here.

## Phase 1: the places to look at (2026-12-28)

`python tools/review-suspects.py` lists them; `--area live,rig,probe` prints one area's places with file and line. The list is made anew from the
code each time, so an entry below names its commit. A place is not a fault: most will be sound. The rules are wide on purpose, and cannot see a
fault that is written some other way, so a reviewer reads the area as well,
and these counts are never the coverage by themselves.

| Area | K1 | K2 | K3 | K4 | K5 | K6 | K7 | K8 | K9 | All |
|---|---|---|---|---|---|---|---|---|---|---|
| atlas | 9 | 6 | 0 | 38 | 0 | 16 | 1 | 2 | 0 | 72 |
| bytecode | 51 | 11 | 9 | 39 | 0 | 38 | 0 | 5 | 0 | 153 |
| claude | 7 | 6 | 6 | 10 | 0 | 5 | 0 | 0 | 0 | 34 |
| corpus | 9 | 2 | 1 | 12 | 0 | 14 | 0 | 2 | 0 | 40 |
| escalation | 34 | 4 | 2 | 35 | 0 | 17 | 1 | 10 | 0 | 103 |
| fixers | 115 | 8 | 0 | 53 | 0 | 37 | 15 | 3 | 0 | 231 |
| genome | 66 | 3 | 3 | 73 | 0 | 71 | 2 | 9 | 0 | 227 |
| live | 51 | 7 | 1 | 51 | 0 | 13 | 6 | 1 | 0 | 130 |
| probe | 43 | 6 | 2 | 55 | 0 | 25 | 1 | 3 | 0 | 135 |
| probe-mod | 183 | 0 | 0 | 81 | 0 | 0 | 0 | 0 | 0 | 264 |
| research | 13 | 1 | 1 | 16 | 0 | 12 | 0 | 3 | 0 | 46 |
| rig | 17 | 1 | 0 | 18 | 0 | 15 | 0 | 0 | 0 | 51 |
| root | 413 | 82 | 56 | 496 | 0 | 298 | 30 | 40 | 0 | 1415 |
| save | 26 | 2 | 0 | 33 | 0 | 14 | 1 | 0 | 0 | 76 |
| scan | 206 | 66 | 3 | 222 | 0 | 70 | 15 | 10 | 0 | 592 |
| tests | 0 | 0 | 96 | 0 | 22 | 0 | 0 | 0 | 459 | 577 |
| tools | 7 | 8 | 6 | 8 | 0 | 9 | 0 | 1 | 0 | 39 |
| **All** | 1250 | 213 | 186 | 1240 | 22 | 654 | 72 | 89 | 459 | 4185 |

Not searched (read these by hand): 2 .csv, 2 .jar, 157 .json, 8 .md, 11 .txt, 4 .yml. They hold rules and texts these searches do not know.

K9 (a test that still passes when its fix is taken out) cannot be read from the code. What is listed is the likeliest form: a test that asserts only
that something is absent or empty. A reviewer proves one by taking the fix out (`mutate_check.py`).

## Phase 2: the pilot on `live/`, `rig/` and `probe/`

Reviewed at f8c31a88, 2026-12-28, by one fresh read-only agent.

| Measure | Result |
|---|---|
| Size | 41 files, 11,700 lines, all read whole; callers read in part |
| Cost | 295,000 tokens, 52 tool calls, about 6 minutes |
| Faults reported | 13, and 3 minor ones |
| Shown by a snippet or a test | 12 of the 13, and one minor one; the rest follow from the code |
| False alarms | none so far; 2 reports were narrowed when fixed (4 and 5) |
| At a place phase 1 listed | 3 of the 13: the lists alone would have missed most of them |

| # | Kind | Fault | Verdict |
|---|---|---|---|
| 1 | K1 | `combat-round` is logged when the game defines the mission, so a run stuck on the mission list had "shown combat" and `record --accept` took it | fixed: START and END are needed, and every planned round must have started |
| 2 | order | the PASS record was written before acceptance was decided, so a stopped record still opened the archive gate | fixed: written afterwards, `NOT_ACCEPTED` for a refused member |
| 3 | K6 | a record without `--accept` wrote LIVE_VALIDATED for an unbound run, with a sentence claiming combat | fixed: says what the log shows; the same findings stop it |
| 4 | K8 | a FAIL line no member owns changed no verdict, and `regress` did not name it | fixed in `regress`; the record already stopped on it |
| 5 | K4 | a content-parity (or gene-expression) stage that threw read as a pass | fixed: UNCLEAR. A log with no parity line at all still reads NOT_OBSERVED |
| 6 | K8 | a later FAIL of the same files left the older PASS current | fixed: `CONTRADICTED` until they pass again |
| 7 | K3 | a killed harness leaves the owner's launcher values pinned | fixed in 106.5: kept on disk while the run lasts |
| 8 | K6 | `probe-group install` and `rig-up` kept a leftover probe profile, which replaces the setups | fixed: `retire_profile` |
| 9 | K4 | the saves check compared one install with another's baseline | fixed: SKIPPED, and says so |
| 10 | K6 | vanilla rows came from a fixed `_rig` folder | fixed: the core the probe runs on |
| 11 | K2 | `GRP-A2` in a report hid `GRP-A` | fixed: the whole id |
| 12 | order | the ledger ordered one day's runs by name | fixed: by time |
| 13 | K3 | the rig stayed owned when reading the launcher values failed | fixed |
| minor | K7, K6 | `#` rows counted in the mission list; `rig-reset` did not ask who owns the rig | fixed |
| minor | - | a `.ship` in a subfolder | fixed in 106.5 |

Found while fixing 3: the summary line `content-ids|all-content` belonged to no one, so one member's bad id stopped every other member's record. Fixed.

**Did they touch a result we rely on?** Read-only check of every run record against its own log: 274 workspaces, 600 PASS rows. Nine old runs
(2026-10 and earlier) had no battle in the log, and all of their mods passed again later with one. No mod's newest PASS lacks a battle, an unowned
FAIL line other than accepted content-parity ones, or a later FAIL. Nothing needs a retest.

**Not looked at:** `save_reload_run.py`, `mass_test.py`, `java_matrix.py`, `prepare_test.py`, `bf-test.ps1`; K9 (whether the area's tests fail without
their fix); the probe's Java beyond the lines that were needed. The 316 listed places were read with the files, but only the fault places have a
written verdict each.

## Phase 3, area 1: the code that writes to mods

Reviewed at 15f33a40, 2026-12-28, by two fresh read-only agents. The owner approved going on the same day. "Shown" means the reviewer ran it on a
made-up mod; "code" means it follows from the lines. The verdict column is filled in as each one is checked and fixed.

| Measure | 1a: fixers and other rewriters | 1b: workspace life cycle |
|---|---|---|
| Cost | 368,000 tokens, about 5 minutes | 232,000 tokens, about 7 minutes |
| Faults reported | 16 groups | 16, and 8 smaller |

| # | Kind | Fault | Basis | Verdict |
|---|---|---|---|---|
| A1 | K7 | `conversion.py`: the `supplies/day` conversion writes `#"Old Ship"` as `"#""Old Ship"""`, so a commented-out hull loads; cells past the header are dropped | shown | fixed: each record keeps its own text, `#` rows are untouched, extra cells stay, hulls left blank are named |
| A2 | K7 | `procgen.py`: the added row is in vanilla's column order, not the mod's | shown | fixed: the row is placed by the mod's own header and line ends; a table with no usable header is refused, a missing column is named |
| A3 | K7 | `strip_plan.py`: `vendor-copy` of a hull mod row uses the provider's column order and can glue it to the last row | shown | fixed: the row is placed by the target's header after a complete last line; a header-only table is kept; left-out values are listed in the dry run too |
| A4 | order | `translation.py`: two keys translated alike give a repeated JSON key; a quoted `#` in a translation is not refused | shown | fixed: the second key, and an edit on a line the game would cut at `#`, are left unchanged and reported |
| A5 | K2 | `translation_formats.py`: translating a jar string also renames a field, method or class that shares the constant | shown | fixed: a string that shares its constant with a name gets a constant of its own; a string that is the name of an enum constant in any of the mod's classes is left as it is in every class, script and data file and reported; the source gets only what the jar took |
| A6 | K7 | `encoding.py`: with `gbk` named, bytes that happen to be valid UTF-8 are kept as wrong characters | shown | fixed for `gbk` and `gb18030`: read whole, UTF-8 lines of a mixed file kept, an undecidable line and a line of both encodings refused, a line readable both ways named; `shift_jis` left: an existing test wants valid UTF-8 kept inside a line |
| A7 | K7 | `carrier_bays.py`, `csv_data.py`: a value for a new column goes past the header when the row has trailing commas | shown | fixed: a new cell goes right after the header's last column, in the sister fixers too (`wing_data.py`, `wing_costs.py`); a row with an unpaired quote is refused |
| A8 | K7 | `csv_data.py`, `wing_costs.py`: a line-by-line edit cuts a cell that spans lines | shown | fixed: both work on whole records; a stray quote is refused. The design type is now matched on the `id` column, not on the first |
| A9 | order | `fixers/__init__.py`: files are written one by one; a failed write leaves half a fix that a second run calls done | shown | fixed: when a write fails every file is put back, new folders go, and the command says so |
| A10 | K2 | `jar_patch.py`: a removed overload is not refused, only names are compared | code | fixed: a member whose descriptor went is refused unless named in `allow_removed`; private and compiler-made members and the constructors of anonymous and local classes are left out |
| A11 | K6 | `csv_data.py`: `csv-vanilla-row-override` also removes a row the finding never listed | shown | fixed: the fixer removes the listed rows only; both use the raw first character (RC8-47) |
| A12 | K4 | `conversion.py`: a dependency version is changed in a comment and reported as done | shown | fixed: comments are not searched, and the result is read back |
| A13 | K2 | `runtime.py`, `interfaces.py`, `removed_api.py`, `signature_rewrites.py`: Java edits that break the file or touch another receiver | shown | fixed: all four (`addMarket` is left alone only on a receiver that is positively no economy), and the braces of `missing-custom-ui-button-pressed-callback` and `spawned-ship-captain-personality-risk` |
| A14 | order | `hand_remove.py`: files can be moved with no record; references inside jars are not checked | part shown | fixed: destinations and the record are checked first, a failure puts the files back or names those it could not, and class uses and strings in loaded jars that hold the path, the file name or exactly the id count as references |
| A15 | K2 | smaller: spaces before quotes in a text, line endings of a Java source, a local path written into `weapon_data.csv` | part shown | fixed: all three; the evidence note also holds no comma, which would have made its comment row a real one |
| A16 | K6 | most fixers do not say which files they left alone | code | fixed: the named fixers use the 104.10 notes, as do `dependency-version-major-mismatch`, `local-weapon-spec-unregistered` and the `supplies/day` conversion |
| B1 | K4 | `src_to_jar.py`: a source with no original is skipped by the proof, and the proof passes | shown | fixed: a source original/ lacks refuses the build and is named |
| B2 | K8 | `baseline.py`: an accepted finding that lists several ids hides later ids; `done_audit` and `revive` read keys without the version stamp | shown | fixed 2026-12-28, as the owner chose: a new acceptance records everything the finding names, and an item added later or a count that rose reopens it; an old one keeps working and `baseline-audit` counts it as not fully recorded. `done_audit` and `revive` read the key and its details together |
| B3 | K6 | `archive.py`, `src_to_jar.py`, `supersession.py`: in a pack the first mod is taken as the original, not the one with the same id | shown | fixed: one lookup (`live_trust.comparison_root`), by id in a pack; no match means nothing is compared; `rebuild-jar` refuses a jar several folders of original/ hold when none is this mod's |
| B4 | root | `rebuild_jar.py`: `--install` can write to `working/working/` or `working/original/` and says installed | shown | fixed: the place inside the mod is worked out from every spelling; a jar outside the mod is not installed |
| B5 | K4 | `rebuild_jar.py`: a class the sources lack is copied in before the comparison, so it passes | shown | fixed: such classes are named and make the result REVIEW, which is not installed, unless `--keep-class` names them (a bundled library); compiler-made ones do not count; each run compiles into its own folder; `escalation apply --rebuild-jar` refuses a class whose source the attempt removed |
| B6 | K4 | `intake.py`: a raw zip is reused when only the file names match | shown | fixed: compared byte for byte |
| B7 | stale | `state_snapshot.py`: after one failed file the next snapshot skips a new archive | shown | fixed: a finished source is skipped only when its files are unchanged |
| B8 | stale | `state_snapshot.py`: deletions are never recorded, so a restore mixes old and new | shown | fixed: deleted files stay in the copy, are listed in the snapshot's record (whole source folders too) and left out of a restore; what lies behind a link that leads nowhere is an error, not a deletion |
| B9 | K6 | `cmd_archive.py`: `archive --json` takes no snapshot | code | fixed |
| B10 | stale | `revive_queue.py`, `done_audit.py`: a resumed run accepts a result for another core, or for an archive replaced since | shown | fixed: `content_parity.py` too |
| B11 | order | `revise.py`, `workspace_tools.py`: a failed run still raises the version | shown | fixed: the files are put back on failure; `revise` moves the `[BF rN]` tag |
| B12 | K6 | `revise.py`: the previous archive is missed when its folder has another name | shown | fixed: `archive.py` too, and only a folder of the same mod id; a flat Done/ folder still counts as no previous archive |
| B13 | K4 | `revision_renames.py`: an unshipped old jar hides a removed class from the save check | shown | fixed: only shipped jars that mod_info.json names |
| B14 | order | `revise.py`: resuming `finalize` can record the wrong zip | shown | fixed: the zip is found by its name, and a resume finishes the copies |
| B15 | K7 | `copy_drift.py`: a jar named in another case is shipped twice; a commented-out `jars` line is read | shown | fixed |
| B16 | loud | `done_audit.py`: one broken zip ends the audit | shown | fixed: reported as a packaging problem |
| B17 | small | `move_machine.py` line endings; `mod_changelog.py` loses lines on assemble; `descriptions.py` line ends and an old author-only copy; `explain_proofs.py` half an extraction; `build.py` old classes; records not archived; `migrate.py` line endings and BOM | mostly shown | fixed: all eight |

**Not looked at:** `shadow_triage`, `vendor_plan`, `linkage`, `obf_plan`, `obf_rewrite` beyond the lines needed, the Java helper sources, the
catalogue half of `target_bump.py`, and K9. The listed places have no verdict each.

**Did they damage a mod we rely on?** Read-only comparison of 374 workspaces with their originals, 2026-12-28. No mod shows the mark of A1, A6, A7, A8,
A10 (119 patch records), A11, A15 or B4. A2: 28 procgen tables were changed or added, all in vanilla's column order, no row too long. A3: 27 tables miss an id the original had; none
is a glued row or a vanilla row that is commented out. A5: 112 rebuilt or patched jars, no translated member name lost. B1: one mod (Vacuum, whose three
sources are ours). B2: 34 mods accept a finding that lists several ids; the live content and class checks look each id up on their own, so a missing one
would have failed the run. B3: twelve workspaces have several mods in `original/`; only their archive notes are affected. Not checked: A4, A9, A12-A14 (each
stops with an error, or a scan, compile or start shows it), B5 (no record says which jars it rebuilt), B6 (the raw folders are gone).

## Phase 3, area 2: escalation and the agent commands

Reviewed 2026-12-28 at fbf55664 by a fresh read-only agent; `escalation/`, `shadow_triage`, `group_accept`, `translate_batch`, `descriptions_draft`, `recipe_trial` and what they call.

| # | Kind | Fault | Basis | Verdict |
|---|---|---|---|---|
| C1 | stale | `escalation apply` takes an attempt by an old VERIFIED line of the same number, also when the newest one FAILED, and without the run lock | shown | fixed: the attempt's own newest result decides and the folder must agree; the lock is taken |
| C2 | K4 | an agent that timed out or exited with an error is VERIFIED | shown | fixed: FAILED with the exit code or timeout as the reason; its files stay |
| C3 | K2 | `escalation verify` and the gate miss new damage inside a finding that is one per mod | shown | fixed: scans are compared item by item, with counts and classification |
| C4 | stale | a decision sheet accepts findings the owner was never asked about | shown | fixed: the sheet holds what was asked, and a changed question is refused by name; an older sheet needs writing again for `accept` |
| C5 | K7, K3, order | rulings and revocations lost: lines holding U+0085 or U+2028, a line after a torn one, a revocation that cannot be finished, a renamed workspace skipped, the same ruling twice in a day | shown | fixed: one reader and writer (`jsonl_log.py`) with a check against new ones; a revocation finishes on a rerun and names what it did not reach |
| C6 | order | `escalation run --apply` overwrites an edit made to the same file meanwhile | shown | fixed: measured against the start; the attempt stays verified and unapplied |
| C7 | K2 | a group acceptance carries another member's exception to a new version, by count | shown | fixed: the exceptions themselves are recorded and compared |
| C8 | K6 | `translate-batch` and `descriptions draft` hang past their timeout, then end in a traceback | shown | fixed: one runner that ends the whole process tree |
| C9 | K6 | an attempt is scanned without the workspace's settings baseline | shown | fixed |
| C10 | K4 | `escalation sheet --apply` says applied when it was not | shown | fixed: each mod not reached is named, and the exit code is 1 |
| C11 | order | `escalation prune --apply` deletes verified work that was not applied, and ignores a live run | shown | fixed |
| C12 | small | jar sources outside `src/`; `approve-fixer` drops other policy keys; revoked fixers as precedent; `shadow-triage` partial record; a usage limit as FAILED attempts | mostly shown | fixed: all five |

**Second review.** Two fresh agents reviewed the fixes and B2: 17 more findings, all fixed except the limit below. The costliest: an acceptance without details hid new damage an agent made, and
the edit was applied; an acceptance missed `count:43` turning 60, one more faulty line, REVIEW turning MANUAL and a removed null check; a revocation cleaned a copy and called itself done;
one member's record covered another's exception when no mod was on the stack. **Limit:** a list a check cuts short is compared as far as it was shown, with the number of hidden items.

**Did they happen?** Read-only over the real records, 2026-12-28: 337 of 339 escalation ledgers (two are locked) and all 28 rulings. C1: no failed attempt was applied. C2: no accepted
attempt has an exit code other than 0; 22 older ones do not record it. C5: no line is unreadable, and nothing was ever revoked. Not measured: C3, C4, C7 (61 reports carry an acceptance).

## Phase 3, area 3: the scanner

Reviewed 2026-12-28 at 0aeb6292 by two fresh read-only agents, one for jars and Java (D), one for data files (E). A claim about the game rests on javap of RC10 unless a run is named.

| # | Kind | Fault | Basis | Verdict |
|---|---|---|---|---|
| D1 | K7 | the list of classes the game refuses is not the game's: `StringWriter`, `ByteArrayOutputStream` and others missed, `FileReader`, nio `Path` and `InvocationTargetException` wrongly refused | shown | fixed: one copy of the game's rule (RC8-98, seen live in RC10LV-G25) for the scan and the jar tools |
| D2 | K4 | loose scripts outside `data/scripts` and `src`, and wildcard imports, are not checked for refused classes | shown | fixed |
| D3 | K4 | a removed game method called on the mod's own class is never judged | shown | fixed: followed up the mod's classes into the core; unknown when a library is in between |
| D4 | K4 | a class that also implements a JDK interface is not checked for missing game methods | shown | fixed |
| D5 | K7 | a jar mod_info.json does not list still hides loose scripts | shown | fixed: only listed jars count (RC8-99); a mod with jars of which none is listed gets `jar-not-listed` |
| D6 | K7 | the same for a dependency's spare jars, with the advice to delete a working script | shown | fixed |
| D7 | K8 | code that runs *without* another mod is skipped as guarded by it | shown | fixed: the condition is read; the probe uses the same function |
| D8 | K4 | a mistyped `--vanilla-core` gives a cleaner scan with no word about it | shown | fixed: refused; the report names the core or says there was none |
| D9 | K4 | one damaged jar entry hides the rest of the jar from linkage, or ends the scan | shown | fixed, and in five other jar readers |
| D10 | K4 | an optional-library verdict ignores jar classes without source | shown | fixed |
| D11 | K2 | interface checks see the first interface only, and count commented-out methods | shown | fixed |
| D12 | stale | a stored scan stays current after its inputs change | shown | fixed |
| D13 | K4 | `retired-vanilla-class-copy` finds no reference install on this machine and says nothing | shown | fixed: a configured folder; the report says when none is found |
| D14 | K2 | shared-state checks see direct children of the game's classes only | shown | fixed: the mod's own base classes are followed |
| D15 | K8 | a null check on another method's variable of the same name makes a lookup SAFE | shown | fixed |
| D16 | K8 | a partly ported class hides a removed market condition | shown | fixed |
| D17 | K7 | a commented-out row counts as present in `replace-drops-rc8-entries` | shown | fixed |
| E1 | K7 | rows switched off by a `#` in their name column count as defined | shown | fixed, also in the probe, the faction fixer, the fleet and the carrier checks |
| E2 | K4 | one byte that is not UTF-8, or one broken file, switches off every check on that file | shown | fixed: read as the game reads it; a spec file that does not parse is reported |
| E3 | K6 | a repeated key, a row without a key and an open quote are checked in two tables only | shown | fixed: 29 tables (RC8-97) |
| E4 | K6 | a `.system` without a row, and a projectile nothing defines, are not reported | shown | fixed |
| E5 | K6 | required numbers left blank are not reported | shown | fixed |
| E6 | K4, K8 | script classes in seven more tables are never read; a class only in `src/` counts as present | shown | fixed (RC8-94) |
| E7 | K8 | wings in `default_ship_roles.json` are never checked | shown | fixed (RC8-93) |
| E8 | K6 | hull and engine styles and phase sprites are checked for genes, not for mods | shown | fixed: one module for both |
| E9 | K8 | faction files laid over a dependency's faction are skipped | shown | fixed |
| E10 | K6 | a wing's variant, a module's variant, a hull's system and several images are checked by nobody | shown | fixed (RC8-95, RC8-96), as REVIEW |
| E11 | K6 | false alarms: a mission naming `<hull>_Hull`; a dependency's skins and hulls | shown | fixed; `shiproles-wing-id` is a real fault, seen in one rig boot 2027-01-02 (RC8-93) |

**Second review.** Two fresh agents reviewed the fixes, 2026-12-28: 20 more faults (11 in jars and Java, 9 in data files), all fixed. The costliest were made by the first fixes: an old
game method an abstract class passes on was hidden, the `buttonPressed` fixer could replace a working inherited handler, `patch-jar-class` refused classes that had shipped with a refused name,
one file that is not UTF-8 stopped the comma fix for all, and spec files were read from folders the game never lists (RC8-100). Twelve fixes had no test that noticed their removal; each has one now.

**Did they happen?** Read-only over 374 workspaces, the scanner before (0aeb6292) against the one after the first fixes. Real: compiled missions of five mods name ships nothing defines, a Fatal when
the mission is started, which no live run had seen because the probe read only missions with a source: Arkgneisis, Zorg18, KIND STRANGER Disassemble Reassemble (archived), Yuri Expedition and the old
Exigency copy (not archived). The probe reads them now. Four kinds of false alarm came out of the same comparison and are fixed: a skin of a game hull, one class in two jars, a class of a library's
own type, an entity the game leaves out. The refused-class list over Done/ (459 copies, 37,580 classes, 305 jars): only bundled libraries hold classes the old list missed; 18 archives hold
classes it wrongly refused.

**Limits.** A subclass in a jar without source is not seen by the contract check. A quote opened in one row and closed in a later one swallows the rows between without a finding. Icons of submarkets,
conditions and special items are not checked. `obfuscated_members` skips the mod's own classes. The start-up faults of RC8-94 to RC8-97 are read from the game's code, not seen in a run.

**After the second review**, the same 374 workspaces again (6f830a5f): no scan failed, the false alarms are gone, and the summed scan time is 5,543 s against 6,894 s before the review. Nothing new
was called broken except one severity: a utility mod's bundled library (Fast Engine Rendering's JOML) is medium, since a mod that needs it may load it.

**Found by CI, not by the reviewers:** 37 folder walks in `scan/` took the file system's own order, so two machines could list a mod's findings in another order, and a check that keeps the first
find could keep another one. All are sorted, and so are the 99 in the other packages (106.4, kind "order"); `tests/test_walk_order.py` fails on a new one.

## Phase 3, area 4: saves and bytecode

Reviewed 2026-12-29 at 8328aa5e by two fresh read-only agents, one for `bytecode/` (G), one for `save/` (S). All shown on made-up mods and saves, some also on real saves.

| # | Kind | Fault | Verdict |
|---|---|---|---|
| G1 | K4 | relink, port-interfaces, patch-jar-sources and jar-packets call a source faithful when its text, numbers or branches differ from the jar | fixed: one comparison of the whole code, `class_code.py` |
| G2 | stale | relink builds from left-over sources, or from a decompile of an older jar | fixed |
| G3 | K6 | src-to-jar undoes a change made only in the jar, such as a translation, and says PASS | fixed: refused unless named |
| G4 | K7 | a source that is not UTF-8 puts replacement characters into the jar, or stops the queue | fixed |
| G5, G6 | K4 | a second class in a source, and one of two sources of one name, are installed unproved | fixed |
| G7, G8 | K4, K6 | less access, a static change or another superclass passes | fixed: reported, and refused unless named |
| G9, G10 | stale | a relink queue and `java-matrix --skip-known` reuse answers for another core or mod version | fixed |
| G11, G12 | K4 | the code digest misses switch targets; a bytecode rule leaves method references behind | fixed |
| S1 | K4 | "safe to remove" for a save full of the mod's ids | fixed: ids are read under the names the game writes (RC8-101, RC8-102) |
| S2, S7 | K4, order | save-doctor passes a save whose class the new version dropped; a snapshot restore can lose the save | fixed |
| S3, S9, S10 | K4, K7 | save-compat says LOADS for a dropped package, an unreadable jar, an alias it did not see | fixed |
| S4, S11 | K7 | classes in `defined-in=` and `enum-type=`, and NaN in attributes and vectors, are not seen | fixed; what NaN does on load is not proven |
| S5 | K4 | the release gate's content half never ran | fixed |
| S6, S13, S15 | K1, K7 | script counts, save comparison and fingerprint miss objects | fixed |
| S8, S14 | K1 | VERIFIED and CURRENT without anything compared | fixed |
| S12, S16, S17 | K8, K1, K7 | false alarms without a descriptor; a removal plan that leaves a dangling reference; `#` rows count as defined | fixed |

**Did they happen?** Read-only over all 188 steps of the 130 jar patch folders on record (87 mods, 789 changed classes), 2026-12-29. Text and number constants of every changed class: each difference
is a repair made on purpose or the compiler's way of joining text; no replacement characters. For the 287 classes that came from relinked, ported or decompiled sources also calls, fields and
arithmetic: the same. **Limit:** the order of steps and the sense of a branch were not compared, and two jars that exist twice in their mod (Erexeus 1.3.0, Special Hullmod Upgrades) were left out.
No stored save verdict exists in `Done/` or `In operation/`.

**Second review.** Two fresh agents reviewed the fixes: 15 more faults, all fixed, except that a method's `throws` list is still not compared. The costliest: the new comparison ignored a class's own header, so an edit never built was recorded as built (made by
the fix); "safe to remove" did not name enabled mods that need the mod, and stood when a data file could not be read; the release gate gave a false FAIL over another mod's ids (made by the fix).

**Measured on real files.** 359 sources of 25 mods compiled and compared with their jars: 320 the same, 10 really different (Mirfak: the jar was translated, its source was not), 11 do not compile, 18 honest
ones refused (Arkships and RotcesRats, built with Eclipse's compiler; use `patch-jar-class` there). Six real saves keep or improve their verdict; Nexerelin's false "will fail" is gone.
**Limits.** Removed or transient fields are not checked, and the answers say so. A CSV broken after a good header is not noticed. A process killed between the two renames of a restore leaves the old save under its `.replaced-` name.

## Phase 3, area 5: the gene bank and compositions

Reviewed 2026-12-29 at ff5677b0 by two fresh read-only agents: `genome/` rename, edit, insertion, compose and collisions (H), and closure, proofs, bank and impact (G). Shown on made-up mods.

| # | Kind | Fault | Verdict |
|---|---|---|---|
| G1 | K8 | an old fault in the donor hides a new hole in the carrier, and isolation passes | fixed: whole id lists, matched exactly (`isolation.py`) |
| G2, G3 | K4 | the closure loses classes and content, and `missing` stays empty | fixed: a reference the donor answers and the carrier does not is listed as missing |
| G4 | K4 | the verdict ignores what the gene itself lists as missing | fixed: FAIL, or a separate "the donor lacks these too" |
| G5 | stale, K4 | a boot proof can pass on other files than the static proof checked | fixed: the work copy is hashed at staging and at evaluation |
| G6 | K1, K4 | `gene impact` says CLEAN when what the gene needs from the game is gone | fixed (`vanilla_needs.py`) |
| G7, G10 | stale | evidence does not name its game; a resumed bank rebuild keeps old records | fixed (`made_against.py`, checkpoint heads) |
| G8, G9 | K4, K2 | texts from `strings.json` are not carried or mentioned; a library used through a wildcard import is no need | fixed |
| G11 | K4 | "no dependents" although a donor jar class uses the gene | fixed |
| H1 | K4, K7 | weapon and projectile files under `data/shipsystems/` do not exist for the genome code | fixed: one list of spec folders |
| H2 | K7, stale | the gene takes a class from a jar the game never loads | fixed |
| H3 | K4 | `gene collisions` exits 0 on real collisions, four causes | fixed, report schema 6 |
| H4 | K7 | a gene edit can comment out a hull's row and still pass | fixed: refused |
| H5, H6 | K7, K2 | the wrong description when two types share an id; subtraction removes a neighbour's setting | fixed |

**Did they happen?** Read-only over the 10 stored compositions and 415 bank records: no edit comments out a row, all 245 vanilla needs exist on RC10, no record misses a part, and pilots P1-P4 still pass.

**Second review.** Two fresh agents reviewed the fixes: 13 more faults, all fixed. Made by the fixes: isolation failed when a check had cut its list without saying so (one helper, `cut_list.py`, now names what is
left out in 24 scan files), and boot evidence went stale when an unrelated mod changed. There before: subtraction failed over a donor part that rightly uses the gene; a changed copy of a vanilla hull without its own row was
dropped; parts shared with the donor were taken without a word; entity `baseId` and two weapon effect fields were not followed.

**Measured on real files.** 55 genes of six mods: isolation PASS on all, before and after; subtraction FAIL on 40 before and 24 after, each of the 24 a real shared class, projectile or picture. 36 genes of three other donors kept
their members and identity through the second round of closure fixes.
**Limits.** Stored proofs keep their old verdict until they are proved again. The atlas needs one full build before collision reports are made again. Nothing here was seen in a live run.

## Phase 3, area 6: the mod atlas, the corpus tools and the research reports

Reviewed 2026-12-29 at 4fa1b5a7 by two fresh read-only agents: `atlas/` (A), and `corpus/`, `research/` with their callers (B). Shown on made-up mods. These modules change no mod; the cost is a wrong decision.

| # | Kind | Fault | Verdict |
|---|---|---|---|
| A1, A2 | K4, K7 | one bad byte empties a table; an unreadable jar or class counts as "does not use it" | fixed: what was not read is a fact of its own (`atlas_unread.py`) and every answer names it |
| A3 | K6 | `version-impact` misses removed game methods called on the mod's own class | fixed |
| A4, A5, A7 | stale, order | moved, deleted or renumbered mods and replaced archives answer for the current one; old answers reused | fixed: `gone_mods`, checkpoint heads |
| A6, A9 | K7 | commented-out rows count as defined; ids guessed from a constant's name | fixed (`game_csv`, `atlas_constants.py`) |
| A8, A10, A11 | K1, K6 | a removed class's member "unchanged"; the wrong pair compared; "fixed since" from a run with other mods | fixed |
| A12, A13 | order, K7 | a damaged predictions file is wiped; the likely winner taken by folder name | fixed |
| B1 | K7 | versions ordered by number alone | fixed: one order for the package (`version_order.py`), with UNCLEAR as an answer |
| B2, B6, B7, B15-B18 | K4, stale | archives skipped without a word; OK without looking; old answers resumed; our own builds read as an author's release | fixed |
| B3 | K6 | the first mod of a pack is the baseline | fixed |
| B4, B5 | K1, K4 | `research diff` hides a changed field initialiser and what it did not compare | fixed |
| B8-B14 | K4, K2, K1 | "no occurrence" for an unreadable jar, a full class name never found, one name or record explaining an unrelated loss, labels without evidence, counts cut at the display limit | fixed |

**Second review.** Three fresh agents reviewed the fixes: 21 more faults, all fixed but the one under Limits. Made by the fixes: a differing class dropped once two mods ship the script; versions with a space misread between runs; a mod whose
`mod_info.json` could not be read for a moment marked gone; lookups five times slower. There before: SUPERSEDED from an archive without comparing content (now read from the archive, or "a person decides"); a partial old tree used as the whole past.

**Measured on real files.** 212 release pairs rebuilt, none backwards, 13 unclear. In the stored supersession inventory ten mods read UNCLEAR. Templars' report: "added" 21 to 13, "moved" 7 to 2.
**Limits.** A data id stays "checked" when a host's jar cannot be read, though that jar might use it. The corpus index and the atlas must be built again before their answers are used. py7zr and tables inside a real `.7z` or `.rar` were not tested.

## Phase 3, area 7, first part: texts, content, verdicts and records

Reviewed 2026-12-29 at d9e0c4a6 by two fresh read-only agents: what reads or writes a mod's texts and content (A), and what gives a verdict or keeps a record (B).

| # | Kind | Fault | Verdict |
|---|---|---|---|
| A1, A8 | K7, order | a translation could end a quoted cell early and break the table; an apply could stop half way | fixed: the game's own table reading, and all files or none |
| A2 | K4 | `translate-check` OK, 0 left, although files could not be read | fixed: they are listed |
| A3, A4, A11 | K7 | valid ships taken out of vanilla factions, commented-out rows counted as defined | fixed; the Ironclads and Vacuum decisions stand |
| A5 | K4, K2 | `remove` took out files the game still needs | fixed |
| A6, A7 | K7 | a copied description lost text but was credited to the author; a damaged character written into a mod | fixed |
| A9 | order | `carry-records` could write over or lose a record | fixed |
| A10 | K2 | the forwarding fixer wrote into the wrong class | fixed |
| A12 | K4 | `preset-check` passed without checking | fixed |
| B1, B12 | K4 | a method that became static, or an access that changed, was CLEAN; most interface methods were not compared | fixed |
| B2-B4 | K4, K6 | CLEAN, a compile PASS and READY_FOR_LIVE_TEST that nobody had earned | fixed |
| B5, B10 | K4, K6 | a Fatal excused in a log; a stuck group called PASS | fixed |
| B6 | K6 | a bundled copy of an API class hid missing methods | fixed: the core's class wins, as in the game (RC8-107) |
| B7-B9, B17 | stale, K6 | an impact, a run or a target of another build taken for the current one | fixed |
| B11 | K4, K2 | `content-parity` CLEAN after losses | fixed |
| B13, B14 | K6, K7 | a release could ship local-only files or lose the mod's own jar | fixed |
| B15, B16 | K4, K6 | mods left out without a word; duplicate classes missed | fixed |

**Second review.** Four fresh agents reviewed the fixes: about 32 more faults, all fixed but those under Limits. Made by the fixes: a Western table taken for Chinese and saved with wrong characters; an empty quoted cell copied as a quote mark;
29 false linkage lines for classes a mod bundles from the game; a run shown on the build in the folder now instead of the one its log names. Older and found late: an uncaught exception in the game's own thread passed acceptance; a class, field or method
that became final or abstract was CLEAN; a lost picture counted as moved because another file had its name.

**Measured on real files.** Linkage over 251 mod folders and 257 jars of `Done/`: no line lost and three new, each a member RC10 lacks (Void-Tec's shipped jar, and the untouched originals of FlowerGod and Tyrador). Logs: 1,471 read, none of the 339 of recorded runs
changed; 11 other runs are newly FATAL. All 365 workspaces with a run keep their live status. `dropped-features` over 382 workspaces: no new alarm, two false ones gone. `content-parity` over 30 archives: no verdict changed.

**Limits.** A bundled class reached only by name (`Class.forName`, a data file) counts as unused. A GB18030 file whose Chinese characters all stand alone is listed as unreadable. `java-matrix` still says REFUSED before a real failure, and `atlas/atlas_links.py`
has no rule for bundled leftovers. A stored translation batch left unfinished before this change starts again. Nothing here was seen in a live run.

## Phase 3, area 7, second part: rigs, archives, copies and evidence

Reviewed 2026-12-29 at 9150c674 by two fresh read-only agents: archives, snapshots, copies and the suite's own checks (C), and rigs, launchers, runs and stored evidence (D).

| # | Kind | Fault | Verdict |
|---|---|---|---|
| C1, C14 | order, stale | `build-tag` could write into the author's original, and replaced another copy's build record | fixed: refused; the earlier record is kept |
| C2, C3 | K1, K4, K6 | a snapshot taken from the wrong folder, or one with files missing, was restored with OK | fixed: refused, FAIL or RESTORED_INCOMPLETE |
| C4 | K2, K4 | any record of a patched jar explained whatever jar was there now | fixed: tied to the jar's bytes; older records say "not proven by content" where the kept jar does not settle it |
| C5, C6 | K4, order | a copy plan left out sounds and styles; an apply could stop half way | fixed |
| C7, C13 | order | `translate-export` wrote over a filled translation; a damaged `COPIES.json` was replaced by an empty one | fixed: refused |
| C8-C11 | K1, K2, K4 | green, HEALTHY or accepted answers from a red job, an old commit or skipped tests; a renamed and cut file missed | fixed |
| C12, C15 | K2, K7 | folded files without a source; a star system in a comment counted | fixed |
| D1 | K6 | a case could be qualified against another build than its policy names | fixed |
| D2, D3 | K6, K4 | test commands could write into a real install or another mod's folder; a boot that did not pass, or never loaded the mod, ended with 0 | fixed |
| D4, D9 | K7, K6 | launcher lines misread; an old install used under another version's name | fixed |
| D5, D6, D8, D13 | K1, K4, K6 | recipes, behaviour comparisons and balance records that called unlike or unchecked things equal | fixed |
| D7 | K1 | an empty capacity log said that all rules hold | fixed |
| D10-D12 | K2, K7 | a test plan of another mod; Lombok and unread files not named | fixed |

**Could an earlier decision be wrong? Checked on this machine, 2026-12-29.**
- C4, a jar explained by its name: the 86 jars with a patch record in `In operation/` were compared entry by entry with the first copy kept. 31 hold a changed class that no patch record names; every one of those classes is named in another report or record of its workspace, apart from the 243 leftover copies taken out of Terraformers, whose removal is recorded.
- C3, folders a snapshot cannot read: none in `Done/`; eight in `bridgeforge-state/`, all temporary folders of a dry run.
- C5, a sound or style that was not copied: a scan of RevenantLib against RC10 finds none.
- C9, a file that was renamed and cut: git shows none in a merge into main.
- D2, a probe mod in a real install: none in the RC7, RC9 and RC10 folders.
- D7, the capacity rules RC8-34 to RC8-36: the stricter check reads the cited run (CAP2-20261012) as 84 states on three fleets, all hold.
- D4: `_rig-0985a\run-j27-frpp.bat` names an argument file that is not there, so that launcher cannot work. No current run uses it.

**Second review.** Three fresh agents reviewed the fixes: about 30 more faults, all fixed but those under Limits. Made by the fixes: a damaged game jar stopped the version lookup with a traceback; a whole restore read FAIL when a folder had become unreadable since an earlier
snapshot. There before and found late: Java that cannot compile was VERIFIED when a jar held the same class; an approval of one build covered a later one whose name was not plain `rN`; `prepare-test --boot` passed without the mod being enabled; open risks
were looked for in a folder no workspace has.

**Measured on real files.** `audit-shipped` over the 89 workspaces with a patched or anchored jar: the same answer before and after, 72 PASS and 17 FAIL; in seven of the 72 the jar is now called not proven by content. The board shows an open-risk count for 261 of
383 workspaces, none before. The one stored behaviour comparison (Flu-X) must be made again; it was not a PASS before either.

**Limits.** A sound named only by jar code is not listed by a copy plan. An empty `In operation/` does not stop a snapshot, only a missing one. `balance-record` refuses to combine runs with different probe settings, also where the difference may not matter. Recipe trials stored before this change are not corrected until they are run again. Nothing here was seen in a live run.

## Phase 3, area 8: the Java code

Reviewed 2026-12-29 at 609d5952 by one fresh read-only agent: the probe mod, the Janino harness, the capacity mod and what reads their output.

| # | Kind | Fault | Verdict |
|---|---|---|---|
| 1 | K1, K4, K7 | a loose script Janino could not load, or one whose package is not its folder, counted as compiled | fixed: judged by its place, as the game does (RC8-108); NOT_LOADED and "never asked for" are UNKNOWN |
| 2 | K1, K6 | factions the game does not know, and hull mod descriptions, passed without having been looked at | fixed: a line for each; tallies count only what answered; warnings shown per mod |
| 3 | K1 | the bounty check did not compare the flagship or the number of escorts | fixed |
| 4 | K1, K8 | a reload that lost entities was put down to "one system with fewer entities" | fixed: every differing system is named; asteroids and junk are listed, not compared (RC8-109) |
| 5 | K1 | days without a frame were missing from the performance lines | fixed |
| 6, 7 | K1, K6 | capacity and raid results | fixed with area 7, second part |
| 8 | order | scenario steps were lost after a reload | fixed |

**Could an earlier decision be wrong? Checked on this machine, 2026-12-29.** Of 383 workspaces 185 have loose scripts: 121 PASS and 64 FAIL before, now 117 PASS, 64 FAIL and four UNKNOWN (Content-Unlocking-Missions, Disassemble Reassemble,
Militarized Odyssey 2, Musashi Manufactorum), each for files nothing was seen to ask for. In 361 recorded passes no mod lacked a fleet line for a faction of its own. The hull mod description check had looked at nothing in 383 of 386 logged runs, so
no earlier record shows that those descriptions work.

**Second review.** Two fresh agents: about 20 more faults, most of them near variants of 1 (rule commands, a `#` inside quotes, a package that is only the end of the path), and warnings that no report showed.

**Limits.** Hyperspace is not part of the save fingerprint. A class name built in code cannot be followed, so such a file stays UNKNOWN. **Seen in the game, 2026-12-29 (probe 0.3.20).** RC10Y-20261229-VOID2 passed. DIAG-A8-20261229-GRP, with a reload: 14 hull mod descriptions looked at, 0 failed; 18 bounties built and two that need a mod the run did not have; the
entity Corvus loses at every reload is `magiclib_campaign_trail_tracker_object`, MagicLib's own, not a revived mod's (RC8-109). The first run without the console mod could not load two optional command classes and was repeated.

## Phase 3, area 9: tests, CI, hooks and scripts

Reviewed 2026-12-29 at ec5b3fc8 by one fresh read-only agent: what the stand-ins for the game, git and Java promise, what CI and the hooks can miss, and the scripts of the skills.

| # | Kind | Fault | Verdict |
|---|---|---|---|
| 1 | K4 | the probe's Java was compiled by no test in CI; a file that cannot be parsed stayed green | fixed: parsed in CI |
| 2 | K5 | no automated run had ever left the game by itself, while the stand-in always did | fixed: the reason is recorded, and the close request is the one the game's window reads (RC8-112) |
| 3 | K5, K9 | the stand-in for the game started a battle on any click | fixed: it has screens |
| 4 | K4 | a crashed suite was quoted as OK | fixed: DID NOT FINISH |
| 5 | K4 | test files with a byte order mark counted as importing nothing, so 28 modules had no selected tests | fixed |
| 6 | K4 | nothing noticed tests skipped for want of a JDK; the coverage floor was nine points low | fixed: CI fails without a JDK, floor 88 |
| 7 | K4 | the nightly contract check could be green having checked nothing | fixed: only the two projects it cannot read may be left out, by name |
| 8 | order, K4 | a merge could come before the coverage job existed, and take a commit nobody had checked | fixed: named jobs, head commit |
| 9 | K2 | a known failure excused every test of the same name | fixed: full id |
| 13-21 | K4, K5 | smaller ones in scripts, hooks and the shard runner | fixed |
| 10-12 | K2, K4, K8 | ratchets that count per file, miss some ways of writing, or accept a negative mention | fixed 2026-12-29 but for the per-file count, which stays: it names the file, and a by-line list would change with every edit |

**Could an earlier decision be wrong? Checked on this machine, 2026-12-29.** None of the 60 pull requests merged last was merged before its checks had finished. No verdict rested on a natural exit, but two roadmap closures said that one had been recorded; both are corrected.

**Seen in the game, 2026-12-29.** DIAG-A8-20261229-GRP was asked to close the new way and ended by itself: NATURAL, code 0, the first of 368 automated runs. It is the default now and saves about a minute per run.

**Limits.** Not reached: the stand-ins of `rig_doctor`, the skill scripts `sweep_check.py`, `read_results.py` and `scratch_mods.py`, and each `test_review_106_3_*` module one by one.
