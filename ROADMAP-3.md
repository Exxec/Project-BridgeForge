**106. Review the whole repository for hidden faults (owner 2026-12-25: "setup a plan to review entire repo for issues like this once
all major roadmap items are done").** The independent reviews of the December 2026 features kept finding real faults after the features' own tests had
passed; much of the older code never had such a review. Plan, with the nine kinds of fault to look for: `docs/WHOLE_REPO_REVIEW_PLAN.md`. First in the
2026-12-26 reliability queue. Run the inventory and pilot before the wider review. Keep 98.21 last.
- 106.1 (S) **List the suspects.** A script or search per kind of fault lists every place it could occur, so coverage can be counted.
  Built 2026-12-28: `tools/review-suspects.py` lists them per area and kind (`--area live,rig,probe` prints the pilot's places); the counts and the
  way they are used are in `docs/WHOLE_REPO_REVIEW_LOG.md`. A folder that is not this repository fails, and the file types not searched are named.
  Tests: `test_review_suspects.py`.
  Status: DONE 2026-12-28 (#411)
- 106.2 (M) **Pilot on `live/`, `rig/` and `probe/`.** Measures tokens, confirmed faults and false alarms; the owner then decides on the rest.
  Done 2026-12-28 on f8c31a88: one read-only reviewer read all 41 files in about 6 minutes for 295,000 tokens and reported 13 faults and three
  minor ones; ten of the 13 were outside the places 106.1 lists. No current pass of the 268 archived mods with a run record was touched by them.
  Fixed: a battle only defined counted as fought; a stopped `record --accept` still wrote the PASS the archive gate reads; a plain record
  validated an unbound run; one member's bad content id stopped the others' record; a thrown content-parity check read as a pass; a later FAIL of the
  same files left the PASS standing; a leftover probe profile replaced a group's setups; and smaller ones. All verdicts and numbers:
  `docs/WHOLE_REPO_REVIEW_LOG.md`. Tests: `test_review_pilot_106_2.py`. The owner decides on 106.3.
  Status: DONE 2026-12-28 (#412)
- 106.3 (L) **The other areas, highest risk first.** After the owner approves the pilot results and pace, one fresh read-only agent per area; every verdict goes in a log.
  Approved by the owner 2026-12-28 ("Yes to both earlier questions"): one area at a time, the code that changes mod files first.
  Area 1 done 2026-12-28, the code that rewrites mods (A1-A16, #415) and the workspace life cycle (B1-B17, #416): 33 groups of faults, 32 fixed, each set of fixes
  reviewed again (20 more findings, fixed). No archived mod shows a fault that could be looked for. B2, an accepted finding that lists several ids remembers only the
  first: fixed 2026-12-28 as the owner chose ("Yes to both"): new acceptances record everything, the 2,925 old ones keep working and are counted as not fully recorded.
  Area 2 done 2026-12-28, `escalation/` and the agent commands: 12 groups, all fixed (C1-C12); the two costliest never happened in the real ledgers.
  Area 3 done 2026-12-28, the scanner: 28 groups (D1-D17, E1-E11), all fixed, and 20 more from the second review. A comparison over 374 workspaces found missions in jars that name
  ships nothing defines in three archived mods; they are repaired and wait for their live test. Left: one rig boot to settle whether `shiproles-wing-id` is a fault at all (E11).
  Area 4 done 2026-12-29, `save/` and `bytecode/`: 29 groups (G1-G12, S1-S17), all fixed, and the second reviews' findings. None of the 188 jar patches on record shows damage.
  Area 5 done 2026-12-29, `genome/`: 17 groups (G1-G11, H1-H6), all fixed, and 13 more from the second reviews. No stored composition or bank record was affected.
  Area 6, `atlas/`, `corpus/` and `research/`: reviewed 2026-12-29, 31 faults, fixed on branches and in second review. The version order was by number only, so ten
  mods were wrongly told no newer version existed; the owner chose four newer ones ("yes copy all four").
  Area 7, the rest of the root, first part (texts, content, verdicts, records): reviewed 2026-12-29, 29 groups (A1-A12, B1-B17), fixed, and about 32 more from the second reviews.
  Area 7, second part (rigs, archives, snapshots, copies, stored evidence): reviewed 2026-12-29, 28 groups (C1-C15, D1-D13), fixed, and about 30 more from the second reviews. No real
  archive, snapshot or jar record showed damage; seven workspaces' jars are now called not proven by content.
  Area 8 done 2026-12-29, the Java code (#429): 8 groups and about 20 more from the second review, all fixed; probe 0.3.20 played on RC10 the same day. 117 of 185 mods with loose scripts still PASS, four became UNKNOWN.
  Area 9, tests, CI, hooks and scripts: reviewed 2026-12-29, 21 faults, 18 fixed; three ratchets are left to 106.4. An automated run now closes the game by itself (RC8-112).
  Next: 106.4.
  Eight more root files reviewed 2026-12-30 (`docs/reviews.d`), four of them for the first time: 16 faults, all fixed, and tests for most of the guards none watched (#471).
  Nine more the same day, eight for the first time: 14 faults, all fixed, three of them in `requalify`, which could call an unplayed archive played (#472).
  Eleven more on 2026-12-31, ten for the first time: 13 faults, all fixed; every `battle-scenario play` would have ended in an error after its last battle (#475).
  Thirteen more the same day, seven for the first time: 12 faults, all fixed; `rebuild-jar --install` could drop a patch from the working jar (#476). Batch of 2026-12-31 (17 root files, six of them never reviewed; 13 faults): the game of a rig on another rig's JDK was not found as that rig's, a boot could pass on an earlier run's log, and a stop that raised left the game running (#477). Twenty-three more the same day: 17 faults, all fixed; the sweep for
  dropped features did not see a row taken out of a table, and a sheet written again erased the descriptions filled in (#478). Thirty-three more the same day, the tail of the root files: 18 faults,
  all fixed; `check-impact` called unfixed compile errors CLEARED, and an old log passed a `runtime-smoke` that wrote nothing (#479). A second reader of those
  repairs and of fifty-six more files (2026-12-31): 14 faults, three of them in the repairs; a fifteenth, found on the way, had broken a
  warning counter in our builds of Bultach Coalition, First Persean Empire, GMDA and the retired Holy Covenant of Kemet (RC8-118; #480).
  Preparing newer author versions showed two false findings, both ended (#481): a script saved on the very fleet it keeps, and MagicLib called unused beside a
  bounty file it loads by itself.
  Eighteen scanner files the same evening, two readers: 24 faults (`docs/reviews.d`), 22 fixed. The worst one made the automatic fixer require a library
  that the mod checks for itself. Over 390 workspaces the answers of eight changed, and following those up showed that RC10 passes over a second weapon file with
  the same id (RC8-119). A third reader found nine faults in the repairs before the merge: the new guard check still took fourteen ordinary ways of asking for none.
  It now answers certain, unclear or guarded, and only a certain call reaches the fixer. Left: a null check in one method excuses the same lookup in another; a plain scan says too little of a loose script that starts with a byte order mark; the compile check of every revival reports it.
  One locked folder ended `target-impact`, `dependency-graph` and `check-impact` too, and `target-impact` called such a mod CLEAN; every queue command tried on a queue with one (#473).
  `supersession` counted ships an author had commented out as content in 39 of 382 queued mods (Kingdom of Terra: 506, the game reads 226); `library-users` missed what a
  script reaches through the mod's own jar. `supersession` was not run again over the queue: its stored verdicts are of the old count.
  Status: NEEDS-LIVE (one rig boot: whether `shiproles-wing-id` is a fault at all, E11; the reviews and fixes are in #441)
- 106.4 (M) **Fix and prevent.** Each fix has a test that fails without it; a kind found three times gets a check that stops new ones.
  Kind "order", 2026-12-28: every folder walk in the package is sorted (136 were not), and `test_walk_order.py` fails on a new one.
  Kind K7, 2026-12-29: 70 hand-written CSV reads in 38 modules; `test_csv_reader_ratchet.py` lets the number only shrink, so a new question about what the
  game sees goes through `game_csv.py`.
  JSON half of K7, 2026-12-29: of the functions that name a game file and read strict JSON, three were wrong (the standing-approval scope check, the GraphicsLib and AshLib version readers: a `#` comment made
  the file "unreadable"); fixed, and `test_game_json_reader_ratchet.py` names the ones that are right and fails on a new one.
  Kind K4, 2026-12-29: `test_checks_on_nothing.py` runs every command whose name says it judges something on an empty folder; it must not end with 0 or a traceback. Four did the
  first (`scan-coverage`, `check-impact`, `evidence-audit`, `compile-check`) and three the second (`done-audit`, `preset-check`, `roadmap-lint`); fixed. A new command is covered without being listed.
  K6 and K8 have no form a search can find, so the reviewer brief of `bridgeforge-parallel-items` asks for them by name, with K1 and K4. Of review area 9, only the ratchets that count per file are left as they are.
  Status: DONE 2026-12-30 (#441)
- 106.5 (S) **What the pilot left.** Built 2026-12-28: (a) a run keeps the owner's pinned launcher values in the rig's `logs/owner_launcher_prefs.json`
  (never the licence key), and the next start or `rig-reset --apply` gives back what a killed run left, except a value the owner has changed since; (b) `class_sweep` names a jar
  it cannot read; (c) `boot-test`, its pack matrix and `prepare-test` click Play; (d) a fighter's `.ship` in a subfolder is no longer planned as a ship;
  (e) MagicLib bounties past the 20th are named as not checked. Tests: `test_review_pilot_106_2.py`, `test_boot_test.py`, `test_one_launcher.py`.
  Status: DONE 2026-12-28 (#413)


**107. Make repeat runs trustworthy across the suite (2026-12-26).** Owner request: "setup next set of roadmap items based on copied text."
Follow the sequence below, which takes priority over item numbers. OPEN means queued. The pilot decision in 106.2 still governs the wider review.
Use the three reported failures below as review cases. Record a failing test before each fix and link it from the review log.

Owner scope, 2026-12-26: "Everything else add to roadmap." The seven projects are BridgeForge, VoidSmith, SPW,
Project Go, Salvor, SpriteForge and RevenantLib. Use this list for suite discovery, qualification and scheduling.
Start with 106 and 107, then close the CI gaps in 108.6–108.7. Build the contract checks and dependency map
(108.1–108.5 and 111), qualify a snapshot (113), then tackle investigation (109), isolation (112) and integration
(110). Use 114–118 to support those steps as their inputs become available. These are planned jobs.

- 107.1 (M) **Invalidate stale target-impact checkpoints.** In `target_impact.py` check the inputs before accepting a label.
  Reuse the scan registry's content fingerprints for the mod, resolved providers and both cores. Include scan settings and
  schema. Reject older incomplete keys. Interrupt a two-mod run, replace a dependency at the same path and resume.
  The affected verdict must match a clean run (BREAKS in the reported case). Count calls to prove unchanged work is reused.
  Built 2026-12-28 (`target_impact_inputs.py`): each record carries the digest of its mod and of its dependencies' jars, the header those of both
  cores and of the checks. A game class that only a library supplied is the reported case: with the library replaced, the resumed run says BREAKS as
  a clean run does, and the unchanged mod is not checked again. A jar the mod declares counts in any folder, and so does the build its author made it
  for. `gene-impact`'s checkpoint had the same fault (cores by path only) and uses the same header now. Tests: `test_target_impact_inputs.py`,
  `test_gene_impact.py`.
  Status: DONE 2026-12-28 (#411)
- 107.2 (S) **Retest when a live harness implementation changes.** Audit `PROBE_HARNESS_PREFIXES` in `regress_changed.py`
  against the current live, rig and probe modules. Check every registered file or directory exists. The old `live_run.py`
  still re-exports the implementation, so also prove that changing only `bridgeforge/live/live_run.py` selects the expected
  archives. Cover renames and a docs-only change that selects none on otherwise current evidence.
  Built 2026-12-28: the list named five files that had moved, two of them two-line shims and three that no longer exist, so a change to the real
  harness selected nothing. The three packages are now named whole, with the files that play and judge nothing exempt by name. A renamed file is
  listed under its old name too. A test follows every import of every harness file: a module is on the list, or in `SHARED_CODE` with the reason why
  not. An interrupted `probe-group regress` also plays a group again when the harness or one of its mods changed. Tests: `test_regress_changed.py`,
  `test_regress.py`.
  Status: DONE 2026-12-28 (#411)
- 107.3 (M) **Keep SPW units and report missing measurements.** Feed an actual `spw/interchange.py` export through
  `spw_bridge.py`. Preserve `attributed_execution_samples` in samples. Never infer CPU share from counts. A required metric
  missing, ambiguous or in the wrong unit gets NOT_MEASURED. Zero evaluated checks cannot pass. Test measured zero,
  partial results and a measured failure alongside a missing metric so the failure stays visible.
  Built 2026-12-28: SPW's own exporter wrote the test reports. `attributed_samples` stays a count and `cpu_share` is NOT_MEASURED for such a report.
  A mod whose samples SPW could not tell apart blocks a pass, not a failure. SPW exports no name for the samples of a class that several mods carry, only the total, so a limit passes only when it
  lies above all of them. A limit under another name or that is no number is NOT_MEASURED. `perf-gate` exits 3 for it. Open in SPW: export the shared
  samples with their mods. Tests: `test_spw_bridge.py`.
  Status: DONE 2026-12-28 (#411)

**108. Catch failures between projects (2026-12-26).** Extend the existing CI and weekly reverse-order suite.
Keep private inputs and live runs on isolated local rigs. Publish only synthetic fixtures and sanitized diagnostics.
- 108.1 (M) **Test both ends of each contract.** On relevant PRs run shared schema, fixture and fingerprint checks
  against pinned versions. Nightly, run real exporters and consumers at their current revisions, starting with SPW
  performance and Genome. Record both SHAs and the first incompatible field. Exercise a deliberately broken pair
  and distinguish an inaccessible repository from a passing check.
  Built 2026-12-28: `bridgeforge contract-check` clones the projects and runs both ends: SPW's own exporter against `spw_bridge.py`, and the gene contract
  this checkout writes against SPW's and RevenantLib's readers (Project Go and Salvor by their pin; their own CI judges it). Each row names both commits and the
  first field that does not fit. All five pairs fit today. SPW's real exporter with one field renamed, its version raised or a null written as 0 was named each time. `contracts.yml`
  runs it nightly and on a pull request that touches a contract; the private projects are INACCESSIBLE there, so only a local run checks them. Tests: `test_contract_check.py`.
  Status: DONE 2026-12-28 (#415)
- 108.2 (M) **Interrupt and resume weekly.** Stop disposable runs before, during and after checkpoint writes and
  during worker shutdown. Compare normalized results and output hashes with uninterrupted runs. Check for partial
  writes, orphan workers and repeated work. Include changed inputs from 107.1 and log the seed and stop point.
  Built 2026-12-28: `tests/run_interrupted.py` kills `done-audit` and `finding-stats --scan`, with their workers, at five stop points over invented mods and
  compares every file with a clean run's; the weekly workflow runs it with a new seed. Reading `Checkpoint` for it found three faults, now fixed: the
  record after a cut one was lost at the next interruption, a cut inside a character ended the resume, and a record holding U+2028 was never
  reused. The drill also showed `done-audit` reusing the result of an archive changed since (106.3 B10, fixed in #416). Tests: `test_run_interrupted.py`, `test_progress.py`.
  Status: DONE 2026-12-28 (#415)
- 108.3 (M) **Measure cost and revisit problem mods.** Weekly, compare cold and resumed wall time, peak memory and
  repeated tasks on the same host and corpus. Establish variance before setting alerts. Overnight, use 107.2 to select
  historical cases affected by code changes. Compare with the last bound verdict and explain every skip.
  Built 2026-12-29: `tests/run_cost.py` measures `done-audit` and `finding-stats` from nothing and after a stop half-way: seconds, the highest memory of the command
  with its workers, and mods done twice. A figure is judged only against at least five earlier rows of the same machine, Python, workers and mods (the
  median plus four spreads, at least a fifth above it); repeated work is always a fault. Real mods are measured on a fixed copy made once (`--make-corpus`), never on `Done/`.
  `probe-group regress --changed-since` already chose by changed code and compared with the last verdict; it now also gives the reason for
  every workspace it leaves out. Tests: `test_run_cost.py`, `test_regress_changed.py`.
  Measured 2026-12-30 on Test1: a fixed copy of 24 archived mods (12 per command) outside `Done/`, six rounds, which is enough history to judge the next one.
  `done-audit`: 23.3 s from nothing, 14.4 s after a stop half-way, 325 MB. `finding-stats`: 25.4 s, 23.7 s, 366 MB (medians). No mod was done twice.
  The limits are a fifth above that (memory of `finding-stats`: a quarter). Tests of other work ran beside the first rounds, so the first limits may be a little wide.
  Resuming `finding-stats` saves almost nothing on so few mods.
  Not weekly but once for each new game version (owner 2026-12-30, "yes to all three"; earlier: "Not a lot of changes happen often unless a new version release?"): `maintenance`'s job `cost`, which starts the
  script with this machine's copy of mods and history. A script that crashes there is not taken for one that found something. Tests: `test_maintenance.py`. Open: the overnight rerun.
  Status: OPEN (first part in #423, first history in #463, on a new game version in PR #468; still open: the overnight rerun, which needs live testing)
- 108.4 (S) **Make failures reproducible.** On failure retain the smallest replayable input, command, versions,
  hashes and relevant logs locally. Verify a replay produces the same failure and redact paths and private data
  before sharing a report.
  Built 2026-12-28 for 108.2's drill, the only weekly job that makes its own failures so far: `--keep` saves the half-finished state of a failed round (eight small
  invented mods), the command, commit, versions and hashes, with this machine's folders taken out, resumes the copy at once and records whether it
  fails the same way; `--replay` does it again later. The weekly workflow uploads it. Proved on the real `done-audit` fault. 108.3's corpus runs will
  need the same for private mods, kept locally. Tests: `test_run_interrupted.py`.
  Status: DONE 2026-12-28 (#415)
- 108.5 (S) **Reconcile the board and report health.** After merges run `roadmap-board --gh` and flag discrepancies.
  Weekly group failures, missing runs, stale evidence and manual decisions by repository, with links to reproductions.
  Test with a merged PR still listed as open and an unavailable runner.
  Built 2026-12-28: `bridgeforge suite-health` reads the seven projects' main branches and names failed, waiting and switched-off workflows, a weekly or daily
  clock that has stopped, a repository that cannot be read (never "healthy"), and where the roadmap and the pull requests disagree. Its first run
  called VoidSmith's portable release failed from a run by hand of 2026-08-29; later version tags had passed, so it reads tags too. Evidence age and reproductions wait for 108.3 and 108.4. Tests: `test_suite_health.py`.
  Status: DONE 2026-12-28 (#415)
- 108.6 (S) **Reconcile Salvor pin checks by commit.** For Salvor PR #29 the dispatched run succeeded while the
  PR event required action on the same SHA. Show both outcomes, flag missing checks, link the required action
  and reject a green run from an older commit. Never bypass required approvals.
  Built 2026-12-28: `bridgeforge pr-runs PR --repo OWNER/NAME` lists every run of the head commit by workflow and event, links one that waits for
  approval and names a run the head lacks; an older commit's green run never counts. It approves nothing. On #29 it shows the dispatched CI
  green and the PR's own waiting, as on every pin since 2026-12-19. Tests: `test_pr_runs.py`.
  Status: DONE 2026-12-28 (#414)
- 108.7 (M) **Run SpriteForge tests without a GPU in CI.** Discover the CPU suite on each PR using synthetic
  inputs. Qualify GPU features separately on a suitable local runner. Expose skipped cases and prove a failed
  CPU test blocks the check even when the GPU is unavailable.
  Built 2026-12-28 in SpriteForge #4: the whole suite (197 tests, Pillow only, none skipped) on Windows and Linux plus lint, on every pull request. A
  failed or unloadable test and an empty run fail; a skipped test is named; the summary says real rendering is not tested, and `docs/BACKENDS.md` there
  says how to qualify it on the GPU machine. Proved with a deliberately failing test (SpriteForge #5, closed: red on both systems). No branch
  rule was set, so a red check shows but does not by itself stop a merge.
  Status: DONE 2026-12-28 (SpriteForge #4)

**109. Investigate missing combat evidence (2026-12-26).** First feature after the reliability work. Build on 93.10.
- 109.1 (M) **Plan a targeted follow-up battle.** Translate the changed weapon, system or variant into required events.
  Replay the FSF ExtendPack evidence from 93.10. Leave the completed system alone, seek completion for the one that
  started and seek activation for the unused one. Emit the scenario, reason, seed and retry limit before launching.
  Built 2026-12-29: `probe-group followup WORKSPACE TESTID` reads a run's evidence (93.10), turns each changed system, weapon, ship and class into the events that would show it and
  plans up to three different battles for what is missing: which ships and loadouts, how long, the reason and a fingerprint. On FSF ExtendPack's real run (RC10USE-20261225-G8)
  `aEP_WeaponResetCL` is left alone, `XL` needs its end (on `aEP_fga_xiliu`) and `ZL` its start and end (on `aEP_cru_zhongliu`). Six hull mod classes and a campaign class go to a person: no
  battle log shows them. The seed picks the other ships only: the game's own AI has none, so a plan can play out differently. It launches nothing (109.2). Tests: `test_battle_followup.py`.
  Status: DONE 2026-12-28 (#424)
- 109.2 (M) **Run bounded retries and hand off gaps.** Run only on an eligible isolated rig, recheck binding and
  coverage after each attempt and stop on success, crash, repeated scenario or exhausted time/attempt budget.
  Preserve every attempt. Missing behavior stays unresolved with a human review packet. Test each stop condition.
  Built 2026-12-29: `probe-group followup --run` plays 109.1's battles as live runs of their own (`<TESTID>-F1`, `-F2`), rechecks the binding and the log after each, and stops when
  everything was seen, on a crash, a failed run, changed files, only battles already played, or a used-up time or attempt budget. The probe's config is put back; no log is written over; what is left
  goes to a person in `<TESTID>.<workspace>.followup.json`. It refuses before writing anything while the rig is in use, paused or holds other files, another core or another launcher than the
  first run, or when that run itself crashed (independent review 2026-12-29, 11 findings, and four from the review of the fixes). A change only shown through its user (an inner class) goes to a person. `fix-coverage` now also says when the rig
  did not hold the working copy's files. Reading the harness for it showed that a battle longer than 90 s would have been paused by the harness's own SPACE and given up on at 255 s: it now
  waits as long as the config's battle. Tests: `test_battle_retry.py`, `test_live_run.py`.
  First real follow-up 2026-12-29 (DIAG-FU-20261230-DARA, Disassemble Reassemble): the run had not shown `dara_manta_Freight`; one battle was planned, played and showed it, and the four classes no battle reaches
  went to a person. Their reason now says what to play (a mission by name, or the data file that names the class).
  Status: DONE 2026-12-29 (#439)
- 109.3 (M) **Try unfamiliar complex mods before expanding.** Select two unfamiliar mods with different dependencies.
  Compare manual and targeted runs for observed behaviors, retries, elapsed time and human interventions. Record
  live evidence separately from fixture results and use the gaps to reprioritize 110 before starting it.
  Status: OPEN

**110. Connect the suite and schedule shared work (2026-12-26).** Track integration outcomes here and link the
owning repository's implementation PRs when opened. Keep candidate changes subject to owner approval.
- 110.1 (L) **Complete VoidSmith phase 58.** Reconcile its stale G5 prerequisite with 94.G5/G7. Pin the gene contract,
  generate legal variants and faction knowledge proposals, then check fleet roles and coverage for a composed carrier.
  Maintain a versioned benchmark fleet. Compare generations against fixed opponents with matched seeds,
  record effectiveness and SPW cost, refine weak candidates within a budget
  and present ranked choices. Reject an illegal fit and show a reproducible baseline comparison.
  First part built 2026-12-30 (VoidSmith #22): the gene contract is pinned there, and `contract-check` runs its reader. `gene-variants` writes variants for an inserted gene per faction, each read back and
  judged again, and a knowledge proposal nobody applies; `carrier-check` says whether a composed carrier's ships reach its factions' fleets. The pilot's four amalgam hulls got legal variants for the factions
  that list weapons; three composed carriers pass. Two reviews found 25 faults, several of them a PASS that was not earned; all repaired before the merge. Facts found: RC8-114 to RC8-117.
  Second part built 2026-12-30. In VoidSmith (#23, #24): every weapon's flux per second is worked out as the game does (RC8-117), so a fit gets its vents; each fit is refined by at most ten changes, from what the faction knows
  and with the gene kept, and the fits are ranked by predicted score. Two composed carriers went from about 46 to 74 and 79; a run takes 4 to 6 seconds. Here: `battle-scenario from-variants` writes the battles from
  one or more `legal-variants.json`: the best fits and the benchmark's own ship, each in the same place against the same opponents, from a versioned benchmark (`probe-mod/battle-mod/benchmarks/vanilla-1.json`; a test fails when
  it changes under its name). A variant is taken only when its file is the one the report names, by hash; every hull, weapon, wing and hull mod is looked for in the rig before a start. The game's AI has no seed, so what is matched is
  the round (side and order), and a difference counts only beyond chance; unequal deployment points are said beside it. Tried on seven real reports without playing; the mod's scripts compile with the game's own compiler. An independent review found ten faults in both parts, repaired before this merge
  (the worst: a variant the game cannot read, or one with a gun in a slot the hull lacks, passed the check). Tests: `test_variant_battles.py`.
  Open: the battles themselves (54 to 72 per hull), and with them whether a better predicted score wins more; the frame cost of a fit with `measured-run`.
  Status: NEEDS-LIVE (fits against benchmark vanilla-1; built in VoidSmith #22 to #25 and PR #465)
- 110.2 (M) **Compare SPW captures against performance budgets.** Replay matched BridgeForge scenarios before
  and after a change. Report per-mod, per-hull and per-scenario budgets with units, sample sizes, variance and
  confidence intervals. Exercise a real overrun and an inconclusive noisy result. Apply 107.3 to missing data.
  Built 2026-12-30: SPW's `budget` judges measured runs of one scenario, before and after a declared change, against a person's budgets for a mod, a hull or the scenario: a highest value, a highest growth, or both. A run is
  one sample; each figure has its runs, deviation and 95% interval (Student's t, Welch's for growth). OVER and WITHIN need the whole interval on one side, else INCONCLUSIVE; a run without the number is NO_DATA. Another
  scenario, or a difference nobody declared, is refused. `measured-run` here (`bridgeforge/measured_run.py`) makes the file from a played run's log and manifest, `spw measured-run` from a capture.
  Real runs, 2026-12-30: all 14 tried give their figures, and 11 of them a mean of 16.75 to 16.98 ms, because the game holds 60 frames a second: what fits into 16.7 ms does not show. So a budget needs a scenario
  heavy enough to pass that. Tests: `test_measured_run.py`; in SPW `test_budget.py` (an overrun, noise, a missing number, and equal runs that must seldom be called over). Open: a real overrun, played three times before and
  after a change.
  Status: NEEDS-LIVE (a real overrun, three runs before and three after a change; built in #457 and SPW #12)
- 110.3 (M) **Check Project Go translations across revisions and mods.** Flag stale translations, broken placeholders,
  inconsistent terminology against a shared glossary and overflow in constrained UI fields. Test two mod versions
  and a second mod sharing terms. Preserve unchanged translations and allow documented exceptions.
  Built 2026-12-30 (Project Go #23): `check-translations` reads one project per mod and, given their previous versions, names stale and lost translations and approved ones that changed; broken placeholders and
  option ids; terms that differ from a shared glossary or between mods; lines over a quarter longer than the longest the game ships in that field (measured on RC10). Exceptions need a reason and hold for one
  text. Three real translations (2,815 texts): 13 broken, 43 glossary, 27 wording, 23 length. Not seen: whether a long line is really cut off. Tests there: `TranslationCheckServiceTest`, `CheckTranslationsCommandTest`.
  Status: DONE 2026-12-30 (#454; the tool is Project Go #23)
- 110.4 (M) **Rehearse Salvor migrations on a versioned save corpus.** Use local copies only. Validate expected
  changes and unchanged sections after migration, save and reload. Inject a failed migration and prove recovery
  by fingerprint and reload with the original untouched.
  Built 2026-12-30 (Salvor #36): `salvor rehearse` runs a migration on copies of each listed save, compares it with what the case expects, stops it at each stage and proves that the original is untouched
  and that the next try succeeds. Its review found that a rehearsal could pass without comparing enough; repaired before the merge. Still missing: a pack of real saves, and loading, saving and reloading one in the game.
  Status: NEEDS-LIVE (a pack of real saves, loaded, saved and reloaded in the game)
- 110.5 (M) **Constrain SpriteForge respriting.** Check dimensions, anchors and mount positions against source
  geometry. Compose removable overlays and verify a round trip restores the base. Pin the Genome contract when integration starts.
  Record seed, model, settings and input hashes. Compare with reference renders using explicit tolerances and
  catch shifted mounts, alignment errors and transparent-edge artifacts on controlled fixtures.
  Built 2026-12-30 (SpriteForge #6): `spriteforge respray` compares a finished sprite with the one it replaces (size, outline, painted detail, mounts, edge colour, an earlier render), each with a named tolerance;
  `overlay` puts painted pixels on and takes them off again, back to the same base; `finish.json` holds seed, model and input hashes. On 325 real sprites it named two renders one pixel off. Where a hull has too little
  detail to tell, it warns instead of passing. The Genome contract is pinned when integration starts, not before.
  Status: DONE 2026-12-30 (SpriteForge #6)
- 110.6 (M) **Share a resource budget and benchmark Genome extraction first.** Compare serial and parallel
  `genome/bank.py` output for identical ordering and hashes. Start trials at 4–6 gene workers, 4–8 scanners,
  2–4 extractors, 3–4 Java jobs and 2–4 coding agents. Measure 108.3 costs before choosing defaults. Child pools
  draw from the same CPU and memory allowance. Test saturation and cancellation, one ComfyUI GPU queue and one
  live game per isolated interactive desktop.
  Built 2026-12-30. The profile came first: one walk built the same index of the mod and the game about 20 times, four fifths of its time. An index is now built once for each description or walk (`analysis_reuse.keep_within`).
  The real bank (20 sources, 415 records, RC7) rebuilt into empty folders on Test1: each of its five largest sources took about 1,245 s with the old code and takes about 97 s, both with other sources beside it. `gene bank rebuild --jobs N`
  describes several sources at once and stores them one after the other: 685 s with 1 worker, 213 s with 4, 165 s with 6, 161 s with 10, 176 s with 20, so 6 is the default. All 1,234 blobs, manifests and records are byte for byte those of the old code,
  and the ROOT is the same for every number of workers. A review found that a mod edited during a walk could be banked with old parts and new contents; both the walk and the rebuild now refuse that. An interrupted rebuild goes on inside the source it was at.
  The allowance is measured and not booked: without `--jobs`, `parallel.default_jobs` takes no more workers than there are free processors and free memory (8 GB stay free), one while a live run has the machine, and one inside a worker.
  Scanners keep their limit of 16, measured in 95.9. `test_guard --jobs` keeps its own. Nothing was needed for the graphics card or the game: ComfyUI's server queues SpriteForge's requests itself, and `live run-queue` already lets one queue play at a time.
  Not measured: extractors, Java jobs and coding agents. Tests: `test_gene_bank.py`, `test_parallel.py`, `test_analysis_reuse.py`.
  Status: DONE 2026-12-30 (#467)
- 110.7 (L) **Coordinate overnight tests inside BridgeForge.** Extend rig planning and evidence tracking. Start
  with an archive sweep against a new build, then accept VoidSmith variants, Genome transplants
  and compatibility reports. Dry-run dependencies and budgets. Resume an interrupted mixed queue without duplicate
  launches. Reconcile totals for reused evidence, approved repairs, live results, gaps, regressions and decisions
  against individual records. Keep stale or unavailable evidence out of passes.
  First part built 2026-12-30: `live run-queue PLAN --write FILE --dry-run` starts nothing and says per run whether it would play, go on, is done or is skipped, which script or program is missing, that the rig has
  played that id before, what would stop the queue (a pause, a put-back another queue owes, a rig in use, a full disk, a changed run) and what fits into the free hours at the longest time the plan allows. Going on
  after an interruption, without a second launch, is 128.3. Tried on the two queues that wait since the pause: the last fleet battle does not fit into one night. Tests: `test_queue_preview.py`.
  The other parts exist: `revalidate-plan` (95.11) plans an archive sweep against a new build, `morning-report` (129.7) gives the totals from the single records, and `requalify` keeps stale evidence out of passes. A genome
  transplant or a battle of ship variants is a run like any other in this queue. Open: VoidSmith's variants, which need 110.1, and one real mixed night.
  Status: OPEN (dry run in PR #463; still open: VoidSmith variants after 110.1, one real mixed night)
- 110.8 (M) **Compare game APIs with RevenantLib.** Diff exported signatures across builds and use 111.1 to
  identify affected consumers. Run supported adapters against the build matrix. Demonstrate a removed method,
  an unchanged consumer and a missing build with distinct outcomes.
  Built 2026-12-30: `library-builds LIBRARY [CORE...]` looks up every reference of the library's jar in each game build (all recorded ones by default) and the methods the build asks its classes to
  implement. A class that is hit takes along the library's classes that use it, and from there the calls the fixers write into mods, another project 111.1 records (today none beside BridgeForge) and, with `--users`,
  the mods `library-users` found: their jars are looked at once more together with the library, because a mod that extends a library class gets game methods and duties through it. OK, BROKEN and NOT CHECKED (a build
  that is not here, cannot be read whole or is no longer the one recorded; a mod that could not be read) are told apart, and NOT CHECKED has its own exit code (3). OK speaks of the game's classes only, not of what the
  library takes from another mod. What the library itself offers is compared between two versions of it by
  `library-users --against` (128.4). Real run, 2026-12-30: RevenantLib is OK on RC3, RC7, RC9 and RC10; on 0.98a-RC8 its drone classes lack `ShipAPI.getBlockedCommands2` and five more, and the three calls of the
  fixers stay OK. The three outcomes: `test_a_removed_method_an_unchanged_consumer_and_a_missing_build`. With `--users` over the 455 readable mods of `Done/`: eight use the library, all OK on RC7, RC9 and RC10. Tests: `test_library_builds.py`.
  Status: DONE 2026-12-30 (#445)
- 110.9 (L) **Learn balance from played battles, with VoidSmith.** Owner, 2026-12-28: "I'd like to combine this with void Smith so it can 'learn' to
  balance things somewhat." BridgeForge plays, VoidSmith judges (it does not simulate combat). First subject: Exotica's Missile Haywire.
  (a) BridgeForge writes each played balance table as a versioned record: subject, build, settings, scenario, samples, what was measured.
  (b) A person writes the target for a scenario and, after playing, a verdict (too weak, right, too strong). (c) VoidSmith fits how each number moves the
  outcome, says how sure it is, proposes values that meet the targets and names the next battle that would tell the most. (d) Verdicts carry over to the
  next exotic as a starting guess. It only proposes: VoidSmith's rule "heuristics are never tuned automatically" stays, and records naming real mods stay
  under its untracked `generated/`. Every result gets a rating: weak, balanced, strong, overtuned (owner: "Too strong but not impossible"), and anything
  above that is stated as beyond overtuned, never hidden. The owner agreed to the first goal: a Normal Missile Haywire turns about a third of a 30-missile
  salvo and at most a tenth of 100. The thresholds are first guesses, moved by the verdicts. Test: on invented data with a known answer it finds the value; with too few samples it says so instead of guessing.
  (a) built 2026-12-28: `balance-record LOG... --targets FILE` turns the `BALANCE` lines of one or more played runs of the same game and mod build into a
  versioned record under `bridgeforge-state/balance/`, each setting rated from the target file; a target nobody played gives no rating, fewer than three
  battles is said, and different builds are refused. The first record (EXORENDER-12, 48 battles) gives the ratings worked out by hand. Tests: `test_balance_record.py`.
  (b) built 2026-12-28: the target file came with (a); `balance-verdict RECORD --setting ... --verdict too-weak|right|too-strong --by ... --words "..."` appends what the person who
  played it said to `bridgeforge-state/balance/VERDICTS.jsonl`, beside the rating, and says when the two disagree (then the thresholds are the likely error). A setting nobody
  played is refused; without RECORD it lists the newest verdicts. It moves no threshold. Tests: `test_balance_verdict.py`.
  (c) and (d) built 2026-12-30 in VoidSmith (#20): `balance-propose RECORD --vary NAME` names the value most likely to get the wanted rating, how sure that is and the battle to play next. It takes how far equal battles differ from
  the repeated ones, assumes only that the share rises or falls along the number, and claims nothing outside the played values. With too few repeats it lists the missing battles: that is its answer to EXORENDER-12, which has one battle
  of each kind. Verdicts are compared with the target file's bounds; those on other subjects serve as a labelled first guess. Test asked for: `test_balance_fit.py` (a known answer is found; in 50 invented records "95% sure" was wrong in at most a tenth).
  Open: its first real proposal, which needs repeated battles.
  Moved up by the owner on 2026-12-29: (c) comes before 110.1 to 110.8, because the Missile Haywire marks supply its first real records.
  (e) Added 2026-12-28, for later (owner: "we may have to set voidsmith to produce scenarios to test via bridgeforge then adjust balance based on that"): VoidSmith writes the
  battles to play as a versioned scenario file (setup, settings to try, repeats, what to measure, and why this battle tells the most); BridgeForge checks the file, refuses
  what its test mod cannot stage, plays it behind the usual idle gate and returns a balance record; VoidSmith proposes the next values. A person approves every change of numbers, and a
  round stops at a set number of battles. Needs (c) first, and one test mod that reads its battles from a file instead of compiled Java.
  Built 2026-12-30: 128.2 is that test mod, and VoidSmith (#21) writes the next battles as its scenario file from a template (`balance-propose --scenario`): fleets, values, rounds, a limit on the number of battles. A file made from invented data passes this side's shape check.
  Open: a first round through both, with repeated battles.
  Status: NEEDS-LIVE (a round of repeated battles from VoidSmith's scenario, then its first proposal)

- 110.10 (M) **Fleet battles for exotics.** Owner 2026-12-29, on the plan below: "Yes this is a good setup." The checks of one mark on standing ships say whether it works, not whether it is fair. Two equal vanilla fleets,
  both flown by the game's AI, one of them with one or two marked ships: a missile-heavy, a mixed and a missile-poor opponent, each played without a mark, with the plain Missile Haywire and with each mark, several times,
  because the AI has no seed. Measured: who wins, ships lost, damage taken, missiles turned, how often the AI used the mark. Needs EXORENDER-17 to pass first. The records go to `balance-record`, and the owner
  shows the results to Shark. Test: two runs without a mark on either side show how far equal fleets differ by chance, and a mark's effect counts only beyond that.
  2026-12-29: three short trials. In the first two every ship flew home without a shot, because ships made by a script have no crew (RC8-113); the third plays real battles of about two minutes. The first night: three fleets
  with no mark, the plain system and four marks, twelve rounds with the sides swapped, 216 battles.
  Played 2026-12-30, all six runs passed. Against 36 battles without a mark (lead -0.06): the plain system -0.03, Scrambler +0.11, Lance +0.06, Sleeper +0.04, Detonator +0.14, none beyond chance, in no single fleet either.
  Only a difference of about 0.26 (a quarter of a fleet) would show with so many battles. The AI used a mark once or twice in a battle. The table is in the owner's `HAYWIRE-MARKS.md`.
  Status: DONE 2026-12-30 (played, no pull request)

- 110.11 (M) **The same battles with modded fleets.** Owner 2026-12-29: "do another round of testing with modded fleets from the most popular 5 mods. Especially UAF, diable avianics, arma armetura, scalar tech and possibly
  interstellar imperium ... I'd like to see if it makes any difference". 110.10's battles, each mod's fleet of its own standard loadouts (80 to 90 deployment points) against its mirror image, with the mark on the first
  cruiser. After the vanilla round, which it is compared with. Test: a mark's lead over the same fleets without one, per mod, beside the vanilla lead; a difference counts only beyond chance.
  Prepared 2026-12-29: the battle mod reads its fleets from a file and says when a variant is missing.
  Played 2026-12-30: 104 battles (a trial of 14 and three rounds of 30) beside the 216 with vanilla fleets, until the owner ended live testing. Won with modded fleets: no mark 8 of 18, core system 11 of 18, Scrambler 8 of 17,
  Lance 5 of 17, Sleeper 12 of 17, Detonator 12 of 17. Compared inside each fleet, no mark's lead over the same fleets without one is beyond chance (+-0.38 of a fleet; vanilla +-0.27), and no modded lead differs from its vanilla
  one beyond chance (+-0.47). Both together, Detonator comes closest: +0.19 +-0.22. Three or four battles per mark and mod say nothing about one mod. Three more rounds are prepared; the queue goes on from there.
  Status: DONE 2026-12-30 (played; no difference shown, a small one is not ruled out)
- 110.12 (M) **Judge balance with an AI beside VoidSmith, and a person deciding.** Owner, 2026-12-30: "I dont want Voidsmith to make judgements by itself just yet. Id like for it to eventually get a good degree at
  determining balance but id prefer it still utilize AI similar to project Go", then: "Not the same exact pattern but i want it to 'learn' but not fully depend on AI". VoidSmith's estimate from played battles needs no AI; an AI of the
  owner's choice may give an opinion through a file; only a person decides, and every decision is a lesson with what both had said. Nothing is sent and no estimate, target or number of a mod changes by itself.
  Built 2026-12-30 in VoidSmith (`balance-review ask | compare | decide | learned`, tests `test_balance_review.py` there). The AI is not shown VoidSmith's estimate, so the two opinions are independent, and an answer that
  names an unplayed value or a battle that does not exist is refused. On the real Haywire record (EXORENDER-12) it says that nobody can judge yet, since no battle was repeated.
  Later, each on the owner's word: let the lessons correct the estimate; let VoidSmith decide clear cases by itself.
  Status: NEEDS-LIVE (repeated battles, then a first decision on them; built in Project-VoidSmith's #26)

**111. Map changes to affected projects.** Use the seven-project scope in 107.
- 111.1 (M) **Build a dependency graph.** Record producers, consumers, pins, shared fixtures, game APIs and owning
  tests. Check VoidSmith and SpriteForge pins when their integrations start. Detect cycles, unknown edges and
  stale pins. Compare the graph with the existing Genome sister check and Salvor pin workflow.
  Built 2026-12-29: `bridgeforge suite-graph` holds the links between the seven projects (`EDGES` in `suite_graph.py`: files on both sides, the consumer's tests, its pin),
  clones the projects and names a stale pin, a file or test that is gone, an import, workflow checkout or pin file nobody recorded, a cycle of pinned commits
  and a project it could not read. `--affected PROJECT` lists who is downstream, with tests, without a network. A test holds it to `contract-check`'s consumers. VoidSmith
  and SpriteForge use no other project yet, and it will say when they do. First find: Salvor's table of industry fields existed for RC7 only, so on RC10 it would have refused
  such a replacement; it has the RC10 table since 2026-12-29 (Salvor #35). Not seen by it: a format written again by hand on the other side, unless it is recorded. Tests: `test_suite_graph.py`.
  Status: DONE 2026-12-29 (#423)
- 111.2 (M) **Select tests and invalidate affected evidence.** On each commit trace direct and transitive consumers,
  run targeted tests and contract checks, and explain selections. Expand coverage when impact is unknown. After
  merges propagate changes to downstream queues, invalidate affected evidence and run 108.5. Prove a changed
  fixture reaches an indirect consumer without invalidating an unrelated result.
  First part built 2026-12-29: `suite-graph --changed-since COMMIT`, or `--project NAME --changed PATH...`, follows a change along 111.1's links, also through
  another project, by what the Python files really import. It names the tests to run with the way there and the reason, and says why each other link is spared. A deleted module, a
  data file beside the code, a file that does not parse and a project that could not be read all count as reached. Real trial: the 97 files of 106.3's area 6 reach one
  link (Salvor's save reader) and spare eleven. The proof asked for is `test_a_changed_fixture_reaches_an_indirect_consumer_and_not_an_unrelated_one`. Tests: `test_suite_impact.py`.
  Independent review, same day, fixed: it spared Salvor's build of the in-game probe (`-m bridgeforge build-probe-mod`, now a link of its own), a consumer that could not be
  read, the modules only Salvor's tests import, Go's writer of the coverage manifest, and any path not spelled as git spells it. With those links, area 6 reaches two, both in Salvor.
  Second part built 2026-12-30: `suite-graph --changed-since COMMIT --run` runs the reached Python tests in the fresh clones with this checkout's code, uncommitted changes included, in place of the pinned one. A test that
  fails is run again with the code of COMMIT, so what failed before is not blamed on the change. A copy or pin equal to ours is SAME; Java tests, a changed copy and formats written by hand on the other side are NOT_RUN with the
  reason, never a pass. Exit 1: the change breaks a test; 2: something it reaches could not be run. Every test of the other project that imports what changed is run, not only the one
  the graph records. Real trial over 40 commits (952 files): 29 test files of Salvor and the contract tests of SPW and RevenantLib pass, in under five minutes; with `genome.gene.validate` broken on purpose, Salvor's `test_gene_saves.py` fails.
  Independent review, same day: six gaps fixed, among them a new break hidden behind an old failure in the same file, and a test with a stand-in counted as proof. Tests: `test_suite_impact_run.py`.
  The rest was looked at on 2026-12-30 and needs no code of its own. Costly evidence already lapses by content and by nothing else: `requalify` compares the core's files for the comparison with the old build, the archive audit and
  the save rehearsal, and each mod's files for its live run; a suite snapshot is withdrawn only when a change reaches the project that holds it (113.1). A contract pair costs less to run again than to judge. After a merge that touches
  shared code, `requalify` names what lapsed and `suite-health` (108.5) what turned red; the `bridgeforge-pr` skill says so.
  Status: DONE 2026-12-30 (#461)

**112. Isolate reproducible failures.** Use 108.4 replay inputs and a qualified 113 baseline.
- 112.1 (M) **Bisect regressions across revisions.** Hold the other projects and inputs fixed. Recheck both endpoints
  and search disposable checkouts within a run budget. Identify a seeded first bad commit, distinguish build failures
  and flaky outcomes, and report an unresolved range when evidence is insufficient.
  Built 2026-12-29: `bridgeforge suite-bisect PROJECT GOOD BAD --run COMMAND` tests the main line of one project in clones of its own, each deleted again, with the other
  projects at a 113 record's commits (`--with`, `{RevenantLib}` in the command). Both ends are tested first; a commit that does not build, fails in another way (`--match`, exit code),
  is stopped or does not answer the same twice is gone around, and next to the fault the range is reported, never a guess. `--runs` limits a call, and the next call goes on.
  The seeded case is `test_the_merge_that_brought_the_fault_is_named_and_nothing_else_is_touched`. Tests: `test_suite_bisect.py`. Tried on this repository the same day: over 36 merges, it named
  a9f0166d (#423) as the one that added `suite_graph.py`, which git confirms, after testing 4 commits in 4 minutes.
  An independent review the same day made it name wrong commits in three ways: answers kept from a call whose test script was edited since, and files or git settings that one commit's test left in
  a shared project folder or the shared `.git`. Now every commit gets new clones of all projects, the programs and files named in the command are part of the question, and an answer from an
  earlier call is seen again before a commit is named (CHANGED otherwise). A `GIT_DIR` of the caller no longer reaches git (it had pruned the caller's own worktrees), and builds count as runs.
  Status: DONE 2026-12-29 (#427)
- 112.2 (M) **Minimize conflicting mod sets.** Preserve required dependencies and the original failure signature.
  Remove groups, then individual optional mods. Prove the reduced case still fails and removing any remaining
  optional mod stops that failure, or record budget exhaustion. Include a pair that fails only together.
  Built 2026-12-29: `bridgeforge minimize-mods MODS_DIR` takes mods out of a failing `enabled_mods.json`, halves first, then smaller groups, then single mods, and says MINIMAL only when the
  set left fails and passes without each optional mod. A library leaves only together with the mods that declare it; `--keep` mods stay with theirs. `--run COMMAND --match TEXT` tests with any
  command, `--boot` with a start of the game in a rig, compared by its error text. Another failure, a flaky or a stopped run takes nothing out and ends as UNRESOLVED; `--runs` ends as BUDGET with
  the smallest set seen to fail. Tests (every pair of ten): `test_mod_set_minimize.py`. An independent review (2026-12-29) showed MINIMAL resting on
  earlier answers that no longer held, on another launcher or a mod changed meanwhile, and on a logged error that had not stopped the game: such answers are now seen again (CHANGED), asked anew or
  refused. It also found that Ctrl+C in any boot test left the rig with the test's mod list; the rig's own list now always comes back. Open: a first `--boot` run in the rig.
  First real run 2026-12-29 (MINIMIZE-20261230, a made-up mod naming a missing sound): the game's Fatal was read rightly, then the search ended as "changed", because Prepatcher writes its log into its own folder at every
  start. Logs no longer count as a change of a mod.
  Second run (MINIMIZE-2-20261230): MINIMAL, exactly the made-up mod, the library it declares and the Prepatcher that was told to stay, after 14 starts.
  Status: DONE 2026-12-29 (#427, #439)

**113. Reproduce a known-good suite.** Keep manifests local when they refer to private inputs.
- 113.1 (M) **Snapshot successful qualification.** Record all seven commits, game, Java and Python versions,
  resolved dependencies, configuration and contract fingerprints, compatible artifact versions and hashes,
  test evidence and performance baselines. Refuse to label partial or stale results known-good.
  Built 2026-12-29: `bridgeforge suite-snapshot` writes one local record under `bridgeforge-state/suite-snapshots/`: each project's commit and dependency files, the runs
  GitHub made for exactly that commit, 111.1's links, both ends of 108.1's contracts, the target build and its core files, the rig's Java, launcher and libraries with the
  hash of every jar, and 108.3's newest cost rows. It is KNOWN_GOOD only without a single reason; each reason is FAILED, STALE or MISSING, and what could not be read is MISSING. A pin that lags is stale
  only when what changed since reaches the project that holds it (111.2). The first real record is NOT_KNOWN_GOOD, rightly: Salvor's pin is 61 commits behind and `bridgeforge/scan` changed
  since, and the cost was never measured here (108.3's open part). A label therefore needs a Salvor pin that is up to date and a cost run on the same commit. Tests: `test_suite_snapshot.py`.
  Status: DONE 2026-12-28 (#424)
- 113.2 (M) **Verify, compare and restore snapshots.** Plan BridgeForge suite commands for snapshot, verify,
  compare, restore --dry-run and bisect (112.1). Preview changes before restoring into an isolated destination.
  Detect a substituted artifact, reproduce the baseline checks and prove existing worktrees remain untouched.
  Built 2026-12-29: `suite-snapshot compare`, `verify` and `restore`. `verify` fetches the recorded commits into a temporary folder, makes the record again (test runs, links, contracts, game,
  libraries) and compares; a file that differs under the same version or commit is SUBSTITUTED. `restore` shows what it would do, and with `--apply` makes seven new clones; it refuses a folder that holds
  anything or lies in a checkout, and lists the game, Java and libraries that differ, which it never copies. The contracts are checked with the BridgeForge that runs the command, so an exact repeat
  is `verify` from the restored copy. Tests: `test_suite_restore.py`. Open: `bisect` is 112.1.
  Status: DONE 2026-12-28 (#425)

**114. Find gaps in tests and type checking.**
- 114.1 (M) **Map tests to behavior.** Inventory commands, error paths and integration boundaries. Distinguish
  executed assertions, skipped cases and untested behavior. Seed an uncovered command and a missing failure check
  and confirm both appear in the weekly health report.
  Built 2026-12-30: `tests/run_partitioned.py --behaviour` writes down which commands the tests run through the command line and how those end, which programs they really start and how many checks each test
  makes; `tests/behaviour_map.py` joins the shards of both systems with the coverage and names a command no test runs, one no test sees fail or work, a test that ran and checked nothing, and the
  refusals (`raise`, `return 2`, `parser.error`) no test reaches. A record of every shard must be there. What was so at the start is in `tests/behaviour_baseline.json` and may only become less. It runs in CI's coverage job, on every change
  instead of once a week: anything new makes that job red, its summary names it, and `suite-health` shows a red main branch in the weekly report. Skipped tests and programs only stand-ins speak for are
  listed without a limit. The first whole run (6921 tests, both systems, 2026-12-30): 157 commands no test runs through the command line (many are tested by their functions only), 49 no test sees fail, 47 none sees
  work, 1180 refusals no test reaches, and only 3 tests that check nothing. The seeded command and failure check: `test_an_uncovered_command_and_a_missing_failure_check_are_named`. Tests: `test_behaviour_map.py`.
  Status: DONE 2026-12-30 (#444)
- 114.2 (S) **Rediscover documentation tests monthly.** Trace Markdown reads during the full suite, including
  subprocesses, compare with tests/doc_tests.json and propose a reviewed update. Prove a new reader is selected
  on a documentation-only PR and a removed reader is flagged.
  Built 2026-12-30: `tests/run_doc_readers.py` runs each test module by itself under an audit hook that also follows the Python programs it starts, and names a reader the list lacks (NEW) and a listed one that reads
  nothing any more (GONE); `--write` puts the proposal in the file for review. A module that fails is not judged, one that skips tests keeps its entry, and a document it opens without using is named with a reason. The weekly workflow runs it in the first week of a month. Its first use found `test_shared_skills`, which reads the skills and was not in the list.
  Tests: `test_run_doc_readers.py`.
  The whole list was measured again on 2026-12-30: five more modules read documents and are listed now.
  Status: DONE 2026-12-30 (#443)
- 114.3 (M) **Reduce the type error baseline.** Start with checkpoint, evidence and cross-project readers.
  The 2026-12-26 check counted 1,073 existing errors in 222 files. Track resolved errors by module, shrink the
  baseline after verified fixes and retain the no-new-errors check. Reject broad suppressions as progress.
  First part 2026-12-30: 921 known errors became 300, without a `# type: ignore` or a looser option. 387 went because values read from JSON are now said to be `dict[str, Any]` where they are looked into, instead of
  `dict[str, object]` (73 files; no gain in safety, only less noise). The other 234 went with a second commit: 36 files gone through by hand, and what the JSON loader and
  `atomic_write_json` say they take and give, which cleared 73 more in files nobody touched. By hand: checkpoints, run and probe records, archives, the audit of `Done/`, cases, promotion, save
  and atlas commands. One fault came out: a bound probe or dependency without a readable `mod_info.json` ended in "NoneType is not subscriptable"
  (now `identified` names it); a scenario whose own mod has no id is refused there too. 141 files with one to six errors each were left.
  Second part 2026-12-30 (#453): 300 became 106 over about a hundred files, again without an ignore or a looser option. Most were lists and dictionaries that never said what they hold. One fault came out: where a class
  has two fields that are called as often, `forwarding-class-method-missing` took its delegate from a set, so another run could write the forwards to the other field; now the first declared one gets them
  (`test_forwarding_methods.py`). Left are mostly calls that only exist on Linux and options that may be missing by their type alone.
  Third part 2026-12-30: the last 106 went, again without an ignore or a looser option, so the baseline is empty and any fault fails. What only Linux has is now behind `sys.platform`, which mypy understands. No wrong result came out;
  a worker that never started now ends in a sentence instead of "'NoneType' object has no attribute 'pid'".
  Status: DONE 2026-12-30 (#458)

**115. Qualify packaged releases and new game builds.**
- 115.1 (M) **Install and exercise release artifacts.** Weekly and before release, install candidate packages in
  clean supported environments without the source checkout. Smoke-test startup, representative CLI or GUI flows,
  interchange and uninstall. Catch a missing packaged resource and retain the artifact digest and logs.
  Built 2026-12-30 for BridgeForge: `tools/package_smoke.py` builds the wheel and the source package from a commit's own files, installs each in a new environment, imports every module, compares every packaged
  file, scans an invented mod, sends its texts out and back, and uninstalls. Proved 2026-12-30: with the pattern for `scenarios/*.json` taken out of pyproject, both packages fail and name the three files.
  The weekly workflow runs it on Windows and Ubuntu and keeps packages, logs and digests; the release steps of `bridgeforge-pr` name it.
  Tests: `test_package_smoke.py`.
  The other projects, 2026-12-30: `--project FOLDER` does the same for Salvor (with this checkout's BridgeForge packed for it), SPW, SpriteForge and VoidSmith, each used for a first small task of its own. Real run
  of their main branches the same day: all eight packages work. Named rather than passed over: VoidSmith's window modules, which need PySide6; SPW's helper mod for the game, which its guide hands out apart from
  the package; a picture in VoidSmith nothing reads. The weekly workflow runs it for the two public Python projects; the private ones are checked here before a release.
  Status: DONE 2026-12-30 (#452)
- 115.2 (L) **Requalify on a new Starsector build.** Chain the API comparison, archive compatibility sweep,
  copied-save migration and representative live scenarios. Compare with 113, list affected consumers and
  distinguish failures from unavailable rigs. Require current evidence before promoting the new baseline.
  Built 2026-12-30: `requalify [BUILD]` (`bridgeforge/requalify.py`) reads what the other commands left and answers per gate PASSED, FAILED, OUTDATED, NOT_DONE or UNAVAILABLE: the core and its recorded files; the
  API comparison made with exactly that core; `target-impact` over the archives and `done-audit` against that core; a run on that build, of today's files, for every archived mod the build touches (a verdict other
  than CLEAN, a call to a changed member, or archived, also again, after the comparison); Salvor's rehearsal on copied saves, whose result now names the core's files. It names the newest KNOWN_GOOD suite record (113) and the
  projects that use the game's files. It runs none of these checks itself. QUALIFIED, until now set by hand, is set only by `--promote`; `--except GATE=REASON` lets go a gate without evidence, never one that
  failed, and stays in the build's entry. `target set` still makes a build the one we work on: that is needed before anything can be played on it.
  Tests: `test_requalify.py`. Real archive, 2026-12-30: 292 of 457 archives have to have been played on RC10 (264 of them were archived again after the comparison), 165 use nothing it changed.
  2026-12-31 (owner: "Yes but i say ignore/move other copies to designated ignored folder"): only our own archives are judged (268 of 461); `set-aside` moves the other 193
  folders of `Done/` to `Done/_not-ours/`, and the gene bank finds its four sources there. Tests: `test_set_aside.py`, `test_requalify.py`, `test_gene_bank.py` (#474).
  Status: DONE 2026-12-30 (#456)

**116. Reuse verified failure knowledge.**
- 116.1 (M) **Index reproductions and verified resolutions.** Link normalized signatures to 108.4 cases, affected
  versions, root causes, fixes and regression tests. Match a repeat despite changed paths, separate similar failures
  and revalidate a proposed remedy on a copy. Keep unverified suggestions and manual decisions explicit.
  Built 2026-12-30: `failures` (`bridgeforge/failure_index.py`, `failure_signature.py`), one record per failure in `docs/failures.d/`.
  A signature is the exception and message, those of the innermost cause, and that cause's first frames, without folders, counts,
  object ids and the obfuscator's names. `match` answers SAME, ALIKE (with what differs) or NEW, also against the messages quoted
  in `docs/BUG_CLASSES.md`, which can only be ALIKE; exit 0 needs SAME with a remedy that is VERIFIED or MANUAL. `log-triage`
  shows the answer for each FATAL. `verify` runs the record's test on throwaway clones: it must fail on an assertion on the commit
  before the remedy and pass on the remedy and on today's commit; a fixer is tried on a copy of a mod whose scan must report the
  finding before and not after. A remedy or test changed later needs a new proof, and no record that names a person's folder or
  machine is written. The five start-up crashes of the RC10 runs are filed and VERIFIED this way (missing `logo`, two runs;
  `orbital_station`; LunaSettingsListener; `hii_tarii_wing`; `swp_shieldbypass`). Tests: `tests/test_failure_index.py` (24).
  Open: 108.4's scenario cases are not linked, since none holds a crash yet; later crashes are filed when they are repaired.
  Status: DONE 2026-12-30 (#443)

**117. Check that tests catch broken behavior.**
- 117.1 (M) **Run weekly mutation tests.** Extend the existing mutation scripts with a rotating, bounded sample
  of critical paths. Require a passing baseline. Report surviving changes separately from timeouts, invalid runs
  and skipped tests. Demonstrate a seeded bug survives a weak assertion and fails after strengthening it.
  Built 2026-12-30: `tests/run_mutants.py` finds every place in the critical modules of `tests/mutation_targets.json` where one small change is possible (a comparison, `and`/`or`, `not`, a number, a
  left-out refusal, a turned result, `True` for `False`), tries the week's share (each has a fixed week among 24) in throwaway clones, puts each clone back to the commit after every one, and tells CAUGHT, SURVIVED, TIMED OUT, INVALID, SKIPPED and NOT RUN apart; a module whose tests do not pass unbroken is
  not judged, before the round and once more after it. A mutant that changes nothing is left out under `equivalent`, with its reason. Survivors are named in the run's summary with a warning and do not make it red. The weekly workflow runs it on
  a thrown-away machine, because a broken deletion guard is really run. The seeded bug: `test_a_weak_test_lets_a_fault_live_and_a_strengthened_one_does_not`. Tests: `test_run_mutants.py`.
  First real round 2026-12-30 (43 of 1,141 mutants in two minutes): 29 caught, 14 survived. Nine were seen by tests the list did not name (it does now), or by none (tests added: a changed probe config or
  launcher told to the next selection, the default targets of `run-manifest prepare`, a rig held for exactly an hour); three change nothing (`equivalent`); two lost an exit code 2 that `cli.main` gives
  back, so a returned number is only changed, no longer lost. A run started by hand can take a larger share (`rounds`, `round`).
  All faults at once, 2026-12-30: 822 of 1,130 caught, 296 survived. The guards of deletes, writes, bounded reads, the idle wait, the pause and accepted findings have tests for theirs now. Two were real: a folder
  under a root that is itself reached through a link was refused (`check_deletable` compared with the resolved root twice), and a fallback for Python 3.11 could no longer run. The rest (run manifests 76, the
  failure index 43, the run queue 28, `machine-ready` 18, signatures 12) stay for the weekly rounds.
  Status: DONE 2026-12-30 (#444)

**118. Keep unattended work recoverable.**
- 118.1 (M) **Check workstation readiness.** Before long jobs and in weekly health reports, detect abandoned jobs,
  stale worktrees, low disk space and broken rigs. Check ownership and activity before proposing cleanup. Protect
  dirty trees and active sessions. Test low-space refusal and recovery without deleting user work.
  Built 2026-12-30: `bridgeforge machine-ready` names a nearly full disk, a queue that ended with work left or a rig not put back, a hold nobody took away, programs whose starter ended, rigs that are held or
  broken, and worktrees that can go; it changes nothing. A queue at work or an open game is said too, and is no all-clear. `live run-queue` stops before a run, and before a record or archive, on a nearly full disk and goes on with the same command; `probe-group live-queue` and `test_guard` refuse there. `suite-start` and
  `morning-report` show what it finds. The weekly check on GitHub (`suite-health`) cannot see this machine, so the morning page is its place. Tests: `test_machine_ready.py`.
  Status: DONE 2026-12-30 (#443)
- 118.2 (M) **Rehearse recovery monthly.** Review dependency drift and coverage discovery, restore a snapshot in
  isolation and resume an interrupted queue. Verify no duplicated launches or missing records. Report recovery
  time, remaining manual steps and drift. Include nightly 109 follow-ups in the queue alongside 108.1 and 108.3.
  Built 2026-12-30: `recovery-rehearsal` counts every file of the newest snapshot by name, then restores Claude's memory, ten archives and ten working copies (those that never came back so far, or longest
  ago) into a throwaway folder, compares every hash and makes a workspace from each archive; a real `live run-queue` of small programs is killed with all it started in its second run and must go on with
  FIRST CUT BACK CUT BACK LAST and nothing else; the locked dependencies are asked for newer versions, nothing is written. An archive or working copy the snapshot lacks although it is older is a FAIL. It warns
  that the snapshot lies on the data's own drive, as Test1's does, and lists what no program can put back. First real run of an earlier form: 1,532 files came back whole in 134 s beside a full test suite, so
  roughly 19 hours for all 776,289. Its review found that a file missing from an archive passed unseen; 20 findings, all repaired. Tests: `test_recovery_rehearsal.py`.
  Still open: its monthly start and the nightly 109 follow-ups (127.2, whose schedules the owner approves), and the pace on a quiet machine.
  Status: DONE 2026-12-30 (#447; its start, every three months, came with 127.2)

**119. Share repository skills between Claude and Codex.** Owner 2026-12-26: "ok add to roadmap then begin implementing
in recommended order." Start this tooling track with 119, 120 and 121 in that order. Keep the seven-project scope in 107
and the review pilot decision in 106.2. Build on existing commands and respect the authorization for each session.
- 119.1 (S) **Provide Codex entry points for BridgeForge skills.** Maintain one source per skill, generate portable
  discovery files, check drift in CI and verify that script references resolve. Reuse SpriteForge's dual discovery
  convention. Keep machine-specific configuration, memory and credentials outside Git.
  Built 2026-12-26 on `feat/119-shared-skills`, which nobody opened a pull request for; taken over 2026-12-30: `tools/sync_skills.py --write` makes `.agents/skills/NAME/SKILL.md` from each source, and Lint fails when one is stale,
  its source is not readable for both, or a script it names is not there. Tests: `test_shared_skills.py`.
  Status: DONE 2026-12-30 (#442)
- 119.2 (M) **Extend skill discovery to the suite.** Check the other six repositories for conflicts before adoption.
  Map local test1-run, live-run, bridgeforge-live-triage, gene-boot-run, prepatcher-table and gradle-mutation-check
  to available local instructions. Report missing prerequisites. Verify a fresh checkout and both workstations.
  Built 2026-12-30: `bridgeforge suite-skills`. On Test1 only SpriteForge has skills besides this repository, and both its sides are the same, so nothing conflicts; the six machine skills are there. Open: the same look on White_Legion.
  Status: OPEN (built in #442; still open: the same look on White_Legion)

**120. Synchronize repositories and resume sessions.**
- 120.1 (M) **Add suite-sync.** Report branches, tracking, dirty files, missing and duplicate clones and open PRs.
  Fetch explicitly and fast-forward only clean eligible branches. Test diverged, detached and offline cases.
  Built 2026-12-30: `bridgeforge suite-sync [--fetch] [--forward] [--prs]`. A project is known by its `origin`, not by its folder's name. A clone is moved only when it is on the main branch, merely behind, clean and used by no
  program (a game from its rig counts), judged again just before; a failed fetch is OFFLINE, never up to date. First answer on Test1: BridgeForge, VoidSmith, SPW and Project Go are each cloned twice. A first version from 2026-12-26
  (`feat/120-suite-session`, no pull request) looked for fixed folder names; from it come the rules for ignored files, for other branches than main and for a git at work. Tests: `test_suite_sync.py`.
  Status: DONE 2026-12-30 (#442)
- 120.2 (M) **Add suite-start and suite-finish.** Summarize current work, prior handoff, failed checks, eligible
  roadmap tasks, blockers, machine capacity and Test1 readiness. At closeout check acceptance criteria, tests,
  review, docs, board and downstream effects. Resume an interrupted session from a verified handoff.
  Built 2026-12-30: `bridgeforge suite-finish --next TEXT` names the open ends of every worktree that holds work (not committed, only on this machine, not reviewed as it is, the suite not run on it, a stale board, a contract
  another project reads) and writes a handoff to `bridgeforge-state/handoffs/`; `bridgeforge suite-start` says per worktree whether it is AS LEFT, MOVED ON, CHANGED, IN MAIN or GONE, quotes the recorded next step as a record and
  not as an order, and adds what is under way, what can start, the owner's questions, the live runs, the clones and the machine. A damaged newest handoff is an error, not replaced by an older one. Skills `suite-start` and
  `suite-finish`, both begun on `feat/120-session-handoff` (2026-12-26). Tests: `test_suite_session.py`.
  Status: DONE 2026-12-30 (#442)

**121. Manage worktree lifecycles.**
- 121.1 (M) **Inventory worktrees with worktree-manager.** Distinguish the primary checkout, locked, dirty, missing,
  detached, merged and unmerged work. Check reachability, active jobs and PRs before recommending cleanup.
  Report duplicate checkouts and estimated reclaimable space weekly. Unknown state protects the tree.
  Built 2026-12-29: `bridgeforge worktrees [REPO ...] [--sizes]`: REMOVABLE only without a changed, new or ignored file, with every commit in the remote's default branch, no program in it, not locked and unused for a day;
  any doubt is KEEP with the reason. It removes nothing and prints the commands. On Test1: 44 trees in 15 s, 9 removable. An open PR's tree is kept by its unmerged commits. Tests: `test_worktrees.py`.
  Status: DONE 2026-12-30 (#441)
- 121.2 (M) **Allocate worktrees and preview retirement.** Assign isolated worktrees to tasks and record ownership.
  Recheck unique commits, ignored evidence, local changes and live sessions immediately before approved cleanup.
  Test concurrent allocation and a tree that becomes dirty after preview.
  Built 2026-12-29: `bridgeforge worktree take ITEM --by WHO` makes a folder and a branch and records whose it is, inside the repository's own files for that tree; of two at once one is refused. `worktree preview FILE`
  writes down what can go; `worktree retire FILE --yes` judges each again just before removing it, and keeps one that changed, moved, is in use or holds a link to another folder. The branch stays, and git is never forced.
  A taken tree with nothing committed yet is kept. Tests: `test_worktree_tasks.py`. No existing tree has been removed with it.
  Status: DONE 2026-12-30 (#441)

**122. Coordinate dependency-aware development.**
- 122.1 (M) **Build roadmap-executor.** Select eligible tasks using 111, explain dependencies and approval gates,
  plan tests and reserve worktrees within 110.6 budgets. Detect overlapping edits and resume interrupted work.
  Built 2026-12-30: `bridgeforge roadmap-next [ITEM]`, which reads and changes nothing. An open item can start when no unfinished item is named in its task and no worktree holds work for it; a task that speaks of the owner
  or an approval is marked. Work under way is found by the owner note of `worktree take`, the branch name or the commits, with what is not committed, so an interrupted item is gone on with where it lies.
  A branch without a folder counts too, also one only on GitHub. Its reviewer found that way that 106, 119, 120, 121 and 122 had been begun on 2026-12-26 on branches nobody opened a pull request for (`feat/106-review-inventory` holds them all).
  Files changed in two worktrees are named, except what one branch has from the other. With an item it gives the tests of the changed files. At most four at once until 110.6 has measured it; reserving stays
  `worktree take`. That an item is named does not prove that it must come first: the line says which, and a person decides. Tests: `test_roadmap_next.py`.
  Status: DONE 2026-12-30 (#441)
- 122.2 (M) **Add suite-review.** Use the 106 inventory and log to assign independent review, verify findings
  and record unresolved gaps. Demonstrate that changed code invalidates an earlier review.
  Built 2026-12-29: `bridgeforge suite-review`. A review is a file in `docs/reviews.d/`: its commit, the files it covered, what it did not look at, its findings. A file counts as reviewed only while it is
  byte for byte the one that was read, so a change takes the review away (`test_a_change_takes_the_review_of_that_file_away_and_no_other`). `next` writes the brief for a fresh reviewer and an empty record,
  `record` checks the answer, a finding stays UNVERIFIED until `settle` says with what evidence, and `gaps` lists what is open and what no review looked at. The fourteen reviews of 106 and the one of 2026-12-29 are entered,
  their files taken from the briefs the reviewers had. First answer: outside the tests, 203 files as reviewed, 318 changed since, 135 in no review. Tests: `test_suite_review.py`.
  Status: DONE 2026-12-30 (#441)

**123. Investigate CI and coordinate PRs.**
- 123.1 (M) **Add ci-triage.** Classify failed, missing and action-required checks by exact SHA. Reproduce a
  failure locally, propose a fix and validate it. Exercise the Salvor example in 108.6.
  Built 2026-12-29: `bridgeforge ci-triage PR` starts from `pr-runs` (missing runs, runs waiting for approval), reads each failed job's log and names every failed test once with its reason, its jobs and,
  when only one system failed, that system; known list checks say how they are usually mended. `--run-in CHECKOUT` runs those tests there and says whether that is the PR's commit (a reproduction) or a changed one
  (the check of the fix). Tried on six failed runs of 2026-12-29: every cause was named. Tests: `test_ci_triage.py`, with the Salvor #29 case.
  Status: DONE 2026-12-30 (#441)
- 123.2 (M) **Align merge-train with the PR skill.** Replace published-branch rebases and force pushes with
  main merges. Regenerate outputs, retest and require review of changed commits. Stop on substantive conflicts.
  Verify the reviewed SHA before authorized merges and synchronize clean checkouts afterward.
  Built 2026-12-29: main is merged into the branch, pushed plainly; no rebase and no force-push is left in the tool. Each PR needs `--reviewed PR=SHA`: a head, an unpushed commit or an uncommitted
  change beyond it stops the train. `--sync CHECKOUT` brings a clean checkout of main forward, never while a game runs. A conflict outside `CHANGELOG.md` and the generated files is left for a person. Tests:
  `test_merge_train.py`, one of them on real repositories.
  Status: DONE 2026-12-30 (#441)
- 123.3 (M) **Add contract-guardian and regression-hunter.** Use 108, 111 and 112 to trace an incompatible export
  to affected consumers, minimize the case and identify the offending change with replay evidence.
  Built 2026-12-29: `contract-check --remember` keeps the commits of each pair that fits, and `bridgeforge contract-hunt CONTRACT PROJECT` starts from there when one breaks. It moves one side alone (the smallest
  case; when neither alone is enough it says that it takes both), searches that side's main line with 112.1's search while the other is held still, and runs the pair before the commit and the pair with it once more
  before it names it. The report lists who else reads what that project makes, with tests, and `--replay` runs the two pairs again later. A pair that breaks in another way, or cannot be run, is gone around.
  Trial on the real BridgeForge and SPW: a renamed field planted third of five commits was named. For game mods the same two halves are `minimize-mods` (112.2) and `suite-bisect` (112.1). Tests: `test_contract_hunt.py`.
  Status: DONE 2026-12-30 (#441)

**124. Audit evidence and collect decisions.**
- 124.1 (S) **Add evidence-auditor.** Identify incomplete, contradictory and stale evidence. Report fixture,
  live and unavailable results separately. Test a mismatched run manifest.
  Built 2026-12-29: `bridgeforge evidence-audit` compares, for each open workspace, the report's status, the mod's run line, the run record, the
  run's manifest and its log, and says CONTRADICTORY, STALE (files changed, or tested on another build than the target), INCOMPLETE, UNAVAILABLE (recorded, but the file is not on this
  machine) or SOUND. Mods that were played, only started, never run, and unreadable here are listed apart. It changes nothing. Tests: `test_evidence_audit.py`.
  Status: DONE 2026-12-30 (#441)
- 124.2 (M) **Add owner-inbox.** Group decisions with recommendations, evidence and blocked work. Reuse standing
  rulings only within scope and preview existing decision drafts. Test a changed dependency that needs fresh review.
  Built 2026-12-29: `bridgeforge owner-inbox` lists the open findings of escalated mods (grouped, with the earlier answers and where a standing ruling covers a mod), the NEEDS-OWNER items and the questions kept with
  `owner-inbox ask`, which were lost with each conversation before. `answer --depends-on FILE` asks again when the file changed; `park MOD` leaves a mod out on the owner's word. `--draft FILE` previews a decision draft. It
  accepts nothing itself. An independent review found eight gaps (an unreadable question left out, an earlier answer written over, advice that hid rulings which disagreed), all fixed. Tests: `test_owner_inbox.py`.
  Status: DONE 2026-12-29 (#436)

**125. Add project-specific operating skills.** Each skill must demonstrate one successful case and one refusal
or failed case against the owning project's tools.
- 125.1 (M) **Coordinate revival-factory and variant-benchmark.** Batch BridgeForge revivals through validation
  and compare VoidSmith fleets under 110.1. Preserve the owner gate for archiving.
  Built 2026-12-30: the `variant-benchmark` skill goes from a gene to ranked fits, a scenario against the fixed benchmark and a reading that keeps prediction and result apart. The revival half exists: `bridgeforge-revive`
  has `revive-batch` with one decision sheet for the owner, and `live run-queue` plays and records what the standing word covers. A third skill for the two together would only repeat them.
  Status: DONE 2026-12-30 (#466)
- 125.2 (M) **Add performance-investigator and translation-maintainer.** Reproduce SPW regressions and check
  Project Go updates using 110.2 and 110.3.
  Built 2026-12-30 with 125.3 as one skill, `suite-tools`: which project's check answers which question, how it is run and what its answer does not prove. One text instead of five, because each part is a few lines
  and every skill's description is read in every session. `skill-check` proves the BridgeForge commands in it; the other projects' were read from their main branches.
  Status: DONE 2026-12-30 (#466)
- 125.3 (M) **Add save-rehearsal, sprite-validator and api-compatibility.** Exercise disposable Salvor copies,
  SpriteForge geometry checks and RevenantLib consumer reports under 110.4, 110.5 and 110.8.
  Built 2026-12-30 as three parts of the `suite-tools` skill (125.2). Sprites have their own skill in SpriteForge, which it points to.
  Status: DONE 2026-12-30 (#466)
- 125.4 (M) **Add release-manager.** Assemble notes, packages, installation proofs and publication previews using
  115. Reject a mismatched artifact and keep publication and tagging subject to authorization.
  Built 2026-12-30: `tools/release_preview.py V --packages FOLDER` takes what `package_smoke.py --keep` left and says whether this commit is ready as version V: committed, in main, one version in all three
  files, notes with a day, no fragment and no tag there, and the very packages that were tried (commit, names, SHA-256); with `--github` also the tag and the checks of the commit there. When every line is OK it
  prints the commands that would tag and publish; it runs none. Skill `release-manager`. Proved: a ready version and twenty-one refusals, among them a changed, an older and an untried package.
  Tests: `test_release_preview.py`. The other projects' packages come with 115.1.
  Status: DONE 2026-12-30 (#451)

**126. Maintain skills and verified knowledge.**
- 126.1 (M) **Add skill-maintainer.** Check paths, versions, CLI examples, discovery parity and approval rules.
  Run safe examples on fixtures. Detect a removed flag and the published-branch conflict in 123.2.
  Built 2026-12-30: `bridgeforge skill-check` reads CLAUDE.md, the revival guide, this repository's skills and the machine's own as a session would: every command, subcommand and option must exist, a whole
  line of a code block is parsed as the command line would, scripts with their flags and paths must be there, `ruff@` must be the pinned one, and advice to rewrite a pushed branch, merge an unnamed head, use the
  shared stash or throw work away is named unless the words around it forbid it. A command that is taken away is kept in `tests/retired_commands.json`, so a text that still names it is found. The first run over
  18 files found nothing stale. Its review changed every real mention in them one at a time: options alone in a span, subcommands without a flag and names taken away had gone unseen; now they are seen.
  Examples are parsed, never run: whether a command works is 114.1's question. The `skill-maintainer` skill says when to use it. Tests: `test_skill_check.py`, which also holds this repository's own texts to it in CI.
  Status: DONE 2026-12-30 (#449)
- 126.2 (S) **Add suite-knowledge.** Connect the 116 index to session handoffs. Retrieve a verified solution
  with its scope and reject a stale match. Keep machine-private data local.
  Built 2026-12-30: `bridgeforge knowledge WORDS` searches the failure records (116.1), the facts in `docs/RC8_BEHAVIOUR.md`, the bug classes and this machine's handoffs. Each find is HOLDS (a test proves its
  remedy and it was seen on the target build), NAMES IT (its text names the target; read it, exit 3), OTHER BUILD, STALE (remedy, test or test file is not the proved one any more) or ONLY SAID (a suggestion, a handoff).
  `suite-finish --known ID` keeps a record's name and hash in the handoff; `suite-start` shows it as it is now and says when it was changed. Handoffs stay in `bridgeforge-state/`. Of 159 records, 71 of the 113
  facts name no RC10. Two rows of the facts' table were malformed and are repaired; a malformed row is an error now. Its review (14 findings, all repaired) found that only the RC number was compared,
  so the next game version's RC10 would have passed for this one, and that a damaged table or a half-merged test read as "nothing on file" or crashed. Tests: `test_knowledge.py`.
  Status: DONE 2026-12-30 (#451)

**127. Schedule development and maintenance.**
- 127.1 (M) **Connect session, task, PR and merge events.** Preview triggers for 120–124. Check prerequisites,
  deduplicate retries, honor pause controls and record skipped work. Test a duplicate event and an interrupted job.
  Built 2026-12-30: `maintenance run --event session-start|task|pull-request|merge --key KEY` does what follows an event, each job once per key; `--preview` says what would run and why the rest would not. A job
  that could not do its work, or was cut off, is done again; one that was passed over is recorded with the reason. Nothing calls it by itself: a session does. Tests: `test_maintenance.py`.
  Status: DONE 2026-12-30 (#451)
- 127.2 (M) **Coordinate periodic jobs.** Combine nightly investigations, weekly worktree, skill, dependency and
  mutation audits, and monthly recovery, coverage and architecture reviews with 108 and 118. Dry-run the calendar,
  check resource conflicts and produce one health report. Enable only approved schedules.
  Built 2026-12-30: `bridgeforge maintenance` holds the calendar: 14 jobs, each one a command that looks and repairs nothing (`writes` says what one leaves behind). It shows what is approved, due and in the way, and the days ahead with the minutes that want the
  machine for themselves against the free hours. `run` does the approved ones that are due, one runner at a time; `report` puts the newest result of each on one page. An approval keeps the owner's words and
  holds for that very command and rhythm. A job that wants the machine for itself does not start beside a game, a live queue, a pause or a full disk. Dependencies, mutants, coverage and the reversed suite
  run weekly at GitHub already; the `github` job sees them. Its review found that most of the called commands end with 0 also when they found something, so the calendar would have said
  NOTHING FOUND; now each job names what its codes and its output mean, and one whose command cannot say is shown to be read. **No job is approved and no schedule is set up: that is the owner's to say.** Tests: `test_maintenance.py`.
  Owner 2026-12-30, asked whether they are needed when little changes between versions: "yes to the smaller set". The five daily and weekly looks are gone. The archives and the evidence are looked at once per new
  game version (`maintenance run --event game-version --key BUILD`, which `target-bump` names at its end), the shared formats when one changed (`--event format-change --key COMMIT`), the short ones at a session, a
  task, a pull request and a merge. Only the restore keeps a rhythm: every three months, in the free hours of the night. Nothing starts it by itself: `suite-start` names it when it is due.
  Status: DONE 2026-12-30 (#455)

**128. Suggestions the owner approved on 2026-12-29.** Asked for "roadmap additions, skills, automation, enhancements" for every project except Exotica; of fifteen
proposals the owner took the five recommended first ("Yes they sound good"). The fifth, moving 110.9 (c) up, is noted at the end.
- 128.1 (S) **Say which project lags behind the target build.** On 2026-12-29 no file in VoidSmith, Project Go, RevenantLib or SpriteForge named RC10, and RevenantLib's `mod_info.json` said
  RC3. Extend `suite-health` with the build each project was last checked against, read from a file the project keeps, and flag one that is older than `target export` says or that says nothing.
  Test: a project on the target, one behind it, one without the file.
  Built 2026-12-29: each project keeps `bridgeforge-pins/target-build.json` (build, day, what was run); `suite-health` reads it from its main branch and names a project that is BEHIND this machine's target or that
  keeps none. Tests: `test_suite_health.py`. The projects' own files follow, each only after its check on RC10.
  Status: DONE 2026-12-29 (#435)
- 128.2 (M) **Let the test battle read its scenarios from a file.** The duel and exotic test mods are compiled Java, so every new battle is a build. One test mod reads ships, missiles, settings, steps and
  what to measure from a versioned file, and refuses what it cannot stage. 110.9 (e) needs it. Test: the same battle from the file and from Java gives the same result.
  Built 2026-12-29: `battle-scenario check|play|summary|put-back` and `probe-mod/battle-mod`: fleets, the settings the first ship of one side carries (hull mods, or an adapter class of the tested mod's own test jar),
  rounds and limits from a JSON file; every ship, hull mod, class and mod the rig lacks is named before a start; only the listed mods are enabled and the rig's list comes back also after a failure. It plays fleet battles; ships
  standing still with pinned missiles (108.3's checks) stay Java. The mod's scripts compile with the game's own compiler (`compile-check`, RC10). Tests: `test_battle_scenario.py`.
  Live 2026-12-31: SCENARIO-2-20261230 played 110.10's three fleets with six settings from the file, 18 of 18 battles in 48 minutes, and the rig was put back. The compiled mod's rounds
  (EXOFLEET-N1-20261230) staged the same ships, fleet by fleet. The outcomes cannot be compared one for one: a single battle is chance.
  Status: DONE 2026-12-31 (#477)
- 128.3 (M) **One queue for every kind of live run.** `probe-group live-queue` plays the groups of one plan. Reloads, duels, exotic battles and diagnoses are chained by hand-written scripts. Extend it: runs of
  any kind in order, each behind the idle gate, checked before the next one, the rig put back, passes recorded and archived where the owner's standing word covers them, and a resume after a stop.
  Test: a failed run stops what depends on it and nothing else; a pause stops all.
  Built 2026-12-29: `bridgeforge live run-queue PLAN --write FILE` (`live/run_queue.py`): a run is any command with an id; exit code 0 is a pass. The rig is put back after each run, never under an open game; `--record` runs a
  pass's record step; an interrupted run is played again, a failed one is not. After review: each step is written down first, so a queue that died does what it owes; what a run started ends with it; `report`, `live-queue`
  and `regress` have `--strict`, because they end with 0 also for a FAIL. Tests: `test_run_queue.py`. Not done: `live-queue` itself behind the gate for each group; the first real evening's queue.
  Seen 2026-12-29: queues of a diagnosis with its follow-up, a mod-list bisection and trial battles ran on Test1 and put the rig back; tonight's queue has six runs.
  Status: NEEDS-LIVE (a whole night's queue on Test1)
- 128.4 (M) **Build RevenantLib against the target and list who uses what.** Compile it against the target core, correct its game version, and keep a table of revived mods by the classes and methods they call, so
  that a change names the mods to test again. The owning change is made in RevenantLib. Uses 110.8 and 111.1. Test: a removed method names its callers.
  Built 2026-12-29: `bridgeforge library-users LIBRARY [--against NEW]` (`library_users.py`, `library_changes.py`), for any library with a jar. Every use is looked up in both versions as Java does: a call through
  the mod's own subclass, an array, a lambda, an exact class name in a text, a changed parent, a method made abstract, final or static. An independent review ran the first version against a JVM and found 15 ways it
  missed a break; each is now a test (`test_library_users.py`). Loose scripts are matched by name, so they may name too much. Of 455 archived mods seven use RevenantLib, exactly those that declare it, and Xenoargh-FX-Core shares classes with it (12 s). RevenantLib compiles
  against RC10, no reference in its jar is unresolved, and its repository now says so (RevenantLib #9). Not seen: a mod that needs only a hull mod, a weapon or a rules.csv command.
  Status: DONE 2026-12-29 (#438)

**129. Less handiwork and shorter waits (owner 2026-12-29: "yes add all ten").** From where the time went that day: a five-minute live test waited over an hour, one run was repeated because a mod was left
out, a full suite took about 18 minutes in eight parts. Start with 129.5, 129.6, 129.3 and 129.1.
- 129.1 (M) **Playtest kit.** One shortcut opens a battle with a chosen Missile Haywire mark; a key says too weak, right or too strong, and that becomes a `balance-verdict` with who said it. It uses a rig copy, never
  the player's own saves. Test: a key press gives one verdict for the setting that was played.
  Built 2026-12-29: `balance-verdict --from-log LOG --mod ID --subject NAME --by WHO` turns `PLAYTEST|VERDICT|...` lines into one verdict per setting (a second key press in the same run corrects the first; reading a
  log twice adds nothing), with the build and the mod's files from the run's manifest. Tests: `test_balance_verdict.py`. The battle itself (fly the marked ship, F6 to F11) is a local test mod beside the marks' notes.
  Live 2026-12-31: PLAYTEST-REHEARSAL-2-20261230: the kit pressed its keys in two battles, and each gave one verdict for the mark that was played; a picture was taken and the rig put back.
  Status: DONE 2026-12-31 (#477)
- 129.2 (S) **Do 124.2, the decision inbox, early.** The work and its test are in 124.2.
  Status: DONE 2026-12-29 (#436)
- 129.3 (S) **Free hours for live runs.** Owner: "Easiest time would be 12 AM to 6 AM CST." Between those hours a run waits for a short quiet spell in place of 600 s; at any other time nothing changes, a pause always
  wins and input still stops the queue. The gate moves from a personal skill into BridgeForge, with tests. Test: both edges of the window, input inside it, a pause inside it.
  Built 2026-12-29: `bridgeforge live free-hours HH:MM-HH:MM` and `live wait` (`live/idle_gate.py`): 60 s in the hours, 600 s outside, never while a game or Java runs or the idle time is unknown; `live hold`
  and `live go-now` replace the two files the skill's script read. Tests: `test_idle_gate.py`. Open: `live-queue` calls it itself (128.3).
  Status: DONE 2026-12-29 (#431)
- 129.4 (S) **Merge green pull requests of SPW, SpriteForge and VoidSmith without asking.** Salvor has had this since 2026-12-29; BridgeForge's are merged as needed. It needs the owner's word for each of the three.
  Owner 2026-12-29: "Yes your approved for permissions like merging/submitting PRs etc for all the repos." Green pull requests of every own project are merged without asking; Exotica's upstream is not one of them.
  Status: DONE 2026-12-29 (the owner's word, no pull request)
- 129.5 (S) **Repeat the setup of the last pass.** 104.64 only warns: on 2026-12-29 Void-Tec's run lacked Console Commands and had to be played again. `probe-group install` enables what the last pass had, says so, and
  `--without-last-pass-mods` leaves it out. A mod the rig no longer has is named and not guessed. Test: enabled, left out on request, missing from the rig.
  Built 2026-12-29 in `last_pass_mods.repeat`, for `install`, `live-queue` and `regress`; Prepatcher is not repeated, because it needs its own launcher. Tests: `test_last_pass_mods.py`.
  Status: DONE 2026-12-29 (#431)
- 129.6 (M) **Finish a run without a person.** After a run: judge it, record and archive a pass under the owner's standing word (never a comparison, gene, composition, experiment or `DIAG-` run), and bring back only what
  needs a decision. Test: a pass, a pass with an open finding, a crash, a `DIAG-` run.
  Found 2026-12-29: `probe-group live-queue --archive` already judges, records and archives a plan's groups. What is left is every other kind of run, which comes with 128.3.
  Built 2026-12-29: a queue run that finished and leaves a question ends with 40 (`report --strict` with only failed checks, `followup --run` with items for a person) and reads NEEDS_PERSON: its dependents play, it is
  never recorded, and `morning-report` lists it. A crash stays FAILED. A plan that would record a `DIAG-` run is refused whole. Tests: `test_run_queue.py` (all four cases), `test_battle_retry.py`.
  Status: NEEDS-LIVE (a revival's run through `live run-queue --record`)
- 129.7 (S) **Morning report.** One page: what ran overnight, what passed, what was archived, what needs the owner. Built on `suite-health` and the live ledger. Test: a night with a crash and an interrupted run.
  Built 2026-12-29: `bridgeforge morning-report` (`morning_report.py`), with how each run ended (a Fatal, a person at the computer, cut off), its recorded verdict, the run queues (`live run-queue` now remembers where
  it wrote), the archives, the projects' checks and what waits for the owner. An independent review found nine gaps, the worst a stuck run called finished; on the runs since 26 December the fixed
  page names every known stuck, crashed and interrupted one. Tests: `test_morning_report.py`.
  Status: DONE 2026-12-29 (#435)
- 129.8 (M) **Shorten the full suite.** `test_review_106_3_bytecode`, `test_behavior_observations` and `test_case_operations` take 1,321 of 6,884 s (`tests/module_timings.json`). Find what they repeat, most likely starting Java
  for the same input, and share it without weakening a test. Test: the same tests run, the mutation checks still catch what they caught.
  Measured 2026-12-29: no single repeat stands out (the slowest module is 4% of the time), and the parts ran 8 at a time on 36 cores. `test_guard --jobs [N]` runs CI's shards at once and records one result; the same
  tests took 17 minutes in 8 parts and 10.6 in 20. The weights are measured again. Tests: `test_test_guard.py`. Not done: sharing fixtures inside `test_gene_edit`, `test_behavior_observations` and `test_contract_check`.
  Status: DONE 2026-12-29 (#434)
- 129.9 (S) **Find out why `rig-doctor` takes over five minutes.** It ran into post-run's 300 s limit on 2026-12-29. Measure each check first; remember hashes of unchanged files only if hashing is the cause. Test: a
  changed file is still found.
  Found and fixed 2026-12-29: it hashed all 268 mods in the rig that have a working copy (75,000 files a side). It now compares the enabled ones and says how many it left out; `--all-mods` compares all. Tests:
  `test_rig_doctor.py`. `path_locks` took 42 s beside a full test suite; not measured on a quiet machine.
  Status: DONE 2026-12-29 (#433)
- 129.10 (M) **Use both PCs.** White_Legion plays live runs while Test1 runs suites, or the other way round, with results synced to Test1's `Done/`. Needs White_Legion's rig checked first. Test: the same run is never
  launched on both.
  Status: OPEN

**105. Code-health ratchets from the 2026-12-20 overall review (owner 2026-12-20: "yes add the five quick fixes to the roadmap").**
An overall review on 2026-12-20, by the advisor plus metrics and sampling, not a full audit. Security handling of untrusted mods
was good: bounded zip reads, safeio, javap/javac argument checks, `-proc:none`, and the three `shell=True` calls run only the
operator's own `--agent`/`--build` command. Tests and CI were well above the norm. Performance was unmeasured, and the design
suits batch work. Reliability was the weak spot: 453 exception handlers whose whole body is `pass`, `continue` or an empty return
(221 `continue`, 186 `return`, 46 `pass`; counted by AST over `bridgeforge/`), the pattern behind item 104. There is no type
checker or security lint in CI. 234 of 4391 functions exceed 50 lines (the longest 273), several files sit at 760-800 lines, and
1549 lines are over 150 characters. Placed 2026-12-22, owner: "Yes" to
starting now with 105.1-105.3, then 105.4, and 105.5 as files are touched.
- 105.1 (S) **A ratchet on silent exception handlers.** A test counts, per file, the handlers whose body is only `pass`, `continue`
  or an empty return (the AST count above), against a baseline that may only shrink, like `tests/safeio_baseline.json`. A new one
  must count what it skipped (`corpus_coverage.Reason`, a `skipped` list) or carry a comment giving the reason. Start from the
  files with most: `live/live_trust.py` 11, `scan/scan_campaign.py` 10, `scan/scan_jarchecks.py` 10.
  Built 2026-12-22: `tests/test_silent_handlers.py` counts, per module, `silent` handlers (499) and `broad` ones (16) that carry
  no reason in a comment, against `tests/silent_handlers_baseline.json`, which only shrinks. A bare `# noqa` is no reason.
  Not done: converting existing handlers, which goes with 105.5 as files are touched.
  Status: DONE 2026-12-22 (#363)
- 105.2 (S) **ruff's security and broad-except rules behind a baseline.** Turn on `S` (flake8-bandit) and `BLE` (blind except)
  in `pyproject.toml`. Today's hits go in a shrink-only baseline (per-file ignores, or a count test like 105.1), so new code is
  held to the rules without a mass edit. The three operator-command `shell=True` calls get a `# noqa: S602` with the reason.
  Built 2026-12-22: `S` and `BLE` are on. S603/S607 (every subprocess call), S101, S110 and S112 (105.1 covers them) are off
  with the reason in `pyproject.toml`; the other older hits are per-file ignores pinned by `tests/ruff_exceptions_baseline.json` (new code in those files is exempt from that code too).
  The three `shell=True` calls carry `# noqa: S602` with the reason.
  Status: DONE 2026-12-22 (#363)
- 105.3 (S) **The default agent command limits its tools.** `cmd_revive.DEFAULT_AGENT` and the translate/descriptions defaults are
  `claude -p --permission-mode acceptEdits` with no `--allowedTools`, although `escalation/escalation.py`'s docstring recommends
  `--allowedTools "Read,Edit,Write,Grep,Glob"`. The agent reads text taken from mods (a prompt-injection surface), so the
  defaults should name the tools and nothing else. Escalations already edit a scratch copy, and translations are verified
  per entry before they are used.
  Built 2026-12-22 in `bridgeforge/agent_command.py`, and not with `--allowedTools`. Tested with Claude Code 2.1.353 on a scratch
  folder holding its own `.claude/settings.json`: the old default ran that folder's hook command and gave the agent a shell, so a
  hostile mod could have run commands when an agent worked on it. `--allowedTools` only pre-approves tools, and it read the task
  sentence `escalation run` appends as a tool name, so the agent did not start. The new default is `--restricted --safe-mode
  --strict-mcp-config --tools Read,Edit,Write,Grep,Glob`: no hook ran, no shell, a read outside the folder was refused, and the
  edit was made. The review found a second hole on Windows: `translate-batch` and the description drafts start one agent per
  chunk in a folder the agent writes to, and cmd.exe looks there first, so a `claude.bat` written by one agent was run by the
  next start. The program is now started by its full path, with the search of the current folder off. A Claude Code too old to know these options stops with an error. A command given with `--agent` is the
  operator's own and is not changed. Tests: `tests/test_agent_command.py`.
  Status: DONE 2026-12-22 (#363)
- 105.4 (M) **A type checker on new and changed modules.** Run mypy or pyright in CI over the modules a PR changes, and over a
  growing list of modules that pass whole, so type errors are caught without first annotating 98k lines. Pin the version
  as ruff is pinned (`required-version`, the hooks and CI together).
  Built 2026-12-22, over the whole package instead of the changed modules, because mypy 2.5.0 reads all 465 files in 16 s:
  `tools/type-check.py` compares each file's error count with `tests/type_check_baseline.json`, which only shrinks. On the first
  run 222 files had 1087 errors and 243 had none; those, and every new file, must stay at none. CI has a "Type check" job and
  `checks.sh` runs it. About ten of the likeliest-looking errors were read and none was a real bug (loose annotations, or a
  case the code already rules out), so the old ones go down with 105.5. Limit: a file's count can hide one error fixed and
  another added. Tests: `tests/test_type_check.py`.
  Status: DONE 2026-12-22 (#364)
- 105.5 (M, ongoing) **Split the longest functions and the files at the ceiling when they are next touched.** For example
  `behavior_discovery.build_archaeology` (273 lines), `scan_ships._scan_variant_validity` (241), `scan_sources._scan_sources`
  (233), `vendor_plan.vendor_plan` (199) and `cmd_workspace.run_cli` (198); `live/live_run.py` (800 lines), `probe/probe_group.py`
  (787) and `probe/probe_config.py` (778). This is done alongside other work, never as a sweeping refactor. Optionally, a test
  could hold function length to a shrink-only baseline as 105.1 does.
  **Closed as an item 2026-12-25 (owner 2026-12-25: "yes to all").** It is a habit, kept by the 800-line ceiling test and by splitting what is touched.
  Status: CLOSED (a working habit, owner 2026-12-25)
- 105.6 (S) **A broken `claude` on PATH is passed over** (owner 2026-12-22: "Yes to all 3"). Test1's PATH holds an npm
  `claude.CMD` whose program is gone, so every agent command failed although the VS Code extension's copy works.
  `resolve_agent_command` now runs `--version` first; when that fails it uses the extension's binary and says so. With no
  extension binary, the broken one is still used, so its own error shows. The independent review found, and this fixes: the check
  waited for a hung child past its limit; a path holding `&` was split by cmd.exe; and `shutil.which` could pick a `claude` from
  the current folder, or from a relative PATH entry (before 105.6 too), so only PATH's absolute folders are searched. Tests: `tests/test_agent_command.py`
  `BrokenClaudeTests` and `FindProgramTests`. The type check is also listed in CLAUDE.md's "Checks before committing" (same approval).
  Status: DONE 2026-12-22 (#365)
**104. The basics: checks that say how much they looked at (owner 2026-12-18: "yes add 104").** Found 2026-12-18, each
quietly wrong for a while: done-audit skipped 188 of 354 archives as NO_MOD_ROOT (100.19); roadmap-lint's item pattern matched
none of ROADMAP-3's entries; `docs/ROADMAP_STATUS.md` was three weeks stale; a duplicate PR (#298 of #287) and three PRs
claiming the same RC8 row ids (100.18); a locked cache folder ended the bytecode scan (100.17); a bullet in new roadmap text
parsed as a second 95.2; WH Content could not be recorded from a group run (100.16). The pattern: a check that reports "nothing
found" without saying how much it read. Scheduled after 102, before 95.11 (owner: "Continue order of implementation").
- 104.1 **Coverage in every corpus command.** Each whole-corpus command (done-audit, target-impact, finding-stats, corpus-index,
  retarget, dependency-graph, gene bank walks) ends with how many items it read, skipped and why, and fails when skips pass a
  set share (done-audit would have failed at 193 of 354).
  Built 2026-12-19: `bridgeforge/corpus_coverage.py` (one `Reason` per skip, declared once as could-not-read or by rule; `tally`,
  `line`, `finish`, `--max-unread-share`, default 0.1, exit 3). done-audit, target-impact, target-bump (does not set the target
  and keeps its checkpoint past the share), retarget (line only; a failed retarget still exits 1), finding-stats, dependency-graph, corpus-index build, gene census and gene
  bank alleles end with `coverage: read N of M; skipped ...` and put it in their JSON. Flat Done/ folders a reader does not
  support are a by-rule skip until the owner rules on 100.20. Tests: `tests/test_corpus_coverage.py`.
  Status: DONE 2026-12-19 (#312)
- 104.2 **Lints tested against the real files.** A self-test runs each lint and parser over the repository's current files
  (ROADMAP-3, RC8_BEHAVIOUR, the baselines) and fails when a pattern matches nothing it should, as roadmap-lint's did.
  Status: DONE 2026-12-18 (#306, #307)
- 104.3 **The board's PR check without noise.** `roadmap-board --gh` reports stacked PRs and PRs on different lettered parts
  (98.23 (d) and (m)) as duplicates, and asks for top-level PRs (#288, #293) in a Status line no top-level item with
  sub-items can carry. Read stacks from `merge-plan` (102), keep lettered parts apart, and let a top-level item name its PRs.
  Status: DONE 2026-12-18 (#306, #307)
- 104.4 **Finish 100.16, 100.17 and 100.19.** Group-line attribution, the helper cache's fallback, done-audit's flat archives.
  Status: DONE 2026-12-18 (#302, #303, #305)
- 104.5 **target-impact counts a mod whose jars it cannot read as read.** `linkage.jar_classes` and
  `linkage._class_names_cached` catch OSError and BadZipFile and return an empty result, so a declared jar that is corrupt,
  truncated or locked gives no linkage problems: the mod comes out CLEAN and 104.1's coverage line counts it as read, and
  target-bump's share gate never sees it. The swallow predates 104.1; found by #312's review (2026-12-19). Report such a jar
  as a could-not-read skip (or a per-mod unread state) instead of an empty class set. Owner 2026-12-19: "yes your
  recommendations sound good".
  Built 2026-12-20: `linkage.jar_read_error(jar)` walks every class entry with the canonical `iter_class_files_in_jars` (bounded
  reads, not parsed) and names the error for a
  truncated, corrupt or locked jar, including one whose directory reads but one entry fails its CRC part-way through, which
  `jar_classes` returned as a partial set. `target_impact.mod_impact` asks it first: a mod with an unreadable declared jar
  gets the verdict UNREADABLE (the name `gene impact` already used; never CLEAN, so retarget, target-bump and the revalidate
  plan treat it as work first), `unreadable_jars` names each jar and error, linkage is not computed from a partial set, and
  the next step is `jar tf` and a replacement from the release. `touches` and `meaning_hits` get only the readable jars: a
  corrupt deflate stream, an unsupported compression method, an encrypted entry or a non-UTF-8 name had ended the whole run
  there (review 2026-12-20). `gene impact` carries `unreadable_jars` too. Coverage counts it under "a declared jar could not be read"
  (UNREAD) instead of read, so the share gate sees it, and `not_read` lists it. The checkpoint schema is 2, so a schema 1
  checkpoint's CLEAN record for such a mod is not resumed. `jar_classes` keeps its return type (51 callers). Tests:
  `tests/test_target_impact.py` `UnreadableJarTests` (a truncated jar, a bad CRC entry, the four jars that crashed the run, the
  CLI's exit 3, an old checkpoint); 14 mutants, 13 caught. The survivor passes all jars to `meaning_hits`, which reads jars only
  when the cores have API source zips beside them, as the fixtures do not. Not in scope: `_declared_jars` drops a declared jar that is not on disk without a word, the same
  class of gap; whether the game refuses such a mod is unproven, so it is left for a follow-up with evidence.
  Status: DONE 2026-12-20 (#340)
- 104.6 **A jar fixer that cannot run fails loudly.** On 2026-12-19 this machine's `%TEMP%\bridgeforge-helpers-exxec\bytecode`
  and `bytecode-rewrite` were access-denied (100.17), so `revive --apply --approve jar-call-signature-changed` applied no
  jar fix, and still exited 0 with no message on six workspaces. #311 had made BytecodeUnavailable a FIXER_REFUSED
  instead of a crash, but revive then made the refusal an agent packet ("escalation run"), printed no reason, and exited
  0; `fix` ended in a traceback. Reproduced on a scratch copy of DroneLib with the original jar (exit 0, an agent packet,
  no reason). Owner 2026-12-19: "Yes".
  Built 2026-12-19: a fixer whose tool cannot build or run is FIXER_REFUSED with `cause: TOOL_UNAVAILABLE`
  (`bridgeforge/revive_jars.py`). revive lists it under "Fixers that could not run" with the reason, makes its packet the
  owner's with "the fixer could not run (...); clear that, then revive --approve", adds `fixers_not_run` to REVIVE.json,
  prints each to stderr and exits 1. The approved src-to-jar, relink and interface-port rebuilds moved to the same module
  and refuse the same way. `fix` prints "the fixer X could not run: ..." and exits 2. A helper marker that cannot be read
  (`is_file()` raises PermissionError before Python 3.14) is the helper's unavailable error (`helper_cache.helper_built`,
  used by the bytecode, rewrite, delegate and AST helpers). Tests: `tests/test_fixer_unavailable.py` (locked helper folders
  through the real scan, fixer and helper build: revive exits 1 with the reason, `fix` exits 2; the marker case).
  Narrowed 2026-12-19 (owner: "Yes"; with 95.11 round 2): the exit 1 applies only with `--apply` and a fixer that would have
  run; a dry run or an unapproved fixer is reported and exits 0 (`test_a_dry_run_or_an_unapproved_fixer_reports_it_but_exits_0`).
  Status: DONE 2026-12-19 (#322)
- 104.7 **baseline-accept records its reason on the stamp.** `stamp_baseline` wrote a reason only on keys that had none,
  so a re-stamp of a baseline whose keys all had reasons stored only the new version and date: the owner's approval for the
  2026-12-19 re-stamps of DroneLib, Vayra-Merged, FSF and Exotica was not on disk, and the `carried` note a retarget had left
  on Vayra-Merged and FSF was dropped. Owner 2026-12-19: "Yes to all".
  Built 2026-12-19: the stamp records `reason` and `previous_version`; `stamp_history` lists every stamp, oldest first, the
  current one last, seeded from a pre-104.7 `stamp` and appending a stamp the history does not end with, so earlier entries
  and `carried` notes are kept. Per-key reasons are unchanged; a blank reason is still refused. `baseline-audit` rows add
  `stamp_reason` and `stamps`; the archive gate's stale check is unchanged. The four re-stamps were redone with this code and
  the dropped `carried` notes restored from the pre-re-stamp backups. The review found a malformed `stamp_history` (not a
  list) made the audit and the archive gate raise; it is now ignored and replaced at the next stamp. `carry-records` copies the
  old baseline's `stamp_history` with its `stamp`. Tests: `tests/test_baseline_audit.py` `StampHistoryTests`,
  `tests/test_carry_records.py` `test_a_carried_baseline_keeps_its_stamp_history` (11 mutants, all caught, `mutate_batch.py`).
  Status: DONE 2026-12-20 (#325)
- 104.8 **Fixers and a drafter that broke what they handled (RC10 revive sweep, 2026-12-19).** (1) `fullwidth-punctuation-in-text`
  made `，` into `, ` line by line, so in an unquoted CSV field the comma split the row: Omega-Trauma descriptions.csv row
  `KRM_planet2_description` went from 7 cells to 14 (its `.pre-bf-fix-...bak` has no wide row); the owner stopped CSV edits
  until the fixer handles quoting. (2) `rc8-signature-changed`'s `addNebulaFromPNG` guard tested the ninth argument's text
  (`"StarAge" not in`), so Tyrador's `TSC_Anomaly.java:98` (`StarAge TSC_constellation_Age`) got `, null`, which does not
  compile; RC10 still has the 9-argument `(..., int, int, StarAge)` form (javap of RC10 Misc, 2026-12-19). (3)
  `fleet-type-name-missing` wrote `default_fleet_type_names.json` with a trailing comma (The Mayorate, FSF), which
  `non-strict-json-trailing-comma` then flagged. (4) `revival-report-draft --apply --force` on Unofficial-New-Game-Plus (RC10
  core) listed gameVersion `0.98.5a-RC10` as "another version ... than the configured target (0.98a)". Owner 2026-12-19: "Yes
  to all".
  Built 2026-12-19: (1) a CSV is read with the game's rules (RC8-39 quote toggling carried over line breaks, `""` one quote);
  the lines the check flags are converted as before, an unquoted field that gains `,` or `"` is quoted RFC 4180 style, `＂`
  inside quotes becomes `""`; a field with a bare quote, the first field of a `#` row and a `＃` at a line start are refused
  (RC8-47), and the fixer names them when nothing else changed. On a scratch copy of Omega's original CSV: 207 records, widths
  identical before and after, 0 wide rows, 92 of 99 marks converted (the rest on lines with other CJK, as the check). (2) the
  rule fires only on a ninth argument that is positively a String: a literal, a `Terrain` id (all `String`, javap RC10) or a
  name the file declares only as `String`. Over In operation/ and Done/ the old code flagged 7 calls and the new 4: the
  dropped 3 are Tyrador's two copies and Magellan's decompiled `KhamnConstellation.java:672`, each a `StarAge`-declared
  variable; Ironclads' `Terrain.HYPERSPACE` calls stay. The docstring and note now say the added argument is the `StarAge`
  (RC10 `(..., String terrainType, StarAge age)`). (3) entries are comma-separated, with a comma after the last only when
  the object already has members (comments skipped). (4) the drafter's scan used `TargetProfile()` (0.98.x, read as 0.98a);
  it now scans for the build the given core reports (`core_game_version`), as revive does (92.13). Tests:
  `tests/test_fixers_92.py` `test_fullwidth_comma_in_an_unquoted_csv_field_quotes_the_field`,
  `test_csv_records_whose_reading_would_change_are_refused`; `tests/test_signature_rewrites.py`
  `test_a_staraged_typed_variable_is_rc8s_own_overload_and_is_left_alone`; `tests/test_fleet_type_names.py`
  `test_fixer_writes_strict_json_with_no_trailing_comma`, `test_fixer_keeps_the_comma_before_existing_members`;
  `tests/test_revival_report_draft.py` `test_the_scan_targets_the_build_the_given_core_reports` (19 mutants, all caught,
  `mutate_batch.py`). Not run: Test1's `done-audit --all-findings` comparison; the corpus survey above stands in for it.
  Status: DONE 2026-12-20 (#330)
- 104.9 **The shipped copy dropped a nested `reports/` folder (RC10 smoke, 2026-12-19).** `copy_drift.EXCLUDE_DIR_NAME_GLOBS`
  dropped `reports` and `src*` at every depth. IndEvo 5.1.d keeps ten icons in `graphics/icons/reports/` and its
  `settings.json` names `graphics/icons/reports/rep.png`: `probe-group install --stage-providers` copied 938 of 948 files,
  printed "copied (id, version and files verified)" because the check compares two copies made by the same filter, and the
  game stopped at start-up with a Fatal, "Image with filename [graphics/icons/reports/rep.png] not found"
  (RC10RV-G23-0985a-20261219). The filter defines the shipped copy, so archive and release were affected too. Owner
  2026-12-19: "Yes to all".
  Built 2026-12-19: `reports` is excluded only as a top-level folder of the mod root (`TOP_LEVEL_ONLY_DIR_GLOBS`;
  BridgeForge's own `reports/` still never ships), and `_collect` no longer judges each path a second time without its top
  folder, which read `graphics/reports/` as a top-level `reports/`. `src*` stays excluded at every depth: the queue survey of
  2026-12-19 found nested `src*` only as source or build folders (`jars/src`, `production/.../src`, `src/src`,
  `data/shipsystems/scripts/ai/src` with stray `.java`); limiting it to the top level and `jars/` would start shipping that
  stray `.java`. Instead the gap is made visible: `copy_drift.dropped_resources` walks the shipped top-level folders
  unfiltered and lists every file the copy leaves out other than source code and build files (`NON_RESOURCE_SUFFIXES`),
  backups and OS/VCS litter; `compare_copies` carries it as `dropped_resources` (not drift, status unchanged), and
  `stage_providers` records it per provider, which `probe-group install` prints as a WARN under the "verified" line. A mod
  with a nested `reports/` now ships more files, so its shipped hash (`live_trust.shipped_hash`) changes. Tests:
  `tests/test_copy_drift.py` `NestedExclusionTests` (IndEvo's layout, depth 1 and 2) and `DroppedResourcesTests`,
  `tests/test_probe_group.py` `test_a_staged_provider_keeps_a_nested_reports_folder_and_names_what_it_drops` (10 mutants,
  all caught, `mutate_batch.py`; spec in `.claude/skills/bridgeforge-pr/mutations/2026-12-19-104-9/`).
  Status: DONE 2026-12-20 (#336)
- 104.10 **Three gaps found while building 104.8.** (1) `fullwidth-punctuation-in-text` made `＂` a bare `"` in JSON too, which
  ends a JSON string early. (2) The `addNebulaFromPNG` rewrite passes `null` as the `StarAge`, and RC10's 10-argument form
  calls `system.setAge(age)`: was null safe? (3) A fixer that refused some files while it fixed others said nothing; only
  the finding stayed on the rescan (104.8's CSV refusals were named only when nothing else changed). Owner 2026-12-19: "Yes
  to all".
  Built 2026-12-19: (1) every suffix the check reads other than `.csv` is read as the game's JSON: per line (RC10 json.jar
  `JSONTokener.nextString` ends a string at `\n`, `\r` or NUL; lines are split there only, not at U+2028 as
  `str.splitlines` does), `"` and `'` strings tracked, opened only as a value's first character (`don't` is bareword text), a mark that becomes the string's
  quote or `\` is written escaped (`\"`, `\'`, `\\`, escapes nextString accepts), `#`/`//` outside a string start a comment
  converted as written. Refused: a mark outside a string that becomes one of `,:]}/\"'[{;=#()` (nextValue's terminator
  string, plus quotes and `(`), and one inside a string that becomes `#` or makes `//` (the game strips comments before
  org.json, whose nextClean skips only whitespace; whether that pass is string-aware is not proven). javap of RC10
  `org.json.JSONTokener`, 2026-12-19. (2) null kept, the evidence at `signature_rewrites._NEBULA_AGE`: RC10's
  `StarSystem(String)` sets `age` to null and `getAge()` returns the field, else the constellation's age, else null (javap
  -c of RC10 starfarer_obf.jar); no RC10 `data/scripts/world` script calls `setAge`, so Askonia, AlGebbar, Galatia and
  others keep null; the one API reader that fails on null (`PlanetConditionGenerator.createContext`'s `age.name()`, from
  `MiscellaneousThemeGenerator.setUpPKSystem`) is reached only for a system of a procgen constellation, whose `getAge()`
  falls back to the constellation's; the one obfuscated reader (a coreui class) tests `getAge() != null` before building
  a system-wide nebula. Null clears an age set before the call; `StarAge.AVERAGE` would invent one and need an import. (3)
  `FixPlan.notes`: `compute_fix` moves this run's `options["partial_refusals"]` into the plan (a reused options dict's
  earlier notes are not carried); `fix` prints `Refused: ...` (dry run and `--apply`) and adds `refused` to `--json`;
  revive keeps every round's notes, once each, as `fixer_refusals` in REVIVE.json and "Files fixers left alone" in
  REVIVE.md (104.6's list layout). They never fail the run and are not `fixers_not_run`. The full-width fixer reports its
  CSV and JSON refusals there; the encoding and variant fixers already wrote the key. Tests: `tests/test_fixer_refusal_notes.py`
  (JSON escapes and refusals, notes on the plan, `fix` and revive output, de-duplication), `tests/test_signature_rewrites.py`
  `test_a_rewritten_nebula_call_into_a_star_system_passes_a_null_age` (22 mutants, all caught, `mutate_batch.py`). The
  independent review found the quote-in-a-bareword and U+2028 cases (fixed above, with tests). Open: `/* */` block comments
  are not modelled (nextClean skips none; the game's comment pass was not found in starfarer_obf.jar); `fixer_refusals`
  keeps a round's note even if a later round's fixer cleared that file. `_json_line_fixed` joins the `json-comment-strip`
  list in `tests/duplication_baseline.json`: it rewrites text in place and needs character positions, which the lenient
  reader does not give (as `fixers/json_data.py::_ObjectScan.ws`). Not run: a corpus survey of JSON files the fixer
  would now refuse.
  Remainder settled 2026-12-21 by javap -c of RC10: the game's comment pass is `com.fs.starfarer.loading.LoadingUtils`'s
  (String, String) method that builds the JSONObject. Per character, `"` flips an in-string flag, ignoring escapes and not
  tracking `'`; `\n`/`\r` clear both flags; a `#` with the flag off drops the rest of the line. json.jar's nextClean skips only
  whitespace. So `#` is the only JSON comment in RC10: `/* */` and `//` are stripped by neither, and outside a string their `/`
  ends a value, so such a file does not load. Nothing is left to model. The evidence also showed a gap in 104.10's fixer: a
  `\"` it wrote, or a `"` it wrote inside a `'`-string, flips the game's flag, and the game then cuts at a later `#` that
  org.json reads as string text. `_json_line_fixed` now refuses a converted line unless `_game_comment_start` (the game's
  pass) cuts it where org.json's view puts its comment, and it refuses `//` outside a string. The "not proven" refusal of a
  `#` inside a string is replaced by that check: `{"desc":"costs ＃5"}` now converts. A mark that makes `//` inside a string
  stays refused until 104.18 settles the scanner's contrary claim. The independent review confirmed the javap (every mod
  file load reaches that one method) and added one condition: the author's line must be consistent too, so a line that did
  not load is never converted into one that does. Tests: `tests/test_fixer_refusal_notes.py` (single-quoted
  `#`, escaped quote before `#`, `//` outside and inside a string, `#` inside a `"` string converts, the pass model); 5
  mutants, all caught.
  Status: DONE 2026-12-21 (#354)
- 104.11 **`atlas build` stopped at one unreadable folder, and indexed RC8 as vanilla.** (a) On 2026-12-20
  `In operation/Wide-Horizons-1.5.1b/working` and `Wide-Horizons-Content-1.5.1b/working` denied even a listing on Test1:
  `discover_mods`' `iterdir` raised `PermissionError [WinError 5]` and the whole build ended with exit 2, nothing indexed.
  (b) With no roots, vanilla came from `In operation/_rig/starsector-core`, the old rig, whose core reports 0.98a-RC8
  (`core_game_version`, 2026-12-20), while the target is 0.98.5a-RC10; and every core was stored as version "RC8". Owner
  2026-12-20: "yes to all".
  Built 2026-12-20: (a) `discover_mods(..., unreadable=[])` collects a folder it cannot list and goes on (without the list
  it still raises, for `atlas_migrations`); `mod_hash` walks with `onerror`, so a mod with an unreadable subfolder raises
  before anything is stored instead of hashing, re-reading and replacing its facts with a partial set. Each such folder
  gets its own progress line (`UNREADABLE, not indexed (PermissionError: Access is denied); ...`), the summary counts
  `unreadable=N`, `--json` lists `unreadable_folders` (path, reason, and the atlas rows indexed from it before), and a WARN
  naming each folder goes to stderr even with `--quiet`. A failed copy is not added to the seen set, so a readable copy of
  the same mod later in the run is still indexed. Nothing is pruned, so a mod indexed before keeps its earlier facts until
  a build can read it again; the WARN and the JSON say which rows were kept. **Exit code 0** for unreadable mod folders:
  the atlas is an index, not a verdict; every readable mod was indexed, and an unreadable one keeps its earlier facts.
  done-audit's exit 3 (104.1) guards a check whose coverage is its answer; atlas build has no such answer, and a non-zero
  exit would make every scripted rebuild fail on one locked workspace. **Exit 1** when the roots were defaulted and the
  chosen vanilla core is not the one indexed (unreadable, say): overrides are then judged against whatever vanilla the
  atlas still holds, and the WARN names it. (b) `default_vanilla` takes the core `@target` names
  (`targets.load_target`/`target_core` on the same `bridgeforge-state` the token reads, or `<base>/bridgeforge-state`
  with `--base`); the old rig's core only when no `target.json` exists, with a note; the vanilla core is the first root,
  so no other full core under `Done/` or a working copy is taken for it; a target that is set but unreadable, gone or not a game core is exit 2, not a quiet fall back. The
  build prints which core was used, and the summary's `vanilla=<core> (<build>)` names the build read from the core's own
  `starfarer_obf.jar`, which is now vanilla's version in the atlas (`build-unread` when the jar names none). The atlas
  keeps one vanilla: storing it deletes the other vanilla versions (readers match facts on `mod = 'vanilla'` alone, so an
  RC8 row beside RC10 would mix both cores), and a second core in one run is a duplicate whatever build it reports.
  Explicit roots work as before (`atlas build ... @target` already resolved). Real run 2026-12-20 on Test1 (the two WH
  workspaces, AI Tweaks and `@target`): `[1/4]` and `[2/4]` UNREADABLE, AI Tweaks and "Starsector (vanilla)
  0.98.5a-RC10" indexed, `unreadable=2`, exit 0. Review fixes, the same day: a changed mod's hashed files are each opened
  before its facts are replaced (`check_readable`; a file that can be listed but not read was read as empty, so its facts
  were lost), and a file whose `stat` fails is an error, not left out of the hash; an unreadable `mod_info.json` is
  unreadable, not "no id"; a core under an `original/` folder is skipped (stored as vanilla it would replace the real
  one); kept rows are matched on normalised paths; the exit 1 above and the root order. Tests: `tests/test_atlas.py`
  `UnreadableFolderTests` (9) and `VanillaFromTargetTests` (8), unreadability simulated by patching `os.scandir` (listing)
  or the atlas module's `open` (reading) for one path; 20 mutants, all caught (`mutate_batch.py`; spec in
  `.claude/skills/bridgeforge-pr/mutations/2026-12-20-104-11/`). Not covered: on Linux, a child that cannot even be
  stat'd is dropped by `Path.is_dir` without a line (Python 3.14+ returns False on any OSError).
  Status: DONE 2026-12-20 (#337)
- 104.12 **The live harness could not see a main menu a UI theme recolours, and its retry quit the game.** Found
  2026-12-21 in RC10LV-G14-0985a-20261221 (95.11 batch, group 14: RemnantPad and S-TechPad among seven mods): LIVE_STUCK at
  leave-campaign, "the game window is gone". The log shows the probe's campaign END at 125 s, the harness's Escape, Exit and
  OK at 127-131 s, and the main menu back at 131-132 s (save descriptors read, main-menu music). `_main_menu_shown` read no
  band in six reads, so 96.9's retry sent Escape, Exit and OK onto the main menu (154-158 s), which quit the game (music
  cleanup at 158.3 s; no hs_err file). The screenshot `<log>.leave-campaign.png` shows the nine-button menu. Its buttons read
  (48-51, 48-51, 45-48): both mods set `buttonBgDark` [65,65,60,190] in `data/config/settings.json`, which over the menu's
  black backing is (48,48,45); vanilla RC10's [31,94,112,175] gives (21,64,77), the teal `screen_read.is_button_fill` was
  tuned on. The reader was blind for the whole run: its first New Game click was the measured fallback (0.7195), where group
  13's was read (0.6599). Neither mod had run live before. Of the 95.11 plan's mods only these two and Vacuum (in no group
  of this batch) set the colour.
  Built 2026-12-21: `screen_read.blended_fill` (a settings colour times its alpha) and `is_button_fill(..., fills)`, which
  keeps the teal test and also takes a pixel within `FILL_TOLERANCE` (6) of a given fill; `main_menu_buttons(bitmap, fills)`.
  `main_menu.themed_button_fills(rig)` reads each enabled mod's `buttonBgDark` (a `#` line skipped) and `real_hands` passes
  them as `Hands.button_fills`, kept by `recording`. Every enabled override counts, not only the one load order keeps: both
  mods carry the same value, so the run cannot show which wins. The tolerance is not 12: the buttons' anti-aliased edges
  read (37,36,36), joined neighbouring buttons into one tall band, and `_full_rows` then dropped the rest as cut; on the
  screenshot scaled back to the 1920x1440 the reader captures, tolerances 4-8 read nine buttons with Missions at y 0.439
  (the screenshot's 421/960), 12 read one. Tests: `ThemedFillTests` in `tests/test_screen_read.py` (4: the blend, a grey
  menu read only with its fill, an edge row that must not join buttons, another grey not taken) and `ThemedFillsTests` in
  `tests/test_main_menu.py` (7: enabled and disabled themes, the key where Starsector accepts it, a near-black theme,
  malformed lists and ids, `real_hands`, no mod list, the menu check and the recording hands). An independent review found
  that both mods' `mod_info.json` end an object with a comma, so the first build's strict `json.loads` skipped them and
  would have read nothing on G14's own rig; the id is now read by `mod_files.read_mod_info` (lenient), and on a scratch rig
  made from the two mods' own files the fills read (48,48,45). It also found that a malformed mod list or id could raise
  out of `real_hands` once the game was running: `themed_button_fills` now never raises (the teal test still stands).
  The key is matched first in an object, after another key, unquoted and with float values; a `#` line is dropped first;
  a fill darker than `MIN_FILL_SUM` (30) is ignored, as it would match the menu's black backing. 13 mutants, all caught.
  Not done: `confirm_button` (the generic New Game fallback) still reads teal only; a menu whose
  reading finds no band at all still takes the 96.9 retry. Group 14 passed on Test1 with it (RC10LV-G14-0985a-20261222), and RemnantPad and
  S-TechPad are archived.
  Status: DONE 2026-12-22 (#349; the two "Not done" limits above stand)
- 104.13 **`probe-group record` did not know the start-up noise the owner ruled harmless.** Found 2026-12-21 on
  RC10LV-G17-0985a-20261221: a LIVE_DONE run, FATAL 0, failed its report on MOD-ERROR=2. Both lines were Adjusted Sector's
  `AS_SupplyAssemblySubmarket` and `AS_FuelSiphonSubmarket`: `Error while initializing plugin [...]: Cannot invoke
  "com.fs.starfarer.api.FactoryAPI.createCargo(boolean)" because the return value of "com.fs.starfarer.api.Global.getFactory()"
  is null`. Vanilla's own `LocalResourcesSubmarketPlugin` logs the same line in the same run, and in every RC10 run. The
  owner ruled this kind, RevenantLib's `dl_FiverDroneSystem` init and Arma Armatura's `armaa_counterShieldScript` init harmless
  on 2026-12-20 ("yes to all", 95.11 "Smoke noise rulings"). Only the session's smoke driver knew them: `log_triage`, which
  `report` and `record` use, counted each line as a MOD-ERROR. The three are now `KNOWN_NOISE` rules, each matched on its
  plugin name and the start of its message. The factory-null rule needs the plugin-init prefix and the factory-null text, for
  any plugin (the ruling is about the kind); the other two name their plugin and message. Any other plugin-init error, or the
  factory-null text outside plugin init, is still a MOD-ERROR. The review found that a noise rule matched before the Fatal
  patterns, over the head line and the unprefixed lines after it, so a Fatal printed right after a ruled line was hidden:
  `_classify_event` now checks the Fatal patterns first. Over the rig's 181 logs the Fatal counts are the same before and
  after. With it, G17's report reads MOD-ERROR=0 and PASS for all seven members. Tests: `tests/test_log_triage.py`
  `OwnerRuledStartupNoiseTests` (5). 7 mutants, all caught.
  Status: DONE 2026-12-21 (#350)
- 104.14 **`record --accept` asked a reason for a `module-info` class-sweep line.** Found 2026-12-21 on
  RC10LV-G25-0985a-20261221: Fast Engine Rendering 1.1.2+bf.2 read PASS in the report but was left out of the record over
  34 class-sweep keys. One was `module-info` ("not a class because access_flag ACC_MODULE is set"), a Java module descriptor
  the sweep lists like a class. `sweep_artefact_keys` now names that key, plus `class-sweep|all-classes` when every class it
  counts is one, and `record_group` passes them to `assess_group` and `accept_run`, which ask no reason for them; a subject
  with a second FAIL line of another kind stays a finding. The first version also set aside the sandbox refusals ("File
  access and reflection are not allowed to scripts") that `group_report` sets aside. The review found that wrong: the sweep
  loads through `Global.getSettings().getScriptClassLoader()` (`CampaignProbeScript.checkClassSweep`), the game's own
  loader, so that line is the failure a player meets when the class loads (RC8-40; `scan_jarchecks`' sandbox check). Those
  still need an acceptance, and the comment on `_SWEEP_ARTEFACT` now says so (the report's own leniency is 104.15). A class of
  a library the run did not enable is not set aside either: the owner's 2026-11-27 rule needs it to load in a run with that
  library (the WHC1 test of 100.21). FER therefore stays left out for its 31 `org.joml` classes, `fer_StressTest` (Console
  Commands) and the summary. Tests: `tests/test_group_accept.py` `SweepArtefactTests` (5, including the review's case of an
  ordinary class refused by the sandbox). 10 mutants, all caught (one widens the pattern back to the sandbox line).
  Status: DONE 2026-12-21 (#351)
- 104.15 **The group report reads PASS over a sandbox refusal in the class sweep.** `group_report` sets aside every class-sweep
  line saying "not allowed to scripts" as a probe-loader artefact (REG-20261012 group 4), so a member whose own code touches
  `java.lang.reflect` or file I/O reads PASS, and a plain `record` (without `--accept`) marks it LIVE_VALIDATED; RC8-40 shows
  that line is the real in-game failure (104.14). Measured 2026-12-21 over the 181 logs of `_rig-0985a`: one run has such
  lines, RC10LV-G25-0985a-20261221, all 31 of them FER's bundled `org.joml` classes. No FER class outside `org.joml`
  references `org/joml` (only `module-info.class` does), so FER's code never loads them. Proposed: make the line a member
  FAIL unless `probe_accepted.json` accepts it, with the owner's ruling on FER's `org.joml` as the first acceptance. It
  reverses the 2026-10-12 decision, so it waited for the owner. **Owner 2026-12-21** ("For 3 I'll follow your
  recommendation", on the recommendation to accept FER's `org.joml` lines and make a sandbox refusal fail the report):
  `_SWEEP_ARTEFACT` now matches only `module-info`, so a sandbox refusal is the member's FAIL unless its
  `probe_accepted.json` accepts the line. FER's 31 `org.joml` lines are accepted in its workspace, with that evidence. Tests:
  `tests/test_probe_group.py` (`module-info` set aside; a sandbox refusal fails the member, and its acceptance clears it).
  Status: DONE 2026-12-21 (#353)
- 104.16 **The archive's junk gate offered "record why they stay" and had no way to.** Found 2026-12-21 on
  RC10LV-G26-0985a-20261221: Arkgneisis passed and was recorded, but `archive` refused it over three "- Copy" files in
  `working/`, all shipped by the author (both zips in `original/` carry them, as does the earlier archive). One is real
  content: `data/hulls/loa_arsstation_core - Copy.ship` defines hull `loa_arsstation_core2`, which `ship_data.csv`, a variant,
  `descriptions.csv` and a light table use, so deleting it would break that ship. `al_rod - Copy.wpn` repeats `al_rod.wpn`
  (same id) and `al_solidtrail - Copy.png` is named by nothing. The gate now leaves out a junk-named file that has a
  non-empty reason written by `audit-explain WORKSPACE FILE --reason` in `reports/SHIPPED_CHANGES.json`, and its message
  names that command. `archive-preflight` (staging a release zip) still flags such a member; that is a separate check for
  publishing. Tests: `tests/test_content_parity.py` (a recorded file stays, an unrecorded one or a blank reason still refuses).
  4 mutants, all caught.
  Status: DONE 2026-12-21 (#352)
- 104.17 **A bounty whose required mods the run did not enable is conditional (owner standing rule 2026-12-21).** RC10LV-
  G24-0985a-20261221: Locked and Loaded failed on `bounty|lockedAndLoaded/avan_devilish_astronauts` (`required_mods_id`
  `diableavionics`) and `nuke_directors_cut_vic` (`vic`), neither in the run, so MagicLib correctly loaded neither; YunruCore's
  eight were the same (2026-11-19, ruled for that mod only). Owner 2026-12-21 ("Yes to 1 and 2", 2 being: accept the two and
  make it a standing rule). The probe config now carries `bounty_required_mods` (`probe_expectations.bounty_required_mods`,
  merged per group), `group_report` sets aside a bounty FAIL whose required mods were not all enabled as
  `conditional_bounties`, and `record_group` passes those keys to `set_aside` (104.14), so `record --accept` asks no reason.
  A bounty that names no required mod, or whose mods were all enabled, still fails. A config built before this has no such
  map, so its bounties still need an acceptance (Locked and Loaded's two are accepted in its workspace). Tests:
  `tests/test_probe_group.py` (conditional; gated but enabled, and ungated, still fail), `tests/test_group_accept.py`
  `ConditionalBountyRecordTests`. 7 mutants over 104.15 and 104.17, all caught. The independent review narrowed it: only
  the probe's "MagicLib has no bounty data for this id (not loaded)" line is conditional (`MagicBountyCheck.java`); a spawn,
  faction or flagship FAIL of a gated bounty stays a failure, and keeps a not-loaded line of the same bounty a failure too
  (`test_only_the_not_loaded_line_of_a_gated_bounty_is_conditional`; both mutants caught).
  Status: DONE 2026-12-21 (#353)
- 104.18 **The scanner's JSON comment model disagrees with RC10's loader.** Found 2026-12-21 while settling 104.10: javap of
  RC10 `LoadingUtils` and json.jar shows `#` is the only JSON comment, cut by a `"` count that ignores escapes and `'` strings
  (104.10). `scan_json._strip_line_comments` strips `#` and `//`, tracks `'` strings and honours escapes, and the
  `json-slash-comment` finding (SAFE, info) tells the user "Starsector's lenient (org.json-based) loader accepts them". If
  javap is right, a loaded JSON file with `//` outside a string fails to load, and a `'costs #500'` value is cut by the game,
  yet the scan calls both fine. To do: (1) under the live-run lock, sweep Done/'s shipped loaded JSON (`.ship`, `.wpn`,
  `.proj`, `.variant`, `.system`, `.skin`, `data/config/*.json`) for `//` outside a string; a hit in a LIVE_VALIDATED archive
  means another load path, which must be found before anything changes; (2) if none contradicts, make `json-slash-comment`
  a load failure (with the evidence) and model the game's pass in the scanner; (3) then lift 104.10's remaining refusal of
  `//` inside a string.
  Built 2026-12-22: (1) no `//` outside a string in 40,103 shipped JSON files of `Done/`. (2) RC10's own `LoadingUtils`, run
  over 42 small texts, confirms the javap reading (RC8-74). `scan/scan_json_load.py` models that pass and org.json's strings,
  unquoted values and brackets, and stops where the root closes: `json-slash-comment` (`//` and `/*`) is now REVIEW, high in
  mod_info.json and `data/`, low elsewhere, and new `json-hash-in-string` names a `#` the game cuts or keeps wrongly. Both
  also cover `.faction`, `.ship`, `.skin`, `.variant`, `.wpn`, `.proj` and `.system` (not `.skill`: its loader was not
  checked), and are reported when `_parse_json` cannot read the file. `_parse_json` still reads a file as the author meant,
  so other checks do not go blind. (3) the full-width fixer converts `//` inside a string. No fixer for `//`: nothing shipped
  has it. Review found `=>`, brackets and apostrophes in unquoted values flagged falsely, and `/*` and unparsable files
  missed; RC10's loader settled each case and all are tests. The final model finds nothing in RC10's own files and, over the
  350 archives (41,080 files), only two IDE schemas under `.idea/`. Tests: `tests/test_scan_json_load.py`.
  Status: DONE 2026-12-22 (#358)
- 104.19 **`record --accept` asked a reason for a summary line whose every line was accepted.** Found 2026-12-22 on
  RC10LV-G45-0985a-20261221 (Vayra's Ship Pack): the report read PASS, with eight accepted `content-ids|mission-variant:` lines
  and one accepted content-parity id, yet `record` left the mod out for `mission-fleets|all-missions`. That line only counts the
  mission-variant and mission-wing lines above it, and `group_report` skips every summary line (`probe_record.SUMMARY_ITEMS`);
  `group_accept.assess_group` had no matching rule, so a summary was covered only by its own acceptance entry. Now
  `_covered_summaries` covers a summary key when every per-item FAIL line it counts in the log is accepted or set aside, and
  never when the log names none of them. Tests: `tests/test_group_accept.py` `SummaryCoverTests` (mission summary covered and
  the member recorded; one line not accepted; a summary with no line to count; a class summary over an accepted class and a
  set-aside `module-info`). Review, the same day: `split_uncovered` rebuilt the cover without this rule, so one member's
  unrelated uncovered line stopped the whole group again; it now applies the rule to the recorded members' acceptances only
  (two more tests). Left as it was: an id two members both list is covered by either member's acceptance, because
  `assess_group` pools them; the uncovered summary used to stop such a group by accident.
  Status: DONE 2026-12-22 (#355)
- 104.20 **A faction's `commanderSkills` may name a skill the game does not register (owner approved 2026-12-22: "yes to
  all").** RC10LV-G34-0985a-20261221 (Hiigaran Descendants) died at New Game with a NullPointerException in
  `SkillSpec.isAptitudeEffect` through `FleetFactoryV3.addCommanderSkills`: `hiigaran_descendants.faction` lists
  `fighter_doctrine`, which `skill_data.csv` carries only as a `#` row (RC10 line 115; also commented out in RC7, RC8 and RC9),
  so it is never registered (RC8-47, RC8-18). It is chance-dependent: the mod was LIVE_VALIDATED on 2026-10-05 because no
  trade fleet spawned that day. To do: (1) a scan check, `faction-commander-skill-unregistered`, over the `commanderSkills` of
  every `.faction` file against the skill ids registered by the core, the mod and its declared dependencies; (2) a fixer that
  drops only the unregistered entry, gated on approval; (3) a sweep of `Done/` under the live-run lock. Hiigaran itself is
  fixed by hand at 2.1+bf.2.
  Built 2026-12-22: `scan/scan_commander_skills.py` and `fixers/commander_skills.py`. RC10's
  `CoreLifecyclePluginImpl.verifyFactionData` (javap) walks the whole `commanderSkills` and `officerSkills` of every faction at
  each load: an unregistered id is a Fatal there, except `fighter_doctrine` in `commanderSkills`, which it takes out quietly.
  A New Game builds fleets before that check, and `FleetFactoryV3.addCommanderSkills` gives a commander the first one or two
  skills (levels 4 and 6; `player_only` ones dropped; in file order unless shuffled, absent shuffle = 0). So the finding is
  REVIEW and high, or low when `fighter_doctrine` is out of a commander's reach. Only `factionDoctrine` is read: a list in an
  old `doctrine` block is inert (javap of `SpecStore`; The Nomads). An id the core does not know at all counts only when every
  declared dependency was looked at. The fixer drops only the entries, re-parses the file and refuses any other difference;
  it works from the scan's own findings, so a skill a dependency registers stays. On the authors' files it gives the hand-made
  fixes of Hiigaran, New Galactic Order, Neutrino (tomatopaste) and Sylphon RnD byte for byte. An independent review found the
  load-time check, the ignored dependencies and the absent-shuffle default; the first version rated some certain crashes low.
  The sweep of `Done/`: 350 mods; only those four can crash, 14 other archives list `fighter_doctrine` out of reach, and none lists another unregistered id. Tests: `tests/test_commander_skills.py` (13).
  Status: DONE 2026-12-22 (#356)
- 104.21 **A drone system's `droneVariant` may name something that is no variant (owner approved 2026-12-22: "yes and yes").**
  RC10LV-G34-0985a-20261222 (Hiigaran Descendants) stopped in combat with "Ship hull variant [hii_tarii_wing] not found!":
  `hii_drone_interceptor_wing.system` names the wing id where the game needs the variant `hii_tarii_interceptor`; the system is
  the Hiigaran Space Station's, so only a battle with that station shows it. Nothing in the scanner reads `droneVariant`. To
  do: (1) a check over the `droneVariant` of every `.system` file a ship system row uses, against the variant ids of the core,
  the mod and its dependencies, naming the wing's own variant when the value is a wing id; (2) a gated fixer for exactly that
  wing-id case; (3) a sweep of `Done/`. Hiigaran itself is fixed by hand at 2.1+bf.3.
  Built 2026-12-22: finding `drone-system-variant-missing` (`scan/scan_drone_variants.py`), high when a hull or skin of the
  game, the mod or its dependencies carries the system (also as a phase ship's `defense id`) and low when none does, and a fixer (`fixers/drone_variants.py`) for the wing-id case only, since nothing
  says which ship another wrong name meant. On the author's Hiigaran file it gives the hand-made fix byte for byte. The sweep of
  `Done/` (350 mods; no hit in RC10's own files): Hiigaran is the only one that can crash. Ironclads (`drone_mining`,
  `drone_UIN_mining`), Shadowyards (`ms_fdsingle`) and Caymon's Ship Pack (`csp_ravelin_drone_guards`) name variants that do not
  exist, on systems no ship of theirs carries. Tests: `tests/test_drone_variants.py`.
  Status: DONE 2026-12-22 (#357)
- 104.22 **`record` refused every run of a mod that replaces the mission list.** Found 2026-12-22 on RC10LV-G38K-0985a-20261222
  (Ironclads, PASS): "the run is not bound to its staged inputs", with an empty problem list. `probe-group install` adds the
  probe mission's row to such a mod's rig copy, else nobody can reach the probe's battle; the run evidence (75 R1) then saw a
  staged copy that differs from the working copy. Now `probe/probe_mission_row.py` holds that edit for both sides:
  `evaluate_run` accepts a staged copy only when the mod replaces the list, the probe is enabled, and the hash the manifest
  recorded at launch is the one the working copy has once that row is added; so any other changed, extra or missing file is
  still refused. The run record and `live_runs.jsonl` keep it as `staged_additions`. The refusal now lists each member's own
  problems. Review moved the decision from the rig's files now to the launch hash. Not covered, both still refuse:
  `case_qualification` and `genome/boot.py` compare raw hashes, and a scenario's settings edit. Tests:
  `tests/test_probe_mission_row.py`, `tests/test_group_accept.py`.
  Status: DONE 2026-12-22 (#359)
- 104.23 **0.98.5a asks more of a mod's player faction and bounty settings (owner approved 2026-12-22: "Yes and yes").** Ironclads
  stopped New Game twice on RC10 (RC10LV-G38I and G38J-0985a-20261222): its replaced `player.faction` had no
  `portraits.player_male`/`player_female` (RC8-75), and its `maxPersonBounties` 6 fell below vanilla's raised minimum 9
  (RC8-77). Reading on showed a third: two missing respawn fleets (RC8-76). To do: (1) checks for these and for portraits a
  merging mod adds only to the standard lists, which New Game no longer offers; (2) gated fixers; (3) the owner's other yes: fix
  the archived portrait packs, bumped and run live.
  Built 2026-12-22: `scan/scan_player_faction.py` and `fixers/player_faction.py`. Three findings are high and a crash:
  `player-new-game-portraits-missing` (a mod that replaces `player.faction`), `player-respawn-fleet-missing` (that, or an
  `ext_respawnFleetId` that names no fleet) and `event-minimum-above-maximum` (the five whole-number pairs `BaseEventManager`'s
  subclasses read; no fixer, the value is a choice). `player-portraits-not-at-new-game` is low (nothing crashes) and
  tier input: the owner chooses the mods.
  The fixers copy the mod's own standard lists or `shuttle`, and refuse an edit that would change anything else, repeat a key
  or move where the game cuts a comment. RC8's New Game panel read `getAllPortraits`, so the packs' portraits were offered
  there. Review ran the portrait fixer on copies of the queue's 55 files with the gap: RC10's own loader read each the same,
  plus the new lists. Tests: `tests/test_player_faction_gaps.py`.
  Packs, 2026-12-22: the fixer ran on the ten revived mods that are only portraits (Animal, Battletech, Degenerate, Furry,
  Interesting, Marine, Meme, Portrait Faction Expanded: Hegemony, Power Fantasy, Punishing Gray Raven), each at +bf.2. All
  passed RC10LV-G70P-0985a-20261222 and are archived. The run shows they load; nobody has looked at the New Game picker yet.
  Status: DONE 2026-12-22 (#360)

- 104.24 **Save tools read a compressed save as an empty one.** Found 2026-12-23 while proving 94.G5's rename in the game: a new
  rig save held none of Navarchy of Tania's classes by our reading, and nine once decompressed.
  - *Cause:* StarsectorPrepatcher 0.23.0 writes `campaign.xml` as Zstandard by default (`patch.zstdSaveCompression`, its README);
    every rig save since 2026-12-20 is one (89 of 132 set aside). The game's own `compressSaveGameData` writes
    `campaign.zip` instead (javap of RC10 `CampaignGameManager`; one rig save), which no tool looked for. Nearly every save tool opened the file as text and dropped what it could not decode, silently:
    `save-compat` said UNKNOWN, and `save-doctor` would call a sound save TRUNCATED.
  - *Fix:* `save_reader.open_campaign` reads all three forms as one stream, and every save tool uses it. A form it does not know
    is an error, and so is damaged data; an empty, zero-filled or cut-short file is TRUNCATED. With both files there, the
    descriptor's `<compressed>` decides, as in the game. Sizes are compared uncompressed.
    `save-doctor --break-cycle` writes its repaired copy as plain XML.
  - *Independent review:* two HIGH (the game's zip is `campaign.zip`, and a stale other form was read) and four MEDIUM; fixed.
  - *Not changed:* a plain save cut short still reads as far as it goes outside `save-doctor`, which says TRUNCATED.
  - *Tests:* `tests/test_save_compressed.py`, 9 cases: the three forms give the same answer through each save tool.
  - *Earlier results:* `save-*` output from saves made with Prepatcher 0.23.0 before this fix says nothing about the save. Live
    runs are not affected: the probe reads the running game, not the file.
  Status: DONE 2026-12-23 (#373)
- 104.25 **`save-removal-plan` missed every class whose name holds an underscore.** Found 2026-12-23 by 94.G6: with Eridani
  Combine's star-system gene gone, `save-doctor` named `ECE_PlanetaryCommandCenter` as unresolved and the plan had 0 objects, so
  Salvor refused the save. XStream writes `_` as `__` and `$` as `_-` in element names, and the plan compared them as written
  (`save-compat` has decoded them since EPTA213-20261013). A nested class was missed the same way. Test:
  `tests/test_save_doctor.py` `test_a_class_name_the_save_encodes_is_found`.
  Status: DONE 2026-12-23 (#377)
- 104.26 **`archive` called an author's Windows shortcuts lost content.** FSF ExtendPack's `aEP_test - Shortcut.lnk` and one more under
  `data/variants` had been moved to scratch/ by the `shippable-work-file` fixer, with the move on record, and content parity still refused the
  archive (2026-12-25; it went through with `--allow-unexplained`).
  **Done 2026-12-25.** Content parity and the dropped-feature sweep share one list (`file_drops.NEVER_LOADED_GLOBS`): shortcuts, artwork
  sources, office and IDE files are litter. The fixer's .tmp, .diff and .patch are not on it: a mod could read one by name (review). A recorded
  reason alone still does not excuse a missing data file: Edmunds Church's removed XP script was a feature, and asking twice is right there.
  Tests: `tests/test_content_parity.py` `test_each_class`,
  `tests/test_archive_gate.py` `test_moved_work_files_stop_neither_gate`.
  Status: DONE 2026-12-25 (#399)
- 104.27 **No live run ever checked that a mod's hull mods loaded.** `live_content_parity.CSV_KINDS` read `data/hulls/hull_mods.csv`; the game's
  file is `data/hullmods/hull_mods.csv`, and the check's own test wrote the wrong path too. None of 127 RC10 probe configs on the rig lists a
  hull mod. Found by the review of 93.10 (2026-12-25).
  **Fixed 2026-12-25.** The probe already compares the kind (`ContentParityProbe`), so the next runs check it, and may report hull mod rows
  that archived mods never had loaded. Test: `tests/test_live_content_parity.py`.
  **Live 2026-12-25, RC10HM-20261225:** eight archived mods with many hull mods, all PASS, and all 364 hull mods loaded (All the Domain Drones 1,
  Arkgneisis 25, Bultach 39, Epta 82, SEEKER 0.6 22, Sunrider 36, United Aurora Federation 0.8.4c1 90, YunruCore 69). The review read 170
  workspaces' tables and expects no new failure for an archived mod.
  Status: DONE 2026-12-25 (#400)
- 104.28 **The withdrawn wing and slot rules were still in 36 unarchived working copies.** 99.2 restored the archives; Neutrino's and Edmunds
  Church's working copies, found by hand on 2026-12-25, showed the rest. No archived mod still has one (Navarchy of Tania's six differ from an
  intermediate backup, not from the author's files).
  **Done 2026-12-25 (owner: "yes to all").** 107 loadouts in 36 mods have the author's 125 wings and 68 weapons back, only where wings and
  weapons were all that differed and no other fixer had changed the file. Each restored weapon's slot exists on its hull, skins included. The
  trimmed copies are in each workspace's `scratch/loadout-restore-2026-12-25/`, the list in `reports/LOADOUTS_RESTORED.json`. *Left by hand:*
  five Xenoargh Rebal loadouts whose built-in hull mods changed as well.
  Status: DONE 2026-12-25
- 104.29 **`bundled-source-stale` called a freshly built jar stale against its own source.** `javac` writes a synthetic bridge in a public class
  for each public method it inherits from a package-private one, and the check read those as "methods only in jar". Found on our own Exotica
  add-on (2026-12-25), whose jar had been built from that source a minute before.
  **Fixed 2026-12-25.** The class parser records the methods the compiler marked synthetic and the check skips them; a real method only the jar
  has is still reported. Tests: `tests/test_signature_rewrites.py` `BundledSourceStaleTests`.
  Status: DONE 2026-12-26 (#403)
- 104.30 **A special item with no `order` stops the game, and no check said so.** Our own Exotica add-on had that column blank and died with a
  Fatal dialog before the main menu (DIAG-SSX1-20261225; RC8-84). **Built 2026-12-26:** `special-item-number-missing` reports a row whose
  `order` or `stack size` is not a number, or whose `base price` is text. The independent review found that Python's csv module and the game
  split a quoted or space-padded row differently, which gave false alarms and missed real ones, so `game_csv.loader_rows` now ports the game's
  parser. Tests: `tests/test_special_item_numbers.py`.
  Status: DONE 2026-12-26 (#403)
- 104.31 **A mission list that repeats the game's own missions was called broken.** Hegemony Expeditionary Auxiliary lists 14 of them beside its own;
  `mission-required-file-missing` said each would be a Fatal. **Fixed 2026-12-26:** with the core given, a mission whose folder the core has is
  fine. Test: `tests/test_mission_files.py`.
  Status: DONE 2026-12-28 (#405)
- 104.32 **Nothing checked the pictures in `planets.json`.** Firestorm Federation names four textures the game has since renamed and stopped before
  the main menu (RC10UNC-20261226-G1). **Built 2026-12-26:** `asset-reference-missing` reads every picture a `planets.json` entry names. Test:
  `tests/test_rc8_variant_and_asset_checks.py`.
  Status: DONE 2026-12-28 (#405)
- 104.33 **`jar-source-not-rebuilt` called jars unbuilt that already held the edit.** Jars patched in 2026-10 predate the record `src-to-jar` keeps
  (92.25), so their sources were reported for good. **Built 2026-12-26:** `src-to-jar --confirm-built` compiles each such source by itself against
  the target and, when it gives exactly the classes in the working jar, `--apply` records it; the jar is never written. On the first four mods
  13 of 15 sources matched, one is comments only, and the last showed why the proof is needed: Gensoukyou Daze's jar holds five place names in
  English that its source still had in Chinese, which a rebuild would have undone. An edit that was taken back (ICE) is no longer called unbuilt
  either, unless it had been built. Since the review of PR #405 (2026-12-28) every class of the source is compared, a second top-level one too, and
  a comments-only source is refused while the jar holds its class; the 121 recorded sources were checked again and stand. Tests:
  `tests/test_src_to_jar.py`.
  Status: DONE 2026-12-28 (#405)
- 104.34 **A star type the code only compares with was called undefined.** AI War asks `getTypeId().equals("star_dark")` and makes no such star, yet
  got a critical finding. **Fixed 2026-12-26:** `star-type-undefined` skips a name that is only an operand of `equals`. Test:
  `tests/test_false_positives_92.py`.
  Status: DONE 2026-12-28 (#405)
- 104.35 **`hullmod-instance-state` reported scripts the game never runs.** Kingdom of Terra's jar was fixed in an earlier pass, but the author's
  loose `data/hullmods` copies stayed as they were and 13 of them were reported for good; a rebuild from them would have undone the fix.
  **Fixed 2026-12-26, corrected 2026-12-28 (review of PR #405):** a field is dropped when the jar's class lacks it, or holds a plain value the
  jar never writes after construction. An array or object is still reported: nine of Kingdom of Terra's jar classes share theirs (harmless there,
  they are refilled each frame, and accepted by the owner on 2026-12-26). Tests: `tests/test_hullmod_state_jar.py`.
  Status: DONE 2026-12-28 (#405)
- 104.36 **The New Game fallback went round a mod's own menu.** Unofficial New Game Plus opens a menu whose first option returns to it, and the
  fallback clicked that option until its 12 pages ran out (RC10UNB-20261226-G2). **Built 2026-12-26:** a page answered before gets its next
  option. The run's saved pictures are recognised as the same page. Tests: `tests/test_new_game_generic.py`.
  Status: DONE 2026-12-28 (#405)
- 104.37 **A commented-out lookup was reported as a live one.** Kingdom of Terra stopped at `hard-coded-campaign-system-reference` for a
  `getStarSystem("Garghool")` that is only in a comment. **Built 2026-12-26:** the system and entity lookup checks read the source with
  its comments blanked. Tests: `tests/test_campaign_lookup_guard_fixer.py`.
  Status: DONE 2026-12-28 (#405)
- 104.38 **A faction without a logo passed every check and stopped the game.** Antediluvians and Cobalt Arms crashed RC10 before the main
  menu (RC10M-20261226-G1, -G2), and four more queued mods had the same gap; all six also lacked `displayNameWithArticle`, which the
  loader requires too (RC8-85). **Built 2026-12-26:** `faction-required-field-missing` names the required fields a mod's own faction
  lacks; a file merged with the game's or a dependency's is left alone. Tests: `tests/test_faction_fields.py`.
  Status: DONE 2026-12-28 (#405)
- 104.39 **A place looked up by a name the game no longer uses.** Gekelonians asked Corvus for "Corvus I" (`getEntityByName`), which RC10 calls
  Asharu; its station then orbited null and New Game was a Fatal (RC10M-20261226-G3). Wanted: a check that a literal `getEntityByName` name is
  given by the game's or the mod's own generators, with the old Corvus names mapped (Corvus I is Asharu, II Jangala, III Barad).
  **Built 2026-12-28:** `place-name-undefined`, in loose sources and in jars. RC10's `getEntityByName` compares exactly and returns null (RC8-90). The
  first names of all seven Corvus planets are mapped. Of 668 original and working copies only Gekelonians' original is reported. Tests:
  `tests/test_named_lookups.py`.
  Status: DONE 2026-12-28 (#406)
- 104.40 **A mod that restyles the game's planets failed for the game's own systems.** Obvious Neutron redraws `star_neutron`; the probe counted
  it as the mod's type, reported the game's 12 neutron stars as leaked, and the summary line left the whole group UNCLEAR
  (RC10M-20261226-G5). **Built 2026-12-26:** a config built for a rig leaves out the types the rig's core has. Until then the four mods
  concerned carry the lines in `probe_accepted.json`. Tests: `tests/test_campaign_layout.py`.
  Status: DONE 2026-12-28 (#405)
- 104.41 **Four more start-up and New Game crashes that every check passed** (live runs of 2026-12-26). Each needs a check that names the id:
  - (a) a fleet role naming a loadout nobody defines: Thule Legacy and AI War list `kite_Interceptor`, which RC10 calls
    `kite_hegemony_Interceptor` though its file is still `kite_Interceptor.variant` (G8). Read `variantId`, never the file name.
  - (b) a sprite asked for by literal category and key that no `settings.json` has: `misc/rings1` in five mods (G7, Scion Collective).
  - (c) a `.wpn` without an `id` at a path neither the game nor a declared dependency has: Dakkaholics restyles Iron Shell's
    `eis_dualrailgun` (G9).
  - (d) `legacy-market-condition` looks for the old id and `addCondition` in one class; AI War and Thule Legacy keep the list in the system's
    class and the call in a helper (G10), and `Conditions.SPACEPORT` still compiles.
  **Built 2026-12-28:** (a) `ship-role-variant-missing`, for the faction files the game loads; (b) `texture-name-undefined`, for `getSpriteName` and ring
  bands (RC8-91); (c) `weapon-spec-without-id`; (d) the list and the helper are read together, unless the list's class also names ported code. Swept over
  668 copies: every crash above is found in its mod's original, the five `rings1` mods included. In live-tested copies five lines remain, all code
  that never runs or a texture that is only not drawn (CTB's two bar events, prv Starworks' unused `prvBrand`, Vayra's bulwark icon). Tests:
  `tests/test_faction_roles.py`, `tests/test_named_lookups.py`, `tests/test_fire_sounds.py`, `tests/test_legacy_market_conditions.py`.
  After the review of PR 406: a lookup that may only run with another mod, a file a declared dependency may have and a `<hull>_Hull` loadout are
  reported with less confidence; an old condition that code only tests for or removes no longer counts; a place named in a class of the game's API
  counts as named. The sweep's 39 findings stayed the same.
  Status: DONE 2026-12-28 (#406)
- 104.42 **A Fatal at New Game costs a live run about ten minutes.** The harness waits for the campaign while the game shows its Fatal dialog
  (G3 and G7: 480 s each). It records the dialog in `<TESTID>.windows.txt` as it appears, so it can end the run there. On 2026-12-26 a
  helper script outside the harness did this by stopping the rig's own java.exe.
  **Built 2026-12-28:** every wait of a live run, a reload and a duel run ends on the recorded dialog, and the result quotes its text. Not yet seen in a
  live run. The review of PR 406 found that a duel's own wait never looked and that a Fatal before its menu left the run as a raw error; both are
  fixed. The run waits 3 s before it ends, for the watcher's screenshot. Tests: `tests/test_window_gone_fatal.py`.
  MINIMIZE-2-20261230 (2026-12-29) showed that a plain start of the game (`boot-test`, `minimize-mods --boot`) still waited its full six minutes on a dialog written down after 6 s: 36 of that search's 37 minutes. It ends
  there now too. Test: `test_boot_test.py`.
  Live 2026-12-30: SCENARIO-1-20261230 met a Fatal dialog (a mission file was missing) at 06:52:13 and its run was over at 06:52:22, with the dialog's text in the result.
  Status: DONE 2026-12-30 (#406, #440)
- 104.43 **The New Game walker clicks an option where its text stands.** Tore Up Plenty asks for a flagship and a frigate in text
  dialogs of its own (RC10M-20261226-G20, 2026-12-26). "Frigates (A-R)" ends at x 0.34 and the walker clicked at 0.40, so ten clicks
  missed it. A planet drifting behind the dialog made each miss look like a new page, so the next position was never tried, and the run
  ended LIVE_STUCK after 12 pages. `screen_read.option_texts` now finds the option lines by their colour, (170, 222, 255), and the walker
  clicks each line's own centre, judges a dialog by its options alone, gives a dialog that comes back its next option, and stops after
  two rounds. The limit is 20 pages. Checked on that run's twelve screenshots and on RC10UNB-20261226-G2's. Tests:
  `tests/test_new_game_generic.py` (a short option with a drifting planet, a returning dialog, option positions).
  Status: DONE 2026-12-28 (#405)
- 104.44 **The New Game fallback pressed Cancel beside a green Confirm.** Unofficial New Game Plus's "Start Inheriting" dialog has a story-point
  button, which the game draws green, next to a teal Cancel. The button finder knows teal only, so every confirmation was cancelled until the 12
  pages ran out (RC10M-20261226-G22). **Fixed 2026-12-26:** a green button left of the teal one, in the same row, is the confirm. Page 4 of that run
  now reads as Confirm. Live-proven by RC10X-20261226-POLARIS and -ICE2. Tests: `tests/test_new_game_generic.py`.
  Status: DONE 2026-12-28 (#405)
- 104.45 **A missing hull mod in a variant is a crash, not a silent loss.** The scan called it medium and "dropped silently" (RC8-08). HullMods
  Expansion's three variants with `swp_shieldbypass` passed the scan as accepted and stopped a new game with a Fatal when a fleet got one
  (RC10P-20261226-G2, RC8-86). **Fixed 2026-12-26:** `content-reference-unresolved` is critical for hull mods too and says why. Tests:
  `tests/test_batch_lessons.py`.
  Status: DONE 2026-12-28 (#405)
- 104.46 **The probe expected an item the author commented out.** A `special_items.csv` row starting with `#` does not exist for the game (RC8-47),
  but the probe config listed its id, so Disassemble Reassemble failed on `dara_pirate_package` (RC10P-20261226-G3). **Fixed 2026-12-26:** such rows
  are skipped. Tests: `tests/test_probe_config.py`. Confirmed live: the mod passed in RC10W-20261226-G11 (probe FAIL 0, FATAL 0; the config no
  longer names the item) and was archived.
  Status: DONE 2026-12-28 (#405)
- 104.47 **A mission's ship names behind a random picker were not read.** `mission-variant-not-defined` read names written in `addToFleet` only.
  Vayra's bearsfruit adds three SEEKER variants to a picker and passes the pick; SEEKER 0.6 has none of them, so the mission could stop the game.
  **Fixed 2026-12-26:** the check follows `P.add("id")` through `v = P.pick()` or `P.pick()` into `addToFleet`. Tests:
  `tests/test_mission_variant_not_defined.py`.
  Status: DONE 2026-12-28 (#405)
- 104.48 **A weapon that names a sound the game no longer has can stop the game when it is used.** Antediluvians passed loading and
  the campaign, then a NullPointerException in `createBeam` ended the battle (RC10P-20261226-G8): `reflectorbeam` names
  `beam_medium_loop`, which RC10's sounds.json lacks. Gekelonians' `repeater` did the same with its charge-up sound (G12), which the
  first version of the check, beams only, missed. **Built 2026-12-26:** `weapon-fire-sound-undefined` (critical), RC8-87: both sounds of
  a beam, a gun's `fireSoundOne`, a missile's `fireSoundTwo` (javap). A gun's `fireSoundTwo` is checked by the game: it is only silent.
  Tests: `tests/test_fire_sounds.py`.
  Status: DONE 2026-12-28 (#405)
- 104.49 **A faction whose ships are in no fleet role builds empty fleets, and only a live run said so.** Vacuum, Antediluvians and
  Batavia each spent a run on it (RC10M-20261226-G23, RC10P-20261226-G8 and G9). **Built 2026-12-26:** `faction-ships-without-role`
  (REVIEW with a fleet list of its own, else a note), RC8-88. A sweep of the open workspaces found the same gap in Cobalt Arms,
  Gekelonians and Qualljom before their runs. Tests: `tests/test_faction_roles.py`.
  Status: DONE 2026-12-28 (#405)
- 104.50 **A clean run read UNCLEAR because Fast Rendering cannot build a mod's spawn points by itself.** Its script store calls
  `newInstance` on every script; one whose constructor takes arguments, or an abstract class, logs "Error while initializing plugin [X]: X"
  (javap, 2026-12-26). The mod builds its own later. Owner 2026-12-26: "yes", harmless for every mod. **Fixed 2026-12-26:** that exact
  line, the class name as its only message, is known noise; any other failure of the same script stays the mod's error. Tests:
  `tests/test_log_triage.py`.
  Status: DONE 2026-12-28 (#405)
- 104.51 **Removed market conditions in a mod's economy files were not reported.** Firestorm Federation stopped at New Game with "Market
  condition [orbital_station] not found" (RC10P-20261226-G11); `legacy-market-condition` read scripts and jars only. **Fixed 2026-12-26:**
  it also reads `startingConditions` in the files `economy.json` lists. A sweep found one more, Scion Collective, before its run. Tests:
  `tests/test_legacy_market_conditions.py`.
  Status: DONE 2026-12-28 (#405)
- 104.52 **The probe built a mod's empty blueprint template and reported it broken.** Tiandong's `tiandong_retrofit_fighter_bp` is a
  `single_bp` row with no plugin params: the game only makes it for a given wing, so its null wing said nothing about the mod
  (RC10P-20261226-G14). **Fixed 2026-12-26:** such rows are left out of the probe config. Tests: `tests/test_probe_config.py`.
  Status: DONE 2026-12-28 (#405)
- 104.53 **New Game Plus's refused online list kept clean runs from being recorded.** With Unofficial New Game Plus on, every start logs a
  401 answer to its request for rule pick counts, and the mod says itself that it does not matter (RC10V-20261226-G2, RC10Q-20261226-G1 and
  G2). Owner 2026-12-26: "yes to all", harmless for every mod. **Fixed 2026-12-26:** that message with a 401 answer is known noise; another
  answer or another message still counts. Tests: `tests/test_log_triage.py`.
  Status: DONE 2026-12-28 (#405)
- 104.54 **A battle never began when no warship fitted the deployment limit.** RC10X-20261226-R1G18 (Maelstrom Sylphon) stopped at round 1 with
  the deployment window open and nothing selected: Finis Star costs 265 of 194 points and the side's other three ships are tankers and
  freighters. javap of RC10's `ui.impl.M`: All takes no civilian ship while a warship is unselected, and no ship dearer than the points left.
  **Fixed 2026-12-27, probe 0.3.17:** a side with warships of which none costs 160 points or less (40% of a battle size of 400, the smaller
  side's least share) gets the vanilla filler ships; the combat plugin then spawns what stayed in reserve. Tests: `tests/test_mission_files.py`.
  Status: DONE 2026-12-28 (#405)
- 104.55 **An archive note called any `original/` "the download as received".** Vacuum has no author's original; its comparison copy is our own
  early build (owner 2026-12-27: "Yes", labelled). **Fixed 2026-12-27:** when `original/PROVENANCE.txt` exists, the note quotes it under
  "What changed from the comparison copy". Used for Vacuum's archive the same day. Tests: `tests/test_archive.py`.
  Status: DONE 2026-12-28 (#405)
- 104.56 **An empty test patrol was blamed on a faction that only lacks imported ships.** Magellan Plus 1.3's Skytigers failed
  `faction-fleet-gen` (RC10X-20261226-R1G30), as 1.5a's had (accepted 2026-11-27 with "cause not found"). Cause: the probe's patrol has no
  market, so `Misc.getShipPickMode` returns IMPORTED; `Faction.getBaseValidEntries` (javap of RC10, 2026-12-27) then draws only on
  `shipsWhenImporting`, which names the parent faction's ships and none the Skytigers know. Their shop passes PRIORITY_THEN_ALL
  (`SkytigersShipMarket.java:181`). **Built 2026-12-27, probe 0.3.18:** an empty patrol is tried again with PRIORITY_THEN_ALL; ships there
  give WARN with the cause, none gives FAIL as before.
  Live-proven by RC10X-20261226-R2G7: 29 ships for the Skytigers, WARN, and Magellan Plus is archived.
  Status: DONE 2026-12-28 (#405)
- 104.57 **Our intake dropped two sounds a mod plays, and a group acceptance hid it.** Terraformers 20260116.1 stopped at start-up:
  `Fatal: Resource [sounds/TFsquatter/techno_rave_1(1).ogg] not found` (RC10X-20261226-R1G35). `--strip-junk` had taken the `(1)` files for
  duplicate downloads although `sounds.json` names two of them. The scan reported it as `asset-reference-missing`, the id missing sprites have, and
  it was accepted on 2026-12-26 with a group about pictures. **Built 2026-12-27:** intake and `archive-preflight` keep a junk-named file that a data or
  source file of the archive names; a file missing from `sounds.json` (music apart), `settings.json` graphics or `planets.json` is now
  `startup-asset-missing` (MANUAL). Of 65 readable intake reports 14 had removals, and only this mod named a removed file. The two sounds are back in the workspace and
  the acceptance is withdrawn. Tests: `tests/test_intake_strip_junk.py`, `tests/test_rc8_variant_and_asset_checks.py`.
  Terraformers starts and is archived (RC10X-20261226-R2G9 and -TERRA3).
  Status: DONE 2026-12-28 (#405)
- 104.58 **A station's map icon was clicked as a confirm button.** ICE with Unofficial New Game Plus was LIVE_STUCK (RC10X-20261226-ICE): the New Game
  walker took a teal station icon behind UNGP's menu, 0.02 of the window wide, for the confirm, on every visit. A button is 0.077 wide. **Built
  2026-12-27:** `screen_read.confirm_button` asks for a fill of at least `CONFIRM_MIN_WIDTH` (0.035) in one of the band's rows. Of 219 saved New Game
  screens only ICE's eight wrong clicks and one Windows error box read differently. Live-proven by RC10X-20261226-POLARIS and -ICE2, 8 pages each.
  Tests: `tests/test_new_game_generic.py`.
  Status: DONE 2026-12-28 (#405)
- 104.59 **A hint over a Nexerelin campaign stalled a run, and nothing showed it.** Terraformers with Nexerelin was LIVE_STUCK twice
  (RC10X-20261226-TERRA, -TERRA2): the campaign was up, but the game's own hint "Your fleet does not have enough personnel to fully crew all of your
  ships" paused it, and the generic walker is off for Nexerelin. **Built 2026-12-27:** a New Game stall leaves `<TESTID>.new-game-stuck.png`, and the
  walker answers a dialog over a Nexerelin campaign once the probe has logged `campaign-armed`; Nexerelin's own pages are left to its own flow.
  Live-proven by RC10X-20261226-TERRA3. Tests: `tests/test_live_run.py`, `tests/test_new_game_generic.py`.
  Status: DONE 2026-12-28 (#405)
- 104.60 **Less handiwork after a merge and for a new check** (owner 2026-12-28: "Add skills or any Improvements, automation etc you think are
  worthwhile"). **Built 2026-12-28:** (a) `roadmap-status merged N` sets DONE on every item that says only `PR #N`, once GitHub says it is merged; first
  used for #405's items. (b) The `bridgeforge-new-check` skill, with `sweep_check.py`: any scanner check over every original and working copy in about a
  minute. It showed four kinds of false alarm in 104.39 and 104.41 that their tests had passed. (c) `descriptions apply` refuses a row with an unknown
  fourth column; it had put that column into the text the player reads. (d) `star-type-undefined` no longer reads a `getString("star_system", ...)` key as a star.
  Tests: `tests/test_roadmap_status.py`, `tests/test_descriptions.py`, `tests/test_false_positives_92.py`.
  Status: DONE 2026-12-28 (#406)
- 104.61 **Small tool improvements from the RC10 mod repairs** (owner 2026-12-28: "yes, start on the small tool improvements"). **Built 2026-12-28:**
  - (b) A body type of a mod that puts system names together in code (`mod_body_types_composed`) in another system is a WARN, not a FAIL: Tyrador and
    Vacuum (RC10W-20261226-G25, G26). Only calls on the sector in code the game reaches count; names in strings.json are known names.
  - (c) `live_trust.original_root` finds a mod two folders down in `original/`. Only by the mod's id: it may be a library or an
    addon. Of all workspaces only Blackrock Drive Yards' answer changes, to a copy identical to the one it had.
  - (d) `patch-jar-class --install` records the sources it built, so `jar-source-not-rebuilt` stops naming them (Stinger Shipyards). A later edit is
    reported again, and a class changed in the jar after the build still stops a rebuild.
  - (e) `data-class-reference-missing` reads a dependency's loose scripts and the dependencies of dependencies. Over 374 working copies 9 critical
    findings became 2; the 7 that went (Magnetar twice, Magellan Shenanigans) name classes their dependencies have.
  - (f) `live-queue --archive` says before a run which members' accepted findings lapsed, since `record --archive` refuses them after it.
  - (g) A special item whose plugin throws without its data is a WARN (four UNGP rule items, Tiandong's retrofit blueprint). A plugin class that is
    missing, refused or cannot be made stays a FAIL: the game wraps it as "Problem loading class" (javap of RC10).
  Not done, with reason: (a) leaving classes packed under a wrong path out of the class sweep (Terraformers' stray library copies, since removed from our
  copy): 15 of its 151 have no proper copy anywhere, so no rule separates them from a class that is really lost; planet types the game has were already left out (104.40); a class the script sandbox refuses would also fail in play, so it stays
  a FAIL (Pearson's JOML). Tests: `tests/test_probe_config.py`, `tests/test_campaign_layout.py`, `tests/test_live_trust.py`, `tests/test_jar_patch.py`,
  `tests/test_rc8_data_class_and_hardcoded_checks.py`, `tests/test_live_queue.py`.
  Live 2026-12-28: RC10Y-20261228-TYRADOR (probe 0.3.19) ran with no FAIL line; `tsc_nauvis` in the generated system Beta Sayyadina is a WARN.
  Status: DONE 2026-12-28 (#408)
- 104.62 **More from the same list** (owner 2026-12-28: "continue with the smaller ideas while the checks run"). **Built 2026-12-28:**
  `faction-doctrine-not-read`: the game builds a faction's doctrine from `factionDoctrine` alone (RC8-92). Of 374 working copies 11 mods have a faction
  with the old `doctrine` block; The Nomads' has today's keys, so its author's values are ignored. The other ten are 0.8 blocks and only a note. The
  revival skill now says to compare dependencies when a newer version replaces our copy, and to install, run and record from one checkout.
  Dropped after measuring: a version_files.csv row naming a missing file (none in the working copies); a note about a mod's own `BaseHullMod`
  (`patch-jar-class` already refuses the changed parent class and says how to fix it). Test: `tests/test_faction_roles.py`.
  Status: DONE 2026-12-28 (#408)
- 104.63 **The limit tests before a push** (owner 2026-12-28: "continue roadmap work while the tests run"). **Built 2026-12-28:** `checks.sh` also runs
  the tests that hold a limit over every module (module size, silent handlers, duplicated functions, unsafe writes, paths, fixer exports, import
  boundaries), side by side with its other steps. #406 and #408 passed it and then failed in CI on one of these. Test: `tests/test_ci_setup.py`
  `test_the_pr_script_runs_the_tests_that_hold_a_limit`.
  Status: DONE 2026-12-28 (#409)
- 104.64 **The mods the last pass had** (owner 2026-12-28: "continue roadmap work while the live tests run"). **Built 2026-12-28:** `probe-group install`
  names the mods a member's last pass had enabled and this install leaves out, with the options that add them. The Nomads' run RC10Y-20261228-NOMADS
  lacked Console Commands and LunaLib, so its two console commands failed the class sweep and the run was repeated. Only runs that tested the mod
  alone are compared. Test: `tests/test_last_pass_mods.py` `test_names_the_mods_the_last_pass_had`.
  Status: DONE 2026-12-28 (#410)
- 104.65 **The duel driver checks that each battle starts** (owner 2026-12-28: "ok continue roadmap work while the builders and suite run").
  **Built 2026-12-29:** `probe-group duel` clicked Continue once after a battle and then waited the whole battle time for the next one. In
  EXORENDER-15-20261229 that click was lost and the run waited out its 900 s. The driver now clicks Continue until the mission list is read on
  screen (three tries), waits up to 60 s for the next battle's first line, takes a picture and tries once more, then stops and says why. Not yet
  seen in the game: the next duel or exotic run shows it. Tests: `tests/test_duel_run.py` `test_a_lost_click_on_continue_is_clicked_again`,
  `test_a_mission_list_that_never_comes_back_stops_the_run_and_says_so`, `test_a_battle_that_does_not_start_is_tried_once_more_then_reported`.
  Status: DONE 2026-12-29 (#421)
- 104.66 **`descriptions draft` stops on a locked neighbour** (found 2026-12-29 on SCY Nation Utility 0.4).
  One workspace the user may not open (`Wide-Horizons-1.5.1b/original`) ended the draft for any mod in the queue with "Access is denied". It is now
  named and left out. Tests: `tests/test_descriptions_draft.py` `test_a_workspace_that_cannot_be_listed_is_named_and_left_out`.
  Status: DONE 2026-12-29 (#421)
- 104.67 **`campaign-fleet-reference-missing` reported loadouts the game makes itself** (found 2026-12-29 on Crown Constellation 0.2.0b).
  The game makes an empty loadout `<hull>_Hull` of every hull and skin (RC8-48); the mission checks knew it, the campaign check did not (kind K6). A
  `_Hull` name of a hull the mod lacks is still reported. Tests: `tests/test_zorg_campaign_checks.py`
  `test_the_empty_loadout_of_a_hull_is_known_and_that_of_no_hull_is_not`.
  Status: DONE 2026-12-29 (#421)

- 104.68 **A translation could rename a dialogue's option** (found 2026-12-30 by Project Go's `check-translations` in Nightcross's translation).
  `na_zgr_makePitch11:...` came back as `zgr_makePitch11:...`; the rule that answers an option is found by that id. `translate-apply`, `translate-batch` and the
  reference prefill compared placeholders only. In a CSV's `options` column they now also compare the ids, in order. The pattern reads 8,059 of vanilla RC10's 8,082 option lines; most of the others are comments. Project Go #23 has the
  same rule. Nightcross itself is active upstream and not ours to repair. Tests: `test_translation.py` `test_a_changed_option_id_is_reported_and_not_applied`, `test_translate_batch.py`.
  Status: DONE 2026-12-30 (#454)
- 104.69 **`requalify` stopped on a locked folder and called eight passed mods failed** (found 2026-12-30 on its first run with the live gate on real data).
  A workspace whose folder Windows has locked ended the command. It is now named and left out, and counts against the gate only when a run is missing somewhere.
  The eight: recording one mod of a group again wrote the run's record anew with that mod alone, so the record no longer named the others (34 of 629 run lines). `write_run_record` now keeps the other members of the
  same launch (same manifest and log) and what was observed of it; a second launch of the same plan writes over the log, so then the others are only named, as `replaced_members`. For the records already written, `evidence-audit` lets the run's manifest decide when the mod's own line is BOUND to that very manifest: it must name the mod, with
  these files. Real data after the fix: 267 of 292 mods RC10 touches have a passing run of today's files, 0 failed, 2 changed since (Erexeus 1.3.0, Nightcross Armory 2.2.0), 23 without a run, nearly all copies of
  other people's current mods. Tests: `test_requalify.py`, `test_live_trust.py`, `test_evidence_audit.py`.
  Status: DONE 2026-12-30 (#459)
- 104.70 **`done-audit` never compiled the loose scripts it reports on** (found 2026-12-30 on the RC10 audit of 461 archives).
  `loose-script-compile-error` was one of its crash findings, but the scan was not asked to compile, so a script that stopped compiling on a new build could only show as the `loose-script-janino-risk` guess: 95 of those in 40 of the
  owner's revivals. With a core given it now runs javac and the game's own Janino, as `revive` does. Over the 68 mods with a guess (42 s) every one of those revivals compiles, one of them with two scripts nothing asks for
  (Musashi-Manufactorum). `mission-variant-not-defined` is low when no mission list of the mod, the game or a dependency names the mission; a mod without a list of its own counted as startable (KIND-STRANGER-Metelson-Industries' jar-only `Test`).
  Tests: `test_done_audit.py`, `test_mission_variant_not_defined.py`.
  Status: DONE 2026-12-30 (#460)
- 104.71 **The libraries came from the old rig, whatever build was asked for** (found 2026-12-30, same audit).
  `queue_rig_mods` took `In operation/_rig` first. On Test1 that is the RC8 rig, so `done-audit`, `revive` and `patch-jar-class` against RC10 did not see the base mods that lie only in the RC10 rig, and expansions were reported for styles,
  systems and weapons their base mod defines. The rig whose core is the given one now comes first, `_rig` after it. Rerun on the 461 archives: 145 findings in 12 mods are gone (62 hull styles, 55 engine styles,
  28 weapons, systems and ids), and one is new and real: Bingus Sustem declares IndEvo 4.1.b where the RC10 rig has 5.1.d, so the launcher would switch it off (RC8-23); its passing run did not show that, since runs start the game directly. A lookup the scan calls SAFE because the mod null-checks it no longer keeps an archive from CLEAN (17 of the owner's revivals).
  `campaign-spawn-registration-disabled` leaves out the commented-out pirate spawns the game's own `SectorGen.java` has (line 161 on RC10); Adjusted Sector starts from a copy of it. Tests: `test_queue_rig.py`, `test_scanner.py`, `test_done_audit.py`.
  Status: DONE 2026-12-30 (#462)
- 104.72 **Optional libraries behind a check are accepted for every mod** (owner 2026-12-30: "yes to all three", to "accept safely checked optional libraries for all mods").
  A mod that uses a known library only where it first checks that the library is installed runs with and without it, yet each such mod was a question. `standing_acceptances.json` now holds the rule, and an entry can be narrowed by the scan's
  evidence: a use without a check, a mod that throws without the library and a jar class whose use shows no check still come to the owner. It covers the 20 findings in 16 of the owner's revivals of the 2026-12-30 audit.
  Bingus Sustem, on the same answer, asks for Industrial Evolution 5.1.d (`+bf.2`, RC8-23); it is archived after its live run. Tests: `test_standing_acceptance.py`.
  Live 2026-12-31: Bingus Sustem 0.6.9+bf.2 passed (RC10-BINGUS2-20261231: its star system was made, no fatal error) and was archived.
  Status: DONE 2026-12-31 (#468)

**103. Lift the 2026-11-22 hold on 95.11, 96.11 and 95.2 (owner approved 2026-12-18)** Moved to docs/archive/ROADMAP-3-done.md (all done).

**102. A merge train for the open pull requests (owner approved 2026-12-18, item 103's order)** Moved to docs/archive/ROADMAP-3-done.md (all done).

**101. Roadmap status that tools can read, and a board generated from it (owner 2026-12-18: "If this is...** Moved to docs/archive/ROADMAP-3-done.md (all done).

**100. The 0.98.5a-RC10 hotfix (owner 2026-12-17).** The owner: "a new starsector hotfix has landed at
C:\Games\Starsector-0.98.5a-RC10\", then, on the four questions: "1. yes" (bump the target), "2. yes I don't know if they've
been updated yet" (check the three broken mods upstream), "3. yes for now" (build a rename relink fixer), "4. I'll follow your
recommendation" (98.23 l). Updated Fast Rendering, Java and Prepatcher downloads were left in Test1's Downloads; TriOS may update
the library mods (a desktop app, run by the owner).
- 100.1 **Done 2026-12-17.** **Catalogue and target bump** (Test1, `bridgeforge-catalogue` skill).
  - `target-impact` RC9 -> RC10 over `Done/`: 347 mods, 344 CLEAN, 3 BREAKS (Nightcross skipped, SUPERSEDED).
  - Jar diff RC9 -> RC10: `starfarer_obf.jar` 1354 classes renamed and 1204 changed; `fs.common_obf.jar` 26 renamed and 33
    changed; `fs.sound_obf.jar` 16 renamed and 7 changed; `starfarer.api.jar` 1 class added and 65 changed.
  - The API diff: 1 method removed. `ThreatShipConstructionScript(String, ShipAPI, float, float)` became
    `(String, float, ShipAPI, float, float)`; vanilla passes the ship's CR as the new second argument. No fixer rule applies.
  - `target-bump C:\Games\Starsector-0.98.5a-RC10\starsector-core` over `Done/` and `In operation/`: 576 mods, CLEAN 571,
    BREAKS 4, REVIEW 1. The target is 0.98.5a-RC10 (`bridgeforge-state/targets/0.98.5a-RC10/CATALOGUE.md`).
  - BREAKS, all calls into renamed obfuscated internals:
    - Wide Horizons 1.5.1b: `SpecStore.super(Class, String)`;
    - Station Augments 2.4.3+bf.1, both the archive and the workspace: 7 combat-AI members;
    - CTB Stellar Convenience Store 0.5.7c: `ui.ooO0.<init>`.
  - REVIEW: All-the-Domain-Drones, two orphaned rule overrides (`ome_askHire`, `ome_wontHire`).
  - `retarget --apply` over the 226 CLEAN workspaces (gameVersion, `+bf.N`, mod changelog line, carried baseline): 215
    retargeted. 11 failed, each for one reason: their `mod_info.json` writes the version as an object (`{"major", "minor",
    "patch"}`), which `bump-version` refused ("set it by hand"); nothing was written for them, and `retarget` plans them
    again (100.6).
  Status: DONE 2026-12-17
- 100.6 **bump-version and the object version form.** RC10's `ModManager$VersionInfo(JSONObject, String)` reads the object
  with `getString("major")`, `optString("minor", "")` and `optString("patch", "")` and joins them with dots (javap
  2026-12-17), so a string `"patch": "1+bf.1"` reads as `2.1.1+bf.1`, as a plain string version does. `bump-version` puts
  the suffix there (#289, stacked on #285; an independent review found no CRITICAL or HIGH, and its three findings were
  fixed: stored versions written as the dict's repr before this change are read in the joined form, a null patch is
  refused, a test class moved back). `retarget --apply` with that branch on Test1 retargeted 10 of the 11, each with a
  one-token patch edit (ICE `3` -> `"3+bf.1"`, Exotica `"1"` -> `"1+bf.1"`). Awaiting merge (#289 after #285).
  Status: DONE 2026-12-18 (#289)
- 100.7 **Done 2026-12-17.** The eleventh, Vayra-Merged, has a plain version but `#"gameVersion":"0.9.1a-RC8",` above the
  real key; the gameVersion fixer edited the comment and its read-back refused. It now keeps the first edit that reads back
  as the target (#290, `test_a_commented_out_game_version_before_the_real_one_is_left_alone`); Vayra-Merged is retargeted
  to 3.3.14+bf.2. All 226 CLEAN workspaces now declare 0.98.5a-RC10. Their 226 mod changelog fragments are in the main
  checkout's `mod-changelog.d/`, uncommitted, as the RC9 retarget's were.
  - `retarget`'s progress lines read "(from checkpoint)" on every item, though it keeps no checkpoint: it passed no time to
    `progress.report`. It now passes each item's time (`test_retarget_apply_progress_gives_each_items_time_not_from_checkpoint`).
  Status: DONE 2026-12-18 (#290)
- 100.2 **The rename relink fixer** (owner: "yes for now"). Maps a mod's calls into obfuscated internals the new build renamed,
  by name-blind matching of the two cores, and rewrites only those references. A mapping is REVIEW at most. **Built
  2026-12-17, PR #291 (awaiting merge).** Station Augments' seven combat-AI members were relinked with it and the mod archived
  LIVE_VALIDATED from RC10-SA1 (100.8).
  Status: DONE 2026-12-18 (#291)
- 100.3 **Done 2026-12-17.** **The rig on RC10.**
  - `_rig-0985a\starsector-core` links to `C:\Games\Starsector-0.98.5a-RC10\starsector-core`.
  - Fast Rendering v1.0.10 and StarsectorPrepatcher 0.23.0 replace v1.0.3 and 0.18.9 (`setup_frpp.py`; JDK 25 stays). The old
    folders and launcher are in `_addons\rc9-frpp-aside-20261217\`. The stock `fr.vmparams` did not change between the two FR
    versions, and Prepatcher's settings file kept no local edits.
  - Prepatcher 0.23.0 declares gameVersion 0.98.5a-RC10 and ships no name tables. Its agent binds the game's names from the
    installed core at start-up (`RoleBindings`, `BindingCache`, `GameNamespace.forRuntimeInstallation`; javap 2026-12-17), so
    no RC10 table is needed (the `prepatcher-table` skill is not needed for this build). rig-doctor's `prepatcher_namespace`
    said WARN because the agent had no detector class; such an agent is now SKIPPED, with its log named as the evidence
    (`test_an_agent_that_binds_names_at_start_up_has_no_table_to_predict`).
  - Not done: the Java 28 download is the Mikohime 0.8.3 configurator, an interactive tool with no JDK inside; the rig keeps
    JDK 25. `run-j27-frpp.bat` names a `fr.rig.j27.vmparams` now aside; rerun `setup_j27.py` before using it.
  - **Proof run RC10-PROOF1-0985a-20261217** (Neutrino, `run-j25-frpp.bat`, after the idle gate: Test1 idle 11831 s, no java):
    LIVE_DONE, stages main-menu, campaign, combat-1. Prepatcher 0.23.0: CLEAN, 84 patches applied on 52 classes, WARN 0,
    ERROR 0, nothing rolled back or failed open (RC9's PROOF1: 63 on 40). log-triage FATAL 0, MOD-ERROR 0; no linkage error;
    no dialog besides the game window. stderr's three `neutrino_*_Hull is not a valid ship variant id` lines appear in the
    same number in RC9NC-LIVE2, LIVE6 and LIVE7, so they predate RC10.
  Status: DONE 2026-12-17
- 100.4 **The three BREAKS upstream** (research 2026-12-17: GitHub releases and their `mod_info.json`; the forum refused
  automated reads).
  - Wide Horizons: active. 1.5.1e (2026-12-02) declares 0.98.5a-RC9; our archive is 1.5.1b.
  - CTB (CJY's Toy Box): 0.5.8a (2026-11-08) declares 0.98a-RC8 and is not save-compatible with earlier versions; our archive
    is 0.5.7c.
  - Station Augments: 2.4.3 (2026-06-19) is still the latest release; the last commit was 2026-08-25. It stays our port.
  - Owner, 2026-12-17: "I say start with newer upstream versions." The release zips match GitHub's asset digests
    (Wide Horizons v1.5.1e `sha256:298c88fa...`, two mods, Core and Content; CjyToyBox v0.5.8a `sha256:f5a31a53...`). Both are
    taken in as new workspaces (`Wide-Horizons-1.5.1e`, `Wide-Horizons-Content-1.5.1e`, `CjyToyBox-0.5.8a`) and revived on
    RC10. Station Augments, with no newer release, gets 100.2's relink on our copy.
  Status: DONE 2026-12-17 (upstream versions taken in, 100.8)
- 100.5 **98.23 (l) follow-up** (owner: "I'll follow your recommendation"). The two withdrawn slot fixers are kept and run
  only by hand. `csv-missing-design-type-column` joins the standing acceptances (RC8-62 c; #284). `csv-row-extra-columns`
  does not: RC8-62 (a) proves only that empty trailing cells are ignored, while the same id is MANUAL/high for a row whose
  content spills past the header and loads into the wrong columns. Empty padding was accepted per workspace until #292
  (100.8), with which revive keeps the authors' empty CSV padding under the standing ruling; spilled content stays MANUAL.
  Status: DONE 2026-12-18 (#284, #292)
- 100.8 **Authors' files kept** (owner 2026-12-17: "Follow recommendations", on the six Wide Horizons and CJY's Toy Box
  questions: relink both, accept the as-authored findings, restore both authors' files and stop the two fixers that changed
  them, relink 0.5.7c only for an existing save, move the locked 1.5.1b workspaces aside once unlocked, Particle Engine from
  the owner).
  - Restored: Wide Horizons Content's `rules.csv` (now byte-identical to `original/`) and CJY's Toy Box's `mod_info.json`
    dependency list (LazyLib only, as authored; gameVersion stays 0.98.5a-RC10). The fixed copies and the backups are in each
    workspace's `scratch/restored-20261217/`.
  - Why the fixers ran. CSV padding is SAFE, and revive applies an all-SAFE `auto` fixer unattended. CJY's Toy Box keeps
    each library's calls in a wrapper class (`CTBGraphicsLibAction`) with no check of its own; its plugin sets
    `hasShaderLib = isModEnabled("shaderLib")` and that flag guards every call into the wrapper. The scanner looked for the
    check only in the file that uses the library, so the finding had no `guard:present` and the fixer declared GraphicsLib,
    MagicLib and BoxUtil.
  - The fix (stacked on #284): a standing acceptance may name the `classifications` it covers, and `csv-row-extra-columns`
    joins for SAFE padding only; revive neither trims nor asks about it, and a spilled MANUAL row still comes to the owner.
    An `isModEnabled("<id>")` check in any file of the mod now marks the library `guard:present`, so the fixer leaves it to
    a person. `tests/test_author_files_kept.py`; each of the four changed lines was mutated and its test failed.
  - Relinked with #291's branch (dry run, then `--apply`; jars backed up in `scratch/obf-relink-20261217/`):
    Wide Horizons Core `WideHorizons.jar` (`SpecStore.super` -> `o00000` in `WHMusicPoolAccess`) and CJY's Toy Box
    `CjyToyBox.jar` and `CTBAnimation.jar` (`ui.ooO0` -> `ui.l`, superclass and constructor). javap shows the RC10 names.
    CJY's Toy Box ships its source; `CTBPortraitOverride.java` now names `ui.l` too. The Wide Horizons Core finding left
    is the RC8 fallback: `find098aRc8` names `loading.specs.b`, absent since RC9 and caught by the mod. The RC10 path
    resolves (RC10 has the `specs.o0ooO...` class with `o00000()` returning `WeightedRandomPicker`, javap).
  - Accepted per workspace with `escalation accept`, quoting the owner. Wide Horizons Core: the RC8 fallback, the
    internal references now resolving, the replacement sector generator, and the guarded Nexerelin start. Its LazyLib
    calls are unguarded (`MathUtils` in `WHPulseAnomalyEntityPlugin`), so the standing fix declares LazyLib.
    Wide Horizons Content: the three boss items without descriptions, the two design-type findings and Eidolon's lists.
    CJY's Toy Box: all 37 packets, each with the same finding id and file in the scan of the live-validated 0.5.7c archive.
  - Accepting CJY's Toy Box's source findings surfaced their jar twins (`hullmod-instance-state` x2,
    `saved-object-holds-market-ref`) as new packets. Revive dropped accepted findings before pairing a jar class with its
    source. The pairing is now `source_coverage.drop_covered_jar_findings`, which `_scan` applies against the accepted findings,
    so an accepted source finding covers the class compiled from it (`AcceptedSourceCoversItsJarClassTests`, mutated).
    `revive.py` fell to 824 lines (cap lowered).
  - Independent review: no CRITICAL; one HIGH, fixed. A plugin that throws when the library is missing (Hiigaran
    Descendants' pattern) counted as a guard, so the library went undeclared. The fail-fast check is now read in every
    file, and a guard must be a condition or an assignment (`if (`, `=`, `!`, `&&`, `||`, `?`), not a log line. `_scan`
    pairs a jar class only with an *accepted* source finding; open pairs are left to `build_packets` as before, so a
    classification that differs on the jar still reaches the fixer gate. Tests for each, mutated. Known limit: naming
    the CSV fixer for a repairable spilled row also trims that file's padding, since the fixer works on the whole tree; its
    pending diff shows it.
  - All three revive to UNATTENDED_DONE; each draft reads READY_FOR_LIVE_TEST. Wide Horizons Content lists its 6 padded
    rows as accepted by standing rule.
  - Follow-up: revive left both Wide Horizons mods at gameVersion 0.98.5a-RC9, as RC9 shares RC10's 0.98.5a base. They
    were set to RC10 by hand (`fix --finding mod-info-game-version-inexact --target-game-version 0.98.5a-RC10`). Revive
    should pass the target's exact build to that fixer.
  - **Station Augments live run RC10-SA1-0985a-20261217** (idle gate passed: Test1 idle 2362 s, no java): LIVE_DONE, stages
    main-menu, campaign, combat-1. Prepatcher 0.23.0 CLEAN, 86 patches on 54 classes, WARN 0, ERROR 0. probe report: FATAL 0,
    MOD-ERROR 0, `niko_stationAugments` PASS. The five Console Commands class-sweep lines are in its `probe_accepted.json`; no
    other linkage error. `Invalid augment id: SA_defensePlatforms` is the mod's own log line, also in RC9SA-LIVE, RC9SA-SR and
    P962SA-LIVE.
  - **Wide Horizons Core live run RC10-WH1-0985a-20261217** (gate passed at idle 783 s): LIVE_DONE, stages main-menu,
    campaign, combat-1. Prepatcher CLEAN, 84 on 52 classes. FATAL 0, MOD-ERROR 0. Open probe lines:
    - `campaign-layout`/`content-parity` miss Hybrasil Echo. javap of `WideHorizons.jar`: the one path to
      `WHHybrasilEchoSystemGenerator.getOrCreateForStaticRift` is `WHDarkStationInteractionDialogPlugin.optionSelected` ->
      `synchronizeStaticRift` -> `WHStaticRiftManager.calibrateStaticRiftForStation`, so the system exists only after the
      player picks that option at a dark station. Conditional content; awaits the owner's ruling.
    - `class-sweep` FAILs `WHBlackProjectStart` (Nexerelin's `CustomStart`), `WHCommand` and `WHDiagRuntimeCommand` (Console
      Commands' `BaseCommand`). Setup-dependent; the standing class-sweep rule needs a run with both enabled (RC10-WH2).
  - **CJY's Toy Box live run RC10-CTB1-0985a-20261217**: LIVE_STUCK before the main menu. Fatal at load: `Command
    [Nex_RebellionActions] not found`. The author's `rules.csv` has 14 rows calling Nexerelin commands
    (`Nex_RebellionActions`, `Nex_StabilizePackage`), as in the archived 0.5.7c; `mod_info.json` declares only LazyLib. The
    restore is not the cause: the withdrawn fix had added GraphicsLib, MagicLib and BoxUtil, not Nexerelin. Declaring
    Nexerelin would edit the author's file: REVIEW, for the owner. The author's notes (`FOR MODDERS.txt`, the language list,
    `log.txt`) do not mention Nexerelin.
  - **RC10-CTB2-0985a-20261218** (CTB with Nexerelin 0.12.3 and MagicLib): loaded past the Fatal to the main menu, then the
    game exited while the harness was still waiting for the menu to settle. Inconclusive, cause a person at Test1: the
    gate checks idle only before launch. Evidence: `actions.json` is `[]` (no harness input); `input.csv` shows input every
    second from 00:01:49, before the game was in front, with the cursor at the screen's top-right corner (1919,0; 1816,3).
    WH1's pre-click phase shows only the harness's moves about every 5 s. The stdout ends with the JVM's CodeCache summary
    and there is no `exit.json`; WH1 and RC9SA-SR2 were KILLED by the harness and have neither, so CTB2's game exited
    cleanly (Exit or window close). No hs_err, no Fatal dialog. Re-queued as RC10-WH2 (Nexerelin, MagicLib, Console
    Commands: the class-sweep rule and the Nexerelin-on-RC10 control), then RC10-CTB3.
  - **Owner 2026-12-18:** "yes, i don't know much about this so i'll follow your recommendation for this. For now add nex. to
    its mod_info.json unless we know more like if it has a guard for nex. etc." Applied:
    - Record and archive Station Augments (RC10-SA1), and Wide Horizons Core once RC10-WH2 passes; after the queued runs, so
      nothing touches the rig mid-run.
    - Hybrasil Echo accepted as conditional content in Wide Horizons Core's `working/reports/probe_accepted.json` (three lines:
      `campaign-layout` `system:Hybrasil Echo` and `mod-systems`, `content-parity` `systems:Hybrasil Echo`). `probe-group
      report` on WH1 now reads PASS.
    - CJY's Toy Box declares `nexerelin`. Its Java guards Nexerelin (`CTBModPlugin` `hasNexerelin = ...isModEnabled("nexerelin")`),
      but a `rules.csv` command is resolved while the game loads, before any mod code runs (CTB1), so no guard can cover those 14
      rows. The old `mod_info.json` is in `scratch/nex-dependency-20261218/`. Revive (dry run): UNATTENDED_DONE, findings 82 -> 82.
  - **2026-12-18 results.**
    - **RC10-WH2-0985a-20261218:** LIVE_DONE (main-menu, campaign, combat-1) with Nexerelin 0.12.3, MagicLib 1.6.1 and Console
      Commands. Class sweep 137 loaded, 0 failed. probe report PASS (Hybrasil Echo accepted). Nexerelin 0.12.3 starts a new game
      on RC10.
    - **Wide Horizons Core and Station Augments recorded LIVE_VALIDATED and archived** (owner: "yes").
      - WH Core needed `audit-explain` for `jars/WideHorizons.jar`. A javap -v diff against the 1.5.1e original shows one class,
        `WHMusicPoolAccess`, calling `SpecStore.o00000` in place of `SpecStore.super`.
      - Station Augments' baseline was re-stamped from +bf.3 to +bf.4, because the bump is the relink.
      - Both records first refused: the rig's MagicLib and GraphicsLib had been updated after the runs, and the binding check
        caught it. They were recorded with the tested copies put back.
    - **Rig libraries updated** from the owner's updated install, read only: Particle Engine 0.10.3 (new), MagicLib 1.6.1 ->
      1.6.3, GraphicsLib 1.12.3 -> 1.12.4, AshLib 2.2.3 -> 2.3.1. The old copies are in `_rig-0985a/_replaced-20261218/`. The
      install's Nexerelin is 0.12.2d, older than the rig's 0.12.3, which stays.
    - **RC10-CTB3-0985a-20261218:** a native crash 4 s after start, before any mod loaded (`EXCEPTION_ACCESS_VIOLATION` in
      `StarsectorPrepatcherOpenAL.dll`, in `ALC10.alcCreateContext`, from `sound.new` during audio init). Nobody touched Test1
      (idle 955 s). It is the first such crash in the rig's logs, so it is environmental, not CTB. The JVM wrote
      `hs_err_pid28888.log` into the RC10 install through the rig's junction. It was moved to the run's logs, leaving the
      install as it was (100.12). Re-queued as CTB4, then WHC1 (Wide Horizons Content with Particle Engine).
    - **RC10-CTB4-0985a-20261218:** LIVE_DONE (main-menu, campaign, combat-1), FATAL 0, Prepatcher CLEAN, with Nexerelin
      declared. Not recorded; two lines wait for the owner. (1) MOD-ERROR: `Error while initializing plugin
      [data.scripts.weapons.CTBHarpoonGunEffect]`, a class new in 0.5.8a that reads `Global.getCombatEngine()` at load, when
      there is none. (2) probe FAIL `faction-fleet-gen|ctb_trader`: FleetFactoryV3 built an empty patrolMedium. The faction
      file is byte-identical to 0.5.7c, twelve hulls carry `ctb_trader_bp`, and it has no doctrine block. Also five test hulls
      never deployed (WARN).
    - **RC10-WHC1-0985a-20261218:** Wide Horizons Content with Core and Particle Engine. LIVE_DONE, FATAL 0, MOD-ERROR 0,
      Prepatcher CLEAN. The run had four full suites beside it, so its load times are slow. Both mods UNCLEAR, from group lines:
      campaign-layout `type:wh_dark_star_01` (Ulmar) and `type:wh_dark_star_02` (Zykra) "in system(s) the mod did not create (no
      procgen weight)". WH Core's `WHDarkStarSystemGenerator.generate` creates those systems with Content's star types, which
      Content's `star_gen_data.csv` gives weight 0. Not recorded until the owner rules.
    - **Owner 2026-12-18: "Yes to all"** (accept CTB's empty ctb_trader patrol as authored, run a duel for the harpoon gun,
      accept WH Content's two dark-star lines). Written to each workspace's `probe_accepted.json`.
      - The dark stars' guard, from javap: WH Core's `WHSectorProcGen` calls `generateDarkStarSystems` only when
        `WHSectorHelper.isContentEnabled()`; RC10-WH2, Core without Content, has none.
      - CTB's reason says plainly that Test1 holds no record of 0.5.7c's own live run, so "unchanged since 0.5.7c" rests on the
        faction file alone.
      - WH Content still cannot be recorded from WHC1: in a two-member group the campaign-layout lines are attributed to
        neither mod, so no workspace's acceptance applies (100.16).
      - CTB stays unrecorded until the harpoon duel (MOD-ERROR=1). #297 does not judge duel runs, so its input recorder is read
        by hand.
  - **WH Content 1.5.1e recorded and archived 2026-12-19** from RC10-WHC1-0985a-20261218 (owner 2026-12-19: "Yes"), with WH
    Core 1.5.1e recorded LIVE_VALIDATED in its workspace from the same run (its archive in Done/ left as it is, owner
    2026-12-18). `record --accept` first stopped: WH Core's three Nexerelin/Console Commands classes (and `all-classes`) were
    uncovered in the group run, so WH Core was left out and its layout acceptances stopped counting, leaving `mod-systems` and
    `system:Hybrasil Echo` owned by no one. They were accepted under the standing class-sweep rule (owner 2026-11-27): neither
    library was enabled in WHC1, the classes extend their APIs, and RC10-WH2 with both enabled loaded all 137 classes. The older
    `Done/Wide Horizons - Content-1.5.1b` is a flat folder (100.20) and was left in place, so this archive did not `--refresh`.
  - **CTB's grappling hooks fire without a fault (2026-12-25, CTBHOOK-20261225-hook):** six rig-only ships carried them and the medium one fired; all
    three sizes share the script whose load-time error was in question. RC10-CTB5-20261226, the mod as shipped, is LIVE_DONE with 12 of 12 extra
    loadouts, and FAILs only `market-supply` for `ctb_ore` and `ctb_rare_ore`: `ctb_refining` demands them from the first day, while the author's
    `CTBBlueHouse2` supplies from a storage that starts empty and launches its greenhouse after 100 days. Whether the ore ever arrives is not known.
  - **CTB 0.5.8a recorded and archived 2026-12-26** from RC10-CTB5-20261226 (owner 2026-12-26: "yes accept earlier recommendations."). The two
    ore-supply lines are accepted as authored. The harpoon script's load-time line is known noise in `log_triage` now, for exactly that message:
    the script is built before there is a battle, and it fired in one without a fault. Test: `tests/test_log_triage.py`.
  Status: DONE 2026-12-26 (#404)
- 100.9 **Rule commands that cannot resolve** (owner 2026-12-18: "yes"). A `rules.csv` row whose script column calls a
  command no loaded jar provides is a Fatal at load (CTB1: `Command [Nex_RebellionActions] not found`). The game resolves
  commands while it loads rules, before any mod code runs, so an `isModEnabled` guard cannot cover them. A scan check names
  each command whose class is in neither vanilla, the mod nor a declared dependency. Where a known provider supplies the
  class (Nexerelin for `Nex_*`), the finding is REVIEW and suggests declaring it; it is never applied unattended.
  **Built 2026-12-18, PR #295 (awaiting merge).** `rule-command-not-provided` (`scan/scan_rule_commands.py`, RC8-71) takes rule
  commands over from `data-class-reference-missing`. On CTB 0.5.8a's original it reports exactly `Nex_RebellionActions` and
  `Nex_StabilizePackage` (provider nexerelin); vanilla RC10's 196 commands all resolve. `tests/test_rule_commands.py`; 17
  mutants caught. Live evidence for RC8-71: CTB4 reached LIVE_DONE once Nexerelin was declared, so both commands resolve
  from Nexerelin's jar. **Before merge:** run `done-audit` and `findings-diff` over Done/ on this branch (background). The
  new id is in `done_audit.CRASH_CLASS`, so baselines accepted under `data-class-reference-missing` may stop covering these
  findings. Without `--providers` the check gives UNKNOWN for most mods. Measure both counts.
  Status: DONE 2026-12-18 (#295) (Done/ findings-diff: 12 findings moved to rule-command-not-provided, nothing lost)
- 100.10 **A person at Test1 mid-run** (owner 2026-12-18: "yes"). The gate checks idle only before launch; CTB2 was ended by a
  person and needed hand triage. The live run reads its own input recorder. Input the harness did not send (`actions.json`)
  makes the verdict LIVE_INTERRUPTED, a re-runnable inconclusive result, never LIVE_STUCK or a mod failure.
  **Built 2026-12-18, PR #297 (with 100.12).** The harness's own unlogged Alt tap in `bring_to_front` explains
  the input WH1 showed with the cursor still; actions now carry `tick` and `fronts`. Two or more foreign input events make
  LIVE_INTERRUPTED: CTB2 has 18; WH1, WH2, SA1, CTB3 and seven more runs have 0. `record` refuses such a log. 24 mutants
  caught. The owner left the `<id>-R2` question to Claude (2026-12-18: "I'll leave that for you to decide"): `live-queue` stops
  at an interrupted group without checkpointing it, so the next run of the queue gives that group a fresh id (`<id>-R2`); there
  is no replay within the same run, so nothing re-runs blind. Merged 2026-12-18 (#297, through #308). Follow-ups: one clean
  `probe-group live` on Test1 (LIVE_DONE, `tick` and `fronts` in `actions.json`); duel runs judged too; LIVE_INTERRUPTED in
  the machine-local live-triage and live-run skills.
  **Proven live 2026-12-25:** the AB-FSF-20261225 runs ended LIVE_DONE with no interruption, 0 seconds away, and `tick` and `fronts` in their
  actions files, on code that judges foreign input.
  Status: DONE 2026-12-25 (#297)
- 100.11 **Revive passes the target's exact build to the gameVersion fixer** (owner 2026-12-18: "yes"). RC9 and RC10 share
  the 0.98.5a base, so revive left both Wide Horizons mods at RC9.
  **Built 2026-12-18, PR #296 (awaiting merge; stacked on #292).** The check returns early on a shared base, so the fixer never
  ran. Revive now runs the fixer as a build stamp after its rounds, as `retarget` does, only for an exact RC target, an older
  RC of the same base, the fixer approved and `--apply` (`revive_version.py`, `tests/test_revive_build_stamp.py`; 11 mutants
  caught). Not yet run on the Wide Horizons workspaces. **Owner to rule:** the archived WH Core 1.5.1e still declares RC9;
  restamp it (`restore-from-done`, revive, `archive --refresh`) once #296 merges, or leave it.
  Status: DONE 2026-12-18 (#296)
- 100.12 **A JVM crash report stays in the run's logs.** The live launch sets `-XX:ErrorFile` to the run's logs folder, so
  `hs_err` never lands in the core behind the junction. The verdict names the problematic native frame (CTB3:
  `StarsectorPrepatcherOpenAL.dll`).
  **Built 2026-12-18, PR #297.** `-XX:ErrorFile=../logs/<TESTID>.hs_err_pid%p.log` through the game's JAVA_TOOL_OPTIONS; the
  verdict names the problematic frame and the top Java frame. Only a real crash proves where the file lands.
  Status: DONE 2026-12-18 (#297)
- 100.13 **archive's hint for a stale baseline names the workspace path.** It suggested `baseline-accept
  Station.Augments-2.4.3+bf.1`, which answers "has no baseline to accept"; the path form works.
  **Built 2026-12-18, PR #294 (awaiting merge).** The hint quotes the workspace path; `baseline-accept` given a folder with no
  `working/` says to give the path. `ArchiveGateBaselineTests`; both changed lines mutated and caught.
  Status: DONE 2026-12-18 (#294)
- 100.14 **`revive --target 0.98.x` writes the literal `0.98.x` into `gameVersion`** (found building 100.11, not fixed). The
  normal finding path takes the target text as given; a wildcard target should leave the declared version alone.
  Status: DONE 2026-12-18 (#296)
- 100.15 **CI red on every PR since 2026-12-17: CPython 3.15.2 and later keep a source zip entry's flag bits.** Translation's
  jar rewrite passed the source `ZipInfo` to `writestr`, so `test_translation_conformance`'s `jars/test.jar` differs from the
  shared fixture in the UTF-8 name flag. **Fixed by #287** (2026-12-17, CI green; merge it first, then rebase the rest).
  #298, opened 2026-12-18 for the same failure, was a duplicate and is closed.
  Status: DONE 2026-12-18 (#287)
- 100.16 **Group lines a member's acceptance cannot reach.** `probe_record` gives a campaign-layout line to a mod only when
  the group has one member. In WHC1 (WH Content with WH Core), the dark-star, Hybrasil Echo and `mod-systems` lines went to
  the group, so neither workspace's `probe_accepted.json` applied and WH Content cannot be recorded. Attribute a `type:`
  line to the mod that defines that body type, and a `system:` line to the mod whose code creates the system. Otherwise let a
  member's acceptance of the exact `check|subject` cover a group line. Then record WH Content from WHC1.
  Status: DONE 2026-12-18 (#303)
- 100.17 **A helper cache entry that is not a folder ends the scan.** `bytecode._helper`'s
  `mkdir(parents=True, exist_ok=True)` raised FileExistsError on Test1's locked, pending-delete
  `%TEMP%\bridgeforge-helpers-exxec\bytecode\<digest>` (8 suite errors, 2026-12-18). An unsafe cache folder already
  degrades to "helper unavailable" (`helper_cache.helper_directory`); this OSError should too. Separately, the suite under
  `test_guard` still used the system temp folder with TMP and TEMP exported from Git Bash; find out why.
  Status: DONE 2026-12-18 (#305)
- 100.18 **RC8_BEHAVIOUR row ids collide across open PRs.** #275, #279 and #295 each append rows to the end of the same
  table (RC8-63 to RC8-71), so the second to merge conflicts there. Reserve ids when an item starts, or keep rows as
  fragments the way the changelog does.
  **Built 2026-12-24:** `roadmap-lint`, which CI runs through its test, fails when two rows have one id: settling the merge conflict by
  keeping both rows was the way it could go unseen. The conflict itself stays: rows are added about once a week, too few for fragments.
  Test: `tests/test_roadmap_lint.py`.
  Status: DONE 2026-12-24 (#385)
- 100.19 **done-audit skips flat archives.** `done_audit.archived_root` accepts only a `Done/<Mod>/` holding one mod folder (beside
  `original/` and `workspace/`). 188 of 354 archives keep the mod's files at the top (CTB 0.5.7c, Wide Horizons 1.5.1e), so
  done-audit reported them NO_MOD_ROOT and checked nothing in them (2026-12-18: NO_MOD_ROOT 193, CLEAN 11, STALE 149). Found
  running #295's precondition, which therefore covered only the 161 nested archives (2656 findings before and after, none
  moved). Fix the root rule, then redo #295's comparison over all of Done/.
  Status: DONE 2026-12-18 (#302)
  #295's comparison redone over all of Done/ with the fix (348 of 354 archives audited; 6 have no mod_info.json): 11345
  findings before and after, 12 moved one for one from `data-class-reference-missing` to `rule-command-not-provided` in four
  flat archives (CTB Stellar Convenience Store, Sephira Labs 1.1 and 1.2, XVP), no acceptance lost.
- 100.20 **The other archive readers and the flat folders.** The 188 flat folders 100.19 made readable were not written by
  `archive`: none has `ARCHIVE_NOTE.md`, `workspace/` or a queue workspace, 183 have no zip, and some mods sit there in two
  versions (AI Tweaks 2.2.10 and 2.2.11, PatchLib 1.1.0 and 1.1.2). `target_impact._mod_folder` reads them;
  `finding_stats._archived_copy`, `restore-from-done` (`workspace_tools._shipped_folder`) and `corpus_releases`
  (`Done/*/*/mod_info.json`) do not. The owner rules first whether they are archives or stray copies; that also sets the
  denominator for 104.1's coverage share and how many groups 95.11 smokes.
  Owner 2026-12-19: "Safe to ignore for now." Nothing in Done/ moves; 104.1 reports such folders as a named by-rule skip.
  Status: PARKED (owner 2026-12-19: "Safe to ignore for now")
- 100.21 **`record --accept` splits a group without 100.16's attribution.** `probe_record.group_report` gives a group's
  campaign-layout lines to their owner (`_layout_owners`, `_accepting_member`, #303) and skips the `class-sweep|all-classes`
  summary, but `group_accept.split_uncovered` decides who is left out through `_key_owner`, which knows neither. In
  RC10-WHC1 (2026-12-19) WH Core's uncovered classes left it out, its `mod-systems` and `system:Hybrasil Echo` lines then had
  no owner, and the whole group stopped instead of recording WH Content alone. Give `_key_owner` the same attribution as
  `group_report` (one function both use), with a test built on WHC1's lines.
  Built 2026-12-19 (#313): `probe_record.LineOwners` is the one attribution `group_report` and `group_accept._key_owner` share;
  a summary key belongs to the member owning every line it summarises. `tests/test_group_accept.py` replays WHC1's lines (before:
  the three keys stop the group; after: only WH Core is left out). Open: a layout line covered only through
  `live_accepted.jsonl` still stops a group.
  Status: DONE 2026-12-19 (#313)
- 100.22 **Three jar-call rules for RC10: `Misc.getOfficerSalary` twice, `BaseSalvageSpecial.setExtraSalvage`** (owner
  2026-12-19: "Yes"). Better Colonies, Content Unlocking Missions and DME each call one of them; the evidence is the RC8, RC9
  and RC10 `starfarer.api.zip` sources and 0.9.1a's from jaghaimo/starsector-api commit 12408ff. (a) RC8's
  `getOfficerSalary(PersonAPI)` is gone on RC9 and RC10: a NoSuchMethodError. (b) `getOfficerSalary(PersonAPI, boolean)` still
  links, but its boolean went from `mercenary` to `checkIfInPopulatedSystem` (RC10 Misc.java 4511). Better Colonies'
  `bc_sleeper` passes true, so at a colony a mercenary's salary shows about 20 times too low. (c) 0.9.1a's static
  `setExtraSalvage(CargoAPI, MemoryAPI, float)` is `addExtraSalvage` with the same descriptor. "add" merges where "set"
  replaced, which is the same on DME's fresh memory. The instance `setExtraSalvage(CargoAPI)` became `addTempExtraSalvage`
  and is left alone. All three are REVIEW.
  Built 2026-12-19: three `jar_call_rewrites.RULES` under `jar-call-signature-changed`.
  - **(a)** It writes `(p, Misc.isMercenary(p), false, false)`, RC8's formula and the source twin's, with a new `static:`
    appended value (DUP the last argument, call the static method). The brief asked for `(p, false)`. That form now means
    checkIfInPopulatedSystem (x0.1 for an `$inactive` officer), and rule (b) would match it again on the next scan or fix
    run. `bc_sleeper` makes both calls in one class.
  - **(b)** It appends `false, false`. A new meaning gate opens only when the target's `starfarer.api.zip` names that
    boolean something other than `mercenary` (`api_sources.parameter_names`; no zip, no rule). It also opens only for a
    mod whose author declared a build before 0.98.5a (`mod_made_before`: original/'s mod_info first, as working/ may be
    stamped; nothing declared, no rule). The finding is tier `auto`, and a mod made for 0.98.5a means
    checkIfInPopulatedSystem (independent review). The scan now also reports calls that link but changed meaning
    (`meaning_changed_calls`); its jar walk skips an unreadable jar and an oversize class.
  - **(c)** A rename through the new `rename-method-call` helper action, which builds a fresh constant pool so the old
    Methodref is gone. `RENAMED_METHODS` takes descriptor-keyed entries (`renamed_method`), and relink's source rename
    counts arguments for them (`rename_source_calls`).

  Tests: `tests/test_jar_call_salary_salvage.py`. The rewritten classes run under `-Xverify:all`, a rescan is clean, and a
  second fix run finds nothing. The meaning gate opens on neither the absent zip nor the old name. The rename leaves the
  instance form alone. A mod declaring 0.98.5a keeps its two-argument call, and an unreadable jar does not stop the scan.
  The validator and the descriptor-keyed renames are tested too. Thirteen mutants, all caught. Open: `target-impact`'s
  next steps see only linkage problems, so a jar whose only hit is the meaning call does not list this fixer; the source
  twin (`signature_rewrites`) has no author-version gate.
  Both closed 2026-12-23. `target-impact` lists `jar-call-signature-changed` for such a jar (`meaning_calls`) and
  reads it as REVIEW rather than CLEAN; the review line stays, since a static import or a method reference is beyond the fixers.
  `gene impact` gives the review line only: a banked gene does not say which build its author declared. The source twin rewrites
  the two-argument call only in a mod whose author declared a build before 0.98.5a (`MEANING_SINCE`, `mod_made_before`): it
  used to rewrite a mod made for 0.98.5a too, whose call means the new thing. The author's build is also found for an archive and
  for an escalation's or recipe trial's copy (independent review: those copies are stamped with the target, and went silent). Tests: the last two in
  `tests/test_jar_call_salary_salvage.py`.
  Status: DONE 2026-12-23 (#317, #378)
- 100.23 **Relink a return-type-only call in the bytecode, without source** (owner 2026-12-19: "Yes"). `relink` recompiles
  from shipped or decompiled source. FSF ExtendPack's `aEP_BurstDissipate` and `aEP_SoftfluxDissipate` are Kotlin with a
  member named `const`, which Java cannot express, so the decompiled source fails (`<identifier> expected`). Both call
  `TooltipMakerAPI.addImageWithText(F)V`, which RC10 declares as `(F)Lcom/fs/starfarer/api/ui/UIPanelAPI;`.
  Built 2026-12-19: `bytecode/bytecode_relink.py`, a fallback of `relink` for the classes whose source is missing or whose
  jar the source route left NOT_PATCHED. The source row stays in the result, marked `superseded_by: bytecode`.
  - **Gate (`relink_plan`).** It is read from the target core, not the finding's truncated candidates:
    - a method call whose old return is void;
    - exactly one core method of that name with the same parameters, returning a value and resolving from the owner;
    - every invoke of the method has its kind (static or not, interface or class owner; `ClassInfo.static_methods`).
    Anything else refuses the class, including a non-void return changed to a subtype, which would need the class
    hierarchy to prove.
  - **Helper.** `relink-return-type` calls the new descriptor and pops the value (POP, or POP2 for long and double).
    Frames are unaffected, and the helper's javadoc gives the argument. A class that still names the old method afterwards
    (a method handle) is refused.
  - **Approval and install.** REVIEW, under the same `jar-linkage-unresolved` approval revive's relink uses. The jar is
    written by `jar_patch.install_jar_classes`, the install path `patch-jar-class` already used, extracted for both.
  Tests: `tests/test_bytecode_relink.py`:
  - the classes are relinked with no source, and with source that does not compile;
  - the calls sit in a loop, a branch and a try, run under `-Xverify:all`, and are followed by `pop`/`pop2` in javap;
  - every other jar entry is byte-identical, and a rescan is clean;
  - each refusal: a parameter change, a non-void return, two candidates, a constructor, a field, a static method that
    became an instance one, and a surviving method handle;
  - a jar fixed partly from source and partly in bytecode ends RELINKED, as its dry run said (independent review).
  - a bytecode helper that cannot build or run raises BytecodeUnavailable, which revive reports as a fixer that could not
    run (104.6) and `relink` exits 1; it is never a class with nothing to do.
  Thirteen mutants, all caught. Applied 2026-12-19 to FSF ExtendPack's two classes: only those two jar entries changed,
  javap shows the new descriptor followed by `pop`, and the JVM links both with `-Xverify:all`. Open: a non-void return
  changed to a subtype is refused, and method access is not checked (the core index records none).
  **Closed 2026-12-25 (owner 2026-12-25: "yes to all").** No mod needs a non-void return changed to a subtype today; it is refused, not guessed.
  Status: CLOSED (rare remainder until a mod needs it, owner 2026-12-25)
- 100.24 **`src-to-jar`'s proof refused jars an older javac built** (owner 2026-12-19: "follow your recommendation"; found
  running the RC10 queue revive's decision 5 from White_Legion, #327). Dry runs against the copied 0.7.2a/0.8.1a/0.95.1a cores
  refused all eight mods; Tore-Up-Plenty, Gensoukyou-Daze, Neutrino Nostalgia and Polaris-Prime were refused only because
  the proof compared `javap -c -p` text with just `#N` stripped. A Java 7 javac and JDK 25's (release 8) number the
  constant pool differently, so constants past 255 load with `ldc_w`, later offsets shift and javap's padding moves; with
  those normalised their 16 refused classes were identical. Arkships (4 of 7 classes differ), Tritachyon (real drift),
  AI-War (src imports a package neither src nor jar has) and Traverser (needs Capture Crew) stay refused for real reasons.
  Built: `src_to_jar.layout_free_javap`: offsets become instruction ordinals, branch/switch/exception-table targets the
  ordinal they land on (an offset inside an instruction stays raw and never matches), `ldc_w`/`goto_w`/`jsr_w` read as
  their short forms, padding collapsed before `//` only (constants kept verbatim). An independent review then found three
  false PASSes already in main's proof, fixed here: `#\d+` was stripped from the whole line, so `"#123456"` and
  `"#654321"` (colours) compared equal (now only the operand's indexes and an `InvokeDynamic #N:` bootstrap index go);
  javap printed cp1252 on Windows, so two same-length CJK strings, or 'é' and 'ê', compared equal (now
  `-J-Dstdout.encoding=UTF-8`); a javap that failed printed nothing on both sides, which compared equal (now
  `SrcToJarError`). javap also runs with `-constants`, so `static final` values count. Still unseen by `javap -c`: a
  lambda's or method reference's target (BootstrapMethods), annotations, generic signatures. Re-run on Test1 with this
  code: the four PASS, the other four refuse as above. Tests: `tests/test_src_to_jar.py` `LayoutFreeJavapTests` (a moved
  branch, switch case or handler range, a changed constant or opcode, spacing in a string or declared constant, a `#`
  string all still differ) and `JavapTextTests` (real javac: non-ASCII and `#` strings, `static final` values, an
  unreadable class raises); the existing proof tests pass unchanged.
  Status: DONE 2026-12-20 (#333)
- 100.25 **An archive's note points at the revival report for a changed jar, but the reason is elsewhere.** Found 2026-12-21
  archiving Outer Rim Alliance: `ARCHIVE_NOTE.md` says "At least one jar differs from the original: see the revival report for
  how it was rebuilt and tested", but its revival report never names `jars/ORA.jar`. The change is explained in
  `working/reports/ESCALATION_REVIEW_SHEET.md` (three VERIFIED null-guard escalations) and in the workspace's
  `reports/SHIPPED_CHANGES.json`, and `Done/` keeps neither. Proposed: carry `SHIPPED_CHANGES.json` into the archive and
  name each changed jar's recorded reason in the note.
  Built 2026-12-21: the note's changed and added lines each name their reason, read through `audit_shipped` (fixer backups,
  jar patches, REVIVE.json, the escalation ledger, carried records, SHIPPED_CHANGES.json), one line and cut at 300 characters,
  or "no recorded reason". The jar sentence says the reasons are beside each jar, or names any differing jar without one. The
  count sentence `master_log` reads is unchanged. `SHIPPED_CHANGES.json` is copied to the archive's `workspace/`;
  `restore-from-done` puts its per-file entries back in `<ws>/reports/` (where the audit reads it, not `working/reports/`),
  without the `live`/`baseline` waivers, which spoke about the archived workspace. Archives written before this (including
  the 2026-12-21 RC10 batch's, which ran on the code before it was pulled) keep the old note.
  Review fixes, the same day (no CRITICAL or HIGH): each restored entry is bound to the restored file's SHA-256, and the audit drops
  a bound entry once its file changes (a retarget's relink would otherwise inherit the archived reason); a malformed record no
  longer raises from the audit or the note; a jar past the listed lines is named as one without a reason; an entry without a
  reason reads "no recorded reason", not "None"; a reason's own "live-validated" text cannot be read as the note's live date.
  Tests: `tests/test_archive_reasons.py` (10, including archive -> restore -> audit and a rebuild after restore); 19 mutants, all
  caught.
  Status: DONE 2026-12-21 (#347)

**99. Standing rules reassessed against live evidence (owner 2026-11-27).** A standing fixer dropped weapons that did not fit
their slot, on the belief that the game could not use them; a live test showed it keeps and fires them. Owner: "Ok this is
significant and we may have to check other rules and reassess them. Ontop of reversing this rule for already revived mods."
Rule from now on: a fixer runs without asking only when an RC8-NN row (a live run, a log or javap) shows the game fails without
its change.
- 99.1 **Done 2026-11-27.** **The variant slot rules.**
  - Proven on RC9:
    - RC8-56: a weapon larger than its slot is kept and fires;
    - RC8-57: a weapon of the wrong type is kept and fires;
    - RC8-58: wings beyond the bays are kept in the variant, and only as many launch as there are bays;
    - RC8-59, the campaign side:
      - the game's own fit check says these weapons do not fit;
      - NPC fleets are refitted by the game's inflater to fit slots, OP and bays, whatever the file holds;
      - a player's ship keeps the author's loadout across a save and reload.
  - The owner's rulings: "Keep as authored" for size mismatches, then the same for type mismatches and for extra wings.
    "Re-approve it" for `variant-weapon-slot-missing`, a Fatal when the ship is drawn (RC8-17).
  - Test1's three approvals of 2026-09-29 were withdrawn by script (98.23 h), and slot-missing was re-approved with ruling
    `Rc189b0071e40`. `docs/BUG_CLASSES.md` LOA-VAR-01 is corrected. The revive skill carries the rules.
  Status: DONE 2026-11-27
- 99.2 **The withdrawn rule, reversed in archived mods.** Owner: "Start now", then "Retarget all 20 to RC9".
  - Inventory (read-only, Test1's `Done/` against the RC9 core). BridgeForge made about 160 of the archives; the other 193
    folders in `Done/` are mods as downloaded. 22 archives lost entries to the withdrawn rule: 40 weapons (5 for size, 35 for
    type) and 47 wings. The wings are counted as a multiset, so a repeated wing cut from a list counts.
  - Every affected variant file differs from the author's only by those removals, so it comes back whole.
  - 3 removals of weapons in slots the hull lacks stay (RC8-17).
  - The 17 archives validated on RC8 read CLEAN for RC8 -> RC9 (`target-impact`: 0 breaks, 0 relinks, 0 review); the 3 on
    RC7 read CLEAN for RC7 -> RC9.
  - Order: a pilot of three through to a report, then the rest. Then groups are live-tested and re-archived with `+bf.N`.
    Anything not live-tested stays staged.
  - The per-archive list names mods, so it stays on the machines (`bridgeforge-state/reassess-20261127/`).
  - The owner's "20" was the count before wings were counted as a multiset. The recount added two archives made for RC8
    (22 in all: 19 made for RC8, 3 for RC7), handled under the same ruling. They were not in the `target-impact` run above.
    A second run over their RC8 archives the same evening read CLEAN too, so all 19 RC8 archives read CLEAN for RC8 -> RC9.
    Both are among the 15 re-archived below.
  - **15 of the 22 re-archived 2026-11-27.** All 22 were restored and bumped. 15 reached UNATTENDED_DONE with an RC9 report;
    the other 7 are blocked by checks added since they were archived (below).
    - The 15 ran live on both machines (JDK 25 + Fast Rendering + Prepatcher, RC9; 7 runs; every one LIVE_DONE, no Fatal).
      They were recorded and archived on Test1; each earlier archive is in `Done/_replaced-2026-11-27/`.
    - The done check passed for all 15:
      - every restored variant is byte-identical to the author's;
      - the build is RC9 and the version carries `+bf.N`;
      - no variant is listed as changed.
    - Owner rulings on the way:
      - "Accept when unchanged": a probe line or caught exception is accepted with a written reason when the files involved
        are byte-identical to the archive and the game carried on. One WARN-level caught exception came from a mod's own
        CSV loader.
      - One mod's two missing weapon rows: "Archive as authored". `javap` showed the only code naming them never runs.
    - Two of the 15 archives rested on an acceptance the owner had not given:
      - one carried from a standing acceptance that was a session decision, not the owner's;
      - one `class-sweep` acceptance under the owner's setup-dependent rule. The rule has three conditions: the other mod
        was not enabled in the run; the mod declares or integrates with it; and the class loads in a run where that mod
        is enabled. The third was shown only from the code, not in a run.

      Asked "accept" or "re-check" for each, the owner answered "Accept" (2026-11-27). The ruling is quoted in both
      workspaces' standing `probe_accepted.json` entries. The archives in `Done/` are unchanged.
    - The 7 blocked are staged only, never archived. Each is blocked by one or more of these:
      - `undeclared-library-dependency` agent packets (4 of the 7);
      - a `declared-library-unreferenced` decision;
      - `system-generation-unguarded` (code tier);
      - `faction-known-lists-missing` packets;
      - `saved-object-holds-market-ref` (to inspect);
      - `mission-variant-not-defined` (a decision).
  - Two gaps found on the way.
    - Queued with 98.23 (d), the carry item: `restore-from-done --for-retarget` builds the new workspace from the archive's
      shipped copy and leaves the old one's records in `_stale-<date>/`. Lost that way:
      - the standing `working/reports/probe_accepted.json`;
      - everything the shipped-copy audit reads: fixer `.bak` backups, `scratch/` jar-patch and work-file records, the
        escalation ledger, `REVIVE.json`, `SHIPPED_CHANGES.json`.

      So every retargeted archive came back unexplained. On 2026-11-27 these were carried by script, each from the stale
      record and only for byte-identical files. Restore should carry them itself.
    - Queued as 98.23 (m): `probe-group record --accept` stops the whole group when one member has an uncovered line. On
      2026-11-27 the way through was `accept` per workspace with `--accept-findings`.
  - **Closed 2026-12-23** (owner: "Approve all but 4"). The RC10 pass archived the 7 as well. Read-only check of all 22 in `Done/`:
    each reads LIVE_VALIDATED for 0.98.5a-RC10; every shipped variant equals the author's, compared also with the `original/` of
    each earlier archive in `Done/_replaced-*`, where the cuts still show; and a scan of each shipped copy against the RC10 core
    reports no `variant-weapon-slot-missing`, so none of the restored weapons is the RC8-17 Fatal.
  Status: DONE 2026-12-23
- 99.3 **Every other standing rule, by evidence** (an audit of the code, docs and tests, spot-checked).
  - *Proven needed:* `faction-known-lists-missing`, `procgen-planet-row-missing`, `procgen-mod-body-leak` (if the author
    meant it), `jar-linkage-unresolved`, `rules-csv-curly-quote-unreadable`, `variant-weapon-slot-missing`.
  - *Proven unneeded (kept as authored):* slot mismatches and extra wings (99.1). Over-budget variants are proven to load
    (RC8-06: RC8 ships 12 of its own over budget).
  - *The data-format fixers, now tested* (DATAFMT-BOOT-0985a-20261127; RC8-60 to RC8-62). Owner 2026-11-27: "I will
    follow your recommendations on what to do as I can't imagine these would effect any mods significantly."
    - `csv-fullwidth-number`: needed, because full-width digits read as 0 (RC8-61). The standing fix stays.
    - `data-file-not-utf8`: needed for JSON files, where the byte becomes U+FFFD (RC8-60), and, since 2026-12-07, proven
      needed for CSV files too (RC8-63). The game decodes every file as UTF-8. In descriptions and rules every CP-1252 byte
      except 0x91/0x92 then shows as an apostrophe (`caf` plus CP-1252 0xE9 read `caf'`, an em dash read `'`). In a CSV a mod reads
      through the API it stays U+FFFD. A mixed file keeps its valid UTF-8 text, and so does the fixer. The standing fix stays.
    - `csv-row-extra-columns` and `csv-missing-design-type-column`: change nothing the game reads (RC8-62). Their standing
      approvals are withdrawn on Test1, and the findings are accepted as authored (the revive skill). Already-archived
      changes stay: they alter nothing the game reads.
    - The space-before-quote case misleads only BridgeForge's own CSV reader (Python's csv), not the game. Queued: read
      such rows the way the game does, and stop flagging them.
  - `mod-info-game-version-inexact`, settled 2026-12-07 (RC8-64): the launcher drops a mod whose major version differs
    (`0.97a-RC11` on RC9: not tickable, removed from the saved enabled list at start), so the fix is needed there. For
    `0.98a` or `0.98a-RC*` on 0.98.5a the launcher only warns and keeps the mod enabled: there the fix is a label. A direct
    start loads every one. The check's explanation ("the launcher unchecks a mod whose base version differs") is wrong for
    the second case. **Done 2026-12-07** (owner: follow the advisor; option A, kept small): one id, tier still `auto`, so `revive`
    and the retarget still write the target version, a same-major one now as a version stamp (like `+bf.N`), not a fix 99
    proves needed. The check moved to `scan/scan_game_version.py` (scan_libraries was at the 800-line ceiling; re-exported
    there), where `_game_major` splits as the launcher does; a different major is
    `high` and names the launcher's refusal, a same-major one is `low` and called a label (both REVIEW, evidence
    `major:differs`/`major:same`). Tests: `test_rc8_carrier_procgen_checks` `ModInfoAndShadowingTests` (major high, same-major
    low for `0.98a`/`0.98a-RC8`, `0.98.5a-RC3` on RC9 not flagged, the major split).
  - *Still assumed:*
    - `shippable-work-file`: hygiene, and the game never loads those files. It stays.
  - *The code fixers, settled 2026-12-08* (RC8-65 to RC8-70: javap by three parallel read-only agents, then one scratch-mod
    boot, BF993/BF993B-0985a-20261208, below):
    - `jar-call-signature-changed`: **needed** (RC8-65; all three rules open on RC9 throw `NoSuchMethodError`). It stays.
      RC9 itself changed no descriptor (RC7 -> RC9 api-diff); the rules matter for RC8-era mods revived now.
    - `target-interface-method-missing` (loose scripts): **needed** where the game compiles the script, because Janino
      refuses the class outright (RC8-67). Not needed for a script a jar class shadows, which is never compiled.
    - `jar-interface-method-missing`: needed **only for a method something calls** (RC8-66: the class loads; the call
      throws). Every contract method but `AutofireAIPlugin.getTargetMissile` is called by RC9. It stays at tier `code`.
    - `nexerelin-corvus-mode-import`: needed **only for a script the game compiles** (RC8-67: Hiver's `modPlugin` yes,
      UAF 0.8.4c1's unreferenced `UAFGen.java` no); the rewrite is equivalent from `onNewGame` on (RC8-69).
    - `undeclared-library-dependency`: **not needed by the game** (RC8-68: plugins run in name order whatever is declared,
      and all jars share one class loader). The declaration only makes the launcher tick the library and refuse a mod
      whose library is missing; `probe-group install` relies on it. Its text ("does not enable it first") is wrong.
    - The campaign lookup guards (`hard-coded-campaign-system-reference`/`-entity-reference`): the game returns null for a
      missing id (RC8-70), so the guard is inert when the id exists and turns a Fatal into a skipped method when it does
      not, which depends on the setup (a random sector, a total conversion), not on the build.
    - **For the owner** (recommendations first; no code changes until the rulings):
      1. `undeclared-library-dependency`: keep it standing for the launcher's tick-and-refuse and the harness (recommended:
         cheap and it never changes what the game loads), or make it a decision? Either way its text is corrected.
      2. Lookup guards: keep them unasked only for ids no file of the mod defines (`external-or-core-unresolved`), and
         accept the ones the mod defines or creates in the same file as authored (recommended), or keep them as now?
      3. Narrow two checks to what the game compiles (recommended): `nexerelin-corvus-mode-import` and
         `target-interface-method-missing` only for scripts the game compiles (registered, under `plugins/`/`world/`, the
         `modPlugin`, or named by one of those), and never for a jar-shadowed script.
      4. Whether an `AbstractMethodError` in combat is Fatal or caught: a duel-runner combat run (98.23 j) would show it.
         Not needed to keep `jar-interface-method-missing` as it is; wanted only if the owner wants it auto-applied.
  - 451 more archived variants changed by other rules (OP trims, merges with the reference build), mostly in four total
    conversions: to reassess after 99.2.
  - *The space before a quote, 2026-12-24:* a row whose only oddity is a space before an opening quote gives no finding now; the game
    reads it as written (RC8-62 b). It must read, with that space dropped, as exactly the cells the game's reader gives.
    Over 42,134 CSV files in `Done/` and `In operation/`, three rows are such rows: Star Lords' `commands.csv` 16 and 17 and
    LOST_SECTOR's `descriptions.csv` 191. BridgeForge's other CSV readers still read those rows wide and stay as they are: only
    a value after such a field would be misread. *Independent review, same day, fixed:* rows were judged by id, so an earlier row
    with the same or a blank id hid a spilled one (the older bare-quote check had this fault too); each row is now judged by its
    own line. Tests: `test_a_space_before_an_opening_quote_is_no_finding`,
    `test_a_row_is_judged_by_itself_and_only_a_harmless_space_is_silent`.
  **Closed 2026-12-25 (owner 2026-12-25: "yes to all").** Question 4's combat run is only wanted if `jar-interface-method-missing` is ever to apply by itself. The
  archived ordnance trims were reversed in 92.20, and the wings and slot weapons in 99.2 and 104.28.
  Status: CLOSED (question 4 not needed as the rule stands, owner 2026-12-25)
- 99.4 **Experiments queued** (rig-only scratch mods, never recorded; the harness is the duel runner's, 98.23 j):
  - **Done 2026-11-27:** the campaign: NPC fleet autofit (`DefaultFleetInflater`), save/reload, and the game's own fit
    verdict (`WeaponSlotAPI.weaponFits`) for the 99.1 cases and an over-budget variant (RC8-59, SLOTCAMP-SR-0985a-20261127).
    Not tested: the refit screen's handling when a player edits such a ship;
  - **Done 2026-11-27:** start-up tests of the data-format cases, run as one scratch mod read back through the API
    (RC8-60 to RC8-62).
  - **Done 2026-12-07 (Test1, live testing opened by the owner that morning):** a CSV mixing UTF-8 with CP-1252 bytes,
    read through every loader (RC8-63), and the launcher's handling of four mismatched gameVersions (RC8-64). Runs
    DATAFMT2-0985a-20261207 (launcher start; it stopped at the launcher after the launcher had saved the mod list, because
    the harness's Play click does not work with the Fast Rendering launcher: to look at) and DATAFMT2B-0985a-20261207 (direct,
    SMOKE_PASS). Both ran after the idle gate; the rig was restored afterwards. Harness in Test1 `bridgeforge-state/exp-99-4-20261207/`.
  - **Done 2026-12-08 (Test1):** the code fixers. Three read-only agents worked through javap of RC7, RC8 and RC9, plus
    RC9's own Janino offline, for the six findings in parallel; then one boot of four scratch mods (`zz-bf-993*`, built by
    `bridgeforge-state/exp-99-3-20261208/build.sh`: one class linked against RC8's API, two compiled against stub copies
    of the old interfaces, a loose script, and three mods for plugin order). BF993-0985a-20261208 settled order,
    interfaces and Janino (RC8-66 to RC8-68). Its three reflective calls were refused by the game's sandbox
    (`SecurityException: File access and reflection are not allowed to scripts`, diagnosed from the log), so
    BF993B-0985a-20261208 called them directly: `NoSuchMethodError` for all three (RC8-65). Both SMOKE_PASS after the idle
    gate; the rig was restored, keeping another experiment's disabled `zz-bf-sa-shunt-check`. Run with the new
    `bridgeforge-rule-experiment` skill, whose `restore` was fixed on the way to remove only the folders it installed.
  - Still to run, if the owner wants them: the launcher's display (a picker screenshot) and a combat run for an
    `AbstractMethodError` in `onHit` (99.3 question 4).
  Status: DONE 2026-12-18 (#275) (refit screen not tested live)

**98. The 0.98.5a-RC9 hotfix (owner 2026-11-25).** The owner installed RC9 over RC7 on White_Legion and asked for it on
Test1, then for a check of what the roadmap and the workflow need. Owner rulings the same day: "Yes, bump to RC9", "Port all
four", "Finish on RC7, re-bank later" (the gene bank), and "Live testing is ok for now if need be while working".
- 98.1 **Done 2026-11-25.** **RC9 on Test1, beside RC7.** Installed silently (NSIS, `/S /D=C:\Games\Starsector-0.98.5a-RC9`)
  from the owner's installer; the core reports 0.98.5a-RC9. RC7 stays at `C:\Games\Starsector-0.98.5a-RC7`: White_Legion no
  longer has it, and it is the old core of the comparison and the build the gene bank (94.G3) was described against.
  White_Legion's registry now names RC9 as the target (`target set`).
  Status: DONE 2026-11-25
- 98.2 **Done 2026-11-25.** **Catalogue, RC7 -> RC9** (`target-impact` over Test1's `Done/`, the `bridgeforge-catalogue`
  skill, about 5 minutes): 350 archives, CLEAN 346, BREAKS 4, RELINK 0, REVIEW 0. Every break is a call into obfuscated game
  internals the hotfix renamed; no public API member changed for any archive.
  - Neutrino Corporation 1.8.9+bf.1: `combat.systems.return.advanceEvenIfPaused` and `.fire` (its drone system AI).
  - Station Augments 2.4.3+bf.2: `combat.ai.system.oO0O.o00000(...)`, `loading.specs.M.createSystem` and `createSystemAI`.
  - Wide Horizons 1.5.0 and 1.5.1a: `loading.specs.b.o00000` (two archives of one mod).
  Status: DONE 2026-11-25
- 98.3 **Done 2026-11-25.** **The target moves to RC9.** `target-bump C:\Games\Starsector-0.98.5a-RC9\starsector-core --from
  ...RC7...` on Test1 recorded RC9 (previous RC7) and made it the target; White_Legion's registry names it too.
  - *api-diff, RC7 -> RC9:* no class, method or field removed; 5 public classes changed, by additions only:
    `FleetEncounterContext`, `BaseGetCommodityBarEvent`, `BaseSubmarketPlugin`, `WeaponSpecAPI`, `Misc`.
  - *Its catalogue* (`bridgeforge-state/targets/0.98.5a-RC9/` on Test1) covers `Done/` and `In operation/`: 578 mods,
    CLEAN 572, BREAKS 6. The six are the four archives of 98.2 plus the working copies of Neutrino Corporation and Station
    Augments. 358 CLEAN mods use one of the 5 changed classes; the catalogue lists them first for live tests.
  - CLAUDE.md "Target", the README, the revival guide, `docs/LOCAL_HANDOFF.md`, `docs/ROADMAP_STATUS.md` and the revive
    and catalogue skills name RC9. `retarget` was not run: the CLEAN archives need no change (the owner's question said so).
  Status: DONE 2026-11-25
- 98.4 (M) **Port the four.** Approved ("Port all four"). Neutrino Corporation and Station Augments were ported to RC7 with
  the hand tools of 96.14 (`scratch/rc7-remap/` in their workspaces): the same tools map RC9's names. Wide Horizons is ported
  once; the 1.5.0 archive moves to `Done/_replaced-<date>/` if 1.5.1a supersedes it. Then `+bf.N`, a live run on an RC9 rig,
  and the archive on the owner's word. The renames recurring at the next build are the evidence 96.14 asked for.
  **Progress 2026-11-25** (owner the same day: "Finish live testing then pause. I will need to update prepatcher/FR etc.";
  then "continue roadmap work outside of live testing. May have to update some of these mods to more current versions"):
  - *Neutrino Corporation 1.8.9+bf.3, READY_FOR_LIVE_TEST.* RC9 restored RC8's `combat/systems/F` for RC7's
    `systems/return`; reversing the RC7 port's two constants gives a class equal to the author's original byte for byte.
    target-impact RC7 -> RC9 CLEAN. `retarget --apply` bumped it to +bf.2 itself and a hand `bump-version` made +bf.3 (+bf.2
    is unused; `retarget` bumps, so nothing should bump after it). Live run RC9NC-LIVE-0985a-20261125: LIVE_STUCK. The game
    reached the main menu, then closed cleanly about 8 s later: no exception, no dialog, a normal JVM exit. The harness had
    not acted yet (its actions log is empty; it waits 20 s at the menu before the first click), so neither its click nor
    Neutrino is shown to be the cause. StarsectorPrepatcher 0.18.8 failed open, as on RC7. Next, after the owner's rig
    update: a vanilla-only smoke on the RC9 rig, then the run again.
  - *Station Augments 2.4.3+bf.3, READY_FOR_LIVE_TEST.* RC9 renamed four game classes it uses and the methods of two game
    interfaces: `systems/return` -> `systems/F`, `specs/M` -> `specs/do`, `ai/O0O...` (256 characters) -> `ai/D`, `ai/F`
    -> `ai/G`. Of `G`'s methods, `super(F,D,..)V` -> `o00000`, `super()Z` -> `o00000`, `Ó00000()Z` -> `Object`.
    `system/oO0O.o00000` -> `super`.
    - *Evidence.* RC9's own types (`BasicShipAI.shieldAI` is `G`, `threatEvalAI` is `D`, `Ship.phaseCloak` is `systems/F`,
      `specs/do.createSystemAI` takes `D`), and identical method bodies of `G`'s game implementer `combat/ai/null` in both
      builds.
    - *The tool* (ASM, kept with the evidence in the workspace's `scratch/rc9-remap/`) patched the two shieldShunt classes.
    - *Checks:*
      - linkage and missing interface methods against RC9: none;
      - a JVM load with the verifier on: links on RC9 (the RC7 jar fails, `NoClassDefFoundError: combat/ai/F`);
      - the names it looks up by reflection: unchanged;
      - `compile-check` PASS, target-impact CLEAN; `retarget` made +bf.3.
    - *Record.* `retarget`'s report and changelog line say no change was needed: see 98.10. A second changelog line
      (`mod-changelog add`, Test1) says what was ported. Upstream has nothing newer (2.4.3 is the last release; one later
      commit is unreleased).
    - *What its live run must show.* A passing run alone proves nothing for this port. The RC7 port's safety net catches
      `Throwable` in the shield-shunt hook, so the RC7-ported bf.2 jar would also "pass" on RC9, with the shunt off and only
      a log line to show it. The run must put a station with the shield-shunt augment into combat, and the log must hold no
      error line from `shieldShunt`. (Corrected 2026-11-26: the catch logs only the exception's own text through
      `niko_SA.SA_debugUtils`, so the line to look for names the linkage error, not `shieldShunt`. The shunt check below
      replaces the station battle as the proof of the remapped code; it leaves station modules unproven.)
  - *Wide Horizons: no port needed, an upstream update instead.* The author released 1.5.1b on 2026-11-25 for 0.98.5a-RC9.
    It picks RC9's renamed picker class or the RC8 one by the game's version string (`supportsStarsector0985aApis()`)
    and catches a LinkageError around its music setup; javap shows both RC9 members.
    Taken in as `Wide-Horizons-1.5.1b` and `Wide-Horizons-Content-1.5.1b`. `revive` against RC9 ends ESCALATED (Core 7
    findings, Content 5); the code findings are false positives (98.8, 98.9) or the guarded RC8 fallback. Wide Horizons is
    maintained (three releases in 11 days) and its `Done/` copies are plain upstream folders, not BridgeForge archives:
    keeping it as a plain 1.5.1b copy or taking it through acceptances and a live test is the owner's choice.
  - *Libraries in the RC9 rig:* target-impact RC7 -> RC9 over its `mods/`: 25 of 26 CLEAN; the 26th is the rig's old
    Station Augments, which the next install replaces. Newer upstream versions: LunaLib 2.1.0 ("Updated to 0.98.5a"),
    MagicLib 1.6.1, Nexerelin 0.12.3 ("Update for Starsector 0.98.5a"), GraphicsLib 1.12.2. Wide Horizons Content needs
    Particle Engine, which the rig lacks. Nothing was written into the rig: the owner is updating it.
  **Progress 2026-11-26** (owner: "Resume live testing and continue"; later the same day: "pause live testing unless computer
  idle for a good amouunt [sic] of time"). The 30 minutes are a reading of "a good amount", not a number the owner
  gave: a live run starts only after Test1's desktop has had no input for 30 minutes, checked right before each run. The
  harness's own clicks reset the idle timer, so a second run needs a new check. Lifted the same evening (owner: "Lets
  remove the if idle then live test rule for now. Go ahead and live test until paused again."): live runs need no idle
  check until the owner pauses them. No run is recorded or archived: that waits for the owner.
  - *The rig as it stood.* Fast Rendering 1.0.2rc1 and StarsectorPrepatcher 0.18.8 were unchanged. Prepatcher fails open on
    RC9, as on RC7, so every run below ran unpatched. Upstream: Prepatcher 0.18.9 (2026-11-20) names 0.98a-RC8 and
    "0.98.5a-RC8", not RC9, and says each release supports the latest validated 0.98.5a RC. Fast Rendering 1.0.2 and
    1.0.4rc1 exist. Which versions the rig takes is the owner's call.
  - *The 2026-11-25 menu exit did not reproduce,* in three runs, each LIVE_DONE (main menu, campaign, one combat round):
    - RC9VAN-A: the probe alone with an empty config (vanilla filler fleets), plain JDK 25;
    - RC9VAN-B: the same with Fast Rendering and Prepatcher;
    - RC9NC-LIVE2: the Neutrino group exactly as on 2026-11-25 (same mods, versions and launcher).
    Read-only checks of the 2026-11-25 run found no cause:
    - the harness sends nothing during its 20 s wait at the menu, and its window watcher only reads titles and takes
      screenshots;
    - the game logged no exception, and the JVM printed its exit summary, which is consistent with an orderly exit rather
      than a crash or a kill;
    - no crash file was written.
    The cause stays unknown.
  - *Neutrino Corporation 1.8.9+bf.3: live PASS on RC9* (RC9NC-LIVE2): FATAL 0, MOD-ERROR 0. One warning: 3 of 31 planned
    hulls never deployed, the three whose only variant is empty. The RC7 archive run (P962NC2-LIVE-0985a-20261119) had 17 of
    31, so the warning is not new. The ported class is `Neutrino_FighterDroneSystemAI`, the AI of the `neutrino_rotte`
    system that the fighters Floh, Gepard Eins and Gepard Drei carry. Five Neutrino carriers in the battle launched
    wings, and their variants carry Gepard Eins or Gepard Drei wings (jackhammer2, theend, hildolfr and piledriver Gepard
    Eins; unsung Gepard Drei). The game loaded the class at startup, and the run's stdout and stderr hold no linkage error.
    So the ported AI was loaded and drove deployed fighters; whether it fired is not logged. Archiving waits for the owner. The rig has been staged for other
    groups since, so recording this run needs its group re-staged, or a new run.
  - *Station Augments 2.4.3+bf.3: standard live PASS on RC9* (RC9SA-LIVE): FATAL 0, MOD-ERROR 0. It shows the same five
    class-sweep failures (its console commands need the Console Commands mod) and the same "Invalid augment id:
    SA_defensePlatforms!" line as the RC7 archive run SA-SR3-20261119. The shield shunt did not run: augments apply only
    in a campaign battle at a station whose market holds them (`scripts/effectApplierScript`).
  - *The shunt check: PASS on bf.3, and the control fails it.* It is a rig-only mod, kept with its source in the workspace's
    `scratch/rc9-remap/shunt-check/` and never shipped. In the probe's mission it calls `shieldShunt.applyInCombat` on one
    enemy AI ship whose AI is `BasicShipAI` and whose shield is front or omni. Then it logs, once a second, whether
    `BasicShipAI.shieldAI` still holds SA's wrapper (`shieldShunt$applyInCombat$testValTwo$1`, which implements RC9's
    `combat/ai/G`), and whether `SA_KKdamper`, the system the wrapper's advance method drives, has run.
    - *Pass:* the wrapper is installed, the ship's phase-cloak system is `SA_KKdamper`, the ship stays alive with the
      wrapper for at least 20 s, the damper is active for at least a second, and no linkage error is logged.
    - *Control first:* the same run with the RC7-ported bf.2 jar must fail the check, to show that the check can fail.
    - *Why it is built this way:* the swap only runs on Windows and when the AI is a `BasicShipAI`; otherwise SA skips it
      without a log line. SA calls `getId()` outside its try block, and the id is set late, so the check sets one first. It
      compiles against the public API and SA's jar only, and reads `BasicShipAI.shieldAI` through SA's own
      `ReflectionUtils`.
    - *What it does not cover:* station modules, since the target is a ship.
    - *Control, RC9SA-SHUNTCTL-0985a-20261126* (the RC7-ported bf.2 jar in the rig copy): SA logged
      `NoClassDefFoundError: com/fs/starfarer/loading/specs/M`. The target, an enemy Hammerhead, kept the game's own
      shield AI (`combat.ai.interface`); the wrapper was never installed, and the shield rose and fell under fire.
    - *Port, RC9SA-SHUNT-0985a-20261126* (bf.3): the wrapper was installed, with `SA_KKdamper` in the phase-cloak slot.
      The ship stayed alive with the wrapper for 56 s, the damper was active for 12 s in four bursts, and the shield never
      rose, since the wrapper drives the damper, not the shield. No linkage error was logged. Probe report PASS (FATAL 0,
      MOD-ERROR 0).
    - Both runs' check lines are kept in `scratch/rc9-remap/shunt-check/` (`<run>.evidence.txt`).
  - *Station Augments' save-reload gate on RC9, not passed.* Its RC7 archive run (SA-SR3-20261119) was a save-reload run,
    and gate `bf-strag-station-augments` rests on it; SA's `+bf` plugin exists for saving. RC9SA-SR-0985a-20261126
    (the same solo plan, `--save-reload-after-days 3`) ended LIVE_STUCK at new-game. The campaign started, then 15 s later
    the game saved, returned to the main menu and exited in order, with no probe check between. The harness had sent
    its last input 15 s before the campaign started, and the probe logged no save of its own. Test1's last keyboard or
    mouse input came shortly after the exit, while the harness sent nothing, so a person at the desktop is possible but not
    shown. (Corrected 2026-11-26: this said "5 s after"; the time was taken before the check's own SSH steps.) During that
    save, SA's `+bf` plugin logged `BF-SA-PATCH|save|detached=35`, so its save-time detach works on RC9.
  - *After the idle gate was lifted, 2 of 2 runs failed; the 6 runs before it, on a quiet desktop, passed.*
    - RC9SA-SR: above.
    - RC9NC-LIVE3-0985a-20261126 (Neutrino's fresh run, before the archive the owner approved): LIVE_STUCK at
      combat-round-1. A main-menu click opened Load Game instead of the mission list, and the next clicks loaded a save
      (98.11).
    - *Evidence of a person at Test1:* idle checks saw input at about 15:47, 16:45 and 17:32, and 0 s idle at 18:12. A
      5-second input recorder run at 18:14, with no game running, logged the cursor moving and another window in front.
    - *Owner, about 18:15:* "Wait until Test1 is idle (Recommended)", that is about 10 minutes without input before each
      run, with the input recorder alongside (98.13). The gate then saw Test1 in use at every check from 18:47 to 19:47
      and launched nothing.
  - *Owner rulings, about 18:15:* Neutrino: "Fresh run, then archive"; Station Augments' save-reload: re-run once; the
    rig: "Match my RC8 install"; Wide Horizons and UAF: "Both are active", so neither is revived (the owner's rule for
    active mods).
  - *Paused, about 20:05:* "Pause live testing temporarily." The queued Neutrino and Station Augments runs wait.
  - *The rig, updated about 20:05 (not a live run):* Fast Rendering 1.0.3, Prepatcher 0.18.9, LunaLib 2.1.0, MagicLib
    1.6.1, Nexerelin 0.12.3 and GraphicsLib 1.12.3, copied from the owner's RC8 install. Before copying, the library folders
    were checked for edits made after unpacking; there were none. The old versions moved to `_addons/retired-20261126/`,
    nothing deleted. The rig-local setup script now reads the FR and Prepatcher versions from their archives; the JDK 27
    launcher was rebuilt from the new files. Prepatcher's 16 checksums match, and rig-doctor passes apart from its usual
    warnings. Prepatcher 0.18.9 names no RC9, so it is expected to fail open there too.
  - *United Aurora Federation:* the author released 0.8.4c1, which declares 0.98.5a-RC9. The archive (0.8.4c,
    live-validated 2026-11-17) is CLEAN on RC9. UAF's own master version file names 0.8.4c1 as the latest release (it
    still says starsectorVersion 0.98a-RC5). UAF is active, so it is not revived.
  - *Owner 2026-11-27,* answering "Archive Station Augments bf.3?" and "Wide Horizons 1.5.1b and UAF 0.8.4c1: take the
    upstream updates?": "Yes, yes". Same message: "J28 setup on white legion for now then later we can mirror to test1 as
    usually white legion is updated sooner. Pause live testing temporarily but continue everything else at your
    recommended order." Live testing was paused on both machines (`live pause`, 98.16) and checked: no gate loop, no
    BridgeForge task, no java on Test1.
  - **Station Augments 2.4.3+bf.3 archived 2026-11-27** from RC9SA-SR2-0985a-20261126 (`probe-group record --accept
    --archive --refresh --observe-exit`): New Game, save, reload after 3 days, both halves LIVE_DONE, report PASS, on the
    RC9 rig with the libraries of 2026-11-26. The run predates 93.29, so it binds only to the rig's current probe config:
    SA's group was re-installed exactly as the run had it (`install 1 --plan PLAN-962e.json --also-enable
    starsector_prepatcher --save-reload-after-days 3`), and the config hash matched the run's manifest (`41dc3083...`).
    The shield-shunt port is proven for ships (RC9SA-SHUNT; its control failed as expected); station modules are unproven,
    and the note says so. bf.2 moved to `Done/_replaced-2026-11-27/`.
  - **Wide Horizons 1.5.1b in `Done/` 2026-11-27,** as a plain upstream copy like the ones before it (WH is maintained upstream,
    so it is not revived). The Core and Content folders come from the intakes' `original/`, not `working/`, which `revive
    --apply` had changed. Both are byte-identical to the owner's installed 1.5.1b (41 and 186 files). The four raw copies of
    1.5.0 and 1.5.1a, which break on RC9 (98.2), moved unchanged to `Done/_replaced-2026-11-27/`, with a README.
  - **United Aurora Federation 0.8.4c1: not swapped in yet.** The archive (0.8.4c) is live-validated and CLEAN on RC9, so it
    stays in `Done/` until 0.8.4c1 passes a live run. Compared file by file (2026-11-27), 0.8.4c1 is 0.8.4c plus player
    portraits in `player.faction`, a version bump in `mod_info.json` and `uaf.version`, and 16 junk files intake strips. It
    still has both problems the 0.8.4c revival fixed with approved fixers. One is the curly quote in a `rules.csv` dialog
    cell (`rules-csv-curly-quote-unreadable`). The other is `UAFGen.java` importing Nexerelin's `SectorManager`
    (`nexerelin-corvus-mode-import`; every loose script compiles at startup, so it fails without Nexerelin). Next: stage
    0.8.4c1 as a workspace with the same fixes, then a live run when live testing resumes, then `--archive --refresh`.
  - **Closed 2026-12-23** (owner: "Approve all but 4"). The last two pieces came with the RC10 pass: Neutrino Corporation
    1.8.9+bf.4 and United Aurora Federation 0.8.4c1+bf.2 were archived live-validated on 0.98.5a-RC10 (changelog fragments of
    2026-12-22).
  Status: DONE 2026-12-23
- 98.21 (S) **Mikohime Java 28 on White_Legion's rig: built, not proven.** Owner 2026-11-27: "J28 setup on white legion for
  now then later we can mirror to test1 as usually white legion is updated sooner". The owner's RC8 install runs Mikohime
  Unofficial Configurator v0.8.1 with jdk-28+24 (`28-beta+24-ea`). Neither of its documents names a game version, and its
  last entry (2026-10-15) predates 0.98.5a.
  - *Built,* by the machine-local `bridgeforge-state/live-wrappers/setup_j28_miko.py`:
    - White_Legion's `In operation/_rig-0985a`, whose `starsector-core` is a junction to the RC9 install.
    - The JDK copied to `In operation/_rig/jdk-28+24` (422 files, SHA-256 manifest beside it).
    - Prepatcher 0.18.9 with the RC9 rig jar (98.14); the stock agent is in `_addons/`.
    - Fast Rendering 1.0.3 and its resource-cache agent in `fast_rendering/`.
    - Mikohime's files from its zip in `mikohime/`. They match the owner's install file for file, apart from the
      configurator's own files and the optional OpenAL add-on, whose installed DLL equals the zip's.
    - `run-j28-miko.bat`, which is never the default.
  - *The arguments are the owner's `Miko_Simple.txt`,* changed only where a path would reach the read-only install through
    the junction:
    - logs to `../logs`, and `-XX:ErrorFile` there too;
    - `fr.jar` and the cache agent from `../fast_rendering`, and the cache in `../fr-resource-cache`.
    RC8's and RC9's stock classpaths are identical, so Mikohime's jar swaps carry over unchanged: Janino and
    commons-compiler 3.0.12, jcraft-jorbis, log4j 3 with disruptor, its XStream 1.4.21 fork, and its own lwjgl, jinput,
    lwjgl_util, jaxb and txw2, with matching natives.
  - *One deliberate difference:* the rig's log config goes to the console and the file, at the game's own levels. The
    owner's "Reduced" config logs to a file only and silences the loading and rules loggers, but the harness reads the game's
    console output.
  - *Checked:*
    - JDK 28 accepts every argument (`java @args -version`, the agents left out; exit 0, none refused);
    - every file the arguments name exists;
    - no `--enable-preview` (88.24);
    - `rig-doctor`: isolation, licence-key presence and the Prepatcher RC9 table PASS. It fails only for the missing
      `enabled_mods.json` and probe: no group is installed yet.
  - *Not proven:* live testing is paused. Its runs are a different class of evidence from the game's own launcher: Janino and
    XStream are not the game's.
  - *Next:* mirror to Test1's rig with the same script, then a vanilla smoke and one group run when live testing resumes.
    Test1's memory may need a smaller heap than the owner's 10 GB.
  **Proven on White_Legion 2026-11-27** (owner: "yes accept then run live testing on white legion. When complete re-run the last
  few revived mods under combination of J28, FR, Prepatcher"; then "we can probably take less care with J28 runs and just run
  everything together in batches then dig deeper if issues arise"):
  - WLJ28VAN-B, vanilla plus the probe: LIVE_DONE. The manifest says Java 28, Prepatcher was CLEAN with 63 patches on 41
    classes, and the console log config let the harness see the main menu.
  - J28A-SR, Zorg V18+bf.11 and UAF 0.8.4c1: LIVE_DONE with two combat rounds, and the save-reload LIVE_DONE through
    Mikohime's XStream 1.4.21 fork. Only `systems` differs (RC8-41). Report: zorg PASS; uaf only its accepted weapon lines.
  - J28B-SR, Station Augments bf.3 and Neutrino bf.3: LIVE_DONE, the reload too (only `systems` differs). Report: both PASS;
    3 of 32 Neutrino hulls were undeployed, as on Test1.
  - J28BATCH-SR, all four mods together: LIVE_STUCK at combat round 2, after the main menu, the campaign, the save and round
    1. The battle did not start after the Play click, nor after its one retry, though the screenshot shows the probe mission
    selected with its order of battle loaded. Round 2's normal maps loaded in about 2 s at 366.7 s; the game sat at the
    mission screen from 264 s. *Cause open* (an unstarted round-2 click) until its action timeline is compared with
    J28A-SR's passing round 2. It is not a J28 crash: no exception, no Fatal.
  - The J28 runs are never recorded: Mikohime's Janino and XStream are not the game's, so they are another class of
    evidence.
  **Owner 2026-12-23:** "I personally always play with FR, prepatcher, java28 and mikoheimes launcher. I understand this will need
  separate live testing but we can park that until we are complete in everything else." So this is work to do last, not optional:
  the owner's own play set-up. When it starts: set the launcher up again for RC10 with the owner's current Mikohime, JDK 28, Fast
  Rendering and Prepatcher, find the cause of J28BATCH-SR's stall, then run the archived mods in groups with a save and reload.
  Its runs stay a separate class of evidence from the JDK 25 rig's.
  Status: PARKED (owner 2026-12-23: after everything else, then live-test the owner's own Java 28 + Mikohime set-up on RC10)
- 98.5 **Done 2026-11-25.** **Repoint the 0.98.5a rigs.** `_rig-0985a`'s `starsector-core` links to RC9 (RC9's launcher,
  `vmparams` and `jre` equal RC7's); `rig-doctor` isolation and launcher_prefs PASS. `_rig-genes` stays on RC7: the gene
  bank is on RC7 until 98.6.
  Status: DONE 2026-11-25
- 98.6 (M) **Re-bank the gene bank on RC9**, after 94.G3 slice 2 completes on RC7 (owner: "Finish on RC7, re-bank later").
  The bank holds one build (`checked_build`), so this is a second bank or rebuild learning one core per build: decide when
  it starts.
  Recommendation 2026-12-18 (94.G4, #304): restate for RC10 with one bank folder per build. 94.G4's gene impact RC7 -> RC10
  found all 228 genes CLEAN, pilots P1-P4 included, so the re-bank needs no fixer; a per-build folder keeps RC7's bank (the
  build 94.G3 described) intact beside the RC10 one, where a multi-build rebuild would change every gene record at once.
  **Done 2026-12-23, for RC10, one folder per build** (owner 2026-12-22: "yes, proceed with that order", whose fifth step was
  the RC10 bank in its own folder). `Genes-0.98.5a-RC10/` on Test1, built with `gene bank rebuild --bank` from the RC7 bank's
  own `sources.json` (20 sources; only `build` changed) in 83 minutes, with other tests running beside it.
  - *Result:* 415 records, 0 refused, 0 problems; `gene bank verify` exit 0; ROOT `e3d6a005...`. The RC7 bank is untouched
    (ROOT `0f1c4f9c...`; the SHA-256 of `ROOT`, `entries.json` and `index.json` equal before and after).
  - *Compared, record by record:* the same 20 sources and anchors, the same licence and needs, and the same 593 payload
    hashes. Every record differs in `build`. 166 also differ in their manifest, by the donor's `+bf.N` version since the RC7
    build, and three of those in more: Bultach's custom start and one variant, and Tania's combat plugin, described from
    `In operation/<mod>/working`, which no longer holds `src/`. Their classes are the same bytes, now with the reason
    "compiled only"; the source is still in each mod's `original/`. They now equal the archive's genes, so there are 225
    manifests instead of 228.
  - *What it shows:* describing against RC10 changes no gene, as 94.G4's impact check predicted. It is not a boot.
  - `/Genes-*/` is gitignored like `Genes/`: a bank holds other people's files.
  Status: DONE 2026-12-23

Found during 98.4 (2026-11-25), added under the owner's standing instruction to keep adding findings (2026-11-16):
- 98.7 **Done 2026-11-25.** **target-impact and the linkage check miss a removed supertype.** Station Augments' anonymous AI class implements
  the game interface `combat/ai/F`, which RC9 renamed to `G`. Neither tool reported it. `linkage.unresolved_references` reads
  only member and class constants a method uses, and `missing_interface_methods` skips a class whose supertype it cannot
  find ("a library could implement anything"). The class fails at load with `NoClassDefFoundError`. Check every game-package
  superclass and interface of a mod class against the new core, report it as BREAKS with the class named, and treat a
  supertype present in the old core but absent in the new one as a removal, not as an unknown library.
  *Sweep 2026-11-25, read-only* (every jar under Test1's `Done/` and `In operation/`, 766 jars): 8 jars name a game
  supertype RC9 lacks. Seven are copies of Station Augments (archives, `_replaced` archives, a patch folder). The eighth is
  the archived Fast Rendering 0.6.8: its own `combat/ai/admiral/G`, which replaces the game's class, implements
  `combat/oooO` (its class file lists it among the interfaces, not as the superclass; read 2026-11-25, corrected from
  "extends" 2026-11-26). The rig uses Fast Rendering 1.0.2rc1, which has none. So the RC9 catalogue missed no other mod through a
  removed supertype. It still cannot see an obfuscated member that resolves under the same name on both cores but means
  something else on the new one: that needs the body comparison of 96.14 (`bodymatch.py` in Station Augments'
  `scratch/rc9-remap/tool/`). Fast Rendering is not judged by the linkage check at all: its agent adds the accessor
  methods it calls at run time.
  *Built:* `linkage.unresolved_references` reports each mod class's superclass and interfaces. A `com/fs/` supertype that
  the core, the mod's own jars and the provider jars all lack becomes a `supertype` problem.
  - *Order:* it is added after the references, so an existing finding's first evidence line, part of an accepted
    finding's key, does not change.
  - *No double report:* a missing superclass was already reported as the `class` problem of the constructor's `super()`
    call, so only an owner no `class` problem names is added. In practice that is the interface case.
  - *Consumers:* `target-impact` marks the mod BREAKS and writes "extends or implements `<class>`, which the new core
    lacks"; the scanner's `jar-linkage-unresolved` evidence reads `<class> [supertype missing]`; `relink` lists it as a
    port.
  - *`relink` now refuses* a workspace with such a class (NEEDS_PORT), as it already did for a missing superclass: a
    class that cannot load needs a hand port first.
  - *One text form:* `linkage.reference_text` is the text of a problem for all three. `jar_batch`'s port list is now dotted.

  Tests:
  - `tests/test_jar_linkage.py` `RemovedSupertypeTests`:
    - a removed interface is reported, after the references, and a removed superclass only once;
    - a JDK interface, a mod-defined game-package class and a library-provided one are not;
    - a game-package interface no jar provides is reported;
    - the scan's evidence names it, and `relink` lists it as a port.
  - `tests/test_target_impact.py` `test_a_game_supertype_the_new_core_lacks_breaks_the_mod`: BREAKS, the report line and
    the hand-port step. A copy ported to the new interface is CLEAN, with the interface listed as newly resolved.

  Eight mutants are all caught: the check removed, provider jars ignored, the `com/fs/` filter dropped, the de-duplication
  removed, supertypes put first, "calls" in the report, the scan's marker dropped, and the old port text. An independent
  review found that the first draft's ordering would have changed accepted findings' keys, a missing superclass was
  reported twice, and one assertion could not fail; all three are fixed. Acceptance, against RC9's real jars with this
  code: Station Augments' RC7-ported jar reports the call to `oO0O.o00000` and then the supertype `combat.ai.F`; the
  RC9-patched jar reports nothing.
  Status: DONE 2026-11-25
- 98.8 (S) **settings-key-missing: a key the mod sets before it reads it, or reads under a catch.** The scanner raised four
  packets for Wide Horizons 1.5.1b, naming 15 keys, and none is a real miss (javap over the whole jar):
  - 14 keys (`coreWorldScale`, `constellationSize`, ...) are written by the same jar with `SettingsAPI.set*`, from its
    LunaLib settings, before it reads them with `getFloat`/`getBoolean`;
  - the 15th, `campaignSecondsPerDay`, is in no settings file, vanilla RC9's included. Wide Horizons reads it inside a
    try/catch that falls back to the unconverted value.

  A key the same jar writes, or reads only inside a catch, should not be reported as missing.
  **Done 2026-11-26.** The rule as built: a key written in the mod's jars, or in a loose script the game runs, counts as
  defined. The order of write and read is not checked, and a source's try/catch is not read (no case yet). Every uncertain
  case counts as a miss: a wrong exemption hides a crash, while a missed one costs only an acceptance.
  - *Evidence* (javap of RC9's `StarfarerSettings`, 2026-11-26):
    - `setFloat`/`setBoolean` put the key into the settings JSONObject `getFloat`/`getBoolean` read;
    - every getter rethrows a missing key as `RuntimeException(JSONException)`, and `JSONException` is a checked
      `Exception`, so only a handler of RuntimeException, Exception or Throwable can catch it.
  - *Writes:* `settings_keys.javap_writes` counts a write only when the stack proves it. Between `getSettings(); ldc
    String key` and the setter, the instructions must leave exactly one value and take nothing from below it
    (`_only_adds_one_value`).
    - So `setFloat(key("x"), v)`, `setFloat("x".concat(y), v)` and a getter nested in the value name no key.
    - A value with a branch, or an instruction the model leaves out (`i++`'s `iinc`), is a missed write.
    - The value must be boxed right before the setter (`Float.valueOf`, `Boolean.valueOf`, `Boolean.TRUE/FALSE`, a new
      Float or Boolean). A Float from a call, a cast or a map may be null, and a null write makes the next read throw:
      the getter's cache holds the null.
    - Writes are typed: `setFloat` covers `getFloat` and `getInt`, `setBoolean` covers `getBoolean` (javap: a boolean read as
      a float misses its cache and fails in `JSONObject.getDouble`).
    - Only jars `mod_info.json` lists count, since a leftover jar never loads.
    - `source_writes` counts only `Global.getSettings().setX("key", <literal>)`, and the scan takes it only from a loose
      script under `data/` whose package matches its folders and whose class no jar defines: a bundled `src/` tree never
      runs, and a jar class wins over its loose copy.
    - The scan gathers every write before it filters any read.
  - *Catches:* `_caught` reads the exception table the way the JVM does.
    - The first row in order that covers the call and catches RuntimeException (a RuntimeException, Exception, Throwable
      or `any` row) decides.
    - Its handler is followed through gotos to a return (caught) or an `athrow`; a conditional branch, a loop, the end or
      a call is undecided, which counts as not caught. The exceptions are logging, building the message and a `java.lang`
      exception's constructor; `catch (Exception e) { fail(e); return 0f; }` throws from inside `fail`.
    - After an `athrow` the thrown class is unknown, so only a Throwable or `any` row can be the next stop.
    - A `JSONException` row never counts; a finally that returns swallows, as in Java.
  - *Review* (independent, same day): the first version took a `goto` in a handler for a swallow, used any covering row
    instead of the first, read writes from bundled sources and took the first literal as the key. It suppressed all five
    reads of a javac-compiled probe, where four crash. All of this was rebuilt as above.
    A second independent review of the rebuild found that a handler calling a method that throws counted as a return. It
    also found that writes were untyped, took null-able values, came from unlisted jars, and came from a loose script whose
    package does not match its folder. All are fixed as above, and its javac probes joined the fixture.
  - *Acceptance:*
    - A stub of Wide Horizons 1.5.1b's jar, `mod_info.json` and `settings.json`, against RC9: 17 findings naming the
      15 keys on main, 0 on the branch. The jar writes 51 keys, including the 14; `campaignSecondsPerDay` and four of
      its own keys are read under `catch (Throwable)` with a return.
    - A sweep of Test1's `Done/` (351 archives, this check alone) with main's code and then the branch's (both before
      and after the review's rework): 53 findings in 10 archives become 20 in 7. Nothing new appears.
    - The 33 dropped are Wide Horizons 1.5.0 and 1.5.1a (16 each, the same keys) and Detailed Combat Results 5.4.2's
      `DetailedCombatResults_UseReportedDamagesOnlyV1`, read in `UseReportedDamagesOnly()` under `catch (Throwable)`
      that returns false.
  - *Tests* (`tests/test_settings_keys.py`; real javac shapes in `tests/fixtures/settings_keys_javac_shapes.txt`, sources
    included):
    - `ReadsUnderACatchTests`:
      - the real `toDays` listing under Throwable, RuntimeException and Exception rows;
      - no try, `JSONException`, a finally that rethrows, and rows ending at or starting after the call;
      - a rethrowing wrapper; a branching handler; a finally that returns; one method's table not leaking into the next;
      - the javac shapes that crash: ordered catches, try-with-resources, a try or a synchronized block in the catch,
        `throw new Error(e)` past `catch (Exception)`, a first handler that branches;
      - the javac shapes that swallow: a plain return, a goto to a return (also with the next handler's `athrow` right
        after it), and a rethrow an outer `catch (Throwable)` returns from;
      - the second review's javac shapes: a call that throws on the handler's path, a rethrow after the catch, a finally
        into a subclass catch, `catch (Error)`, a multi-catch of subclasses, sibling catches, a switch in the handler;
        and the swallows: a finally into `catch (Throwable)`, a labelled break, a synchronized block inside it;
      - a handler that loops.
    - `SettingsWritesTests`:
      - both of Wide Horizons' setter shapes, a getter nested in the value;
      - receivers that are stored, passed on, returned by another call, or given a non-literal key;
      - the javac shapes: `key("x")`, a branching value, `.concat`, `new Float(...)`, a void call before the setter,
        `i++`;
      - anchored source writes; which sources are loose scripts; one jar's reads and writes from one listing.
      - the second review's write shapes: boxed, constant and computed values are written; casts, map values and a Float
        from a call are missed;
      - a source write with a non-literal value or another receiver, and a loose script whose package and folder differ.
    - Three scans:
      - a loose script setting its own key;
      - a jar's write covering a loose script's read, typed (`getInt` reads a float write, `getFloat` not a boolean one);
      - an unlisted jar's write, and writes in `src/` and in a loose script a jar class shadows, defining nothing.
  - *Also:* `jar_reads` became `jar_settings` (one javap launch per jar gives reads and writes), and its duplication
    baseline entry is renamed with it.
  - *Mutation check:* 35 mutants through `mutate_batch.py`, all caught at the final commit.
  Status: DONE 2026-11-26
- 98.9 (S) **data-class-reference-missing ignores a dependency's jars.** Wide Horizons Content's `rules.csv` commands
  (`WHStartBarEventDialog`, `WHStrangeM2Cmd`, ...) are classes in its dependency Wide Horizons Core's jar, under the
  `ruleCommandPackages` entry `org.widehorizons.rulecmd`. The scanner looked only in the mod's own jars. Resolve rule
  commands through declared dependencies' jars and every `ruleCommandPackages` entry.
  **Done 2026-11-26.**
  - *How the game looks a command up* (javap of RC9's `com.fs.starfarer.campaign.rules.A`):
    - its static initializer copies the merged settings' `ruleCommandPackages` entries as written; it adds
      `com.fs.starfarer.api.impl.campaign.rulecmd` only when that key is missing (its `JSONException` handler);
    - `getCommandClass` tries `loadClass(package + "." + command)` for each entry;
    - otherwise it throws "Command [X] not found in packages".
  - *The check:* `scan_references._rule_command_packages` gathers the entries of vanilla's, the mod's and every declared
    dependency's `settings.json` verbatim, since lists add; the vanilla package is the fallback when none lists any. A
    command now resolves when `<package>.<command>` is a class in a dependency's jar. The mod's own classes still resolve by
    simple name, as before. The list is read only when the mod has rule commands and a dependency has classes.
  - *Review* (independent, same day): the first docstring said the vanilla package is always added, and entries were
    trimmed, which the game does not do; both fixed. Packages come from every copy of a dependency and classes from one,
    as the existing helpers already do; left as is.
  - *Acceptance* (Wide Horizons Content 1.5.1b's `mod_info.json`, `settings.json` and `rules.csv`, with Core 1.5.1b as the
    provider, against RC9): main reports 4 MANUAL findings, one per `WH*` command; the branch reports none.
  - *Tests:* `tests/test_dependency_resolution.py`
    `test_a_rule_command_in_a_dependencys_jar_resolves_through_rule_command_packages`:
    - a package listed by the mod, by the dependency, or by vanilla's settings only resolves;
    - an unlisted package, and one listed with a leading space, stay reported;
    - a full class name that is not a rule command is never looked up by its simple name.
  - *Mutation check:* 9 mutants, all caught.
  Status: DONE 2026-11-26
- 98.10 (S) **`retarget` records "no change" after a hand port.** For Neutrino Corporation and Station Augments it wrote
  "`target-impact` found no API, linkage or data change affecting this mod" into the revival report and the changelog,
  although each jar was hand-patched first. `retarget` should take a note, or notice that the working jar differs from the
  last archive, so the record says what was ported. Until then, 98.4 above is the record `archive` must cite.
  **Done 2026-11-26 (it notices; no note option).**
  - *The comparison:* before it rewrites `mod_info.json`, `apply_retarget` compares the workspace with its last archive,
    `Done/<workspace name>`. `changed_since_archive` uses the files `archive` would ship (`copy_drift._collect`: no
    `reports/`, sources or build folders), so a freshly restored workspace compares equal. The CLI looks in
    `<data root>/Done`.
  - *The note* (`retarget_note`), in three cases:
    - files differ: it names up to five, says they were "changed before this retarget", and says `target-impact` found
      "nothing left to change";
    - nothing differs: the old sentence;
    - no archive, or one with no shipped mod folder: the old sentence plus "(no archive with a mod folder to compare it
      with)".
  - *The result:* it carries `changed_since_archive`.
  - *Baselines:* when files differ, the accepted-findings baseline is no longer carried to the new version (95.10's
    re-stamp said "changed only mod_info.json"). Its acceptances may have been given for the files before the hand port,
    and the version stamp cannot tell, so it goes stale for `baseline-accept`. Found by the independent review the same day.
  - *Neutrino and Station Augments:* their records from 98.4 are unchanged; 98.4 stays the record `archive` cites for them.
  - *Acceptance* (read-only, Test1's real workspaces against `Done/`):
    - Neutrino Corporation 1.8.9 lists `jars/NeutrinoJAR.jar`;
    - Station Augments 2.4.3+bf.1 lists `jars/niko_stationAugments.jar`;
    - both also list `mod_info.json`, which their retarget already rewrote (a retarget compares before that write);
    - Armament Collection Station lists nothing and keeps the old sentence.
  - *Tests* (`tests/test_target_bump.py`):
    - `test_a_retarget_after_a_hand_port_names_what_changed_since_the_archive` (a changed, a removed and an added file; a
      restored workspace with its own reports compares equal; a current baseline is carried only when nothing changed);
    - `test_a_retarget_with_no_archive_says_it_was_not_compared` (also an archive folder with no mod folder, and the
      five-file cap);
    - `test_retarget_apply_looks_for_archives_in_the_data_roots_done`.
  - *Mutation check:* 12 mutants, all caught.
  Status: DONE 2026-11-26

Found during 98.4's runs (2026-11-26), queued the same way:
- 98.11 (S) **The main-menu reader can click the wrong button, and nothing checks that the mission list opened.**
  RC9NC-LIVE3-0985a-20261126: after leaving the campaign, the harness clicked (0.660, 0.439) as "Missions". The game then
  listed two saves, which is the Load Game screen. The probe-row, Play, Deploy and Space clicks went into it and loaded a
  save, and the game exited about 22 s later with no harness input.
  - *The reader:* `screen_read.main_menu_target` maps buttons by position, counting from the bottom of a fixed
    eight-button list, and accepts any band count of eight or more. Two extra bands below Quit shift "Missions" onto
    "Load Game".
  - *The missing check:* `to_mission_list` checks only that the main menu went away.
  - *Fix:* accept only the expected count (eight, or nine with Continue); confirm the mission list is up (its layout read
    from the screen) before the row click; otherwise take a screenshot and stop.
  - *Test:* `FakeGame` with extra bands.
  **Progress 2026-11-26: the strict reading is built; confirming the mission list is still open.** Branch
  `fix/98-11-menu-count`.
  - `screen_read.main_menu_target` names a button only from a reading of exactly eight buttons, or nine with Continue.
    `main_menu_present` (eight bands or more) says whether a menu is up at all.
  - The menu helpers moved to `bridgeforge/live/main_menu.py` (re-exported by `live_run`, which was over its 800-line
    ceiling).
  - `main_menu.menu_point` raises `MenuMisread` on a steady reading that looks like a menu (eight bands or more) but cannot
    name the button, rather than clicking a guess. The message tells a misread (not 8 or 9) from a well-read menu without
    the button (Continue with no save). A steady reading of fewer bands (a menu sliding in, another screen) and an unreadable
    screen keep the old behaviour: read again, then click the measured fraction.
  - `click_menu` takes any menu-like reading after its click as "still up", so a misread menu is read again, not left
    behind for the Play click; `_main_menu_shown` likewise counts a misread menu as shown, so the campaign is not left a
    second time onto it.
  - Where it stops: `live_run.drive` ends LIVE_STUCK at the stage in progress with a screenshot
    (`<TESTID>.<stage>-menu.png`) and the actions file; `save_reload_run.drive_reload` ends LIVE_STUCK with a screenshot;
    `duel_run.run_duel` reports it as the run's problem. Nothing is clicked on that menu.
  - *Review (independent, same day):* the first version refused any steady reading that was not 8 or 9, including a
    few bands before the menu settled, and its after-click check still used the strict namer; both fixed as above.
  - *Tests:*
    - `tests/test_screen_read.py` `test_more_bands_than_the_menu_has_give_nothing`;
    - `tests/test_main_menu.py` (6 tests: a reading not yet a menu, a steady misread, an unreadable screen, a menu still up
      after the click, a menu that gives way, the eight-band boundary);
    - `tests/test_live_run.py` `test_a_menu_that_reads_with_extra_bands_is_not_clicked_and_the_run_stops`;
    - `tests/test_save_fingerprint.py` `test_continue_on_a_misread_or_save_less_menu_clicks_nothing`;
    - `tests/test_duel_run.py` `test_a_misread_main_menu_plays_no_duel`.
  - *Mutation check:* 11 mutants, all caught. *Full suite:* 3583 tests, OK (skipped=13); hermeticity PASS. Not yet run live.
  - *Still open:*
    - confirming the mission list is up before the row click (`screen_read.list_rows` reads the list's thumbnails; whether
      the Load Game screen reads differently needs a screenshot of each, which the next refusal will give);
    - eight buttons plus one extra band read like nine with Continue, and nine that lose a band read like eight (band
      spacing, or whether a save exists, could tell them apart);
    - an unreadable capture, or ten unsteady readings, still click the measured fraction.
  **2026-12-24:** every run now keeps a picture of the game's window when the mission list should be up
  (`<TESTID>.mission-list.png`, before the row click), so the check can be written from real pictures.
  **The mission list, 2026-12-24.** After the click on Missions the run waits for the mission screen, known by its Back to Menu and Play
  Mission buttons side by side (`screen_read.mission_list_shown`), and ends LIVE_STUCK at `mission-list` with a picture when it does
  not come. Over the 138 harness pictures on Test1 it recognised the three that show the list and none of the other 135. *Independent review, same day, fixed:* a planet or engine flare
  behind a button hid it; the colour over any scene counts now when the bar starts and ends where a button's does. A Load
  Game screen is not among them. An unreadable screen, or a UI theme's own mission screen, keeps the older clicks. `duel` checks it too.
  Tests: `MissionListTests`, `test_another_screen_after_the_click_on_missions_gets_no_clicks`. Not yet run live.
  **2026-12-25:** 8+1 bands could be told from 9 by even spacing, but none of 62 kept pictures shows the main menu. Every run now keeps
  one (`<TESTID>.main-menu.png`, when the menu reads as up, before the click); the rule waits for a few of them.
  **The spacing rule, 2026-12-25.** Seven runs of the day kept their main-menu picture. In all seven the eight fixed buttons stand 22 to 23
  pixels apart (1280x960) and Continue 30 to 31 above Tutorials, 1.30 to 1.35 times as far. `screen_read.main_menu_spaced` asks for that:
  the last eight even within 15%, a ninth 1.20 to 1.45 gaps above them. Eight buttons with a stray band, or nine that lost one, now end
  the run (`MenuMisread`) and nothing is clicked. In the kept picture, scaled down, the buttons are about 3 rows apart, which the band
  reader bridges, so it finds 1 to 3 there; at full size they are 4 to 5 apart. *Independent review, same day, fixed:* a menu that never held
  still was clicked blind, and a column with a stray band beat one that read right. No good menu was refused in 620 simulated sizes. Tests: `test_a_stray_band_or_a_lost_one_is_not_the_menus_spacing`,
  `test_the_spacing_measured_on_rc10_is_the_menus`, `test_the_right_count_with_another_spacing_is_refused`. Not yet run live.
  **No blind clicks, 2026-12-25.** With a game window there and most of ten readings of it failing, `menu_point` now ends the run instead of
  clicking the measured point; a few failed pictures are read past, and a window that is gone is reported as gone, with the log's last lines. The mission-list check answers no in the same case, under a UI
  theme too. Without a window to read (no geometry) the measured points stay. A screen that reads, but never as a menu, still gets the
  measured click: an unknown theme's menu looks like that. New Game's later fixed clicks are not checked either. Tests: `test_a_window_that_cannot_be_read_gets_no_blind_click`,
  `test_a_window_that_cannot_be_read_after_missions_gets_no_clicks`.
  **The spacing rule, live 2026-12-25:** all three AB-FSF-20261225 runs read the menu with it and opened the mission list.
  **Live 2026-12-25 with #399:** the eight RC10HM-20261225 runs read the menu, opened the mission list and finished. The stop itself did not
  occur; its tests cover it.
  Status: DONE 2026-12-25 (#399)
- 98.12 (S) **`Hands.front()` ignores whether the game came to the front.** `game_click.bring_to_front` returns it, and
  the result is dropped, so a click after a failed foreground lands in whatever window is in front. Record it in the
  actions log, and retry once or stop.
  **Done 2026-11-26 (both: one retry, then stop).** Not yet run live.
  - *The change:*
    - `real_hands.front` returns `bring_to_front`'s answer.
    - `window_gone.checked_front` wraps a `front`: on False it tries once more, and a second False raises
      `GameNotInFront`. None, which test fakes return, counts as in front.
    - `live_run.recording` applies it with its note, so the actions log shows "front failed: ...; trying again" and
      "front failed again; stopping".
    - `save_reload_run.drive_reload` and `duel_run.run_duel` wrap their hands too. The duel sequence moved into
      `_play_duels`, so one handler covers every `front()` call in it (also those inside `click_menu` and `play_probe_combat`).
  - *Where it stops:*
    - `drive` and `drive_reload` end LIVE_STUCK at the stage in progress, with a screenshot `<TESTID>.<stage>-front.png`
      of whatever covers the game; `drive` also writes the actions file;
    - the duel run reports it as its problem.
    - No click, key or scroll is sent after that; the retry's own `bring_to_front` taps Alt once more.
  - *To watch on the first live run* (second review): `GetForegroundWindow() == hwnd` is stricter than "the click lands on
    the game". A game that is visible and uncovered but not the foreground window used to get its clicks; now it stops at
    `new-game`, and its `-front.png` shows the game itself. The check is per sequence, not per click, as before.
  - *Tests:*
    - `tests/test_live_run.py`:
      - `CheckedFrontTests` (4);
      - `test_a_game_that_will_not_come_to_the_front_gets_nothing_more_and_the_run_stops` (it stops at `new-game`,
        whose click is the first to bring the game to the front);
      - `test_one_failed_front_is_tried_again_and_noted`;
      - `test_real_hands_report_whether_the_game_came_to_the_front`;
    - `tests/test_save_fingerprint.py` `test_continue_with_the_game_not_in_front_clicks_nothing`;
    - `tests/test_duel_run.py` `test_a_game_not_in_front_plays_no_duel`.
  - *Mutation check:* 12 mutants, all caught. The duel test gives the run a short battle wait, so a regression that plays on
    fails in seconds.
  Status: DONE 2026-11-26
- 98.13 (S) **A passing run keeps no actions file,** so a failed run has no baseline to compare with (LIVE3 could not be
  compared with LIVE2). Write `<log>.actions.json` for every run.
  - *Also:* the per-second input recorder used for 98.4 (cursor position, whether the game window is in front, the
    last-input tick; no screenshots or titles; kept with Station Augments' `scratch/rc9-remap/`) could become part of
    `probe-group live`. It shows whether a person touched the desktop during a run.
  **Done 2026-11-27.**
  - *Actions file:* `live_run.drive` writes `<log>.actions.json` in a `finally`, for every outcome, a passing run too. The
    reload records its own keys and clicks: `drive_reload` wraps its hands with `recording` (which also applies 98.12's
    `checked_front`) and writes its file the same way. The duel run keeps none (its hands are not wrapped).
  - *Input recorder:* `bridgeforge/live/input_recorder.py` samples about once a second, from Python (user32 through typed
    ctypes calls): the cursor position, the last-input tick, and whose window is in front: `game` (one of
    `live_run.game_pids`, shared with `real_hands`), `other`, `none`, or `gone` when no game process exists. A call that
    fails leaves its field empty; a sample that fails is an `error` row. It writes `<log>.input.csv` with the PowerShell
    recorder's columns, one line at a time with no handle held, after removing an earlier run's file of the same name. It
    takes no screenshot and no window title (owner rule). `running_game` records from the launch until the harness starts
    stopping the game, so every launch has one: live, reload, duel and gene boots. Outside Windows, in the test suite
    (`BRIDGEFORGE_INPUT_RECORDER=off`), or when the file cannot be started, it records nothing; nothing in it can stop the
    run.
  - *In the result:* `LiveResult.desktop` (from `with_evidence`, which also attaches 98.18's Prepatcher summary) gives the
    record's segments (`other 6s | game 305s | ...`) and `away_seconds`: the time the game, once first in front, was not in
    front while its process ran (another window or none, to the end of the record; `gone` is not away). `probe-group live`
    prints a `desktop:` line per launch (the first launch's labelled when a reload follows) and keeps it in its JSON,
    `live-queue` in each row, and the duel run in its result.
  - *Review (2026-11-27):* a takeover kept to the end of the run read clean (the trailing stretch was left out), several
    tests could not fail, a slow process lookup let the thread outlive its block and hold the file open, one failed sample
    ended the record silently, the suite sampled the real desktop, and the ctypes calls were untyped. All fixed; the stop
    order (recorder before `stop_game`), `drive`'s finally and the tick arithmetic held up.
  - *Tests:* `tests/test_input_recorder.py`; `tests/test_live_run.py` `test_a_passing_run_keeps_its_actions_file_too`;
    `tests/test_save_fingerprint.py` `test_the_reload_keeps_an_actions_file_of_its_own`; `tests/test_direct_start.py`
    `test_the_launch_is_recorded_beside_its_log`; `tests/test_duel_run.py` (the duel's desktop record). Mutation check: 17 mutants
    through `mutate_batch.py`, all caught.
  Status: DONE 2026-11-27
- 98.14 (M) **StarsectorPrepatcher for RC9: build its name table ourselves, for the rig only.** Approved (owner 2026-11-26:
  "Build an RC9 table ourselves", over asking the author or waiting). The licence is MIT plus the Commons Clause, so
  modifying it for our own use is allowed; selling it is not.
  - *Why it fails on RC9:* Prepatcher 0.18.9 (2026-11-19, its last release; RC9 came 2026-11-25) writes its patches
    against Windows 0.98a-RC8's obfuscated names and carries one table per other build translating them. It identifies the
    build from `CombatEngine.getResults()`'s return type (`GameNamespaceDetector`). Missing names fall back to themselves,
    so a partial table could patch the wrong class: the class map must be complete.
    *Corrected 2026-11-26 (javap):* RC9 does not "match no table". Its `getResults()` returns `combat/B/D`, which is the
    Linux 0.98.5a-RC8 table's name for that class, so the stock detector loads the Linux RC8 table on Windows RC9.
    Offline, Prepatcher's own native test then stops with unmapped optimizer targets.
  - *Measured* (read-only, 2026-11-26): the author's RC3 table, checked against the real RC3 jars, resolves 2961/2961
    classes and over 99% of members, which validates the check. Against RC9, about half of the class names still exist,
    and most of those were never obfuscated: RC9 is a fresh re-obfuscation of the 0.98.5a code (2962 classes).
  - *Route:* match RC3 -> RC9 (both 0.98.5a, full bytecode on both sides; Test1 has RC3), then compose with the author's
    canonical -> RC3 table (Prepatcher v0.18.8).
    - Score the matcher first where truth exists: canonical -> RC3 against the author's table.
    - Anchors: string constants and unobfuscated names; the Station Augments port's matching tools are a start.
  - *Refuse to ship unless:*
    - the class map is complete and one-to-one;
    - every game name the built agent references is mapped and exists in RC9 with the mapped descriptor;
    - Prepatcher's own namespace tests pass (read its build scripts before running them).
  - *Deliverable:* a rig-only agent jar kept beside the stock 0.18.9 one, recorded as built, not proven. *Done* when a rig
    run's Prepatcher log shows its patches applied, which waits for live testing to resume.
  **Progress 2026-11-26: built, not proven.**
  - *Route taken:* the owner provided the 0.98.5a-RC8 installer, whose jars the author's RC8 table describes exactly. So
    the match ran RC8 -> RC9 and was composed with canonical -> RC8; RC3 served as the scored control.
    The work was a background agent's, re-checked in the main session (hashes, jar contents, the detector change).
  - *The matcher:*
    - Scored RC3 -> RC8 against the author's two tables: 2841/2841 classes, 17853 fields, 28299 methods, none wrong.
    - RC8 -> RC9: 2962/2962 classes and every member, no ties, agreeing with the author's own generator on every row
      the two share.
    - The RC9 table has the RC8 table's row set. It is complete and one-to-one, and every row resolves in RC9's jars
      apart from the JDK-inherited members every control shares.
    - The needed set (94 classes and 216 members the agent names) is all mapped.
  - *Prepatcher's own test:* `NativeNamespaceCompatibilityTest` gives `OK targets=73 patched=72` on RC9 with the rig jar,
    line for line the same as the stock jar on RC8. Its `GameNamespaceSelectionTest` fails on the author's synthetic probe,
    which carries only `getResults()` and is now ambiguous (below). A variant with `getCombatMap()` passes.
  - *The rig jar:* a copy of the stock jar with the RC9 table added and `GameNamespaceDetector` rebuilt. Every other entry
    is byte-identical, and the stock jar matches its release checksum.
    - Adding the table alone would make RC9 match two tables, so the detector breaks a tie by `getCombatMap()`, whose type
      differs in every build. It runs only when more than one table matches.
    - Detection: canonical, RC8 and RC9 each find their own table, and RC3 still fails open.
  - *Not exercised offline:* the agent's start-up and its payload classes inside the game. RC9 also changed one method
    in a patched area (`CommodityOnMarket.getModValueForQuantity`); the patch still applies, but only a live run shows
    whether it still behaves.
  - *Kept locally* (data root, `bridgeforge-state/prepatcher-rc9/`): the table, the jar, the changed detector source and
    the scripts. Nothing is on Test1 yet.
  - *For the owner:* whether to accept the tie-break, and which jar the RC9 rig runs (the stock one loads the wrong
    table there).
  **Owner 2026-11-26 (after "Live testing open"): "RC9 jar, proof run first", tie-break accepted.**
  - *Stock 0.18.9 on RC9, live:* not fail-open. RC9NC-LIVE4 (22:03; a leftover idle gate launched it during the pause)
    loaded the Linux RC8 table and applied `rulesLiteralParser` to `campaign.rules.Rules`. The game died at start-up with
    `NoSuchMethodError ScriptStore.Ó00000(String)`. Never recorded.
  - *The swap:* the rig jar is installed on Test1's `_rig-0985a`, and the stock jar and its old log are kept in
    `_addons\prepatcher-0.18.9-stock-agent\`.
  - *The proof run, RC9PP-PROOF1* (vanilla + probe, FR + the rig jar, behind the idle gate with the recorder): LIVE_DONE.
    - Prepatcher's log: 120 lines, all INFO; 63 patches applied to 40 classes, obfuscated ones among them; no warning or
      error.
    - The game's log: no Fatal or linkage error. Its four ERROR lines also appear in earlier RC9 runs without a working
      Prepatcher.
    - This meets the Done criterion above. Diagnostic, never recorded.
  Status: DONE 2026-11-26

Found during the runs of 2026-11-26 evening, and the owner's go-ahead the same night ("Queue and implement in your preferred
order then continue live testing followed by more roadmap work based on your recommended order"). Order: 98.16, 98.17,
98.15, then the machine-local `live-run` skill, 98.18, 98.13, 98.19, and the `prepatcher-table` skill.
- 98.15 (S) **RC8-25's LunaLib rule names one GraphicsLib version.** `probe_group.lunalib_rule` enables LunaLib by itself
  only when GraphicsLib's version starts with `1.12.1`. The rig now has GraphicsLib 1.12.3, whose `ShaderLib.init` still
  needs `lunalib.lunaSettings.LunaSettingsListener`. RC9NC-LIVE5 (Neutrino, LunaLib not enabled) died at start-up with that
  `NoClassDefFoundError`, from `NCModPlugin.onApplicationLoad`. *Fix:* decide from GraphicsLib's listed jars, whether they
  reference `lunalib/lunaSettings/`, not from the version.
  **Done 2026-11-26.**
  - *The rule:* `probe_group.graphicslib_needs_lunalib` reads the jars GraphicsLib's `mod_info.json` lists. LunaLib is enabled
    by itself when one of their classes names `lunalib/lunaSettings/`, whatever the version. A jar the manifest does not list
    does not count. `--with-lunalib` and `--no-lunalib` keep their meaning.
  - *Evidence:* GraphicsLib 1.12.3's `Graphics.jar` (the owner's RC8 install, read-only) holds `GraphicsLibSettings` and
    `GraphicsLibSettingsListener`, which name that package. RC8-25 in `docs/RC8_BEHAVIOUR.md` now records 1.12.3 and
    RC9NC-LIVE5, and RC9NC-LIVE6 with LunaLib passed.
  - *Tests* (`tests/test_raw_intake_and_lunalib_rule.py`): 1.12.1 and 1.12.3 with the reference get LunaLib; a GraphicsLib
    without it stays advice only; an unlisted jar's reference is ignored.
  - *Mutation check:* 4 mutants through `mutate_batch.py`, all caught.
  - *Review (2026-11-27):* the real 1.12.1 (extracted from its 7z) and 1.12.3 jars both give True. A corrupt deflate stream
    raised `zlib.error` out of the rule and crashed `probe-group install` and `rig-up`. The rule now walks the jars with
    `scan_classfile.iter_class_files_in_jars` (the full suite's duplication ratchet also asked for that), and that shared
    walker's per-entry handler now catches `zlib.error` and `EOFError` too: a corrupt or truncated entry is skipped and the
    rest of the jar read, for every caller. A `jars` value that is not a list is ignored, and Windows separators in a listed
    path are read on every system. Tests: `test_a_corrupt_jar_a_string_jar_list_and_windows_separators`;
    `tests/test_untrusted_input.py` `test_a_corrupt_deflate_stream_is_skipped_and_the_jar_read_on`.
    Mutation check: the corrupt-entry mutant is caught; the separator mutant can only fail on POSIX (a Windows path reads
    both separators), so CI's Ubuntu shards check it.
  Status: DONE 2026-11-26
- 98.16 (S) **A pause the code enforces.** The owner paused live testing at about 20:05, but an idle gate already in the
  background kept polling, and launched RC9NC-LIVE4 at 22:03 when Test1 went idle. *Fix:* `bridgeforge live pause [--reason]`
  and `live resume` keep a flag on the machine. `probe-group live`, `smoke`, `live-queue` and `duel`, and the
  save-reload run, refuse to start while it is set, so a stray gate cannot launch anything.
  **Done 2026-11-26.**
  - *The flag:* `bridgeforge/live/pause.py`. `live pause [--reason]`, `live resume` and `live status` keep
    `live-paused.json` in the user's local application data (`%LOCALAPPDATA%\BridgeForge`; elsewhere
    `$XDG_STATE_HOME/bridgeforge` or `~/.local/state/bridgeforge`) on the machine that runs the game, so the pause goes on
    Test1 and every checkout and data root there reads it. A flag that cannot be read or checked still counts as paused.
  - *Where it is enforced:* the two places a game starts.
    - `live_run.running_game` raises `GameRefused` before it looks at the rig, which covers the live, save-reload and
      duel runs and the gene boots (they run as `probe-group live`).
    - `boot_test.run_boot_test` returns REFUSED, which covers smoke runs and java-matrix.
    - `runtime-smoke --execute` returns REFUSED before it starts the profile's executable.
    - `live-queue` checks before each group: a refused group is not installed or checkpointed, the queue stops, and its
      checkpoint stays, so the same command plays the rest after `live resume`. java-matrix keeps a variant whose every run
      was refused out of its ledger, so it cannot replace a PASS that `--skip-known` reuses.
    - The refusal names the reason and the time.
  - *The suite:* `tests/support.py` points the flag at a temporary path (`BRIDGEFORGE_LIVE_PAUSE_FILE`), so a paused
    machine's real flag cannot fail the tests that start a fake game.
  - *Review (2026-11-27):* the first version kept the flag in `state_dir()`, so a worktree or a run with another
    `BRIDGEFORGE_DATA_ROOT` read a different flag and would have started the game. It also left `runtime-smoke --execute`
    unchecked, said "not paused" in `live status` for a flag holding `{}` (which refuses), read a failing check as no flag,
    installed every queued group while refused, and let refused variants overwrite java-matrix's ledger. All fixed.
  - *Tests:* `tests/test_live_pause.py` (13): pause and resume, an unreadable flag, one that cannot be checked, the suite's
    path, the machine's folder for every data root and without `LOCALAPPDATA`, `running_game` refusing, a live run ending
    `refused`, a boot test and a runtime smoke refused, a paused queue, `{}` in status, and the CLI;
    `tests/test_java_matrix.py` `test_a_refused_variant_leaves_the_ledger_alone`.
  - *Mutation check:* 8 mutants through `mutate_batch.py`, all caught (first version); the review fixes, 9 more, all caught.
  Status: DONE 2026-11-26
- 98.17 (S) **`rig-doctor` checks Prepatcher against the rig's build.** Stock 0.18.9 picks a table by
  `CombatEngine.getResults()`'s return type, and on Windows RC9 that is the Linux RC8 table (RC9NC-LIVE4 above). *Fix:*
  `rig-doctor` reads the agent jar's tables and the rig core's `CombatEngine` offline. It says which table the agent will
  load, and fails when that table does not describe the core: one or more of the classes the table maps must be missing
  from the core. Each run's manifest also records the agent jar's SHA-256.
  **Done 2026-11-26.**
  - *The check:* `bridgeforge/rig/prepatcher_namespace.py`; `rig-doctor` runs it as `prepatcher_namespace`. It replays the
    agent's detection offline:
    - the tables are those the detector lists: the table ids among its class's string constants (in both real jars,
      exactly the shipped `.tsv` files plus the canonical id);
    - a table matches when it maps canonical `combat/Object/String` to `CombatEngine.getResults()`'s type;
    - a tie is broken by `getCombatMap()` only when the detector carries that tie-break (the rig jar of 98.14 does);
    - a table's class rows are read as the agent reads them: the native name is the rest of the line, the first row wins.
  - *Its verdicts:*
    - PASS: the chosen table's classes all exist in the core's jars, or the core is the canonical build;
    - FAIL: the chosen table names classes the core lacks: it is another build's table;
    - WARN: the real detector would throw (a listed table the jar lacks, a listed table with no getResults row, a tied
      table with no getCombatMap row, two no-argument methods of one name), or no table matches, or several do: the agent
      fails open and the game runs unpatched. Also WARN: a jar without the detector, or a core without CombatEngine;
    - SKIPPED: the rig has no agent.
  - *The manifest:* `run_manifest.runtime_hashes` adds `prepatcher_agent_sha256`, so every run records which agent ran.
    `staged_drift` skips a key a manifest does not have, so a run launched before this can still be recorded; current
    manifests carry the key (None without a jar), so a jar added after launch is still drift.
  - *What it does not check:* the member rows (M, F) of the table, and the `-javaagent` a launcher names (it reads the
    jar at its usual place). A table with every member name wrong still passes. Between the real tables and cores the
    class check is enough to tell the right table from a wrong one.
  - *Acceptance against the real jars* (White_Legion):
    - stock 0.18.9 on RC9 picks `linux-0.98.5a-RC8`, with 1304 of its 2962 classes missing: FAIL, the shape of
      RC9NC-LIVE4;
    - the rig jar on RC9 breaks the tie to `windows-0.98.5a-RC9`, with none missing: PASS;
    - both jars pick their own table on RC8, and match nothing on RC3 (the agent fails open there, as seen with 0.18.8).
    - The independent review ran the real `GameNamespaceDetector` from each jar on JDK 25 against RC9, 0.98.5a-RC8,
      canonical RC8 and RC3: the replay agrees in all 8 pairings. It also found a crash on a jar without the detector,
      PASS where the real detector throws (a listed table removed), and every pre-98.17 run reading as drifted. All three
      are fixed, and the review's jars give WARN, WARN and no drift now (2026-11-27).
  - *Tests:* `tests/test_prepatcher_namespace.py` (16): the stock-on-RC9 FAIL, the tie broken, a tie left unbroken, no
    match, the canonical build, a shipped table the detector does not name, the four cases where the detector throws, a
    jar without the detector and a core without CombatEngine, the first of two rows, no agent, `rig-doctor` running it,
    the manifest's hash, and an older manifest without the key.
  - *Mutation check:* 9 mutants through `mutate_batch.py`, all caught (first version); the review fixes, 11 more, all caught.
  Status: DONE 2026-11-26
- 98.18 (S) **Every live result carries a Prepatcher summary:** patches applied, warnings, errors, rollbacks and the agent
  version, read from `mods/StarsectorPrepatcher/logs/prepatcher.log` for the run's time window. The proof run above needed
  that check by hand.
  **Done 2026-11-27.**
  - *The summary:* `live/prepatcher_log.py` reads the log lines stamped since the launch began (the agent writes UTC stamps
    and opens the file truncated, so a log holds one start), so an earlier start's log never passes for this one.
    `LiveResult.prepatcher` holds the verdict, the version, patches applied and their classes, warnings, errors, rollbacks,
    fail-opens and up to five problem lines. The wording counted is the agent jar's own (a line starting "APPLIED ",
    "Patched ... structurally", "rolled back", "failed open"; checked 2026-11-27).
  - *Verdicts:* CLEAN (an agent start and patches applied), WARNINGS, PROBLEMS, NO_START, NOTHING_APPLIED, NO_LOG (no line
    in the window: the agent did not start), NOT_LOADED (enabled in the mod list, but the launcher's java line loads no
    Prepatcher agent), UNREADABLE (the log, or the summary itself, failed; the run keeps its verdict).
  - *Where the agent is:* the launcher's java line decides (`-javaagent` before the main class), not `enabled_mods.json`,
    which the agent never reads and `probe-group install` rewrites; the log is the agent jar's mod folder's (a relative
    agent is relative to `starsector-core`). A launcher that cannot be read falls back to the mod list.
  - *Where it is attached:* `live_run`, `reload_run` and the duel run; a run that started no game (refused,
    LAUNCH_NO_PROCESS) carries none. `probe-group live` prints one line per launch (the first launch's labelled when a
    reload follows) and keeps both in its JSON; `live-queue` keeps it in each row.
  - *Review (2026-11-27):* the first version decided by the mod list (a group installed without `--also-enable
    starsector_prepatcher` was patched but summarised as absent), printed the first launch's line under a failed reload's
    verdict, called a start that applied nothing CLEAN, missed APPLIED lines without " to <class>" (64 of RC9SA-SR2's 65),
    summarised a launch with no process, let a failing summary throw away a finished run, and left the time window
    unpinned by tests. All fixed; on RC9SA-SR2's real log it reads "prepatcher 0.18.9: CLEAN; applied 65 on 43 classes".
  - *Tests:* `tests/test_prepatcher_log.py`; `tests/test_direct_start.py`'s reload stub returns a LiveResult, as
    `drive_reload` does. Mutation check: 19 mutants on the first version, all caught; the review fixes, 15 more, all caught.
  Status: DONE 2026-11-27
- 98.19 (S) **`findings-diff`: one check over `Done/`, old code against new.** `findings-diff A.json B.json` compares two
  runs of `finding-stats`-style per-archive finding lists and prints what was dropped and what appeared, per archive. The
  `bridgeforge-pr` skill runs it for any change to a scanner check. 98.8's hand-made sweep (53 findings become 20, nothing
  new) is the model.
  **Done 2026-11-27.**
  - *The command:* `bridgeforge/findings_diff.py` reads two inputs, each `done-audit`'s `DONE_AUDIT.json` or a plain
    `{archive: [finding, ...]}` map. It matches a finding by id, file and first evidence line, counts identical findings one
    by one, and prints what each input is (kind, checkout, HEAD), the totals, and per archive the findings dropped and the
    new ones. `--id` limits it to one check; `--json` lists everything.
  - *What it refuses:* an archive either run could not audit (ERROR, NO_MOD_ROOT, closed by the owner) is listed as not
    compared, so a failed scan never reads as findings dropped. It exits 1 when both inputs come from the same checkout
    and HEAD, an `--id` appears in neither input, or no archive is in both.
  - *done-audit:* `--all-findings` lists every finding per archive, accepted ones marked. Without it a record keeps only the
    crash-class, MANUAL and UNKNOWN findings the baseline does not accept, about a third of the check ids; `findings-diff`
    says so. The result and the checkpoint header record the code (`done_audit.code_identity`: checkout and git HEAD), so a
    run resumed under the other checkout starts over.
  - *The skill:* `bridgeforge-pr` step 4 has the sweep for a scanner-check change: `done-audit --all-findings` once with each
    checkout's code on Test1, one after the other, the worktree's with `BRIDGEFORGE_DATA_ROOT` set to the main checkout
    (without it `@target` fails and no rig JDK is found), moving the old JSON away and checking the exit code; then
    `findings-diff`.
  - *On real data:* 98.8's sweep files (a plain map of that one check over 351 mod folders) give "53 findings become 20 over
    351 archives: 33 dropped, 0 new, in 3 archive(s)", the hand count; the re-run of 98.8's final code on Test1 compared
    equal to it.
  - *Review (2026-11-27):* the first version read DONE_AUDIT.json's filtered findings for every check, so a change to most
    checks would have compared nothing and printed "0 dropped, 0 new"; collapsed identical findings into one; let a crashed
    run's leftover file compare with itself; did not list an archive skipped in one run and absent from the other; and the
    skill's worktree command failed on `@target`. All fixed.
  - *Tests:* `tests/test_findings_diff.py`; `tests/test_done_audit.py`
    `test_all_findings_lists_every_finding_and_the_run_names_its_code`. Mutation check: 17 mutants on the first version, all caught; the review fixes, 12 more, all caught.
  Status: DONE 2026-11-27
- *Machine-local skills* (each machine's `~/.claude/skills`, mirrored by `memory-mirror`, not this repository):
  - `live-run`: the bounded idle gate, the input recorder, the run `.cmd` generator, the post-run checks and the pause
    procedure;
  - `prepatcher-table`: rebuild Prepatcher's name table and rig jar for a new game build, with the scored control, the
    needed-set check, Prepatcher's own test and the proof run.
- 98.20 (S) **Archive records written on Test1 never reached the repository.** Found 2026-11-27 after Station Augments'
  archive: Test1's checkout held 17 `mod-changelog.d/` fragments (2026-11-19 to 2026-11-27: Broken Star, Kadur Remnant,
  Neutrino Corporation, Station Augments, Vayra's Sector, YunruCore) and one `release_policy.d/` licence decision
  (Station Augments, 2026-11-19), all untracked. None was in main or in `MOD_CHANGELOG.md`. 96.5 A7 made these records
  fragments so both machines could write them, but `archive` writes them where it runs, and nothing commits them from
  Test1. They are committed by this item's PR, copied byte for byte (`release-notes --check` lists all 18 as pending).
  - *Open:* make the gap visible. For example, `hygiene` could report untracked record fragments, and `archive` could end
    by naming the files to commit. Queued; not built.
  **Built 2026-12-24** (also 98.23 (f)): `hygiene` lists every file in `mod-changelog.d/` and `bridgeforge/release_policy.d/` that no
  commit holds, as a FINDING. Test: `tests/test_hygiene.py`.
  Status: DONE 2026-12-24 (#385)
- 98.22 **Live testing on White_Legion, 2026-11-27.** The owner, in order:
  - "yes accept then run live testing on white legion. When complete re-run the last few revived mods under combination of
    J28, FR, Prepatcher";
  - "We can resize as needed to match test1";
  - "Please archive once complete and continue roadmap work. We'll have to keep live testing on white legion for today and
    sync everything including generated files back to test1 as we go".

  White_Legion is the owner's own desktop; Test1 stayed paused.
  - *The rig* (`In operation/_rig-0985a` on White_Legion, the core a junction to the RC9 install):
    - libraries copied from the owner's RC8 install; LazyLib, MagicLib, LunaLib, Nexerelin and AshLib are byte-identical
      to Test1's rig, and GraphicsLib is 1.12.4 (Test1 has 1.12.3);
    - Test1's JDK 25 copied and hash-checked (431 files), and Test1's launcher files copied byte for byte;
    - 98.21's Mikohime launcher;
    - rig-doctor's saves and core baselines written first.
  - *Guards, each checked after every run:*
    - the owner's game preferences were snapshotted, except the licence key, which was never read, and compared;
    - the install's saves and core matched their baselines;
    - no game java was left running;
    - captures showed the game's window only: 93.24, merged as #267 before the first run.
  - *Screen:* 2560x1600 at 150 %. The harness is DPI-aware and the 1920x1440 client fits with its top at y=60, so nothing
    was resized.
  - *Runs on JDK 25 + Fast Rendering 1.0.3 + Prepatcher 0.18.9 with the RC9 table (63 patches on 41 classes every time):*
    - WLVAN-A, the probe alone: Fatal at load. The probe's mission icon, vanilla art that is never committed, was missing
      from White_Legion's probe release. It was copied from the core as `install_release` does.
    - WLVAN-B, the probe alone: LIVE_DONE.
    - ZORGBF11-LIVE, Zorg V18+bf.11 (below): LIVE_DONE, report PASS. Its save holds ring bands under `zorg_rings`,
      `zorg_rings_module` and `zorg_rings_ships`, and none under `rings2`-`rings4`. Recorded LIVE_VALIDATED on White_Legion,
      after the group was re-staged as launched. The workspace was synced to Test1 (970 files, hash-checked), where
      `archive --refresh` archived it. That needed one `audit-explain` for `settings.json`, the three keys, checked against
      the bf.10 copy. bf.10 moved to `Done/_replaced-2026-11-27/`.
    - UAF084C1-LIVE, UAF 0.8.4c1 without Nexerelin: LIVE_DONE, two combat rounds. Its 12 probe acceptances for 0.8.4c were
      carried: same subjects, files unchanged, both rulings quoted. `record --accept` then stopped on four class-sweep FAILs:
      `data.groundbattles.uaf_*` extend Nexerelin's `AbilityPlugin`. They load when Nexerelin is present (the J28 batch with
      Nexerelin has no UAF class-sweep FAIL), so they are setup-dependent. *This waits for the owner.*
    - *A slip, undone:* while listing those FAILs, `record` was run again without `--accept`, and it marked the workspace
      LIVE_VALIDATED without the acceptance checks. That section was removed from `REVIVAL_REPORT.md` the same minute; a
      copy is kept. The workspace reads READY_FOR_LIVE_TEST and was synced to Test1 in that state.
  - *J28 runs:* see 98.21.
  - *Synced to Test1:* the two workspaces, as above, each earlier Test1 copy moved to `In operation/_aside-20261127/`;
    every run file of the day in `bridgeforge-state/wl-live-20261127/` (104 files, hash-checked); and Zorg's changelog
    fragments, by this PR.
  - *Zorg V18+bf.11* (owner: "revive zorg then give zorg a different, more specific texture key for its rings inside of
    settings.json"):
    - Ironclads also registers `misc` `rings2` (its value is vanilla `rings_ice0`), so with both enabled one mod's ring bands
      took the other's texture.
    - `settings.json` now registers `zorg_rings`, `zorg_rings_module` and `zorg_rings_ships`.
    - `ZorgGen.class` has no source and names the keys only as three String constants before `addRingBand`. Those
      constant-pool entries were rewritten in place; `javap` before and after differs only in those strings.
    - Retargeted to RC9. The owner accepted `procgen-call-argument-suspect` as authored ("yes accept"): the author's corona
      -10000 and radius 0, live-validated in bf.10.
    - Not tested: with Ironclads enabled, and saves made before bf.11. Their ring bands keep the old keys, because
      `RingBandAPI` has no setter for a band's key.
  **Update 2026-12-23.** UAF is settled: 0.8.4c1+bf.2 is archived live-validated on RC10. Zorg V18+bf.12 and Ironclads
  v.11+bf.4 are each archived on RC10 alone. Together they do not load (ZORGIRON-RC10-20261223, diagnostic, Test1, both mods
  enabled): Fatal at start-up, `Ship hull variant or fighter wing with id: [zorg_probe_Configurated] not found!`.
  - *Cause:* Ironclads is a total conversion whose `mod_info.json` replaces `ship_data.csv`, `wing_data.csv` and
    `weapon_data.csv`. Zorg's rows in those files are not read, its variants are skipped, and its faction file then names one.
    The author's own v.11 has the same three `replace` entries, so this is the author's design, not a revival fault (RC8-78).
  - *Ring keys:* no longer in question between these two, which cannot run together. The ring textures were not reached.
  - *Closed by the owner, 2026-12-23:* "yes close 98.22". Zorg and Ironclads are recorded as not usable together.
  Status: DONE 2026-12-23 (Zorg and Ironclads cannot be used together, by the Ironclads author's design)
- 98.23 **Findings of the White_Legion day, and the owner's ruling.** Owner: "Move 93.3 to standard rather than park it. ...
  The rest can be added but unless you deem it beneficial we can defer for when G5 starts." Advisor-recommended now (a-g),
  the rest deferred to G5:
  - (a) The harness changes the owner's `continue` preference (the last save) to the rig's save on every run. 93.28 restores
    only what it pins, so snapshot every value except the licence key, and restore them.
    **Done 2026-11-27.**
    - `rig_prefs.pref_names` lists the value names with `RegEnumValueW` and no data buffer, so no value is read.
      `winreg.EnumValue` would return each value's data, the licence key's too. The White_Legion run script of the same day
      used it: the key was loaded into memory, never printed, written or compared. That script was corrected before any
      further run.
    - `owner_prefs` reads every other value by name.
    - `pinned_launcher_prefs` gives back any value the run changed, added or removed, besides the pinned ones, also after an
      error. The licence key is never read, compared or written.
    - Tests: `tests/test_rig_prefs.py`:
      - `OwnerPrefsTests`: the run's `continue`, an added and a removed value come back; the licence key is never read or
        written; the same after an error;
      - `PrefNamesTests`: the names of a real test key are listed while value reads are made to fail.
    - An independent review found two defects, fixed in the same PR:
      - `probe-group live --save-reload` starts the game twice, and each launch gave every value back. The first launch's
        save moves `continue` to the rig's save, and the reload's Continue loads the last save (RC8-29), so the reload
        started with `continue` naming the owner's save. `rig_prefs.owner_prefs_kept` now takes the owner's values once for
        both launches and gives them back after the reload, or after a failure; inside it, each launch restores only what it
        pins. Test: `SaveReloadPrefsTests` runs two fake launches through the real `pinned_launcher_prefs` (it failed on the
        first version).
      - A listing error in `pref_names` ended the list as if complete, and the restore would then have deleted every value it
        missed. Only `ERROR_NO_MORE_ITEMS` ends the list now; any other code raises OSError.
    - The fix of item 98.20 had cut item 97's heading into the end of item 98; restored.
  - (b) A probe installed on a fresh machine lacks the mission icon (WLVAN-A's Fatal). Installing the probe should copy it
    from the rig's core. **Built 2026-12-24:** `_install_probe_mod` does, when its own copy has none (`tests/test_probe_release_icon.py`).
  - (c) No clean vanilla proof run: `rig-up` needs a workspace mod, and an earlier `rig-up`'s recorded target refused the
    next run (WLJ28VAN-A). Add `rig-up --vanilla`.
    **Built 2026-12-24:** it stages the probe alone (no mod under test, no SpeedUp; `--also-enable` adds one, such as Prepatcher),
    forgets the last staging's targets, and moves earlier saves and a left-over probe profile aside. **Seen live the same day:**
    DIAG-VANILLA-0985a-20261224, LIVE_DONE with Prepatcher and the probe alone, FATAL 0, no line that is not known noise. Tests: `tests/test_rig_up.py`.
  - (d) A re-intaked upstream version loses its probe acceptances. A carry command would bring the baseline and the probe
    acceptances from the earlier workspace, for byte-identical files only, with the owner's ruling quoted.
    `restore-from-done --for-retarget` has the same gap, and a wider one: it also loses every record the shipped-copy audit
    reads (99.2). The carry should cover both.
    **Done 2026-12-17.** `bridgeforge carry-records FROM TO [--apply]` (`bridgeforge/carry_records.py`; a dry run unless
    `--apply`; never deletes, never writes FROM). A record carries only when every file it names has the same SHA-256 in both
    working copies; one about a changed file is listed as left behind with the changed files. A probe acceptance or baseline
    key naming no file speaks about the whole shipped copy; a probe acceptance may name its own `"files"`. Carried entries keep
    their ruling text and gain `carried_from` (workspace, date, why). Probe acceptances and SHIPPED_CHANGES entries join the new
    workspace's lists; backups, `scratch/jar-patch-*/` and `scratch/work-files/` are copied; REVIVE `applied` entries and
    APPLIED ledger lines go to `reports/CARRIED_RECORDS.json`, which the shipped-copy audit now reads (REVIVE.json is rewritten
    by every revive, and the ledger's readers count attempts). Baseline: the keys carry with their reasons but the stamp is
    copied, never renewed, so across a version change they stay STALE_VERSION until `baseline-accept` (ROADMAP 70); they are
    never merged into a baseline the new workspace keeps at another version. `restore-from-done --for-retarget` carries from
    the `_stale-<date>/` folder it makes and prints what it left behind. Tests: `tests/test_carry_records.py` (identical
    carried, changed left behind and named, dry run writes nothing, version change stays stale, outside paths refused, the CLI,
    restore carries by itself).
    Review fixes, the same day: a jar member (`jars/x.jar!pkg/A.class`, as Broken-Star's baseline names one) is compared as its
    jar, and a baseline key or probe acceptance about a file absent from both copies is left behind (it read as identical and
    carried while the jar had changed); a second carry keeps what the first carried, with its first note; CARRIED_RECORDS
    entries record each file's sha256 and excuse it in the audit only while it still matches; a failed carry inside restore
    reports the finished restore and the `carry-records ... --apply` that completes it; a present jar-patch folder is compared
    file by file; names are contained to `working/` through realpath and linked folders are not walked; a `files` that is not
    a list names nothing. Tests: `ReviewFixTests` and `test_a_failed_carry_still_reports_the_restore_and_how_to_rerun_it`.
  - (e) After `bump-version`, `revive --draft-report` refused to replace the old report. It should keep a copy and redraft.
    `bump-version` should also move a name's `[BF rN]` tag.
    **Done 2026-12-17.**
    - `bump-version` moves a name's `[BF rN]` tag to the new `+bf.N` (through `build_tag`, edited in place); an untagged
      name is left alone. Both files are written atomically.
    - `write_revival_report_draft` (what `revive --draft-report` calls) redrafts only when the report ends with the bump's
      section: its last `Version X -> V.` line names the mod's current version and only READY_FOR_LIVE_TEST follows. A
      `## Live run` section recorded after the bump (`probe-group record` keeps the version), or any settled status, means
      the report is refused as before. The old report and plan are first copied to `REVIVAL_REPORT.X.md`/
      `REVIVAL_PLAN.X.md`, sharing one free suffix, never over an earlier copy. The version edit keeps the file's bytes
      (line endings, BOM) outside the version string.
    - Tests: `tests/test_workspace_tools.py` (tag moved, untagged name kept); `tests/test_revival_report_draft.py`
      (bump then redraft keeps both files and refuses the next redraft; an earlier copy is never overwritten).
  - (f) 98.20's visibility check.
  - (g) Live runs on White_Legion in the `live-run` skill: the local gate (ignoring VS Code's java), the preference snapshot
    and restore, and rig-doctor after each run. Take the snapshot just before each launch: the day's run script restored a
    snapshot from 11:36 after every later run.
    **State 2026-12-24:** the harness takes and restores the preferences itself at each launch (a), so the skill needs no
    snapshot; the local gate is in the skill (`gate_local.sh`, used for both diagnostic runs) and `post_run.py` ends with
    rig-doctor. Not yet tried on White_Legion.
  - Found later the same day, while UAF was restored as authored (owner: "Restore UAF as authored and revert my original
    rule"; after the slot-fit live test, "Keep as authored" for UAF and as the standing rule; RC8-56). Queued:
    - (h) `escalation revoke` names a ruling by its id, and the approve-fixer rulings recorded before ids existed have none.
      Test1's three 2026-09-29 approvals (`variant-wings-exceed-bays`, `variant-weapon-slot-mismatch`,
      `variant-weapon-slot-missing`) were taken out of `AUTOMATION_POLICY.json` by script, with a backup and one dated
      `revokes_fixer` line each in `ESCALATION_RULINGS.jsonl`. `revoke` should accept a fixer id for such rulings.
      **Done 2026-12-17.** `escalation revoke QUEUE --fixer FIXER_ID --reason ...` (`escalation_precedent.revoke_fixer_approval`)
      does what the script did: keeps the policy as `AUTOMATION_POLICY.json.<date>.bak` (a free name), takes the fixer out
      atomically, after appending `{"date", "revokes_fixer", "reason"}` (log before policy, as `revoke_ruling`). Refused without a reason, when the fixer has no
      standing approval, and when a standing approve-fixer ruling with an id covers it (revoke that by id, so what derives
      from it falls too). `revoke` takes a ruling id or `--fixer`, exactly one. Tests: `tests/test_escalation_revoke_fixer.py`.
    - (i) Revive on White_Legion found no Nexerelin to resolve UAF's ground-battle classes against, and stopped on four
      `jar-linkage-unresolved` packets that Test1 does not raise. Revive looks for providers in `In operation/_rig/mods`,
      and White_Legion's rig is `_rig-0985a`; `--providers` reaches only missing-content packets, not the scan.
      **Built 2026-12-24:** `rig/queue_rig.py` takes `_rig` when the queue has one (Test1 is unchanged), else the `_rig-*` rig
      whose core is the one scanned against, else the queue's only rig; several rigs on other cores give none. Revive, the report
      draft, `done-audit` and `patch-jar-class` use it, and `--providers` reaches the scan. *Independent review, same day, fixed:* the
      scan that verifies an agent's fix looked in neither, so a correct fix was refused for content revive had resolved (`_rig` had
      this fault before too); each packet now names the folders revive used and `verify`, the auto-accept gate and the review
      sheet use them. Tests: `tests/test_queue_rig.py`.
    - (j) `probe-group duel` waits only for "Reading save data from". The main menu writes that line only when `continue`
      names a save the rig has, so twice the slot-fit runs were reported as never reaching a menu that was up. Live runs
      accept the menu music line too (`MENU_READY`); the duel runner should as well. **Done 2026-12-17:** `run_duel` waits
      for `MENU_READY`. Test: `test_duel_run` `test_the_menu_music_line_alone_counts_as_the_menu_up` (fails on the old wait).
    - (k) 93.24 left one screen copy: `game_click.capture_client` copies the game's rectangle from the screen
      (`CopyFromScreen`). It serves the menu reader, live runs' stall screenshots and the duel runner. With the game in
      front that is only the game, but with a window over it the picture shows the owner's window. Draw it with
      `PrintWindow`, as `window_watch.save_screenshot` does.
      **Built 2026-12-24.** `capture_client` has the window draw its own client area (`PrintWindow`, flags 3). Tried on two real
      windows, one covering the other: the picture held the covered one only, at the right size and origin, in 1 s. A window that
      does not answer cannot draw itself: the capture gives up at once when Windows calls it hung, after 15 s otherwise, and the
      stall screenshot is then missing. *Independent review, same day, fixed:* a single-colour picture (a driver may answer
      without drawing) was read as "no menu" and led to blind Escapes and clicks, so it counts as unreadable and is read again;
      a click is refused when another window lies over its point; an interrupted `live-queue` replays a group whose install
      failed; a missing probe icon is said. `tools/bf-test.ps1`'s unused
      whole-screen capture is removed, and `test_no_tool_copies_the_screen` keeps both out. **Seen live the same day:** in
      DIAG-IRON-PW-0985a-20261224 and DIAG-VANILLA-0985a-20261224 the reader, which has no other capture, found New Game and
      Missions at the points it read before (0.6599,0.4622 and 0.6599,0.4385). Tests: `tests/test_command_line_names.py`.
    - (l) Revive still asks the owner to approve the fixer for every `variant-weapon-slot-mismatch`, though the standing
      rule now accepts them as authored. A standing acceptance that revive applies by itself, quoting the rule, would end
      the question.
      **Done 2026-12-17.** `bridgeforge/standing_acceptances.json` holds the owner's rulings for every mod, each with the
      owner's words, what it covers and the RC8 rows that prove it (`standing_acceptance.py` reads it). It names
      `variant-weapon-slot-mismatch` (size and type, RC8-56/57/59) and `variant-wings-exceed-bays` (RC8-58/59); both are
      tier `none` now, so revive neither runs their fixers (not even under a left-over `AUTOMATION_POLICY.json` approval)
      nor makes a packet, and finding-stats, `escalation verify` and the auto-accept gate stop counting them. REVIVE.json
      (`standing_acceptances`), REVIVE.md and the report draft list them under "Accepted as authored by standing rule"
      instead of as review items. `variant-weapon-slot-missing` stays tier `auto` (RC8-17). The fixers remain for `fix` by
      hand. `render`/`next_action` moved to `revive_render.py` to keep `revive.py` under its cap (now 834). Tests:
      `tests/test_standing_acceptance.py` (table, revive with and without approvals, slot-missing still asked and fixed,
      report draft); `test_finding_stats` exempts standing-accepted fixers from the reachability check.
      After review: the acceptance keeps only the author's findings. One a change introduces is still new work in
      `escalation verify`, the auto-accept gate's no-new-findings and `recipe-trial` (`blocks_when_new`); the draft's
      counts name the REVIEW items listed and the standing ones apart.
      Owner 2026-12-17: the two withdrawn slot fixers are kept, run only by hand with `fix`, and `csv-missing-design-type-column`
      joins the table (tier `none`, RC8-62 c, still blocking when a change introduces it), while `csv-row-extra-columns` stays
      out because one id covers both harmless padding (RC8-62 a) and spilled rows the scanner marks MANUAL, whose cells load
      into the wrong columns.
    - (m) `probe-group record --accept` refuses the whole group when one member has a probe line or caught exception no
      acceptance covers (99.2). The members that are covered should be recorded, and the uncovered one named.
      **Done 2026-12-17.** `group_accept.split_uncovered` gives each uncovered probe FAIL key to the member the group report
      attributed it to (a content-parity key to the mod it names), and each uncovered caught exception to the mod whose
      frame threw (`suspect`) when that member's own acceptances do not cover its count. Those members are left out and
      named (`left_out` in the result, `LEFT OUT <workspace>` on the console); the rest are recorded through `accept_run`,
      which takes the left-out findings as `others`: they need no reason, the report says they were not accepted there, and
      they are never remembered in a recorded member's `live_accepted.jsonl`. A line no single member owns still stops the
      group, recording nothing. `probe-group record` exits 1 when any member was left out. Review fixes the same day: a left-out
      member's caught exceptions are taken from the rest whatever left it out, and only recorded members' acceptances cover
      what remains; a caught exception belongs to one member only when every mod frame of its stack is that member's
      (`involved == [suspect]`); a content id two members' probe configs list has no single owner. Each stops the group.
      A recorded member's probe FAIL key counts as covered only by a recorded member's own acceptance: a key only a left-out
      member's acceptance covers leaves its owner out too (repeated until stable), or stops the group when it has no single
      owner. Tests: `tests/test_group_accept.py`
      (three members, one uncovered, records two; all covered as before; an unowned line stops; caught-exception split;
      exit code).
  - *Deferred to G5:*
    - a probe check that every ring band and every graphics key resolves to its mod's own file;
    - a static check for graphics keys two mods share;
    - a bytecode string-constant rule kind;
    - workspace bundles (93.18);
    - `--client-top auto`;
    - a per-launcher check that the log reaches the console;
    - a progress-aware combat-start wait with faster Play retries. Estimating the time from the batch's size would not have
      caught the J28 stall: its loading took seconds.
  **2026-12-25:** (g) closed (owner: "close the second check"): every live run since December has been on Test1. (i)'s step is in
  `docs/LOCAL_HANDOFF.md`, first section; Test1 has no route to White_Legion.
  **2026-12-26, (i) proved on White_Legion** (df97bce3, core 0.98.5a-RC9; run and reported by a session there). A revive dry run on
  `United-Aurora-Federation-0.8.4c1` ended UNATTENDED_DONE with no packets. The same scan with `In operation` alone as provider gave the
  four `jar-linkage-unresolved` findings (`data/groundbattles/uaf_*`, no Nexerelin); with `_rig-0985a/mods` added it gave none.
  The dry run's reports are on Test1 in `bridgeforge-state/wl-98.23-uaf-revive-20261226/`; the comparison scan is recorded only here.
  Status: DONE 2026-12-26 (#404)

**97. The S series' remaining work, re-queued without gates (owner 2026-11-17: "Park S4. Stop treating S2 and S3 as gates.
Check S series implementation plan and if applicable add remaining items to roadmap queue").**
**Approved; queued after items 95 and 96.** From docs/S_SERIES_IMPLEMENTATION_PLAN.md's "what remains" table (status check
2026-10-26). Each is now an ordinary item: no S-series acceptance waits on it, and it waits on nothing in the S series.
- 97.1 (M) **Copied-save upgrade pilot** (S3.3; owner-approved 2026-11-01, "copied save pilot is approved").
  - Scope: the synthetic `bf_s3_generation_control` seed only, in a new isolated rig, as docs/S3_COPIED_SAVE_PILOT_PLAN.md
    sets out.
  - Build first: an in-game observer that saves to a separately named slot (`ExistingSaveReloadStage` saves to the slot it
    loaded from), and an S3 case adapter for `evaluate_upgrade`.
  - Then one rig run: load the old save with the new build, save to the new slot, restart, reload and compare.
  - It is the base for upgrading real saves on a new game build (95). Not started.
  **Parked 2026-12-25 (owner 2026-12-25: "yes to all"):** until the next game version, when upgrading a real save is wanted.
  Status: PARKED (owner 2026-12-25)
- 97.2 (S) **Recipe reuse, the owner's look at one case** (S2.3, docs/S2_RECIPE_GOVERNANCE.md). `data-file-not-utf8`
  stays BLOCKED until the owner looks at one case where fixing the encoding exposes `rules-csv-curly-quote-unreadable`
  (All the Domain Drones or Metelson). Present that case with evidence and a recommendation, then record the ruling.
  - Two recipes are ready for owner review and 24 need more evidence (the 2026-11-01 trial).
  - A reserved holdout with providers and affected-case invalidation remain to build, as reuse earns them.
  **Closed 2026-12-22 (owner: "Yes to all 3").** 99.3 shows the encoding fix is needed (the game decodes every data file as UTF-8,
  RC8-63), so it stays standing. The curly quotes it can expose remain a person's decision: `rules-csv-curly-quote-unreadable`
  still asks. No exposing file was tested live. The larger holdout and the affected-case invalidation are not built; they were to
  come only as reuse earned them.
  Status: CLOSED (the fix is needed: 99.3, RC8-63; exposed quotes stay a person's decision)
- 97.3 (M) **Scenario families and maintained qualification** (S3.2, S3.4). New-game, campaign, combat and integration
  families, each with a healthy and a known-bug control. When a provider, rule or candidate changes, the obligations it
  affects reopen. Carried by 93.30 (the scenario testbed) and 95.11 (targeted re-validation), not as a separate track.
  **Closed 2026-11-19 (roadmap review): superseded by 93.30 and 95.11.**
  Status: CLOSED (superseded by 93.30 and 95.11, 2026-11-19)
- 97.4 (S) **Measured review minutes** (S2 overall). Measure the owner's active review time only when a speed-up claim
  is made; it is no longer an acceptance step.
  **Closed 2026-11-19 (roadmap review): culled.** A standing rule, not work: measure review minutes only when a speed-up is claimed (owner parked it).
  Status: CLOSED (culled, 2026-11-19)
- 97.5 (S) **Roadmap review** (owner 2026-11-19: "Work in whatever order you think is optimal. Anything you deem low value or
  not really helpful you can cull from roadmap."). Every open item from 78 to 97 was read, except the 94.G series and
  96.5 P9/P10. 42 items now end in a `**Closed 2026-11-19 (roadmap review): ...**` line, each with its reason; no text was
  removed:
  - already built, with the file or check that does it (15): 78.1-78.8, 79.2, 82.5, 82.10, 82.11, 87.5, 88.1, 93.19;
  - superseded by the item named in the line (14): 97.3, 93.14, 93.21, 93.27, 93.29, 93.32, 93.34, 93.35, 87.9, 87.11,
    85.1, 86.3, 86.4, 86.6;
  - culled as low value (13): 86.1, 86.2, 86.5 (AoTD; the owner set it aside on 2026-11-17), 85.2, 88.18, 93.23, 97.4,
    87.6, 82.6, 79.3, 79.5, 79.6 (sister-repository features) and 88.11 (a stale merge order).
  Kept although they looked cullable: 95.6 (the owner approved it as optional), 90.4 and 90.5 (item 90 is owner-approved)
  and item 84 (nothing records that the 94.G series replaced it).
  The order for the rest (owner: "whatever order you think is optimal"): 96.5 P5/P8, 93.51, P9, P10, 95.5, then the 94.G
  series, with Test1 work (93.x rig items, 95.4, 95.11, 96.2) between CI waits.
  Status: DONE 2026-11-19
- Parked (owner 2026-11-17), with the reason recorded beside the S-series entry below:
  - S4.1 supported configurations;
  - S4.2 private exchange and recovery;
  - S4.3 the second-operator trial;
  - S4.4 support and publication commitments.

**96. Skills, the abandoned mods' RC7 ports, a docs pass and a release (owner 2026-11-17: "Go ahead and create earlier skills and utilize other skills mentioned"; "AOTD is active and undergoing a overhaul so we can safely ignore it for now. The others mentioned are abandoned so we will have to do the hard work behind reviving them"; "If need be make sure to bump versions/releases. Also add to queue you or an agent review/update all related docs then sync to github").**
**Approved.** Queued after item 95's small items.
- 96.0 **Owner decisions on the RC8 -> RC7 catalogue (95, 2026-11-17).**
  - Done/ keeps only the latest archive of each mod id ("Only keep latest"). The seven older copies moved, unchanged, to
    `Done/_replaced-2026-11-17/` on Test1, with a README. Neutrino 1.8.9 (gameVersion 0.97) is kept over Nostalgia Edition
    1.87-RC3 (0.95.1a-RC6).
  - Nightcross is closed as SUPERSEDED once 95.15 merges.
  - KoC's G3 record, which names Tania's save, matters only to the record and is left as it is (93.38 fixes new records).
  Status: DONE 2026-11-17
- 96.1 **Done 2026-11-17.** **Skills.**
  - In this repository, `.claude/skills/`:
    - `bridgeforge-pr`: the commit and PR routine, with `scripts/checks.sh` (ruff, roadmap-lint, docs-index, the golden and
      index tests) and `scripts/mutate_check.py`;
    - `bridgeforge-revive`: one mod from intake to archive, with the traps found on 2026-11-16/17;
    - `bridgeforge-catalogue`: Done/ against a new build.
  - On both machines, not here because the repository is public:
    - `test1-run`, a one-off interactive scheduled-task runner;
    - `memory-mirror`, a SHA-256-verified mirror of memory, rules and skills.
  - Tests:
    - `checks.sh` passed every step on this branch;
    - `test1_task.sh` ran `hostname` and `git log` on Test1 and deleted its task;
    - `mirror.py --check` found the 5 changed files, and the mirror run verified 39 memory and 4 skill files identical on
      both machines.
  - Also in use: the `skill-creator` skill to write these; an independent review agent per batch of diffs, which found 11
    problems in 95's PRs, all fixed before merging. To do: `security-review` on 93.33 and `fewer-permission-prompts`.
  Status: DONE 2026-11-17
- 96.2 **Port the abandoned archives the catalogue flagged.** Kadur Remnant (the gated `jar-call-signature-changed` fixer),
  Broken Star (`relink`), Vayra's Sector (`PersonBountyEventData.reportSuccess(int)`: decide the argument from vanilla's own
  callers, 95.14), YunruCore (`hullmod:low_maintenance` now collides with an RC7 hull mod: rename the mod's id, with a
  save-compatibility note, or keep it; owner's call with the evidence), Neutrino Corporation 1.8.9 and Station Augments
  (hand ports of calls into obfuscated game internals). Each one: `restore-from-done`, fix, live test on Test1, `+bf.N`,
  `record --archive --refresh` (the `bridgeforge-revive` skill). AoTD (Vaults of Knowledge, Theory of Toolbox) is skipped:
  active upstream and under overhaul. Nightcross is superseded.
  Lessons from the ports, 2026-11-19, as items 96.9-96.11 and additions to 95.2 and 95.3. The owner asked for a bird's-eye
  view of what to improve and said: "if these are useful now prioritize their implementation now if not save them for after
  G series implementation or at your recommended order".
  **Done 2026-11-19.** All six are archived LIVE_VALIDATED on the 0.98.5a-RC7 rig on Test1, with the owner's standing word
  ("sure archive them if they pass along anything else").
  - **Kadur Remnant:** gated `jar-call-signature-changed` fixer.
  - **Vayra's Sector 3.2.1+bf.1:**
    - `reportSuccess(int)` through the 95.14 rule;
    - three `saved-object-holds-market-ref` findings accepted as authored ("Accept as authored");
    - Vayra's own rare_flagships.csv separator-row warning accepted with the file's hash.
  - **YunruCore +bf.1:** the placeholder `low_maintenance` row dropped ("Drop placeholder").
  - **Broken Star 0.1+bf.4:** `relink`, plus the decorative weapons moved into `data/weapons/`.
  - **Neutrino Corporation 1.8.9+bf.1:** RC8's obfuscated `combat.systems.F` is RC7's `combat.systems.return`, with the same
    members. Two constants were remapped in Neutrino_FighterDroneSystemAI.
  - **Station Augments 2.4.3+bf.2** ("Port + safety net", "Accept 1-3, draft descriptions"):
    - the shield-shunt hook's six renamed classes and the interface methods were remapped in bytecode, by shape match of both
      cores, and its catch was widened to Throwable;
    - two codex descriptions were drafted and applied;
    - the original is the author's 2.4.3 GitHub release, with its asset hash checked ("Find author's 2.4.3").

  The live runs needed 93.59 (wait for the probe's save), 93.60 (GraphicsLib's cache) and 93.61 (descriptions draft), all
  merged the same day. The remap scripts are kept in each workspace's `scratch/rc7-remap/`. Station Augments' shield-shunt
  combat path needs a station with that augment in battle and was not exercised: a wrong mapping logs and skips it rather
  than crashing.
  Status: DONE 2026-11-19
- 96.3 **Docs pass**, by an agent with review: README, `docs/BRIDGEFORGE_REVIVAL_GUIDE.md`, `docs/LOCAL_HANDOFF.md`,
  `docs/ROADMAP_STATUS.md` and CLAUDE.md against what items 93.20-93.38, 95 and 96 changed; then push.
  **Done 2026-11-17.** An agent rewrote the five files for the 0.98.5a-RC7 target. The guide gained sections 0a (intake to
  archive), 2c (`src-to-jar`, `relink`), 6b (probe-group on the 0.98.5a rig, `probe_accepted.json`, `accept`), 12c (archive,
  refresh, restore, bump, close) and 12d (`target-impact`, `target-bump`, `retarget`). Every full command example in the five
  files was parsed against the CLI parser (134 parse; 5 are shorthand). The main session reviewed the diff and corrected
  three things: Nightcross (closed, not to do), the handoff's combat re-runs (93.39) and a user-profile path in the guide's
  `$rig`. Left for later, because each needs code and a golden-file change:
  - help texts that still name RC8 (`revive --vanilla-core`, `relink`, `scan --compile-check`, `rebuild-from-reference`,
    `content-diff`, `close --reason`);
  - `rig-doctor`, which compares mods with `0.98a` and so warns about every revived mod on the 0.98.5a rig;
  - `dependency-substitutes`, which never counts a 0.98.5a provider as current.

  With 96.5 A1.
  **The code left for later is done (checked 2026-12-24):** `rig-doctor` compares mods with the build the rig's core reports, and
  `dependency-substitutes` with the target's series; "0.98a" is only the fallback when neither is known. The help texts name the
  target. Those that still say RC8 cite a behaviour row or an example.
  Status: DONE 2026-12-24 (#385)
- 96.4 **Release.** Once item 95's PRs are merged: `release-notes assemble --version <next>`, the pyproject version, a PR; a
  tag only on the owner's word. Revived mods that change get their own `+bf.N` bump through `bump-version`.
  **Notes assembled 2026-11-17; the tag waits on the owner.** `release-notes assemble --version 0.4.0` moved the 88 pending
  `changelog.d/` fragments (items 79.7 to 96.6 and 93.44) under `## 0.4.0 (unreleased)` in CHANGELOG.md. The package version stays
  0.4.0, so there is no pyproject change. Salvor pins `bridgeforge>=0.4,<0.5` and BridgeForge stays its save-diagnosis provider
  (94 D4), so a 0.5 bump would also need Salvor's pin moved. Owner 2026-11-17: tag and publish v0.4.0 ("Yes"). The heading is
  dated `## 0.4.0 (2026-11-17)`, and an empty `## 0.4.1 (unreleased)` takes the next fragments.
  **Done 2026-11-17: v0.4.0 is published as a pre-release** (22:55 UTC). The receipt is `docs/RELEASE_0_4_0.md`.
  - The annotated tag `v0.4.0` peels to `128830f`, #112's merge.
  - Checked before tagging:
    - the full suite at that commit, in a clean worktree: 2969 tests, OK (skipped=12); hermeticity PASS;
    - main CI's nine jobs on that commit (run 44192728646). A tag push runs no CI since #107.
  - Wheel and sdist were built from a clean checkout. Every packaged file Git tracks equals its blob (wheel 400, sdist 721), and
    an installed-wheel check passed.
  - The draft's and then the public release's assets were downloaded. Both matched `SHA256SUMS.txt` and GitHub's digests.
  - It is a pre-release like 0.2.0: promotion waits on the paused live work, and is the owner's call.
  Status: DONE 2026-11-17
- 96.5 **Repo-wide suggestions** from three independent review agents on 2026-11-17 (performance and parallelism;
  architecture and process; CI and tooling). Measured on this machine, read-only. They are listed for the owner to
  approve, not done unasked. Sizes S/M/L, the most valuable first. Owner 2026-11-17: follow the recommended order of the
  suite-review handoff (FEATURE_GENOME_ROADMAP.md section 14), which takes the remaining small items after 96.4.
  - **A1 (S), first: records say RC8 after the switch to RC7.** Tania's archived report (2026-11-17) is titled
    "(0.98a-RC8)", says the scripts were "compiled against RC8", and heads its live run "(2026-11-17, RC8 rig)". The
    sources: `live/live_accept.py:114`; `probe/probe_group.py:991-993`, which also writes "Owner ran New Game" for
    harness runs; the archive credit line; the MOD_CHANGELOG lines; `master_log`; revive's "0.98a-RC8" fallback. Fix:
    one helper naming the build the core reports. Past records only matter as records (owner's rule for the G3 case).
    **Done 2026-11-17.** Two helpers in `game_version`:
    - `revival_build(working)` is the build a revived copy is for. That is its `gameVersion` (which revive's fixer and `retarget`
      set to the core's own build), else the target its last `revive` recorded, else none.
    - `rig_label(rig)` is "<build> rig", from the rig's core, or "rig (build not read)".

    They feed:
    - the ARCHIVE_NOTE credit line;
    - the MOD_CHANGELOG line (`mod_changelog.archived_text`). Lines for RC8 archives keep the words "RC8", so re-seeding adds
      no second line, and a note older than the credit line seeds as RC8;
    - the credits file;
    - `master_log` (its generic-line pattern takes any build);
    - the `accept` and group-record headings. The group record says "The run started a New Game..." rather than crediting
      the owner;
    - the report draft's title and compile line.

    Six help texts that called RC8 *the* core now say the target or the given core: `revive --vanilla-core`, `close --reason`,
    `relink`, `scan --compile-check`/`compile-check`, `content-diff` and `rebuild-from-reference`. Historical ids such as
    RC8-25 stay. Revive's documented `--target` fallback (0.98a-RC8 without a core) is unchanged: 36 tests run revive without a
    core, and the batch passes `@target`. Records written before the fix stay as they are, by the owner's rule. Tests:
    - `tests/test_build_labels.py`;
    - `tests/test_archive.py` `test_the_note_and_changelog_name_the_build_the_mod_was_revived_for`;
    - `tests/test_group_accept.py` `test_a_plain_record_names_the_rigs_build_and_not_the_owner`;
    - the `accept` headings in `tests/test_live_accept.py` and `tests/test_group_accept.py`, now on a synthetic rig whose core
      reports 0.98.5a-RC7 (`tests/bound_runs.write_core_build`).

    Left open, because each changes behaviour (96.3): `rig-doctor` compares mods with `0.98a`, and `dependency-substitutes`
    never counts a 0.98.5a provider as current.
    An independent review the same day found six problems, fixed in the same PR:
    - `revival_build` now takes the newer of a whole-build gameVersion and an applied revive's target. Revive's fixer
      leaves a same-release gameVersion such as 0.98.5a-RC3 under an RC7 target. "0.98a" alone and a dry run's target name no
      build.
    - Seeding tells a note with no credit line (RC8, as before) from a credit line naming no build ("revived and archived").
      The master log reads notes the same way (`mod_changelog.note_build`).
    - `GENERIC` matches only a whole generated line, so a hand-written "re-revived and archived after..." stays.
    - The accept and record headings read the core the run's manifest recorded at launch (`rig_core`), not wherever the
      junction points at accept time.
    - Three missed RC8 texts are gone: `close` writes "Not revivable" (the reason names the build), and two auto-explain
      reasons say "the game's parser" and "game schema".
    - The report draft's title and compile line are tested.

    Tests: `tests/test_build_labels.py` (same-release precedence, dry run, manifest core, the four kinds of note, generic
    negatives, the draft). Each review case fails on the first version (mutation-checked).
  - **Performance:**
    - P1 (S): one `javap` per jar, not per class (`settings_keys.py:116`, `procgen_args.py:151`). That is 40-77% of a
      scan (UAF: 252 launches, 52.8 of 68.6 s), and revive repeats it.
      **Done 2026-11-17.** `bytecode/javap_batch.class_listings` gives javap all of a jar's selected classes in one call, as
      many calls as the Windows command-line limit needs. It splits the output back per class by each listing's declaration
      line.
      - The split was checked with JDK 25: each listing equals that class's own call byte for byte. The test jar had an inner
        class, an enum, a generic interface, a class without a SourceFile attribute, string constants holding newlines and
        braces, and a missing class.
      - Entry names still pass `zipsafe.javap_class_name` (93.45).
      - Both checks use it.
      - A batch is used only when its listings name exactly the classes asked for, in order; otherwise it is read again one
        class at a time. An independent review found why: javap names the class a file declares, so `p/Foo.class`
        declaring `p.A` prints as `p.A`. Split by name, that listing was lost, and a decoy could replace a real class's
        listing. One call per class credited it to `p/Foo.class`, and so does the fallback.

      On UAF's three jars the two checks went from 252 javap launches and 49.5 s to 5 launches and 1.9-2.5 s, with identical
      results: 29 settings reads and 0 procgen suspects, the same SHA-256 for both lists.
      Tests: `tests/test_javap_batch.py`:
      - one launch per jar for both checks (3 launches before);
      - the split;
      - the command-line budget;
      - the declared-name cases: a misnamed file, a decoy, a class javap cannot read;
      - two real-javap comparisons with one call per class: a plain jar read in one launch, and a jar with a misnamed and a
        missing class.
      The 93.45 tests in `tests/test_untrusted_input.py` now watch `javap_batch`'s launches.
    - P2 (S-M): provider lookups read only each provider's `mod_info.json` (`substitutes.provider_for`). About 35 s per
      scan with providers (Bultach: 29.9 -> 68.2 s).
      **Done 2026-11-17.** `provider_for` and `provider_index` take `contents=False`, which reads only mod_info.json and leaves
      `provides` empty.
      - Five scan steps look providers up: `scan_classfile`, `scan_compile`, `scan_content`, `scan_libraries` and
        `scan_references`. They use only a provider's id, path and version, and now ask for just those. Before, one scan
        built the full index five times.
      - `dependency-substitutes`, revive's substitution cache and `corpus provider-index` still read contents.

      Measured on White_Legion with `In operation` as the provider root: providers added 3.1 s to a Bultach scan
      (17.5 -> 20.6 s) and now add 0.5 s (14.8 -> 15.3 s). The findings are the same 104, with the same SHA-256.
      Tests: `tests/test_substitutes.py` `IdOnlyProviderIndexTests`:
      - an id-only index opens no CSV or jar;
      - a whole scan asks only for ids.

      Both fail with their guard removed.
    - P3 (S): revive drops its duplicate final scan; compile-check caches its harness and core compile (about 2 s a scan).
      **Done 2026-11-17.**
      - **The duplicate scan was also the wrong scan.** After applying fixes, revive scanned the finished tree once more to
        write its artifacts, and that scan had no dependency providers, while every scan revive decides on has them
        (`_provider_roots`, which always includes the queue). So the scan the registry held, which `auto-open` and
        `assess` read, was not the one revive's status came from. Revive now registers its own last scan, with its
        provider roots in the registry context. Nothing in `working/` changes after that scan: packets and the ledger
        live in the workspace's `reports/`, and the fingerprint skips `working/reports/`.
      - **Compile-check** compiled RC7's 116 loose core scripts with every mod's (1.4 s of javac) and the Janino harness
        (0.4 s) on every scan, measured on White_Legion. Both now compile once per process, core and javac:
        - into a folder that process creates and removes at exit, keyed by every input's size and time. Nothing is shared
          between processes, so 93.51's planted-class route does not apply;
        - the core scripts against the core alone, as the game compiles them, with their classes last on the mod's
          classpath, so a mod jar's class still beats a same-named loose script, as in the game;
        - their errors are still reported (`vanilla_companion_errors`, and in `javac_returncode`).

      Tests:
      - `tests/test_revive.py`: every scan has providers, the registered report is the last scan, and the registry
        context and `assess` agree;
      - `tests/test_compile_check.py`: the companions compile once for two checks, and a broken core script is still
        reported.

      Each fails with its guard removed (mutation-checked).
    - P4 (S): AST facts resolve each file once (about 3.5 s a scan).
      **Done 2026-11-17.** A profile of a Sunrider scan (86 `.java` files, RC7 core, White_Legion) found the repeated work
      in `scan_javatext._blank_java_comments`: 4,523 calls and 5.06 s of a 24.8 s scan. About 40 source checks each blank
      every file's comments again. Results are now kept per text and mode for the process: least recently used first out,
      within 64 M characters (an entry counts its text and its result), under a lock; the values are strings, so a caller
      cannot change a cached one. All 129 call sites keep their code.
      After: 247 blankings, 0.51 s, and the scan took 18.8 s (both timed under cProfile). The 70 findings are the same
      (SHA-256 of the findings before and after).
      Tests: `tests/test_blank_comments_cache.py`: equal to the uncached result; each text and mode blanked once over 40
      passes, including a new string read again; the budget holds, and a text over it is blanked but not kept; 8 threads.
      The once and budget guards each fail with their guard removed (mutation-checked).
    - P6 (S): fix the quadratic `_invalid_utf8_offsets`. It is the suite's slowest test at 24 s, and large CP-1252
      files hit it too.
      **Done 2026-11-17.** One decode with a registered error handler. The handler records each undecodable byte and
      resumes one byte past it, which is where the old loop resumed, so the offsets are the same. They are collected per
      thread. `test_large_rules_csv_with_isolated_cp1252_byte_survives_the_fix` went from 37.6 s to under 0.75 s on
      White_Legion. Its five modules took 62.5 s before; with the new test module they took 21.5 s after. Test: `tests/test_utf8_offsets.py`: equal to the old
      loop on 610 inputs (truncated, overlong and surrogate sequences, stray bytes), unmixed across 8 threads, and a
      2.4 MB file with 120,000 isolated CP-1252 bytes.
    - P7 (S): parse the vanilla core once per process (about 2 s a scan, about 6 min per done-audit).
      **Done 2026-11-17.** A profile of a second Bultach scan in the same process showed three core readers called twice per
      scan and cached nothing:
      - `scan_jarchecks._vanilla_api_jar_class_info`: every class in starfarer.api.jar and starfarer_obf.jar;
      - `_vanilla_loose_script_fqns`;
      - `scan_content._vanilla_faction_ids`.

      Each is now read once per core per process. The key is the core's resolved path plus the API jars' size and
      modification time, and for factions the folder's modification time, so another build or a replaced jar is read
      again. The jar classes come back read-only and the script names as a frozenset; faction ids come back as a fresh set
      for each caller, because the rules check adds the mod's factions to it.
      Measured on RC7's core (White_Legion, under load): the jar classes take 0.56 s (6,442 classes), the scripts 0.02 s and
      the factions 0.04 s, and a repeat call under 1 ms. A scan called each twice, so the first scan saves about 0.6 s and
      every later scan in the process about 1.2 s. For `done-audit` over 184 archives that is about 4 minutes. Two Bultach
      scans gave the same 79 findings (same SHA-256) before and after.
      Tests: `tests/test_core_cache.py`:
      - parsed once;
      - read again after a jar changes;
      - read-only;
      - scripts read once;
      - each caller gets its own faction set.
    - P5, P8 (M, S): read each source and each jar class once per scan.
      **Done 2026-11-19.** Measured on Sunrider (86 `.java` files, 240 jar classes, RC7 core, White_Legion): one scan read its
      384 files 27,406 times and its jar classes 3,756 times; the lenient JSON parser ran 2,399 times. Per-check timing
      showed the reads themselves were cheap and two things cost:
      - `java_ast.analyze_sources` resolved a path for each of its 12,003 facts (3.4 of its 4.2 profiled seconds); it
        now resolves each of the 86 files once.
      - Each check re-parsed the same JSON files and jar classes. `scan_mod` now opens the existing bounded parse-reuse
        scope (`analysis_reuse.reuse_within`: 50,000 entries, 128 MB; an enclosing portfolio-worker scope is kept), so a
        file's JSON and a class's facts are parsed once per scan. Each hit is an independent copy, so a check that
        changes its result cannot affect another. Sunrider used 7,282 entries and 20 MB.
      Result, median of three fresh processes each scanning twice, identical findings (SHA-256 of the sorted findings):
      Sunrider 9.91 s -> 7.97 s first scan, 6.98 s -> 5.06 s second; UAF 23.25 s -> 18.73 s and 20.63 s -> 17.09 s.
      Left as they are: the core jars are parsed once per process already (P7), and the remaining raw text reads cost
      well under a second. `portfolio` without `--reuse-parses` now turns reuse off (`analysis_reuse.no_reuse`), so its
      reuse-on and reuse-off comparison still holds. Tests: `tests/test_scan_read_once.py` (each source resolved once
      for 50 facts, was 50 each; the reuse scope kept or opened and closed; a scan parses each JSON file once and its
      one jar class once, which was 23 times; scan_mod joins an enclosing scope and `no_reuse` turns it off). Removing
      either fix fails its test. An independent review found no behaviour change in the scan; its three points (the
      portfolio flag, the error type for an unknown AST line, thin tests) are taken.
    - P9 (M): memoize the AST helper in tests (an estimated 2-3 of 11 minutes).
      **Done 2026-11-19.** Measured first: over the whole suite (3,135 tests) `java_ast.analyze_sources` was called 1,390
      times, 930 of them on folders with no `.java` file (0.4 s); the 460 real JVM runs took 122 s on 329 distinct inputs. The
      memo is in `java_ast` itself, not only in tests, because a revive scans each mod several times: a result is keyed by
      each source's path relative to the root and its bytes, plus the helper's folder (its source digest), so an edited file
      or a new helper misses; each caller gets copies. It holds at most 1,024 results and 200,000 facts (one real mod gives
      up to 12,003). The same measurement afterwards: 70 s of AST time instead of 122 s (with other jobs on the machine).
      Tests that fake the helper's output clear it (`java_ast.clear_memo`). Tests: `tests/test_scan_read_once.py` (the same
      sources run the helper once, a caller's change does not reach the memo, new bytes run it again; fails without the memo).
    - P10 (M): a process pool for target-impact and corpus-index (5 -> about 1.5 min).
      **target-impact part done 2026-11-19.** Each mod's check (`mod_impact`) is independent and read-only, so `--jobs N`
      (default up to 4, one CPU left free; 1 keeps the in-process loop) checks mods in worker processes. The main process
      keeps the checkpoint, so an interrupted run still resumes; records stay in the mods' order and the JSON and markdown
      are unchanged. Progress lines now come in the order mods finish, numbered by mods finished, resumed ones first.
      Measured on White_Legion, RC8 -> RC7 over the owner's RC8 `mods` folder (191 mods, read-only): 68 s with one worker
      and 22 s with four once the files were cached (252 s for the first, cold run), and the two JSON results identical
      (12 BREAKS, 5 RELINK, 5 REVIEW, 169 CLEAN). On 8 mods the gain is small (6-8 s -> 5 s): each worker parses both cores
      once. corpus-index is not done: its indexers write to SQLite as they read, so a pool needs them split into read and
      write first.
      Tests: `tests/test_target_impact.py` (two workers give the same result, in the same order, with one progress line per
      mod; `--jobs 0` refused; the resume test reads the new numbering).
  - **CI and tooling:**
    - C3 (S): stop duplicate push and pull_request runs. 101 of 191 SHAs ran twice, and nine PRs queued for hours on
      2026-11-17. Docs-only PRs run only the doc-reading tests.
      **First half done 2026-11-17.** `.github/workflows/ci.yml` runs on `pull_request`, and on `push` only to `main`, so each
      PR commit runs once. A branch pushed without a PR runs no CI, and this repository opens a PR for every change. The
      docs-only path filter is still open: it needs a list of the tests that read documents (`tests/test_roadmap_lint`,
      `test_gates`, `test_checks_index`, `test_cli_golden` and others) and care that a required check still reports.
      **Done 2026-11-17.** A pull request that changes only documents runs Lint and a new Documentation tests job. Its other
      checks show as skipped, and a push to main still runs everything.
      - **The decision:** `tools/ci-scope.py` reads the pull request's own changes, its merge commit against the base. A
        change is documentation only when every changed path is a Markdown file outside `bridgeforge/`, `tests/`,
        `probe-mod/`, `tools/` and `.github/`. Markdown under those folders is input: package data
        (`kit_resources/TRIAL_GUIDE.md`), fixtures, CI.
      - **The list:** `tests/doc_tests.json` holds the test modules that read a document, with the documents each reads.
        - It was measured: the whole suite (2987 tests) ran under an audit hook on `open()`, and six modules opened a
          Markdown file in the checkout.
        - The guesses above were wrong: `test_gates` and `test_cli_golden` read none, and `test_release_notes` works on
          temporary copies.
        - The tests that start a child process were read by hand; none reads a repository document.
        - A documentation-only run is 46 tests in about 12 s here, against about 10 minutes for the suite.
      - **Every check name still reports:**
        - the single jobs skip whole, and a skipped job reports under its own name;
        - the matrix job runs and skips its steps, since a matrix job skipped whole reports once under its unexpanded name.
      - **A failed scope job runs everything:** each job that needs it carries `!cancelled()`. Otherwise a failed scope job
        would skip them, and skipped checks read as passed.
      - **Checked on GitHub** with a draft pull request based on this branch that changed one Markdown file (#126, closed
        unmerged, its branch deleted):
        - Change scope saw only `docs/INDEX.md` and set `docs_only=true`.
        - Lint and Documentation tests passed: 46 tests, hermeticity PASS.
        - The four matrix checks reported under their own names, in 4-7 s with their steps skipped.
        - Coverage, Dependency audit, uv.lock in sync and Shared fixtures showed as skipped.

      Tests: `tests/test_ci_scope.py`:
      - the classifier and its command line;
      - the list, and that each document it names is documentation;
      - the workflow's wiring.

      Each guard fails its test when removed (mutation-checked).
    - C1 (S): the git hooks never run (`.githooks/` is ignored and `core.hooksPath` is unset). A pre-commit that
      regenerates the generated files would have caught the stale CHECKS.md.
      **Done 2026-11-17.**
      - The hooks are tracked in `tools/githooks/` (`pre-commit`, `pre-push`, executable). They call the tracked
        `tools/precommit-check.ps1` and `tools/prepush-check.ps1`, and skip with a note where there is no PowerShell.
      - Enable them once per clone with `git config core.hooksPath tools/githooks`. The relative path works in every worktree.
      - The pre-commit check now also runs `docs-index --check` when Python files are staged. Checked by hand: with a staged
        new scan function it refused with exit 14 and named the fix; on clean changes it passed in 7.8 s.
      - `hygiene` reports the hooks: SKIPPED in a repository without `tools/githooks/`, PASS when `core.hooksPath` points
        there, otherwise a FINDING with the fix.

      Tests: `tests/test_hygiene.py` `HooksTests`:
      - a repository without the hooks is skipped;
      - off is a FINDING with the fix, and on passes;
      - this repository's hooks are tracked as executable and call its checks, including the `docs-index --check` call.

      The last two fail with their guard removed (mutation-checked).
    - C5 (S): a pre-push static tier plus tests selected by import, under 2 minutes.
      **Done 2026-11-17.** `tools/prepush-check.ps1` runs in three tiers:
      1. the report-status check;
      2. the static tier: ruff on the Python files the branch changed against origin/main, and `docs-index --check`
         (seconds; it catches what a commit made with the hooks off let through);
      3. the tests from `tools/prepush-select.py`, run as `tests/run_partitioned.py --partition fast --modules ...`, so the
         cases in `tests/slow_tests.json` are left to CI's slow job.
      It prints the static and total seconds, and a note when a push goes over 120 s.
      - The selection is one rule, `merge_train.select_test_modules`, shared with merge-train. It takes the cross-cutting
        tests, the tests named after a changed module (as before), and now the tests that import it: an AST read of every
        test file, including imports inside a test, `from pkg import module`, and a root facade of the same name.
        P4's change to `scan/scan_javatext.py` matched no test by name; two test modules import it
        (`test_blank_comments_cache`, `test_mod_guarded_missions`).
      - A module that more than 25 test modules import is central: `scan/scanner.py` has 73, 967 tests, 234 s on
        White_Legion. For such a module only the tests named after it run, and a note says CI runs the rest.
      - The PowerShell copy of the name mapping is gone, along with the test that kept it in step with Python's.
      Tests: `tests/test_merge_train.py`:
      - selection by import (nested, inside a test, by package, by facade; a file that does not parse);
      - the central-module cap and its note;
      - the script's tier order;
      - `prepush-select.py` prints the shared rule.

      `tests/test_source_paths.py` checks that the script has no mapping of its own. The import match and the facade
      match each fail with their guard removed (mutation-checked).
    - C6 (S): the same JDK locally and on CI, and `-encoding` on every test javac (14 of 16 lack it).
      **Done 2026-11-18.** CI installed Temurin 17 while the suite ran locally on JDK 25 (White_Legion has only
      Adoptium 25 builds). `.java-version` (25) now names one version: every setup-java step in `ci.yml` and `weekly.yml`
      reads it (`java-version-file`), and `tests/support.javac_path` asks `find_jdk(prefer_major=...)` for that version
      first, so a machine holding several JDKs compiles test fixtures with CI's. `java_toolchain.jdk_major` reads a JDK's
      `release` file. Fixtures still compile with `--release 17` where they did before.
      A count over `tests/` found 24 javac command lists without `-encoding` in 19 files, not 14 of 16; each now passes
      `-encoding UTF-8` (javac otherwise reads the platform code page on Windows and UTF-8 on Ubuntu).
      Tests: `tests/test_jdk_consistency.py`: every setup-java step reads `.java-version`; an AST check fails on a test
      javac list with no `-encoding` (a starred `DEFAULT_JAVAC_ARGS` counts); `jdk_major`; the preferred version beating
      the search order; and the local JDK matching `.java-version` (skipped with the two versions named when it does not).
      All three guards fail with their fix removed (mutation-checked).
    - C7, C8 (S): wall-clock budgets to `process_time`, `timeout-minutes`, `buffer=True`; a shared setup step and a
      pinned ruff (weekly.yml drifted from ci.yml and failed 5 weeks running).
      **Done 2026-11-18.**
      - C7: the four tests that budget a CPU-bound check (`test_forwarding_methods`, `test_target_delta`, two in
        `test_scan_robustness`) measure `time.process_time()`, not the wall clock, so a busy runner cannot fail them. The
        scan runs in one process, so its own CPU is what the budget is about; javap children are not counted. The tests
        that time a real wait (the launch watchdog, an escalation timeout) keep `monotonic`. Every job in `ci.yml` and
        `weekly.yml` has `timeout-minutes`, about three times its slowest recent run (Windows fast 11.2 min -> 35). The
        suite runners (`run_partitioned.py`, `run_reversed.py`) and the coverage job's `unittest discover -b` buffer each test's
        output, so only a failing test's prints reach the log.
      - C8: `.github/actions/setup-bridgeforge` (composite) sets up Python, the `.java-version` JDK and the install for
        every job that runs the suite: docs, coverage, the test matrix and weekly. `pyproject.toml` pins ruff with
        `required-version = "==0.17.5"`; ci.yml's ruff-action names that version, and the hooks and the PR skill's
        `checks.sh` run `uvx ruff@<pin>`.
      Tests: `tests/test_ci_setup.py`: every job has a timeout; jobs that run `test_guard` use the shared setup and only
      the action sets up Java; CI, both hooks and `checks.sh` use the pinned ruff; the runners buffer output.
      Each guard fails with its fix removed (mutation-checked).
    - C2 (M): time-balanced shards with coverage inside the Ubuntu ones (Windows-fast is 12 min now; PR results in
      about 5-6).
      **Done 2026-11-18.** The test matrix is Windows and Ubuntu x four shards, `tests/run_partitioned.py --shard K/4`.
      - Shards take whole test modules (class fixtures stay together), dealt longest first to the least loaded shard
        (`shard_modules`), so every module runs exactly once and the split is the same on every runner. A module with no
        measured weight counts as the median.
      - The weights are `tests/module_timings.json`: seconds per module from a timed full run on White_Legion (322 modules,
        630 s), written by `tools/module-timings.py` (the largest sum wins over several reports). Four shards come out at
        158 s each; the largest module, `test_behavior_observations`, takes 79 s.
      - The Ubuntu shards run under `coverage run -p` and upload `coverage-data-<K>`; the coverage job downloads, combines and
        applies the floor once every shard passed, instead of running the whole suite again under coverage (5 minutes).
      - The fast/slow split stays for the pre-push hook; CI no longer uses it. Main has no branch protection, so the renamed
        checks block nothing (checked 2026-11-18).
      Tests: `tests/test_test_shards.py` (each module once, longest first, the median for an unmeasured module, whole modules
      in order, a bad spec refused, the measured weights covering the suite and balancing four shards within a tenth, the
      weights tool); `tests/test_ci_scope.py` (the coverage job combines the Ubuntu shards after they pass, the matrix and
      the `/4` agree); `tests/test_ci_setup.py` (every shard run goes through the buffered runner). A wrong shard index fails
      them (mutation-checked).
    - C4 (M): a machine-state sandbox for the suite: winreg raises unless patched; HOME, APPDATA and TEMP point at temp
      folders.
      **Narrowed to S (owner 2026-11-18: "I like your recommended route for C4").** Only the registry guard: in
      `tests/support.py`, any `winreg` call raises unless the test patches it. `rig/rig_prefs.py` writes
      `HKCU\Software\JavaSoft\Prefs\com\fs\starfarer` (the key that also holds the licence key) and rig-doctor reads
      `LongPathsEnabled` from HKLM; today only each test's own patch keeps them off the real registry. HOME, APPDATA and
      TEMP are not redirected: 5 modules read the home folder, the tests already use temp folders, and redirecting them
      would change git's, javac's, java's and uv's environment in every test that starts one. Patch the home folder in a
      test if one of those 5 modules ever needs it.
      **Done 2026-11-18.** `tests/support.py` wraps `winreg.OpenKey`, `OpenKeyEx`, `CreateKey`, `CreateKeyEx`, `DeleteKey` and
      `DeleteKeyEx` on import: any key outside `HKEY_CURRENT_USER\Software\BridgeForgeTests` raises `RegistryGuardError`.
      It is not an `OSError`, because rig-doctor catches `OSError` as "unreadable" and would hide the access. A test that
      patches one of those calls replaces the guard on purpose. Discovery imports every test module before a test runs and
      194 of 317 import `support`, so a whole run is guarded from its first test; the four modules that reach registry
      code without importing it now do, and a test keeps it so.
      The guard found real reads at once: the tests that call `rig_doctor()` and `test_reference_rigs` read HKLM
      `LongPathsEnabled`, so their result depended on the machine; `test_rig_doctor_environment`'s "unknown long-path
      setting" test asked the real key and accepted either answer. They now patch `_long_paths_enabled`, and that test
      asserts PASS for an unknown setting. No test wrote to the preferences key.
      Tests: `tests/test_registry_guard.py` (the preferences key and HKLM refused; the guard's error escapes rig-doctor's
      `except OSError`; the test root allowed and a look-alike prefix refused; a patch replaces the guard and is restored;
      registry-reaching modules import `support`). Removing the guard fails five of them; widening the prefix rule fails
      one (mutation-checked).
    - C9 (M): shared test fixtures (`_write` is copied in 60 files; 39 copies write CRLF on Windows).
      **Done 2026-11-18.** `tests/support.write_text(path, text)` makes the parent folders and writes UTF-8 with LF. 48 test
      modules' own `_write` copies (the two-line make-folder-and-write body, with `write_text` or `write_bytes`) are replaced
      by `from tests.support import write_text as _write`, so no call site changed; the 40 of them that wrote through
      `write_text` wrote CRLF on Windows. 13 variants stay (other parameters, bytes or JSON data, a return value).
      Tests: `tests/test_test_helpers.py` (the writer's folders and LF bytes; no test module keeps a canonical copy, an AST
      check that caught the unannotated copy in `test_done_audit` the first pass missed; the detector's cases). The 704
      tests of the 47 first-pass modules passed with LF fixtures before the full suite.
  - **Architecture and process:**
    - A3 (S): `escalation run --all` breaks the long-running rule (no progress, no checkpoint). `auto-open` and
      `atlas migrations` are missing from the list, and a test should require it.
      **Done 2026-11-17.** All three now print progress and resume from a checkpoint, and all three are listed in
      `progress.LONG_RUNNING_COMMANDS`.
      - `escalation run --all` prints one line per packet and offers `--quiet`. Finished packets go to
        `reports/escalations/run-all.partial.jsonl`, so an interrupted run resumes after the last one; an agent attempt can
        take half an hour.
      - `auto-open` keeps each finished workspace in `<queue>/auto-open.partial.jsonl`.
      - `atlas migrations` keeps each finished pair in `<--write DIR>/<stem>.partial.jsonl`, when the pair labels are
        unique. Without `--write` it keeps none: the atlas folder is not its to write into.
      - Each checkpoint is removed when its run completes.
      - A checkpoint's header names the inputs that change a result, so a changed input starts the run afresh instead of
        reusing a stale record:
        - `escalation run --all`: every run option and each packet file's SHA-256, so packets `revive` wrote afresh are
          run, not skipped. A packet that finished counts as done whatever its outcome; naming it runs it again.
        - `auto-open`: the standing fixer approvals, and each workspace's scan registry, REVIVE.json, escalation ledger
          and packets, and baseline, by size and time. This is how `escalation queue` holds REVIVE.json's time. An edit
          inside `working/` that no scan recorded is not seen by a resumed walk.
        - `atlas migrations`: the API jars, by the SHA-256 the api-diff catalogue records. A pair is known by its label,
          so a pair whose folders changed in between keeps its rows.
        - `Checkpoint` takes a longer list for the same run (ROADMAP 49). The approvals and the API jars are therefore
          a string and a dict, not lists: an independent review found that one more approved fixer, or swapped jars,
          resumed with stale rows.
      - The new list test runs the other way round from the old one: every command that offers `--quiet` must be
        listed, since `--quiet` exists only where a command prints per-item progress. It found exactly `auto-open` and
        `atlas migrations`.

      Tests: `tests/test_progress.py` `LongRunningListTests`:
      - the reverse list check;
      - one resume test per command: interrupted on the second item, then resumed, the finished item is not redone and
        the checkpoint is gone;
      - tests that a changed input starts afresh: a rewritten packet, another `--timeout` or `--auto-accept`, a
        workspace revived in between, one more approved fixer, other or swapped API jars.

      Each fails with its guard removed (mutation-checked).
    - A8 (S): the revival guide still teaches the RC8 workflow (docs pass, 96.3).
      **Done 2026-11-18.** A8 was recorded at 12:28 on 2026-11-17; 96.3 rewrote the guide for RC7 at 13:58 the same day.
      This closes what 96.3 left for later, because each needed code:
      - `rig-doctor` compared every enabled mod with a fixed `0.98a`, so it warned about every mod revived to 0.98.5a on
        the 0.98.5a rig. `rig_doctor.rig_base_game_version` now reads the rig core's own build (`core_build`), falling back
        to `0.98a`. The guide's section 1 said the check was still wrong; it now says what it does.
      - `dependency-substitutes` counted a provider as current only at `0.98a`, so a 0.98.5a provider was never EXACT.
        `substitutes.target_series` takes a given core's build, else (no core given) `bridgeforge-state/target.json`'s, else
        `0.98a`; `rank` and `cover` take that series and the report names it (`target_series`). The report key stays
        `targets_0.98a` (reports and revive options carry it) and means "targets the current series". The 0.98.5a
        launcher unchecks a 0.98a mod, so on an RC7 core a 0.98a provider is no longer current either.
      - Eleven `--help` texts that called the core "RC8" now say "target" (`shadow-triage`, `strip-plan`,
        `substitution-proposals`, `value-proposals`, `api-diff`, `port-interfaces`, `scan --removed-content`, `fix
        --reference-core`, two in `rig-doctor`). The six 96.3 named were already fixed. Kept: `revive --target`'s
        `0.98a-RC8` fallback (the real default), `target-impact`'s example and the `RC8-nn` behaviour ids.
      Tests: `tests/test_rig_doctor.py` (a 0.98.5a-RC7 core warns about a 0.98a mod and not a 0.98.5a one);
      `tests/test_substitutes.py` (on an RC7 core the 0.98.5a provider is EXACT and chosen, the 0.98a one PARTIAL; the
      series from a recorded target and a named core's precedence). Both fixes fail their tests when removed
      (mutation-checked).
    - A9 (S): retire two dead tools scripts and a fourth status list (`prepush-check.ps1` lacks NOT_REVIVABLE).
      **Done 2026-11-18.**
      - `tools/build-done-master-log.ps1` and `tools/copy-done-archives-with-readme.ps1` are deleted, with their
        `.gitignore` exceptions. `master_log.py` (item 65) writes `Done/MASTER_LOG.md` after every archive, and `archive`
        writes each archive's `-with-readme.zip`; nothing called either script. `tools/RepairZorg18.java` stays: it is the
        record of how that release was repaired.
      - The pre-push report check matched its own list of seven statuses, which lacked NOT_REVIVABLE, so a report closed
        with `close --status NOT_REVIVABLE` (95.15) would have blocked a push. `tools/report-status-check.py` matches
        `report_status.REPORT_STATUSES` instead (the same any-word rule as before). It runs once Python is found; with no
        Python the hook now skips it along with the tests.
      Tests: `tests/test_report_status_check.py`: every status in the shared list passes, a report with none fails, a
      NOT_REVIVABLE report passes, the script names no statuses of its own, and the two scripts are gone. Dropping
      NOT_REVIVABLE from the check fails two of them (mutation-checked).
    - A2 (S/M): one resolver for the checkout and the state folder. The `.venv` holds a stale non-editable copy,
      0.4.0, 68 files behind.
      **Done 2026-11-18.** `bridgeforge/paths.py`: `checkout_root()` (the source tree) and `data_root()`, `state_dir()`,
      `ops_dir()`, `done_dir()` (In operation/, Done/, bridgeforge-state/). Without `BRIDGEFORGE_DATA_ROOT` both are the
      checkout, which is what every module computed before, so nothing moves; with it, the data defaults follow it. That is
      what White_Legion needs: its checkouts are worktrees under `bridgeforge-state/github-fixes/`, three levels below the
      real data.
      - 22 module-relative roots in 20 modules now go through it. The data ones (`substitutes.REPO_ROOT` and
        `java_toolchain.REPO_ROOT`, which 10 modules import, `novelty`, `bootstrap`, `build_tag`, `reference_rigs`,
        `release`, `test_plan`, `cmd_archive`'s restore, `cmd_revive`'s Done, `rig-doctor`'s baselines and working
        copies) use `data_root()`. The source-tree ones (`checks_index`, `release_notes`, the probe build and release copy,
        `atlas_predictions`, the capacity, duel and raid mods, `MOD_CHANGELOG.md`) use `checkout_root()`. rig-doctor has a
        second patchable helper, `_checkout_root()`, because it reads both. Package-internal paths (`probe_profiles`,
        `scan_registry`, the `PYTHONPATH` handed to child runs) stay as they were.
      - The suite never sees the variable: `tests/support.py` drops it and `test_guard` starts the suite without it.
      - `hygiene` has a new check, `installed_package`: a plain install, or an editable one at another version, is a
        finding, with the fix (an editable install of the main checkout, not a worktree). On White_Legion it reports the
        `.venv`'s plain 0.4.0 copy.
      Not changed: the command-line defaults written as `Path("bridgeforge-state") / ...` stay relative to the folder a
      command runs in, as documented.
      Tests: `tests/test_paths.py`: both roots default to the checkout; the variable moves the data root and not the source
      tree; a fresh interpreter's module defaults follow it; no module computes a data folder from `__file__`; the suite
      never sees it; the install check (plain, editable at another version, editable at this one, none). The hygiene tests
      patch the install check (machine state). Removing the routing, the plain-install finding or the suite's environment
      strip each fails a test (mutation-checked).
      Follow-up the same day: run from White_Legion's main checkout, the check read an old build's gitignored
      `bridgeforge.egg-info` there (the current folder is on `sys.path`) and called the fresh editable install plain.
      `hygiene._installed_distribution` now skips the checkout's own folder; `test_paths` covers it (mutation-checked). With
      that, the main checkout was fast-forwarded to main and the `.venv` reinstalled editable: `installed_package` PASS, 0.4.2.
    - A7 (S/M): MOD_CHANGELOG and release decisions as fragments, since two machines now write them.
      **Done 2026-11-18.** Test1's `archive` and White_Legion's sessions both edited `MOD_CHANGELOG.md` and
      `bridgeforge/release_policy.json`, so two branches changed the same lines (the 2026-11-17 archives).
      - `mod_changelog.add_entry` writes one file in `mod-changelog.d/` beside `MOD_CHANGELOG.md`, named by date, mod and a
        hash of the line, so the same entry made on both machines is the same file. An entry already in the file or a
        fragment is not added again. `merged_text` / `sections` read the file and the fragments together; the master log's
        timeline and `seed_from_archives` use them.
      - `release.record_policy_decision` writes `bridgeforge/release_policy.d/<mod>.json` (the existing key's spelling);
        `_load_policy`, which every reader goes through, lays the fragments over the file and refuses a malformed one. The
        wheel ships `release_policy.d/*.json`.
      - `release-notes assemble` folds both kinds into their files with the changelog (LF), and `--check` lists them.
      Tests: `tests/test_record_fragments.py` (the file untouched, one file for the same entry on two machines, no
      duplicate of a filed entry, assemble and its dry run, the master log seeing pending entries; a decision laid over
      the file with its key's spelling, folded, a malformed one refused, the package data; `release-notes --check` and
      `assemble` over both). Eight test modules that read the two files directly now read the merged views. Removing the overlay,
      the fold or the duplicate check each fails a test (mutation-checked).
    - A4, A5, A6, A10 (M): one public module for mod files (11 resolvers, 5 `_mod_info` loaders); split the `run_cli`
      if-chains (10 of the 13 functions over 200 lines); split the 1,000-line modules with a size ratchet; one shared
      tree hash with 93.27's cache (13 copies of `_sha256`).
      **A4 Done 2026-11-18.** `bridgeforge/mod_files.py` holds the shapes that were copied: `read_mod_info` (lenient, an
      object or None), `find_mod_root` (the folder or its only child holding mod_info.json, raising `ModRootError`, a
      ValueError), `nearest_mod_root` (the same, returning None) and `workspace_or_mod_root` (`working/` first). Four
      `_mod_info` loaders (live_trust, mass_test, probe_group, target_impact) and five resolvers (copy_drift, prepare_test,
      intake, value_proposals, vendor_plan) now call it; each keeps its own error class. Resolvers with other rules stay
      put and the module says why (build_tag searches two levels, supersession reads original/, target_impact follows
      Done/'s layout, master_log skips original/ and workspace/). Tests: `tests/test_mod_files.py`, including a guard that
      fails when any of those nine functions gets its own mod_info.json path back (checked by restoring vendor_plan's copy).
      Not in scope, left for a later change: 57 one-line inline reads (`_load_lenient_json_file(x / "mod_info.json")`,
      e.g. game_version, behavior_discovery, campaign_layout, cmd_shadow, descriptions_draft) could call `read_mod_info`.
      **A5 Done 2026-11-18.** The ten `run_cli` functions over 200 lines (cmd_rig 437, cmd_corpus 396, cmd_archive 346,
      cmd_bytecode 276, cmd_translate 235, cmd_analysis 233, cmd_revive 231, cmd_scan 225, cmd_probe_group 224, cmd_save
      208) are now a `_HANDLERS` table and one `_run_<command>(args)` per command (120 commands, 112 handlers); probe-group's
      sub-command chain is a `_SUB_COMMANDS` table of eight functions plus `report`. A command's own conditional branches
      (`vendor-copy --plan`, `build-tag --record-only`, the seven `escalation` sub-commands, `compat-set install`) stay in
      its handler, in their old order; `intake`/`board` and the eight save readers share one handler as before. The move
      was done by a script and checked by AST: every handler's statements equal what `run_cli` ran for that command, and
      nothing outside `run_cli` changed. An independent review found no behaviour change. `checks_index` skips `_run_*` as
      it skips `_scan_*`, so docs/CHECKS.md's scanner-helper table is unchanged. Tests: `tests/test_cli_handlers.py` (each
      table equals the command's `COMMAND_MODULES` entry; an unknown command still returns 2; probe-group's table matches
      its parser; `compat-set` with another sub-command returns 2; a failed probe-group smoke prints its JSON once and
      returns 1, an error returns 2, a stopped record returns 1; a ratchet: no new function over 200 lines, the three left
      being `build_archaeology`, `_scan_variant_validity` and `_scan_sources`).
      **A6 Done 2026-11-19.** The four modules over 1,000 lines are split along their seams; the moved code is unchanged
      apart from the one write noted below.
      - behavior_discovery (1,274) -> behavior_discovery 594 (archaeology, the behaviour model) + behavior_evaluation 702
        (probe and save baselines, synthesized tests, expected changes, diff, release evaluation, decisions, coverage).
      - probe_group (1,115) -> probe_group 692 (plan, install, bisect) + probe/probe_record 447 (report, record, smoke).
      - translation (1,086) -> translation 702 (export, prefill, apply, check) + translation_formats 409 (the CSV,
        JSON-like, loose Java, text-line and class-file readers and writers).
      - dossier (1,076) -> dossier 560 (assembly, findings, open questions) + dossier_sections 311 (inventory, artifacts)
        + dossier_render 218 (markdown).
      Each new module depends on the old one or not at all, never both ways. Callers import from the module that defines
      the name (no shims; Project Salvor imports none of the four). A script moved the statements and an AST check
      confirmed every top-level statement of each old module is in exactly one of its parts. The one exception:
      `_write_expected_decision`'s hand-made temp-file-and-replace is now `atomic_write_text` (the same bytes), so
      behavior_discovery's safeio baseline drops by one. record_group's bare `write_text` of REVIVAL_REPORT.md stays bare (an
      atomic replace fails on Windows while an editor holds the file) and its count moves with it to probe/probe_record.py.
      An independent review found no blocking bugs. Tests: `tests/test_module_size.py` (no module over 800 lines unless
      listed with a cap equal to its length, so it cannot grow back; only revive.py, 886, is listed; fails on the old
      1,076-line dossier and on a cap left above its module).
      **A10 Done 2026-11-19.** `bridgeforge/file_hash.py` holds `sha256_file` (streamed in 1 MiB blocks),
      `sha256_file_or_none` (None when not a file) and `file_hashes(root)` ({posix relative path: digest}, sorted). The
      roadmap counted 13 copies of `_sha256`; a search over every function that hashes file contents found 31 that
      compute one of these three results. 28 of them, in 27 modules, are now the shared functions, imported under their
      old names so no call site changed (api_diff, archive,
      archive_intake, src_to_jar, decompiler, dossier, escalation_policy, explain_proofs, evaluation, live_trust,
      move_machine, fixers/presets, reference_rigs, research_decompile, revise, revive, run_manifest, save_snapshot (two),
      scan_registry, shadow_triage, snapshot_restore, substitution_proposals, targets, translation, validate,
      vendor_plan, workspace). workspace's importers (case_identity, fold, migrate, provenance) import from file_hash.
      Three keep their own result for a missing file and call it: lookup (None on any read error), value_proposals ("")
      and escalation_review.snapshot_dir ({} for a missing folder). Streamed and whole-file reads give the same digest.
      Left apart, and the module says why: provenance and scan_registry fold a tree into one digest that is stored;
      revival_audit hashes an open stream in upper case; content_diff, runtime and working_tree build other digests;
      escalation's `_tree` skips `.pre-bf-` files; kit_resources/verify_kit ships in the kit and must not import
      bridgeforge. 93.27's cache (not built) is meant to sit behind `file_hashes`. Tests: `tests/test_file_hash.py`
      (digests equal hashlib's for empty, small and multi-chunk files; None and OSError cases; nested tree order; each of
      the 27 routed names is the shared function; the three wrappers' missing-file results). revive.py lost its copy, so
      A6's size ratchet lowered its cap from 886 to 884, as designed; docs/CHECKS.md lost scan_registry's `_sha256` row.
  **Closed 2026-12-25 (owner 2026-12-25: "yes to all").** P10 (a process pool for corpus-index) and A4's inline mod_info reads move to the whole-repo review, item 106.
  Status: CLOSED (remainder moved to item 106, owner 2026-12-25)
- 96.6 (S) **`archive` does what `record --archive` does first.** On 2026-11-17 the owner said "archive all". All four plain
  `archive` runs refused (Templars, KoC, Eridani, Scrapyard):
  - `audit-explain --auto` then proved 9 of their unexplained files: KoC's moved work files, Scrapyard's credits file and
    Templars' added CSV rows;
  - three lacked the licence decision the owner's standing rule gives (2026-09-27);
  - Eridani's 9 translated files went unproven because translate-batch kept its records in `scratch/translate-work/`, not
    `scratch/translation/`.

  `record --archive` already applied both; plain `archive` applied neither.
  **Done 2026-11-17.**
  - `archive.prepare_archive` (used by `archive`) proves what the files prove, checks the gate and, when the gate allows,
    records the standing LOCAL_ONLY decision for a mod with none.
  - `release.apply_standing_licence` is now shared with `record_group`. A recorded decision is never changed.
  - A refusal lists what was proven and recorded.
  - `prepare_for_audit` copies a translate-batch work folder's records (`export.json` with mode TRANSLATION_EXPORT, and
    `translations.json`) into `reports/translation/`, so the translation proof sees them.
  - `record_policy_decision` writes LF: a plain `write_text` had given Test1's policy file CRLF. One bare write converted.
  - The revive skill describes the plain-archive path and the rule to explain only from records.

  Tests: `tests/test_archive_prepare.py`:
  - plain archive with a proven difference and no decision;
  - a recorded decision kept;
  - a refused archive records no licence;
  - LF;
  - the translate-batch proof.

  Each fails on the old code.
  An independent review the same day found problems, fixed in the same PR:
  - The translation proof was CJK counts plus any record in `reports/translation/`. Copying translate-batch's
    `export.json`, which it writes before translating, armed the proof for any such workspace. It passed a CSV that lost a
    Chinese row, and jars whose bytes happened to decode as CJK. Now it applies only to CSV and JSON-like files, and only
    when every difference replaces Chinese display text (`_translation_only`): a CSV keeps its rows and each changed cell
    held CJK; a JSON-like file keeps its structure and each changed value is a string that held CJK. Values are compared,
    so an id changed on the same line as a name fails.
  - The standing licence was written before `archive_mod`'s own refusals (an existing `Done/<Mod>`, a short
    `--allow-unexplained` reason). `prepare_archive` now only returns the CURRENT live result's date. `archive_mod`
    applies the standing decision in memory and writes it to `release_policy.json` only once the archive is written.
  - A gate passed by a live waiver has no run date, so the reason claimed "live-validated <today>". Now a waiver gives no
    standing decision, and the owner records one with `release-policy set`.
  - An unreadable record (SHIPPED_CHANGES.json) refuses with exit 2 instead of a traceback.
  - The workspace path is resolved before its id is read.

  Tests (each fails on the first version):
  - `test_a_translation_record_proves_nothing_but_a_translation`;
  - `test_a_refusal_after_the_gate_leaves_the_policy_as_it_was`;
  - `test_a_waived_live_result_gets_no_standing_decision`;
  - `test_an_unreadable_record_refuses_without_a_traceback`.

  Left as they were: a proof recorded on a refused attempt is keyed by path and not re-checked when the file changes again
  (older design); `record_group` still records the standing licence before `archive_mod`.
  Status: DONE 2026-11-17
- 96.7 (S) **Release 0.4.1: the four security fixes.** The owner was asked, 2026-11-17, whether to tag a 0.4.1 with the javap
  fix once it merged, and to add a known-issue line to v0.4.0's release page: "yes". The security review that followed 93.45
  found 93.46-93.48.
  - **What 0.4.1 carries:** all four fixes (93.45 #113, 93.46 #115, 93.47 #116, 93.48 #117) and the v0.4.0 receipt (#114).
  - **What waits:** 96.5's performance items (P1 #118, P2 #119, P7) go into the next version, so this release is only its
    fixes.
  - **The notices:** v0.4.0's release page carries a known-issue note, added after #113. `docs/RELEASE_0_4_0.md` has a
    section listing the four problems and their fixes.
  - **The notes and the version:** `release-notes assemble --version 0.4.1` moved the five fragments under
    `## 0.4.1 (2026-11-17)`, and an empty `## 0.4.2 (unreleased)` takes the next ones. The package version is 0.4.1
    (pyproject, `bridgeforge/__init__.py`, `uv.lock`). Salvor's pin `bridgeforge>=0.4,<0.5` covers it.
  - **Publication:** tag and publish follow 0.4.0's process (`docs/RELEASE_0_4_0.md`). The receipt will be
    `docs/RELEASE_0_4_1.md`.

  **Done 2026-11-17: v0.4.1 is published, and is the first full release** (2026-11-18 01:02 UTC as a pre-release, made a
  full release at 01:23 UTC). The receipt is `docs/RELEASE_0_4_1.md`.
  - The annotated tag `v0.4.1` peels to `ed77cbb`, #121's merge.
  - Checked before tagging:
    - the full suite at that commit, in a clean worktree: 2987 tests, OK (skipped=12); hermeticity PASS;
    - main CI's nine jobs on that commit (run 44210899558). A tag push runs no CI since #107.
  - Wheel and sdist were built from a clean checkout. Every packaged file Git tracks equals its blob (wheel 400, sdist 722), and
    an installed-wheel check passed, before tagging and again on the wheel downloaded from the public release.
  - The draft's and then the public release's assets were downloaded. Both matched `SHA256SUMS.txt` and GitHub's digests, and
    the blob check passed again on the public download.
  - v0.4.0's release page now names all four problems and links v0.4.1; only that paragraph changed.
  - Owner, the same evening: "You can make it a full release instead of pre-release".
    - At 01:23 UTC v0.4.1 became a full release, marked Latest. Its notes' opening sentence now says so; nothing else changed.
    - Read back: the flags, `releases/latest`, the notes, the asset digests and the tag.
    - 0.4.0 and 0.2.0 stay pre-releases. A full release certifies the package, not any mod: the live work stays open.
  Status: DONE 2026-11-17

**95. Less hand work and faster re-validation for game updates (owner 2026-11-17: "1 through 5 add to roadmap. 6 I'm not sure we can do that always but if it can be optional that would be great. All others approved."; "Implement the smaller items not the greater phases like S and G").**
**Approved.** Found taking the six-mod batch, United Aurora Federation and Sunrider through revival and live tests on
2026-11-16/17. Sizes: S small, M medium, L large; the small ones are implemented first, one pull request each. The S and G
phases are not part of this item.
Catalogue (owner: "start the scan on already revived mods ... just catalogue what needs to be done"): `target-impact` RC8 ->
0.98.5a-RC7 over the 175 mods in Done/ ran in about 5 minutes on Test1 (2026-11-17): CLEAN 167, BREAKS 4, RELINK 3, REVIEW 1.
Finding what a build changes is already quick; the time goes to full scans and live runs (95.7, 95.10, 95.11). BREAKS: Kadur
Remnant (the gated `jar-call-signature-changed` fixer clears it), Vayra's Sector (95.14), Neutrino Corporation 1.8.9 and Station
Augments (calls into obfuscated game classes: hand ports; check the authors' current releases first). RELINK: 95.13. REVIEW:
YunruCore's `hullmod:low_maintenance` collides with a hull mod RC7 added. Informational: Ironclads replaces `ship_data.csv`
without RC7's new columns `parts/dmod`, `salary` and `salMult`, read as blank (whether a blank salary changes crew costs is
unproven).
- 96.8 (S) **Release 0.4.2: 96.5's performance, CI and small items.** Owner 2026-11-18: "Go ahead with 0.42 release"
  (0.4.2, the version after 0.4.1), cut once C7/C8 (#137), A8 (#138), A9 (#139) and C4 (#140) merged.
  - **What 0.4.2 carries:** the 22 fragments since v0.4.1, now under `## 0.4.2` in CHANGELOG: save-doctor fixes (93.52,
    93.53, 93.55's FACTION_UNDEFINED) and the RC7 menu reader (93.54); 96.5's performance items P1, P2, P3, P4 and P7;
    the CI and tooling items C1, C3, C4, C5, C6, C7/C8; A3, A8 and A9; the 0.4.1 receipt, two archive records and two
    roadmap notes (93.49-93.51, the G series queued).
  - **This PR:** `release-notes assemble --version 0.4.2`; the version in `pyproject.toml`, `bridgeforge/__init__.py` and
    `uv.lock`; README, BUGS.md and ROADMAP_STATUS name 0.4.2; CHANGELOG opens `## 0.4.3 (unreleased)`.
  - **After it merges:** the full suite at the merge commit, main CI, wheel and sdist built and checked as for 0.4.1, the
    annotated tag `v0.4.2`, a full GitHub release marked Latest (as 0.4.1 became) with the wheel, sdist and
    `SHA256SUMS.txt`, and a receipt, `docs/RELEASE_0_4_2.md`.
  **Done 2026-11-18.** Published 2026-11-19 02:36:42 UTC as a full release marked Latest: source `4e71782` (#141), annotated
  tag `v0.4.2` (object `c5eb5f1`). Suite at the source commit 3075 tests OK; main CI passed (run 44443836062); 401 wheel and
  732 sdist files equal their blobs, checked again on the public download; the installed-wheel check passed on both wheels.
  `docs/RELEASE_0_4_2.md` is the receipt, with the asset hashes.
  Status: DONE 2026-11-18
- 96.9 (S) **The live harness checks where it is, and logs when it acted.** After Escape, Exit and OK, `to_mission_list`
  clicked Missions blind. When those keys were lost (93.59: during the probe's save), the run went on clicking the campaign
  map until LIVE_STUCK, with nothing in the result saying why.
  - Read the screen after leaving the campaign: when no main menu is found (`screen_read.main_menu_buttons`), take a
    screenshot, press Escape again and retry once, then stop with a stage that names the screen, so the next unknown cause is
    recovered from or named.
  - Record each key and click with the game log's length at that moment. A stall report then reads, for example, "Escape at log
    offset X, 1.0 s after `campaign END`, while 'Saving to' had no 'Saving stage 8'". Today that took a manual log comparison.
  Priority: now, stacked on 93.59 (the remaining 96.2 live runs).
  **Done 2026-11-19.**
  - `live_run.to_mission_list` leaves the campaign, then reads the screen up to six times, a second apart, for the main menu's
    Missions button. If none is found it takes a screenshot (`<log>.leave-campaign.png`) and sends Escape, Exit and OK once
    more. If the menu is still not there, the run stops LIVE_STUCK at `leave-campaign` and nothing more is clicked. When the
    screen cannot be read the clicks are blind as before.
  - `drive` wraps the hands in `live_run.recording`. Every key, click and scroll goes to `LiveResult.actions` as
    `{t, action, log_bytes}`, and a stuck run writes them to `<log>.actions.json`.
  - Tests: `tests/test_live_run.py`, whose `FakeGame` gains a readable screen whose menu shows after N Exit-OK clicks:
    - a lost first exit is seen, photographed and sent again;
    - a menu that never shows stops at `leave-campaign` after one retry, with its actions saved;
    - a first exit that works needs no retry;
    - every action is recorded against a growing log.
    Removing the retry, or the recording, fails two tests each (mutation-checked).
  Status: DONE 2026-11-19
- 96.10 (S) **`restore-from-done` for a re-port.** Porting Vayra's Sector to RC7 took three manual steps:
  - a September workspace of the same name made the restore refuse ("already exists"). It was moved to
    `In operation/_stale-2026-11-19/` by hand;
  - the restored REVIVAL_REPORT (the RC8 one, LIVE_VALIDATED) made revive's draft refuse ("Would overwrite"). It needed
    `revival-report-draft --force`;
  - Station Augments cannot be restored at all: its shipped folder is "Station Augments", not the archive's name.
  `restore-from-done --for-retarget` should move a stale workspace aside (never delete; DOC-001), keep the old report as the
  previous build's, and find the shipped folder from the archive's own record. Priority: now (Station Augments is a 96.2 port).
  **Done 2026-11-19.**
  - `restore_from_done` finds the shipped folder: `Done/<X>/<X>`, or else the archive's one other folder with a
    `mod_info.json` (`original/` and `workspace/` excluded). Two candidates are refused by name.
  - `--for-retarget` moves an existing workspace to `<queue>/_stale-<date>/` (a free name; never deleted), and keeps the
    restored REVIVAL_REPORT and REVIVAL_PLAN as `*.previous-build.md`.
  - `target_impact._workspace_for` treats any shipped folder of a `Done/<Archive>` as an archive, so "Station Augments" is
    restored, not acted on in place. Its restore step carries `--for-retarget`.
  - Tests:
    - `tests/test_workspace_tools.py`: a shipped folder named otherwise; two mod folders refused; an existing workspace kept
      without the flag and moved aside with it; reports renamed; a second re-port the same day keeps both stale copies;
    - `tests/test_target_impact.py`: the Station Augments layout gets a restore step.
  - Mutation-checked: without the rename, or with `original/` counted as a mod folder, a test fails.
  Status: DONE 2026-11-19
- 96.11 (M) **Revive applies the build-change fixes it is approved for.** `jar-call-signature-changed` is found by
  `target-impact`'s API diff, not by the scan, so `revive --approve jar-call-signature-changed` changed nothing for Vayra's
  Sector, and the fixer had to run as `bridgeforge fix ... --finding jar-call-signature-changed --apply` (as for Kadur
  Remnant). When revive has a target core, it should run the jar linkage check against it so these fixers run in the normal
  flow (`relink` likewise). Priority: after the G series (it pays off at the next game build).
  **Owner 2026-11-22:** kept queued after the G series ("I want to be able to port mods to future updates specifically
  abandoned mods.").
  **Built 2026-12-19.**
  - **Why the fixer did nothing.** The scan has reported `jar-call-signature-changed` since item 89. In this queue,
    though, `linkage.unresolved_references` counted Salvage Everything's jar as a provider, and that jar bundles 3000 game
    API classes, among them the old `PersonBountyEventData`. So Vayra's Sector's `reportSuccess()V` break was never
    reported. Another mod's copy of a class the core defines now provides nothing. On copies, revive with
    `--approve jar-call-signature-changed --apply` against RC10:
    - main: 62 -> 62 findings, jar unchanged;
    - branch: 64 -> 62 findings, `jars/VayraSector.jar` rewritten.
    Read-only over the 333 queue workspaces on RC10, the same copy hid 23 references in 9 mods, among them:
    - Vayra-Merged's two `reportSuccess()V` calls;
    - DroneLib's `isBeingIgnored()Z`;
    - `addImageWithText(F)V` in Exotica, DME and FSF ExtendPack.
  - **obf-relink inside revive** (`revive_build.py`). A `jar-linkage-unresolved` reference into a game internal gets
    `obf-relink`'s plan. The plan runs from the installed core whose version is exactly the `working/mod_info.json`
    gameVersion at entry (or `--relink-from CORE`) to the target. It applies only with `--approve obf-relink` named for the
    run, because every mapping is REVIEW. A standing approval, `jar-linkage-unresolved`'s included, reports the plan only.
    - Every gameVersion fix waits while any jar is unrelinked (HELD), so the next run still finds the old core. That
      covers the same-base stamp (RC9 -> RC10) and the other-base fixer (0.97a -> 0.98.5a). Revive's rounds defer the
      other-base fixer (`deferring_stamp`), and it runs after the relink.
    - Station Augments' RC9 jar (copy): the plan was AWAITING_APPROVAL unnamed. Named, the result was APPLIED, 22 -> 20
      findings, and every one of the jar's 234 entries is byte-identical to the hand-relinked jar archived LIVE_VALIDATED
      (100.8).
    - Wide Horizons 1.5.1b: READY, 1 class. CTB 0.5.7c declares 0.98a-RC8, so NO_OLD_CORE; with `--relink-from` RC9 both
      jars are READY.
  - `relink` (return-type only) already ran under `jar-linkage-unresolved`. A bytecode helper that cannot build is now a
    refused fixer, not a crashed revive.
  - Tests:
    - `tests/test_jar_linkage.py` `test_another_mods_copy_of_a_game_class_does_not_hide_a_break`;
    - `tests/test_jar_call_rewrites.py` `test_revive_applies_the_approved_jar_fix_beside_a_neighbour_bundling_the_old_api`;
    - `tests/test_revive_build.py`: named, standing, dry-run, no old core, stamp held, other-base fix held, partial, exact
      core, crash.
  - Mutation-checked: 14 mutants, all caught.
  - **Owner 2026-12-19, on the four questions of #311: "To answer your questions yes your recommendations sound good."**
    1. `obf-relink` stays named per run; no standing approval covers it.
    2. Mappings that rest on declaration order alone apply when `obf-relink` is named, as now. REVIVE.md counts them, and
       those paths are live-tested first.
    3. A gameVersion fix to another base waits for the relink as the same-base stamp does (built above).
    4. Rescan the 9 queue mods whose breaks Salvage Everything's copy hid, Vayra-Merged first.
  Status: DONE 2026-12-19 (#311)
- 96.12 (S) **Syncing a mod into the rig leaves stale files.** `probe-group install`'s sync and `prepare-test --sync` add
  and update files and never remove one (`sync_working_copy`: "never deleting extras"). Broken Star's bf.4 fix moved two
  `data/weapons/decorative/*.wpn` into `data/weapons/`, and the rig copy kept the old ones. P962BS5 passed live, but record
  refused it: "staged files differ from the candidate working copy". It took a hand move to `_rig-0985a/_stale-staged-2026-11-19/`
  and a re-run (BS6). Sync should move a rig file the working copy no longer has into a dated holding folder in the rig
  (never deleting it), and say so. Priority: with 95.4.
  **Done 2026-11-22.**
  - **What sync does now:** `sync_working_copy` (used by `probe-group install` and `rig-up`) moves each rig file the
    working copy no longer ships into `<rig>/_stale-staged/<UTC time>/<mod folder>/<path>`. It never deletes one, and
    reports what it moved ("moved N the working copy no longer has to ...").
  - **Before:** the drift count included those files, so every later sync reported drift again and never converged.
  - **Batches:** two syncs in one second get separate folders.
  - **Case:** a rig path that differs from a shipped one only in case is the same file on Windows, so it is not
    moved (review of #214: the rig lost and regained it on alternate syncs).
  - **Tests:** `tests/test_probe_group.py` `SyncStaleFilesTests`:
    - the stale file moved intact, and the next sync finds nothing to do;
    - a new rig folder copied whole;
    - two stale batches kept apart.
  - **Mutation-checked:** 4 mutants, all caught after a passing baseline.
  Status: DONE 2026-11-22
- 96.13 (S) **The probe writes no combat END when a battle ends early.** `BfProbeCombatPlugin` writes `combat-perf`,
  `combat-summary` and `combat END` only once `combatSeconds` have passed. In P962SA2-LIVE-0985a-20261119 Station Augments'
  one frigate destroyed the filler enemy first: the game closed the battle (mission score 100%), and the probe wrote none of
  the three. The run ended LIVE_STUCK at combat-round-1 ("no 'combat END' probe line"), although the battle had ended. P962SA,
  where the fight lasted the full time, ended normally. The plugin should write them as well when the engine ends the combat
  itself. That needs a probe release, checked first against RC7's `CombatEngineAPI` for the call that says combat is over.
  **Done 2026-11-22 (code; its live proof is the first 0.3.4 run).**
  - **Evidence:** javap of RC7's `starfarer.api.jar` shows `CombatEngineAPI.isCombatOver()`, `endCombat(float)` and
    `endCombat(float, FleetSide)`.
  - **Probe 0.3.4's `BfProbeCombatPlugin`** ends a battle and writes its END lines when one of these happens:
    - the configured time runs out (as before);
    - a runaway field (as before);
    - the engine says combat is over, checked before the pause check, since the game may sit on its own end screen;
    - one side has no live ship left after ships were deployed.
  - **A new `combat-end|<reason>` line** gives the time and the hull ids still alive per side. It is WARN only for a
    runaway.
  - **The report:** `probe_record.combat_rounds` carries `ended` (reason and detail per battle). `probe-group report`
    prints a battle that ended early ("side-wiped" or "engine-ended"), since hulls meant to deploy later may not have
    fought.
  - **Rebuilt** with `build-probe-mod` against RC7: 54 classes. The release copy is updated, version 0.3.4.
  - **Tests:** `tests/test_probe_group.py` `CombatRoundsTests` (the reasons parsed; the existing round cases carry
    `ended`).
  - **The Java end conditions are proven only live,** by the first run on probe 0.3.4.
  - **Review of #216 (advisor and an independent review):** ships appear one per frame (SR6 logged them about 20 ms
    apart, owner 0 first), so the first version would have called every battle `side-wiped` at once.
    - **Both sides seen:** a side counts as wiped only once both sides have had a live ship.
    - **No reserves:** only when that side has nothing left in reserve (`CombatFleetManagerAPI.getReservesCopy()`,
      javap of RC7).
    - **The engine's own end** needs both sides seen too, since a mission opens paused on its deployment screen.
    - Rebuilt: 54 classes.
    - **The live pass condition:** an ordinary group ends with `reason=time` near 60 s, and every planned hull has a
      `combat-deployment` line.
  - **Live 2026-11-22:** P034-TANIA-20261122 and P034-BULTACH-20261122 on Test1's RC7 rig, probe 0.3.4: LIVE_DONE both. Every
    battle (1 and 2) logged `combat-end` with reason `time` at t=60s. The report shows FATAL 0, MOD-ERROR 0 and both members
    PASS; `run-manifest check` is ACCEPTABLE. Not recorded: these are re-tests of archived mods, run to prove the probe.
  Status: DONE 2026-11-22
- 96.14 (M) **A tool for game classes the obfuscator renamed.** Neutrino Corporation and Station Augments both called game
  classes that RC7's obfuscator renamed with unchanged members (`systems.F` -> `systems.return`, `specs.do` -> `specs.M`,
  `ai.ooOO` -> `ai.C`, ...). Each port needed hand tools, kept in the workspaces' `scratch/rc7-remap/`:
  - a shape matcher over `javap` of both cores (`match.py`);
  - an exact member lister (`members.py`);
  - a constant-pool rewrite (`remap_class.py`);
  - a core-ASM remapper that renames declared interface methods and changed calls (`SaRemap.java`).

  `target-impact` should propose the old-to-new class and method map when it reports a missing obfuscated class, with each
  match's score and the evidence (shape share, agreeing field types). A gated fixer should apply an accepted map to a jar's
  classes, using the bundled ASM, and re-check linkage and interfaces. Priority: after the G series (the next game build).
  **Owner 2026-11-22:** kept queued after the G series ("I want to be able to port mods to future updates specifically
  abandoned mods.").
  **Closed 2026-12-22 (owner: "Yes to all 3").** 100.2 built it: `bytecode/obf_match.py` matches classes and members by
  structure across two cores, `obf-relink` rewrites a jar's references and overriding method names and re-checks each on the new
  core, and `revive` offers it (96.11). `target-impact` checks that a full map exists and names `obf-relink` as the step; the
  map with its evidence is in that command's report, not in the catalogue. Proven live on Station Augments (RC10-SA1).
  Status: CLOSED (delivered by 100.2 and 96.11)
- 96.15 (S) **A snapshot error that never clears.** Test1's `state-snapshot` reported one error on every run, "Permission
  denied" on `Done/_previous/Fuel-Siphoning-1.2.2/Readme.txt`. That file no longer exists. The error came from a
  `snapshot.partial.jsonl` line written before H4 (2026-10-12), which checkpointed the Done source together with its error.
  Each later run reused that line and never walked Done again, so the checkpoint was never finished and
  `snapshot-restore-check` (R8) refused.
  **Done 2026-11-19.** A checkpointed source that carries errors is walked again.
  Test: `tests/test_state_snapshot.py` `test_a_checkpointed_source_that_carries_errors_is_walked_again`. On Test1 the stale
  checkpoint was moved aside (kept as `snapshot.partial.jsonl.stale-20261119`) and a fresh snapshot started. Gate R8 stays
  open until that snapshot ends with no errors and `snapshot-restore-check` passes. That snapshot ended the same day with 0
  errors, and its checkpoint cleared.
  Status: DONE 2026-11-19
- 96.17 (S) **The restore check judged mod copies by strict JSON.** On Test1, 2026-11-19, `snapshot-restore-check`
  restored and verified all 460,382 files of the fresh snapshot into `C:\Users\exxec\BridgeForge-restore-check-20261119`,
  then failed its status check. Every failure was "not readable JSON" in a mod copy kept under `bridgeforge-state`
  (closure checkpoints and original references, such as a `mod_info.json` with a trailing comma or a `sounds.json` with `#`
  comments), all legal for the game. `_status_check` ran strict `json.loads` on every `.json` there.
  **Done 2026-11-19.** A file with a `mod_info.json` at or above it, inside the state folder, is read with the suite's one
  lenient reader (`scan_json._parse_json`). BridgeForge's own state files stay strict. Test:
  `tests/test_snapshot_restore.py` `test_a_mod_copy_kept_in_state_is_judged_as_the_game_reads_it`: a lenient mod copy
  passes, while broken mod JSON and lenient own state both fail. It was red before the change.
  Re-judging the restored copy left two problems, both inside `s1-completion-20261025` and byte-identical to the source:
  an empty `finalize.stdout.json` and a deliberately invalid test fixture. When `restore_check` knows the source root, a
  JSON file the source holds with the same bytes is now reported under `inherited_from_source`, not as a fault. Test:
  `test_json_the_source_holds_unreadable_too_is_inherited_not_a_fault`.
  **Gate R8, restore half: PASS (Test1, 2026-11-19).** 460,382 files restored and hash-verified. The status check,
  re-judged on the restored copy without restoring again, gives PASS on 330 labels with 0 problems and 2 inherited.
  **Gate R8, rig half: PASS (Test1, 2026-11-19).** A rig built inside the restored copy (`In operation/_rig-r8`: a
  junction to the RC7 core, the primary rig's `fast_rendering/`, launcher bat, LazyLib, MagicLib and StarsectorPrepatcher)
  ran with `BRIDGEFORGE_DATA_ROOT` set to the restored copy. `probe-group plan --retest` and `install --also-enable
  starsector_prepatcher` staged Kadur Remnant from the restored workspace (its working tree hashes the same as the
  primary's). R8-RIG-20261119 (`live --direct`, FR + Prepatcher): LIVE_DONE, report PASS, FATAL 0, MOD-ERROR 0;
  `run-manifest check` ACCEPTABLE, member `kadur_remnant` PASS with the candidate hash equal to the workspace's now. A
  reading of the primary rig (newest mtime of logs, saves, mods and `bridgeforge-state`; hashes of `rig_up_state.json` and
  `enabled_mods.json`) taken before setup and after the run is identical. From the restore: the queue, the workspace and the
  state the commands read. From the environment: the game install, the JDK, Fast Rendering and the libraries. Nothing was
  recorded or archived under the restored root: its `snapshot.json` names the real snapshot folder. `restore-manifest.json`
  was not edited, so its `recoverable` still reads false; no command records the rig scenario.
  Status: DONE 2026-11-19
- 96.16 (S) **A flaky research test on Windows CI.** `tests/test_research_inputs.py`
  `test_flags_reach_the_report_and_the_cache_lands_beside_the_report` failed once on Windows shard 3/4 for PR #185 (run
  44643449898): it found 2 cached `TemCrusade.java` copies where it expects 1. It passes locally, and main's run on the
  same merge commit passed (44644028462). Recorded 2026-11-19, after the PR was merged on an UNSTABLE status by mistake.
  **Done 2026-11-19, the same day.** It failed again in slice 5's local full suite and passed five times run alone. The
  cause is in the test, not the product:
  - The decompile cache is keyed by the jar's SHA-256, which is right.
  - The fixture's `make_jar` used `writestr(name, data)`, which stamps each entry with the current time. The working
    and original `Tem.jar` were built moments apart, so under load they could fall on either side of a zip timestamp's
    two-second boundary. They then hashed apart and made two cache folders.
  - Reproduced: two jars built 2.1 s apart hashed `1938697e…` and `38aaa31d…`.
  - The fix is a fixed `ZipInfo` time in `make_jar`. The same reproduction now gives one hash.
  Status: DONE 2026-11-19
- 95.1 (M) **Owner rulings as standing policy.** The owner ruled the same way many times: CSV rows with no file that nothing uses
  (Musashi, Bultach, UAF: "keep them and ignore warning if it doesn't affect anything"), findings the reference build shares in a
  mod that works there (UAF: "Your clear to proceed"), and behaviour as authored with evidence (Sunrider: "yes"). Encode them as
  rules in `AUTOMATION_POLICY.json`, each with its evidence check (no reference found, unchanged on the reference build, guard
  present), so the acceptance is written with that evidence and only exceptions reach the owner. On 2026-11-17 the owner ruled on
  64 baseline findings (UAF 39, Sunrider 25) and 24 probe findings (Musashi 4, Bultach 2, Tania 6, UAF 12); measure on these how
  many the rules settle before enabling them.
  - **The class-sweep rule, built 2026-12-25:** `probe-group class-rule TESTID [--apply]` (`probe/class_rule.py`). It accepts a line only
    when the missing class is a known optional mod's, that mod was not enabled, the mod integrates with it (a mod_info dependency, or
    the class named only in that mod's own data folder), nothing else in the mod names the class, and it loaded in the newest run of the
    same files on the same build with that mod enabled. Each acceptance holds only while that mod is off and that class is the one
    missing (`only_while_missing`, read by the report and by `record`); hand-written entries without it hide the line always, as
    before. An independent review found the last two points missing in the first version.
    On six runs of 2026-12-24 it accepted SEEKER's six lines and one of Sunrider's two, and left the rest for a person. The Sunrider
    line it left is a real fault the hand ruling had missed: `SunriderQuestSkipPlugin` calls `EnableMission.addAvaIfNeeded()`, and
    `EnableMission` implements a Console Commands interface. Tests: `tests/test_class_rule.py`.
  **Closed 2026-12-25 (owner 2026-12-25: "yes to all").** The rulings that came up most are rules now; the rest goes to the review of improvements across the repos.
  Status: CLOSED (the common rulings are delivered, owner 2026-12-25)
- 95.2 (M) **Findings the previous build shares, labelled (93.34).** The owner's decision sheet shows what the target build changes
  first and the pre-existing findings apart.
  Added 2026-11-19 (96.2 lessons): also label a finding whose check is newer than the archive's live validation. Vayra's Sector's
  three `saved-object-holds-market-ref` packets came from a check added after its 2026-10-05 RC8 archive, so the same code was
  live-validated without them; the sheet should say so with both dates. Owner 2026-11-19, asked about the order of this
  session's suggestions: "if these are useful now prioritize their implementation now if not save them for after G series
  implementation or at your recommended order". Priority: after the G series (it pays off at the next game build).
  **Owner 2026-11-22:** kept queued after the G series ("I want to be able to port mods to future updates specifically
  abandoned mods.").
  **Built 2026-12-19** (`bridgeforge/previous_build.py`). Revive scans the same `working/` again against the previous build.
  That build is the one `bridgeforge-state/targets/<target>/build.json` names as `previous`, at its recorded core, whose jars
  must match the recorded fingerprint. The scan uses the same providers, compile check and the previous build as target. Each
  finding is compared by baseline key:
  - PRE_EXISTING: the same classification, explanation and evidence, ignoring core paths and the two build names;
  - CHANGED: the same key with other text;
  - INTRODUCED: absent from the previous scan;
  - UNKNOWN: absent, but the previous scan holds an UNKNOWN finding the target scan lacks (that scan decided less); also every
    finding when there is no previous core, or when the lookup or scan fails, with the reason.
  The scan is skipped when there is no packet and no report draft. Where the labels show:
  - REVIVE.md lists the packets in that order: what the target introduces or changes, then UNKNOWN, then "Already so on
    <build>";
  - each packet .md has an "On the previous build" section;
  - `escalation sheet` adds the `previous_build` and `check_newer` columns and puts the target build's rows first (schema 3);
  - the drafted revival report labels its review and accepted items.
  Check age: `bridgeforge/check_dates.json` (`tools/check-dates.py`, from `git log --first-parent` over `bridgeforge/`) dates
  each literal finding id's first mainline appearance. That date is a lower bound for the check (a renamed id takes the
  rename's date), so a finding is labelled only when it is strictly after the mod's last live validation. The validation is the
  newest PASS in `reports/live_runs.jsonl`, or a `## Live (probe) run` heading in a LIVE_VALIDATED revival report, including
  the archived `*.previous-build.md`. A probe-run heading gives its date through its test id. Both dates and the test id are
  shown. On a scratch copy of Vayra's Sector's RC8 workspace (validated GRP1B-20261005), revived against RC10: its three
  `saved-object-holds-market-ref` packets read "Already so on 0.98.5a-RC9", each with "check first in BridgeForge 2026-10-11,
  after the last live validation 2026-10-05". The `jar-call-signature-changed` packet reads the same, with the check dated
  2026-11-15. Mutation-checked with `mutate_batch.py`, every mutant caught. Tests: `tests/test_previous_build.py` (classify,
  registry core, compare, validation date, check dates and their table, packets, revive, sheet, report draft).
  Status: DONE 2026-12-19 (#315)
- 95.3 (M) **One command per stage chain.** `revive-queue` (93.14): intake, revive, decision sheet, accept, input-tier fixes
  (`bridgeforge fix`, which revive does not apply), report draft; `live-queue`: install, smoke, live, report and record per group,
  unattended, resuming after the last finished step. Each of these is a separate command today, and the Test1 live runs needed
  hand-written task scripts.
  Added 2026-11-19 (96.2 lessons): the 96.2 runs used a hand-written `.cmd` per group (rig-doctor, install, live, report), then a
  separate record and archive. `live-queue PLAN --archive-on-pass` should record and archive a passing group under the owner's
  standing 96.2 permission ("archive them if they pass") and stop on anything else with its triage. Priority: now, the
  `live-queue` half (the remaining 96.2 groups and every re-test).
  **`live-queue` done 2026-11-19** (the `revive-queue` half stays open).
  - `bridgeforge probe-group live-queue --plan P [--group N ...] [--archive [--refresh] --note "..."]` (`bridgeforge/live_queue.py`).
    It runs the plan's groups in order: install (staging providers, probe save after checks, `--also-enable`), `live_run`,
    then `group_report`.
  - With `--archive`, a group that ended LIVE_DONE goes through `record_group(..., archive=True, accept=True)`. A run that
    did not finish is never recorded: its log and the harness's actions file (96.9) go to the summary.
  - The summary's `attention` list holds an error, an unfinished run, a member that did not PASS, and (with `--archive`) a
    PASS member left unarchived, with the reason record gave. Vayra's Sector passed live on 2026-11-19, then needed four
    things explained by hand before archiving: an uncovered caught exception, files changed by the RC8 revival's fixers, a
    junk copy and the resulting stale live result.
  - One progress line per group and a checkpoint (`("probe-group", "live-queue")` in `LONG_RUNNING_COMMANDS`).
  - On Test1 it still needs the direct-start overrides of `live-wrappers/live_direct.py` until 95.4: pass that `play`.
  - Tests: `tests/test_live_queue.py`:
    - passing groups archived, a stuck one not, and listed with its triage;
    - nothing recorded without `--archive`;
    - a failing member left out;
    - a PASS left unarchived listed with why;
    - only the chosen groups run;
    - an interrupted queue resumes after its last finished group;
    - a group's error does not stop the queue.

    Mutation-checked: recording a stuck run, recording without `--archive`, and dropping the unarchived-PASS rule each fail
    a test.
  **The `revive-queue` half built 2026-12-22 (owner: "yes, proceed with that order"): `bridgeforge revive-batch`**
  (`bridgeforge/revive_batch.py`).
  - *`start MOD... --sheet S.csv`:* intake of each ZIP or folder (or a workspace already in the queue), revive with every permitted
    fix, then one sheet with every question a person must answer about these mods. `escalation sheet` holds decision-tier rows only;
    a batch sheet also holds the input-tier ones (77 packets in the queue had no sheet) and the automatic fixes that wait for a yes.
    `fix_changes` says what the row's fixer would change per mod or why it cannot run.
  - *`finish S.csv`:* checks every answer, applies them, revives again, drafts the reports, and gives each mod's state
    (READY_FOR_LIVE_TEST, QUESTIONS, AGENT_WORK, REPORT_BLOCKED, ERROR). While questions remain it writes a follow-up sheet.
  - *An answer does what it says and no more.* `accept` adds exactly the finding keys asked about; two questions that share a key are
    accepted together or not at all. `fix` runs an input-tier fixer on that mod, or names an automatic one for that mod's revive, so
    revive's own gates hold; every question about the finding must say `fix`. No answer changes nothing. Queue-wide approvals and
    standing rulings are left to `escalation rule` and `escalation sheet`.
  - *Checked before anything is applied,* and each answered mod again just before its answers are applied, after an interruption too:
    one that was revived again, edited, closed or live-validated since is left alone. READY needs this revive's own report draft.
  - *Limits:* every open mod of the batch is revived again, answered or not, so unasked permitted fixes can run on it. An approved
    automatic fixer also takes findings of its id that first show up in that revive. Two batch commands at once on one queue share
    revive-queue's checkpoint.
  - *Independent reviews* found the first two versions doing more than they were told (25 defects: a fix reaching accepted
    findings, a live-validated mod edited, an old row answering a new question, a held version stamp written). The third version does
    less instead of guarding more; each case that still applies is a test. A third review found it sound apart from six small points,
    fixed too: question numbers Excel reads as dates, a sheet that named one of a fixer's files, and an approval that outlived an edit.
  - *Real trial (2026-12-23, scratch copy, RC10):* United Aurora Federation 0.8.4c1 from its ZIP. Five questions; the sheet came back
    in Excel's form with one `accept`, two `fix` and two `skip`. Exactly those three were applied, both fixes with backups, and the two
    skipped questions came back on the follow-up sheet.
  - *Not in it:* agent packets are counted, not run; live tests stay with `live-queue`.
  - *Tests:* `tests/test_revive_batch.py`, 34 cases, one of them stopping `finish` at each save of its record. 30 mutants, all caught.
  Status: DONE 2026-12-23 (`live-queue` 2026-11-19; `revive-batch` #369)
- 95.4 (M) **A live harness without wrappers.** Direct start (93.21), first-run preferences pre-flight and pins (93.28), the
  report's own run config (93.29), mission-list reading (93.37) and the run's own save (93.38) in `probe-group smoke|live|record`,
  so `bridgeforge-state/live-wrappers/` can retire.
  **Direct start done 2026-11-19; live confirmation on Test1 pending.** The pins (93.28), the report's run config (93.29), the
  mission list (93.37) and the run's save (93.38) were already in BridgeForge (2026-11-23: of 93.29, only `live` and `record`
  bind the run's own config; `probe-group report` still reads the rig's, so 93.29 is reopened). The wrappers' remaining job was the direct start,
  done by patching BridgeForge at run time. It is built in now:
  - `bridgeforge/live/direct_start.py`. `DirectStart(resolution, client_top)` gives:
    - the game's JAVA_TOOL_OPTIONS (`-DlaunchDirect=true -DstartRes=WxH -DstartFS=false -DstartSound=true`), added to any
      already set;
    - the launcher resolution pin for the run;
    - `place_window`, which moves the game window so its client area starts at screen y `client_top` (Windows), in place
      of the launcher click.
  - `launch.start_game(..., env=)` gives the options to the game process alone; the wrapper set them process-wide.
  - `running_game`/`live_run`, `run_boot_test` and `smoke_group` take `direct=`. `live_queue` passes it to every group's run.
  - CLI: `probe-group live|smoke|live-queue --direct [--resolution WxH] [--client-top Y]`. `--resolution` and `--client-top`
    without `--direct` are refused, and so is `live --save-reload --direct` (the reload's second start still goes through
    the launcher).
  - Test1's runs become, for example: `probe-group live TESTID --direct --client-top -200 --bat run-j25-frpp.bat`.
  - Tests: `tests/test_direct_start.py`:
    - options, environment (the caller's not changed) and pins;
    - malformed resolutions refused;
    - `start_game` passes the environment;
    - CLI validation;
    - `running_game` with `direct` places the window and never clicks the launcher; without it, it clicks as before.

    Mutation-checked: always clicking the launcher, or dropping `env` from `start_game`, fails the tests.
  - Left: one Test1 run without the wrappers to confirm, then delete `live-wrappers/live_direct.py` and `smoke_direct.py`
    (`setup_frpp.py` writes the Fast Rendering + Prepatcher bat, 93.42); `--save-reload` with `--direct`.
  - **Confirmed live 2026-11-19.** On Test1, `probe-group live P954-DIRECT-0985a-20261119 --direct --client-top -200 --bat
    run-j25-frpp.bat` ran Broken Star's group (PLAN-962b group 2) with no wrapper script. It ended LIVE_DONE (main-menu,
    campaign, probe-saved, combat-1), and the report read PASS, FATAL 0, MOD-ERROR 0. Nothing was recorded: it was a harness
    check. The wrapper scripts are local and git-ignored; they go when the owner says so.
  - Wrappers deleted on both PCs 2026-11-19 (owner: "yes").
  - `--save-reload` with `--direct` added the same day. `save_reload_run.reload_run(direct=)` starts the reload's second game
    directly too, and the CLI no longer refuses the pair. This unblocks the gates that need a save-reload run on Test1:
    bf-0b-15 (SEEKER Betelgeuse) and bf-strag-station-augments. Test: `tests/test_direct_start.py` (the reload start receives
    `direct`). Without the pass-through the test fails.
  Status: DONE 2026-11-23
- 95.5 (M) **Run-manifest hash reuse (93.27).** About 5 minutes per live run on Test1.
  **Done 2026-11-19.** `file_hash.cached_hashes(cache_file)` opens a hash cache keyed by resolved path, size and modification
  time (ns); inside it `sha256_many` takes unchanged files from the cache and hashes the rest in 8 threads, and the cache is
  saved when the scope ends. `run_manifest.prepare_run`, `staged_drift` (so `release_run`), `evaluate_run` and
  `environment_drift` open it at `<rig>/rig_hash_cache.json`; `live_trust.shipped_hash` and `run_manifest._tree_hash` go
  through it. The digests are unchanged, so manifests written before stay valid; outside a scope nothing is cached. The cache
  is a speed-up, not evidence: a file whose size or time changed is always hashed again. Tests: `tests/test_hash_cache.py`
  (reuse across scopes, a changed size or time re-hashed, no cache file without a scope, a foreign or unreadable cache starts
  empty, tree hashes equal with and without the cache), mutation-checked on the stamp comparison and the save.
  Status: DONE 2026-11-19
- 95.6 (M, optional) **Two-machine sync.** `sync --to HOST` for the memory folder, workspaces and Done/, hash-verified in both
  directions, never overwriting a newer change without asking; off by default (owner: "if it can be optional that would be
  great"). On 2026-11-17 development ran on White_Legion and live tests on Test1, with workspaces copied by hand (scp).
  **Owner 2026-11-22:** closed as covered ("For everything else I will follow your recommendations."): the Test1 procedure
  and the memory mirror cover it.
  Status: CLOSED (covered by the Test1 procedure and the memory mirror, owner 2026-11-22)
- 95.7 (L) **Scan cache.** Split the scanner's checks into mod-only (cached by file hash and checker version) and build-dependent
  (linkage, API, compile, vanilla data), so a re-scan for a new build re-runs only the build-dependent ones.
  **Owner 2026-11-22:** kept queued after the G series ("I want to be able to port mods to future updates specifically
  abandoned mods.").
  **Measured first (2026-12-24, Test1).** 35 archives scanned one after another: 432 s with the core and the queue as providers, 171 s
  without. So at least 60% of a scan depends on the build or on other mods, and a cache of the rest saves at most 40% of a re-scan for
  a new build. It would also start afresh whenever a check changes.
  **Built instead: no question asked twice in one scan** (`bridgeforge/scan/scan_once.py`). Each scan listed the same 890 or so provider
  folders 5 to 10 times, and the hull, skin and weapon files once per check. Those answers are now kept for the length of one scan and
  never longer, so nothing can go stale.
  - *Every scan gains:* all 355 archives of `Done/`, 16 at once, took 302 s instead of 400 s, with the same 11,686 findings, each
    compared whole.
  - An older cache of a mod's dependency folders lasted as long as the program and missed a dependency installed between two scans; it
    now lasts one scan too. Another mod's malformed `"jars"` no longer ends a scan (independent review, 2026-12-24).
  - *Tests:* `tests/test_scan_once.py`, 6 cases: a provider changed or installed between two scans is seen by the second.
  - **Owner 2026-12-24** ("yes close 95.7, then continue roadmap work"): the persistent cache is not built. A full re-scan of `Done/` is
    5 minutes on this machine, and `target-impact` under one.
  Status: CLOSED (owner 2026-12-24: the scan cache is not built; the faster scan is #384)
- 95.8 (M) **Member-use index.** Index once which game classes and members each mod's jars and scripts use (corpus-index), so
  "which mods use what the new build changed" is a lookup over the api-diff.
  **Owner 2026-11-22:** kept queued after the G series ("I want to be able to port mods to future updates specifically
  abandoned mods.").
  **Built 2026-12-24** in the atlas, not `corpus-index`: its census (81.1) already held the game classes and members each mod uses, by
  name. `bridgeforge/atlas/atlas_links.py` adds an area `link`: each jar's references with their signatures, and the game types its
  classes extend.
  - *`bridgeforge atlas version-impact OLD_CORE NEW_CORE`* resolves each distinct reference in both cores with `linkage`'s own resolver.
    BREAKS: the new core does not resolve it, and the old one did or failed otherwise. CHECK, a lead: the game types a class extends
    leave it a new abstract method to write, or the mod names a class or member that is gone under any signature. No mod is read.
  - *NOT JUDGED* names each mod with a jar that could not be read whole, or indexed before this.
  - *Compared with the full check* on the same 476 mods (Test1): 0.98.5a-RC10 back to the older core in `Fractal Softworks\Starsector`, that
    core to RC10 and to RC7, and RC10 to RC9. The same mods break (24, 8, 9 and 3) through the same references (96, 11, 12 and 8), none
    missed or extra.
    Every mod whose interfaces the full check flags is among the CHECKs. A lookup took 4 to 9 s.
  - *With 95.9 the full check of those mods took 40 to 59 s*, so it stays the answer that counts. The lookup is for a first look, and
    for mods that are indexed but no longer on this machine.
  - *Not seen:* in a loose script, a call on an object (one mod of the 476, `timid_cum`), a wildcard import and a fully qualified name;
    data files, changed meanings, behaviour. A mod not listed is not shown to be fine, and the output says so.
  - *Independent review (2026-12-24)*, all fixed: one damaged jar would have ended the whole atlas build; unread and not re-indexed
    mods passed in silence; the wrong copy of a class in two jars, a break of another kind and a lost inherited method were missed.
  - *An atlas built before this is refused* until `atlas build` has run again: 30 to 36 minutes for 691 mods, 294 MB.
  - *Tests:* `tests/test_atlas_links.py`: the lookup names what `target-impact` names after the mods themselves are deleted.
  Status: DONE 2026-12-24 (#383)
- 95.9 (M) **Parallel scanning** across mods, with the existing checkpoint and resume.
  **Owner 2026-11-22:** kept queued after the G series ("I want to be able to port mods to future updates specifically
  abandoned mods.").
  **Built 2026-12-24** (the G series is done), as `bridgeforge/parallel.py`: independent mods in worker processes, each handed back as it
  finishes, so the checkpoint, the progress lines and the order of the result stay the command's own. `target-impact` had this
  already (96.5 P10) and now uses it too.
  - *New `--jobs`:* `done-audit`, `corpus-recheck`, `finding-stats` (only when it scans) and `check-impact`. The default, for
    `target-impact` as well, is half the CPUs, up to 16. After a worker's error
    no other mod starts; those running are finished and checkpointed first.
  - *Measured on Test1* (36 threads, 48 archives of `Done/`, all findings compared): 548 s one at a time, 230 s with 4, 141 s with 8,
    83 s with 16, 69 s with 30. The results were identical. A worker peaked at 0.25 GB.
  - *Left as they are:* `revive-queue` and `revive-batch`, which change workspaces, keep their default of one; `corpus-index`,
    `dependency-graph` and the atlas do not scan mods.
  - *Independent review (2026-12-24)*, all fixed: workers that built the shared Java helper at once could load half a class and report
    a false `source-ast-unavailable`, so a helper is now compiled apart and moved into place, its marker class last;
    `corpus-recheck` mixed up two copies of one folder name; an error threw finished work away.
  - *Tests:* `tests/test_parallel.py`: one job and three give the same result for each command, an interrupted audit resumes, and
    eight workers with no helper built yet all read their sources.
  Status: DONE 2026-12-24 (#382)
- 95.10 (S) **Acceptances carried across builds.** Baseline keys are normalized already (92.x); carry each acceptance to the new
  target unless the finding's evidence changed.
  **Done 2026-11-17.** `retarget --apply` changes only mod_info.json, but its `+bf.N` version bump made every baseline
  STALE_VERSION. A baseline current before the retarget is now re-stamped at the new version, with
  `stamp.carried = {"from", "why"}`, and each key keeps its owner's reason. The evidence condition holds by construction: a key
  is `id|file|evidence`, so a finding the new core words differently is a new key and comes back for a ruling. A baseline
  already stale before the retarget stays stale. Review fix, the same day: when the version bump fails (a locked file), the new
  gameVersion is undone, so the next plan offers the retarget again instead of skipping it as "already" retargeted. Tests:
  `tests/test_target_bump.py` `test_retarget_carries_a_current_baseline_and_leaves_a_stale_one_stale`,
  `test_a_retarget_whose_version_bump_fails_is_undone_and_planned_again`.
  Status: DONE 2026-11-17
- 95.11 (M) **Targeted re-validation.** On a new build, smoke every archived group and run full live tests only where
  `target-impact` is not CLEAN.
  **Owner 2026-11-22:** kept queued after the G series ("I want to be able to port mods to future updates specifically
  abandoned mods.").
  Built 2026-12-19: `bridgeforge revalidate-plan --impact TARGET_IMPACT.json` (`bridgeforge/probe/revalidate_plan.py`) plans the
  runs and runs nothing.
  - **Groups** are the archive's own: the test id of the last `## Live run` / `## Live probe run` heading in
    `workspace/REVIVAL_REPORT.md`, else the last PASS in `workspace/live_runs.jsonl`, else the archive note's test id. An
    archive with no recorded run is a group of its own. A note that names another run than the report is listed.
  - **Runs:** every group gets a smoke (`probe-group install N --stage-providers`, then `probe-group smoke`). A group also
    gets a full live run (`probe-group live-queue --group N`, never `--archive`) when a member's verdict is not CLEAN. A
    member also counts as not CLEAN when the report has no verdict for its current id and version. Such a member is
    counted as not read on the coverage line, and its prerequisite is a fresh `target-impact`.
  - **Prerequisites:** target-impact's own `next`, verbatim except its workspace step, which is worked out again against
    this queue: `restore-from-done` when the queue lacks the workspace, else a note that the queue's copy is what gets tested.
    With `--rig`, a dependency neither the rig's mods/ nor the group provides is listed too: `install` stages only the
    providers `probe-group plan` found. A group with anything beyond a restore or that note is `blocked`.
  - **Shape:** the plan is a `probe-group` plan (`groups[].group`, and members' `workspace`, `mod_id`, `dependencies`),
    so `install` and `live-queue` take it as it is. Records are matched by label (`Done/<name>`), not by path.
  - **Skipped by rule and named:** `_` folders, closed archives and flat folders. A flat folder is listed with its verdict.
  - Tests: `tests/test_revalidate_plan.py`, 22 tests, one of which feeds the plan through `live_queue` with stand-ins. 24
    mutants, all caught (`scripts/mutate_batch.py`).
  - **Real RC9 -> RC10 plan, 2026-12-19:** the 2026-12-17 report was stale for three archives refreshed since (Station
    Augments bf.4, Wide Horizons and WH Content 1.5.1e). A fresh `target-impact` over Done/ read 349 of 368 and found
    BREAKS 2, both in flat folders (CTB Stellar Convenience Store, Wide Horizons 1.5.1b), and the rest CLEAN.
  - **The plan from that report:** 65 groups over 161 archives, all smoke only, 0 live, 4 with no recorded run, 6
    restores. Coverage: read 161 of 368. Not read: 5 folders with no mod_info.json. Skipped by rule: 188 flat, 13 `_`,
    and 1 closed (Nightcross). Six smoke-only groups are blocked (shown as such) on a provider the rig `_rig-0985a` lacks: armaa (2 members), and
    Terraforming, yunruindustries, IndEvo, US, ORA, cmutils, roider, SCY, swp and secretsofthefrontier (1 each).
  - **Follow-ups (owner 2026-12-19: "Yes" to the recommendations).** Built 2026-12-19 (`bridgeforge/probe/revalidate_steps.py`):
    - **First steps:** `done-audit` on the current code, then a `restore-from-done --for-retarget` only for a member whose
      queue copy differs from its archive by evidence: no copy; another `mod_info` version (unless the copy's revival
      report records `retarget --apply` from exactly that archive version, `Version <archive> -> <copy>.`, to the copy's
      gameVersion, so a plan made again after a retarget restores nothing); or, at the same version, done-audit's STALE
      record from an audit of this Done/ and queue (`--done-audit`, default `Done/DONE_AUDIT.json`, which now names its
      queue). Anything else is a non-blocking `check:` step. The planner does not hash: 156 archive/queue pairs took 388 s
      on 2026-12-19 (Epta Consortium alone 11.8 s); done-audit does that with progress and a checkpoint.
    - **Exempt groups:** a group whose members' last revival-report heading names the target build as its run's core
      reported (`rig_label`'s "<build> rig"; the build is read from the impact's new core) gets no smoke and is listed
      with its test id. A run named only by the archive note exempts nothing.
    - **Providers:** `probe-group plan`'s resolver (`dependency_closure`, `_providers_for`, its default
      `--provider-source` folders), with a new `probe_group.provider_index` so the queue and sources are read once per plan.
      Each provider found goes on the member's `stage_providers` for `install --stage-providers`; one the rig already holds
      is not staged again (the resolver follows a provider's own dependencies without looking in the rig). A group is
      blocked only for a dependency no provider covers. The rig's mods/ is only read.
    - **Retarget before the smoke:** per group, `target-impact` over the CLEAN members' queue copies, then `retarget
      --impact <that report> --apply`. target-impact now labels a `working/` root `<workspace>/working`, so several stay apart.
    - **Owner's decisions on the other two points:** the flat folders stay parked (100.20); the planner, which reads Done/
      in about 4 s (2.9 s with the follow-ups, measured 2026-12-19), is exempt from the per-item progress and checkpoint
      rule. It offers no `--quiet`, so `tests/test_progress.py` never asked for it; the exemption is named in
      `progress.NOT_LONG_RUNNING`.
    - Review fixes, the same day: a provider's own dependency the rig or the group holds no longer blocks; a done-audit
      "equal" counts only when no shipped file of the copy is newer than the audit file; a retarget record of a version
      with spaces ("0.4.5 Alpha") is read.
    - Tests: `tests/test_revalidate_plan_followups.py` (14 tests), `tests/test_revalidate_plan.py`
      `test_a_member_the_queue_lacks_is_restored_first_and_one_it_holds_is_not` (a same-version copy is now a
      non-blocking check). 32 mutants with 104.6's, all caught (`mutate_batch.py`; one survivor of the first batch, "a check
      blocks", was killed by a new assertion).
    - **Real RC9 -> RC10 plan, regenerated 2026-12-19** (the 2026-12-19 report, Done/ and queue on White_Legion, rig
      `_rig-0985a`, read only; 2.9 s): 65 groups over 161 archives; 3 exempt (RC10-SA1, RC10-WH2, RC10-WHC1), 62 smoke
      only, 0 live; 1 blocked (group 23, GRP2D: ORA, whose queue copy Outer-Rim-Alliance is FIXES_PENDING; the resolver
      does not read Done/); 14 restores (6 absent; 8 at an unarchived later version: Navarchy of Tania, KIND STRANGER,
      Outer Rim Alliance, First Persean Empire, The Nomads, Sylphon RnD, Vayra's Ship Pack, RevenantLib), 4 checks (no
      done-audit on this machine); 140 copies already retargeted to RC10 from their archive; 158 CLEAN members get the
      retarget step; 12 providers staged (armaa for 2 members; Terraforming, yunruindustries, IndEvo, US, patchlib,
      cmutils, roider, RetroLib, SCY, swp, secretsofthefrontier).
  - **Round 2 (owner 2026-12-19: "Yes" to the four recommendations).** Built 2026-12-19:
    - **Newer queue copies:** a copy at a later, unarchived version than its archive (a later base, or the same base with a
      higher `+bf.N`; `revalidate_steps.later_version`) is `newer`: the smoke tests it as it is, it is never restored over
      (restore-from-done is what moves a copy to `_stale-`), and the member says "newer than archive: archive after it
      passes" (a setup step, not a blocker). A copy behind its archive is still restored; two versions that cannot be ordered
      ("1.0a" against "1.0") are a `check:`. Absent copies and same-version STALE copies are restored as before.
    - **Done/ as a provider source:** after the queue's ready workspaces and before the outside sources
      (`_providers_for(archives=...)`), only nested archives whose revival report ends LIVE_VALIDATED and built for 0.98
      (`revalidate_steps.archive_providers`); never a flat folder (100.20), a closed archive or an unvalidated one; two such
      archives of one id are a problem, never a guess. Each staged provider records `provided_by` (queue, Done, provider
      source) and the group's provider line names it.
    - **Retarget build:** `retarget --build B` (new) retargets to B without reading target.json; the plan's step passes its
      own `target_build`, and with none there is no retarget step (a group note says why).
    - **Revive exit (104.6):** the exit 1 for a fixer that could not run applies only with `--apply` and a fixer that would
      have run (approved or all SAFE; `fails_run` on the entry). A dry run or an unapproved fixer is still listed in
      REVIVE.md/json and on stderr, and exits 0.
    - Tests: `tests/test_revalidate_plan_round2.py` (newer, behind and unorderable copies; Done/ providers, their order and
      exclusions; the retarget build), `tests/test_fixer_unavailable.py`
      `test_a_dry_run_or_an_unapproved_fixer_reports_it_but_exits_0`; `tests/test_revalidate_plan_followups.py` updated
      (Gamma 1.0 -> 1.0+bf.1 is now newer; the retarget step names RC10). 20 mutants, all caught (`mutate_batch.py`; one
      survivor of the first batch, "every provider labelled queue", was killed by a new test).
    - Review fixes, the same day: versions whose numbers are a prefix of each other ("1.4.11-rc2" and "1.4.11", "1.2.0" and
      "1.2+bf.1") cannot be ordered, so a check, never a skipped restore; a provider staged from Done/ whose mod another
      group smokes from its queue copy gets a group note naming that group and the order (the rig's mods/ keeps a group's
      members, and `stage_providers` will not overwrite a differing copy).
    - Found while regenerating the plan, the same day: at 16:18 a `revive --draft-report` on 43 retargeted queue copies
      replaced their REVIVAL_REPORT.md and kept the old one as `REVIVAL_REPORT.<version>.md`, so the retarget record was no
      longer read and they showed as newer (before round 2 they would have been restored over). The record is now read from
      the kept reports too (`test_a_retarget_recorded_in_a_kept_report_still_counts`; its mutant, kept reports not read, was
      caught).
    - **Real RC9 -> RC10 plan, round 2 (2026-12-19):** the same impact report, Done/ and queue on White_Legion, rig
      `_rig-0985a` read only, and the fresh `Done/DONE_AUDIT.json` (15:36, code 636c1c89). That audit predates #319's
      `queue` field, so the planner was given a scratch copy naming `In operation` (mtime kept): 354 of its 355 records agree
      with that queue (a record compares exactly where the queue holds a copy; the one exception is Nightcross, closed).
      Result: 65 groups over 161 archives; 3 exempt, 62 smoke only, 0 live, **0 blocked** (GRP2D now stages ORA 0.95rc1 from
      `Done/Outer-Rim-Alliance`, an RC8-era archive); 8 newer copies smoked as they are; 7 restores (6 absent, and
      All-the-Domain-Drones, which done-audit found STALE); the 4 checks settled by the audit (D-MOD-Services,
      Logistics-Notifications and Blue-Friend-Balls equal to their archives, All-the-Domain-Drones STALE); 13 providers.
      Group 23 (GRP2D) runs before group 28, which smokes ORA's queue copy 0.95rc1+bf.2; its note says so.
  - **Open follow-ups from the RC10 smoke runs (2026-12-19/20; owner 2026-12-20: "yes to all").** 61 of the plan's smoke groups
    ran on Test1's `_rig-0985a` (`bridgeforge-state/revalidate-RC9-RC10-20261219/smoke/`): 55 PASS, 3 known noise (G1, G17,
    G19), 1 new noise (G61), 2 FAIL (G30, G38). G30 passed with known noise when rerun on RetroLib 1.1.2 (below).
    - **Closed unbuilt 2026-12-22: no command records a smoke pass in a workspace.** `probe-group record` binds only live runs. The owner approved
      recording the passes without archiving; for now the record is a ledger,
      `bridgeforge-state/revalidate-RC9-RC10-20261219/SMOKE_RECORD.json` and `.md` (60 groups, 156 mods with G30's rerun;
      no group needs a live run before archiving). A proper step is needed (for example `probe-group record --smoke`, or a revalidate
      record) that writes the pass into each member's workspace, so `archive` can later cite it.
    - **Provider versions were picked separately, with no check that they work together (built 2026-12-20, below).** Group 30
      (RC10RV-G30-0985a-20261219: Roider Armatura, SCY Nation Utility, SWP Submod Triumphant) died with
      `IllegalAccessError`: Roider Union 2.3.2 (provider source dated 2026-12-18) reads `retroLib.RetrofitsKeeper.CONVERTORS`
      directly, but that field is private in the RetroLib 1.1.1 staged beside it. The owner updated RetroLib to 1.1.2
      (owner 2026-12-20: "RetroLib is updated, rerun group 30"; 1.1.1 moved to
      `bridgeforge-state/replaced-providers-20261220/`). The rerun RC10RV-G30R2-0985a-20261220 ended SMOKE_ERRORS with
      FATAL=0, no `IllegalAccessError`, and only the owner-ruled armaa_counterShieldScript line, so it is known noise
      (ledger entry added). The planner should check that the providers it stages for one group link against each other
      (target-impact's linkage over the staged set) before the smoke.
    - **Built 2026-12-20: `probe-group links`, whether the mods a run enables link against each other**
      (`bridgeforge/probe/provider_links.py`). Read only. It reads every declared jar of the rig's enabled mods (or `--mod`
      folders) and judges each reference a class of one mod makes to a class exactly one other mod of the set defines: `missing`
      (no class of the hierarchy declares the member: NoSuchFieldError/NoSuchMethodError when it runs) and `private` (the member
      that resolves is private to another mod's class: IllegalAccessError). It resolves the JVM's way (fields: class, interfaces,
      superclass; methods: superclass chain, then interfaces; a constructor on the owner alone), with the rig's core for game
      classes. Not judged, and counted, never reported: an owner no mod of the set defines (optional integrations, the game, the
      JDK), an owner two mods define, a hierarchy that leaves the set and the core; package-private and protected access are not
      judged. An unreadable jar is listed. Exit 1 on a problem. `linkage.parse_class` now keeps `private_members` (additive).
      - **Evidence:** Roider Union 2.3.2 with RetroLib 1.1.1 (`bridgeforge-state/replaced-providers-20261220/`) reports
        `roiderUnion.ModPlugin uses retroLib.RetrofitsKeeper.CONVERTORS, private to retroLib.RetrofitsKeeper`; with the rig's
        1.1.2 it is clean (188 references judged in both; javap -p: `private static final` in 1.1.1, `public static final` in
        1.1.2).
      - **All 62 smoked RC10 groups** (members' queue copies, staged providers' sources, the rig's held providers; RC10 core;
        42 s, 3.2 s the slowest group): 2 problems, both in groups whose smoke passed, both real by javap. Group 11: Simulator
        Overhaul's `org.lazywizard.newsim.ASIRB` calls `Console.showMessage(String)`, which Console Commands 4.0.9 lacks (it
        has `showMessage(Object)` and `showMessage(Object, Level)`). Group 28: Neutrino Corporation's `big.nutrition.plugins.NTC_Debug`
        calls the one-parameter `CMUtils.initBuiltinParticleRenderer`, which Combat-Misc-Utils 0.4.1+bf.1 declares with two.
        Both fail only when that code runs (a console command; a debug path), so the plan carries the check per group as
        `link_check`, "after install, does not gate the smoke", not among the commands the smoke waits on.
      - **Both ported 2026-12-20 (owner: "go ahead and port them"):**
        - Simulator Overhaul 1.4+bf.2. `ASIRB` is recompiled, unchanged, from the `.java` the jar ships, against Console
          Commands 4.0.9 (`patch-jar-class`). Its three calls now link to `showMessage(Object)`; only `ASIRB.class` changed
          (29 entries).
        - Neutrino Corporation tomatopaste unstable 2.0.0+bf.2. `NTC_Debug.java`'s four calls pass
          `CombatEngineLayers.BELOW_SHIPS_LAYER`, the layer CMUtils' own `RenderDebug` and Neutrino's `NTC_Renderers`
          pass; no copy of CMUtils with the one-parameter form was found. Recompiled with `patch-jar-class --source-root
          src`; only `NTC_Debug.class` changed (49 entries).
        - Both: javap shows only the new descriptors. `probe-group links` now reports 0 problems for groups 11 and 28.
          `revive --apply --draft-report` ends UNATTENDED_DONE and READY_FOR_LIVE_TEST. Neutrino's one-entry baseline is
          re-stamped at +bf.2 (rules.csv unchanged). Both archived 2026-12-21 after live runs on RC10 (next bullet).
      - **Live runs on RC10, 2026-12-21** (owner: "While you wait you can live test"; then "yes like usual anything that passes
        record and archive. Goal is everything archived already is updated to RC10."). On Test1's `_rig-0985a`, each behind
        the idle gate, each LIVE_DONE with probe FATAL=0 MOD-ERROR=0 and Prepatcher 0.23.0 CLEAN:
        - RC10LV-G11-0985a-20261221 (group 11): all 8 recorded and archived, Simulator Overhaul 1.4+bf.2 among them.
          Ship-Browser first needed its Gradle cache files explained (`jars/ShipBrowserProject/.gradle/`; the 2026-09-27
          archive shipped the same kind). `record` warned HOLLOW for Power-Fantasy-Portrait and Punishing-Gray-Raven-Portrait-Pack
          (passed, but the probe exercised none of their content: portrait packs).
        - RC10LV-G28-0985a-20261221 (group 28): 6 archived, Neutrino 2.0.0+bf.2 among them. Outer Rim Alliance's `jars/ORA.jar`
          differs from the author's in three classes (`ORA_godunov`, `ORA_groom`, `ORA_valis`): null guards in
          `getSectorAccess()`, the three VERIFIED escalations in its `ESCALATION_REVIEW_SHEET.md`; the jar is byte-identical to
          the one the RC8-era archive shipped. A first reason recorded that day called it a container-only repack, from a
          mis-parsed `unzip -v` listing. It was corrected the same day (javap, zipfile CRCs) and ORA re-archived; the
          wrong reason was only ever in the workspace's `SHIPPED_CHANGES.json` (see 100.25).
        - RC10LV-RS-CON-0985a-20261221: RogueSynth (group 28) with Console Commands 4.0.9. Without it, three console-command
          classes failed the class sweep (it integrates through its own `data/console/commands.csv`); with it, all 25 load. Archived
          under the owner's class-sweep rule of 2026-11-27.
        - `Neutrino-Corporation-tomatopaste-unstable`'s `NTC_jackhammer.ship` has no `ship_data.csv` row in the author's original
          either: the game logs it and skips the hull.
        - Changelog fragments: #345.
      - **A smoke pass does not archive (decided 2026-12-21).** `archive` reads the report's final status and the live record's
        build, and the 2026-12-20 ruling recorded the smokes "without archiving". So the route to every archive on RC10 is a
        gated live run per group, recorded under the owner's standing word, with `probe-group links` after each install. Groups
        11 and 28 passed their smoke with a real link break each. Group 38 waits on 95.16. The smoke-record step stays open as
        bookkeeping only.
      - Review fixes, the same day (no CRITICAL or HIGH): a mod's copy of a class the core defines is not judged (which copy
        loads is not settled here), nor a referring class two mods ship; interface methods count only when neither private nor
        static (JVMS 5.4.3.3), and an unjudged class in the superclass chain makes the method unknown; the field walk is
        iterative (a crafted 3000-deep chain); an unreadable jar exits 1; two `--mod` folders of one id and a `--core` without
        starfarer.api.jar refuse; the plan's line sits straight after the install command. Rerun over the 62 groups: the same
        two problems (29 s). Still open: a class a provider dropped (NoClassDefFoundError) is counted as "defined by no mod",
        not named.
      - Tests: `tests/test_provider_links.py` (26). 24 mutants, all caught (`mutate_batch.py`).
    - **Built 2026-12-20: the plan names every provider a group runs against.** It used to name none the rig already held:
      `revalidate_steps.ProviderResolver` resolved nothing without `--rig` and with it dropped any provider in the rig's `mods/`,
      so the G30 rerun plan (`REVALIDATE_PLAN.g30r2.json`) did not list RetroLib, which the smoke used from the rig (byte-identical
      to the provider source's 1.1.2, 44 files, SHA-256). Now each member's `rig_providers` lists what the rig holds (id, folder,
      and version read from the rig's own mod_info.json as text): the dependency closure's rig-held ids, and a staged provider's
      own dependencies the rig holds, found or reported as unfindable. They are never put on `stage_providers` (which refuses a
      differing rig copy). Each group gets `providers_held`, the summary `providers_held`, and the .md one line per held provider.
      Without `--rig` the sources' providers go in `providers_no_rig`: listed, not staged, not blocking. A dependency on another
      member of the group is not a provider. The regenerated real plan (same impact report, Done/ and queue, rig `_rig-0985a`
      read only, on Test1, 2.6-3.0 s, as main) is equal to main's apart from the new keys and an empty `stage_providers` list on
      members with nothing to stage; group 30 lists RetroLib 1.1.2 held, and 50 of the groups list held providers (23 distinct).
      Review fixes, the same day: the queue and sources are read only when a lookup needs them, and a queue not made yet is empty
      (without `--rig` the planner read it unconditionally and crashed where it used to plan restores); a rig copy's own
      dependency the rig lacks, reached through a held provider, is looked up like any missing dependency (staged, or blocking);
      a rig without mods/ reads as no rig.
      Tests: `tests/test_revalidate_held_providers.py` (12). 13 mutants, all caught (`mutate_batch.py`; two survivors of the
      first batch, a group member reached through a held provider and a held provider a source also has, got their own tests).
    - **Smoke noise rulings.** The smoke driver passes a SMOKE_ERRORS group as known noise only when Fatal is 0, there is no
      dialog or linkage error, and every error is one of: GraphicsLib's "generating normal map" TextureData line (seen in
      the passing live-validated runs REV-G1, RC10-WH2 and RC10-WHC1); or a submarket plugin initialised by ScriptStore while
      `Global.getFactory()` is null ("Cannot invoke FactoryAPI.createCargo"), which vanilla's own
      `LocalResourcesSubmarketPlugin` logs in the same run. G1, G17 and G19 were that. **Owner 2026-12-20 ("yes to all"):**
      RevenantLib's start-up error (G61, RC10RV-G61-0985a-20261219) is harmless noise like G19: `Error while initializing
      plugin [data.scripts.shipsystems.example.dl_FiverDroneSystem]: Cannot read field "maxDeployedDrones"`. ScriptStore
      builds the ship system before `dl_ModPlugin.onApplicationLoad` fills `droneSystemSpecHashMap`. Two more kinds are
      already covered by the same ruling: Arma Armatura's `armaa_counterShieldScript` init line when Armatura is a staged
      provider (G19, G30R2), and vanilla's own abstract `data.scripts.world.BaseSpawnPoint`, which fails init in every
      run, passing ones included (game log only). The driver (`smoke/smoke_driver.py`) knows all five kinds since 2026-12-20.
    - Ironclads (G38) is its own entry, 95.16.
  **Live batch done, 2026-12-22.** 161 of the 162 revived archives in `Done/` have a PASS on RC10 for the exact shipped files
  (hash of the archive against `live_runs.jsonl`; every one also equals its working copy). The other is Nightcross, closed as
  superseded. The last, group 46 (eight mods, RC10LV-G46-0985a-20261221), had passed but stayed unrecorded a day: Vayra's
  Sector's known `rare_flagships.csv` warning was accepted for its earlier version only, and the batch script's result line
  read "RECORDED: none". Accepted under "Accept when unchanged" (owner 2026-11-27): only `mod_info.json` differs.
  **Closed 2026-12-22 (owner: "If you recommend closing 95.11 then do so.").** The smoke-record command is not built: a smoke pass
  does not archive (decided 2026-12-21), 161 of 162 archives have a live PASS on RC10 (the other is closed), and nothing reads it. The
  smokes of 2026-12-19/20 stay in `SMOKE_RECORD.json`.
  Status: DONE 2026-12-22 (the live batch; the smoke-record step closed unbuilt)
- 95.12 **Further suggestions** (owner asked "Anything else for bridgeforge, this process, or any sub modules like the probe etc?"):
  (a, S) a combat-round watchdog: no `combat|START` within a bound after the click means a screenshot and one retry (UAF's round 2
  waited out the timeout, 93.37; **Done 2026-11-17**, see 93.37); (b, S) the probe's log header carries its config hash, so `report` and `record` find the run's own
  config (with 93.29); (c, M) acceptance analytics: aggregate accepted findings across mods into proposed scanner rules (Sunrider's
  `initStar(id, "nebula_center_young", 0, 0)` is vanilla's own pattern, RC7's `star_gen_data.csv` gives radius 0; a library used
  behind an `isModEnabled` guard is optional, not undeclared); (d, S) a one-page owner summary per mod at archive time: fixes,
  rebuilt classes, acceptances, shipped changes; (e, M) rig bring-up on a new machine in one command (93.3, 93.5), with the
  licence-key presence check, preference pins and the mods' declared libraries (AshLib was copied by hand for UAF); (f, S) the
  live run minimises its own console window and records the desktop size (93.24); (g, M) probe combat rounds sized by hull count,
  one progress line per round (UAF's 86 hulls took two rounds, "hulls 61-86 of 86"); (h, S) a revive with `--providers` passes
  them to the report draft's compile check (93.36); (i, S) `TARGET_IMPACT.md` shortens obfuscated member names (one Station
  Augments descriptor ran to hundreds of characters). **(i) Done 2026-11-17:** names over 160 characters are cut in the markdown with
  their length; the JSON keeps them whole (`tests/test_target_impact.py`
  `test_render_shortens_obfuscated_member_names_and_the_json_keeps_them`).
  **Owner 2026-11-22:** (e) parked ("For everything else I will follow your recommendations."): one working rig; parked until
  a new machine or game build.
  **(g) Done (verified 2026-11-23):** `live_run` reads the probe's `combat-round|INFO|round N of M` line (`ROUND_LINE`) and records stages `combat-1` to `combat-M` (`tests/test_live_run.py`); **(h) Done (verified 2026-11-23):** `revive --draft-report` passes its providers to the report draft (93.36; `tests/test_revive.py` `test_the_report_draft_resolves_libraries_where_the_scan_does_and_in_named_providers`).
  **Closed 2026-11-23 (owner, roadmap reassessment: "Close superseded/obsolete").** (b): it duplicates 93.29, which is reopened.
  **Closed 2026-11-23 (owner, roadmap reassessment: "Cull low-value"): culled.** (d): every ARCHIVE_NOTE already lists the changes since the previous archive (item 70).
  **2026-12-25:** (c) was already there: `baseline-stats` ranks the checks by accepted findings (2026-10-05), and `standing_acceptances.json`
  holds the rulings it led to. (f) is parked with 93.24.
  Status: PARKED (owner 2026-11-22)
- 95.13 (S) **target-impact points at `relink`.** The three RELINK mods (AoTD Vaults of Knowledge 5.0.7, Broken Star, Nightcross)
  and Sunrider share one member: `StarSystemGenerator.addStableLocations(StarSystemAPI, int)` returns a `List` on RC7.
  `bridgeforge relink` already recompiles return-type-only calls from shipped or decompiled source, unedited; target-impact's next
  step names jar-packets and patch-jar-class instead. Nightcross is not to be worked on (owner 2026-11-17: "nightcross armory has
  been superseded and can safely be ignored").
  **Done 2026-11-17.** A workspace gets `bridgeforge relink "<workspace>" --vanilla-core <new core> --apply`. An archived
  `Done/<Mod>/<Mod>` copy gets `restore-from-done ... --queue <Done's sibling In operation>` first, and its fix and relink steps
  then name `In operation/<Mod>`: the worklist had told `fix` to edit the archive in place, while `retarget` refuses archives
  ("archives move with `archive --refresh`"). When the queue still holds that workspace (`archive` copies), the steps fix it
  and say so instead of restoring over it; review 2026-11-17 found both cases. A loose mod folder keeps the jar-packets route,
  as `relink` needs a workspace. Test: `tests/test_target_impact.py`
  `test_an_archive_is_restored_first_and_a_workspace_is_relinked_directly` (fails on the old code).
  Status: DONE 2026-11-17
- 95.14 (M) **A changed member's default argument, decided once.** `OfficerManagerEvent.pickPortraitPreferNonDuplicate` gained a
  `Random` and a rule exists, so Kadur Remnant clears with the gated fixer; `PersonBountyEventData.reportSuccess()` gained an `int`
  and Vayra's Sector is listed as a hand port. Record what RC7's own callers pass as a rule (`jar_call_rewrites`) with that
  evidence, so the fixer applies it in every mod that makes the call.
  **Done 2026-11-19** (owner the same day: "slot in 95.14 if possible to knock out Vayra").
  - Evidence, from both versions' `starfarer.api.zip`: RC8's `reportSuccess()` counted one success. RC7's
    `reportSuccess(int completedLevel)` counts one exactly when `completedLevel == getLevel() + 1`. RC7's own caller,
    `PersonBountyIntel`, passes its bounty's level, which a rule for every mod cannot know, so the rule passes
    `getLevel() + 1` and keeps RC8's progression.
  - A constant could not do this, so the rewrite has a second kind: `getter:NAME:()I:K` appends the receiver's `NAME()` + K
    to a no-argument instance call (DUP, the getter, BIPUSH K, IADD; no branch, so frames stay valid). The Java helper
    and `append_constant_argument` check that shape.
  - On a copy of Vayra's Sector's `VayraSector.jar` against RC7: both calls (`VayraPersonBountyIntel`,
    `VayraUniqueBountyIntel`) rewritten, unresolved `reportSuccess` references 2 -> 0. The port itself goes through 96.2.
  Tests: `tests/test_jar_call_rewrites.py` (scan, fix, rescan and a run under `-Xverify:all` that prints the passed
  argument, 4 for level 3, and fails with `+0`; gated off on the old API; malformed getter specs refused).
  Status: DONE 2026-11-19
- 95.15 (S) **Superseded archives skipped.** Seven mod ids are archived twice (14 archives: PatchLib 1.1.0 and 1.1.2, AI Tweaks
  2.2.10 and 2.2.11, Vram Optimizer 1.0.50 and 1.0.51, SEEKER 0.3.0 and 0.6, Epta Consortium 2.0.3 and 2.1.3, Templars 0.9.8f and
  0.9.9e, Neutrino 1.87-RC3 Nostalgia Edition and 1.8.9), some on the owner's word (Templars and Epta, 2026-10-13). A superseded
  mark for a Done/ archive, set only on the owner's word, that target-impact, done-audit and 95.11 skip; Nightcross is the first.
  **Done 2026-11-17.**
  - `close` takes a `Done/<Mod>` archive too. It writes the existing dated section, ending SUPERSEDED or NOT_REVIVABLE, to the
    archive's `workspace/REVIVAL_REPORT.md`.
  - done-audit and target-impact list a closed archive (or closed queue workspace) by status instead of checking it.
  - Nightcross was closed SUPERSEDED on Test1 the same day, on the owner's word ("nightcross armory has been superseded and can
    safely be ignored"). The older duplicates were not marked: the owner chose "Only keep latest" (96.0), so they moved to
    `Done/_replaced-2026-11-17/`.
  - Review fixes, the same day:
    - A close beats a done-audit record cached before it.
    - `close` takes the `Done/<Mod>/<Mod>` path target-impact prints, and refuses a folder that is neither a workspace nor an
      archive.
    - A closed library still provides its jars to mods that depend on it.
  - Tests: `tests/test_done_audit.py` (`test_an_archive_the_owner_closed_is_listed_not_audited`, the checkpoint and refusal
    cases) and `tests/test_target_impact.py` (`test_an_archive_the_owner_closed_is_listed_not_checked`, `ClosedProviderTests`).
  Status: DONE 2026-11-17
- 95.16 (M) **Ironclads needs a 0.98.5a port.** Group 38's start-up check failed (RC10RV-G38-0985a-20261219, RC10 smoke
  2026-12-19): `NullPointerException` on `ShipVariantAPI.getHullSpec()` in `SpecStore.init_vanilla`, plus 202 "Ship hull spec
  [X] not found in ship_data.csv" lines. Ironclads replaces `ship_data.csv` and most factions. Vanilla's
  `diktat_achilles.faction` exists on RC7, RC9 and RC10 but not on RC8, so a vanilla id the replaced files lack is a likely
  gap; not pinned. Its last pass is ICBF2D-J25-20261030, on RC8: it has probably never booted on 0.98.5a. Owner 2026-12-20
  ("yes to all"): add it to the queue as a separate port, not part of 95.11's re-validation.
  **Cause and port, 2026-12-21.** RC10's `diktat_achilles.faction` names `executor_Standard` in `variantOverrides`, a variant
  of a hull Ironclads removes, and `SpecStore` calls `getHullSpec()` on it with no null check. The same file lists 24 hulls,
  1 fighter and 44 weapons Ironclads' replaced tables lack. Both standing faction fixers apply, but the second refused the
  first one's copy as an owner's file. `stub_value` now accepts a copy one of them wrote, which must be listed in `replace`
  and open with their `# BridgeForge:` header. Their headers name the core's build instead of "RC8's own"
  (`tests/test_conversion_checks.py` `FactionFixersChainTests`, both orders; 4 mutants caught). Ironclads v.11+bf.4 carries
  the copy. Five `.proj` files had a stray `}` closing the root before `bulletSprite`, which the game never loaded
  (`json-content-after-root`); the brace is removed. The duplicate `IroncladsEcon - копия.jar` has a REMOVALS record. The
  other 11 finding kinds are accepted as authored (owner 2026-12-21: "ok continue, I'll follow your recommendations on
  Ironclads"). One of them is HeavyArmor's `modifyPercent(1f - 0.2f)`, about +0.8% where -20% was likely meant: it stays
  as the mod has always played.
  **Live, 2026-12-22.** Two more stops at New Game, each fixed at v.11+bf.4: no New Game portrait lists in its `player.faction`
  (RC10LV-G38I, RC8-75) and a bounty maximum of 6 under 0.98.5a's minimum of 9 (RC10LV-G38J, RC8-77); two respawn fleets were
  missing too (RC8-76, not run live). RC10LV-G38K-0985a-20261222 passed with three battles; recorded after 104.22, archived.
  Status: DONE 2026-12-22 (#348, #359)
- 95.17 (S) **Accepting a finding re-stamps the mod's whole baseline.** Found 2026-12-23 in the third review of 95.3.
  `baseline.accept_findings` (used by `escalation accept`, `escalation rule` and `revive-batch`) stamps the baseline with the mod's
  current version and gives the new reason to older keys that have none. A key accepted for version 0.5 then reads as accepted for
  today's, with a reason that is not its own, and a stale baseline should pass `archive`'s check (not run). Keep a version per key, or
  refuse to add to a stale baseline until `baseline-audit` has settled it.
  **Built 2026-12-24:** a key accepted into a stale or unstamped baseline gets its own version (`accepted_at`) and its own reason; the
  stamp and the older keys stay as they were. `baseline-audit` counts the stale keys, and the baseline reads OK only when every key is
  current. So `archive` now stops until `baseline-accept` has settled the older ones. An independent review found the same fault
  in `carry-records` (a stale key merged into a current baseline read as current) and that revoking a ruling left a key with a line
  number in place; both are fixed, and `baseline-accept-finding` follows the same rule. Tests: `tests/test_baseline_audit.py`,
  `tests/test_carry_records.py`, `tests/test_baseline_accept_finding.py`.
  Status: DONE 2026-12-24 (#385)

**94. Feature genome: extract and insert features across mods and builds (owner 2026-11-17: "design roadmap from now to endgoal of being able to extract and insert features like DNA"; "all approved. Please make sure everything is traceable and each repo gets a copy of its roadmap specific portion").**
**Review and decisions D1-D4 (2026-11-17):** FEATURE_GENOME_ROADMAP.md section 14. G1 starts after item 96 (D1),
no GUI or multi-game platform (D2), sister conformance tests when their phase starts (D3), BridgeForge stays Salvor's
save-diagnosis provider (D4); work packages WP0-WP7 in the order recorded there.
**Approved strategy addition (GD-1); in progress since 2026-11-19** (owner: "then begin G series after that"; G1's WP1-WP6
done, below). Design, decisions, estimate and sister entries:
[docs/FEATURE_GENOME_ROADMAP.md](docs/FEATURE_GENOME_ROADMAP.md). Ids: phases 94.G1-94.G7, decisions GD-1-GD-5,
refinements GR-1-GR-6 (approved 2026-11-17: one pinned gene.json contract with conformance tests, a gene census before G2,
history as the closure benchmark, a cross-repository trace check, an early Java probe spike, one licence ledger per mod). Commits and pull requests implementing a phase name its id in the subject. Estimate (section 13):
27-45 BridgeForge sessions, 13-21 in sister repositories, 27-43 rig boots or live runs, about 17-29 owner hours.
- 94.G1 **Gene contract and identity** (read-only): versioned `gene.json` (kind, anchors, members with hashes, needs,
  registrations, conditions, persistent state, build, provenance and licence, phenotype obligations); content-hash identity;
  `gene describe`. Acceptance in section 6.
  **WP1 Done 2026-11-19** (owner the same day: "then begin G series after that").
  - `bridgeforge/genome/gene.py`: `describe(mod, "kind:id")` builds `gene.json` schema 1 from `vendor-plan`'s closure for
    the six content kinds. Members are files, CSV rows and jar classes, each with a SHA-256:
    - a text file without its UTF-8 BOM, with LF line ends, no trailing spaces or tabs and no trailing blank lines
      (refused over 64 MB);
    - a CSV row as its named, non-empty, trimmed cells (cells past the header are not part of it);
    - a jar class as its bytes, named by the jar's path in the mod (`jars/x.jar!a/B.class`), found without following
      links or junctions out of the mod; an unreadable jar is skipped.
  - Identity is the SHA-256 of the kind and the members. Provenance and licence are recorded but are not part of it, and
    the manifest holds no machine path, so the same feature in another mod or folder is the same allele.
  - Needs: vanilla-provided parts and the mod's declared dependencies. Licence: `revival_licence`. Unknowns: vendor-plan's
    MISSING and SUSPECT lists, never dropped. One phenotype obligation per kind (G6 makes them probe obligations).
  - Registrations, conditions and persistent state are present and empty in schema 1; `collected_from` says
    `vendor-plan`. They are filled from archaeology with G2's campaign features and registration slicing.
  - `bridgeforge gene describe MOD KIND:ID [--vanilla-core CORE] [--write FILE]`. `validate()` checks every field's shape
    (sister repositories read these files), that the identity matches the members and that no member is listed twice;
    malformed input gives problems, never an exception.
  - Acceptance on White_Legion: 18 manifests, the six kinds on three batch mods (Sunrider, United Aurora Federation,
    Bultach Coalition; RC7 core). All valid; each described twice gives the same manifest; closures of 2-36 members (15 of
    them jar classes) with their unknowns listed.
  - An independent review's points are taken: a row with cells past the header crashed the hash; the jar lookup followed
    junctions, read a jar name as a glob pattern and stopped at a corrupt jar; `validate` raised on malformed shapes. The
    licence `reason` stays in the manifest: it comes from `release_policy.json` and its fragments, which are public here.
  Tests: `tests/test_gene.py` (a hull mod's closure with hashes and its suspect; the same feature copied into another mod
  with the other line ending is the same allele, a changed member a new one; a CSV row with a BOM, padding and an extra
  cell is the same, a renamed one is not; a text file's BOM, trailing space and blank end lines do not count; a jar class
  named by its jar path and a valid jar behind a junction not used; describing twice is identical; malformed shapes are
  reported; bad anchors refused; the CLI). Without the line-ending normalization, or the junction guard, a test fails
  (mutation-checked).
  **WP2 Done 2026-11-19** (GR-1: export, fixtures and pin).
  - `docs/contracts/gene/` is the contract a sister repository copies byte for byte:
    - `gene.schema.json`, a JSON Schema (2020-12) of schema 1;
    - `fixtures/`, two valid manifests (one hull mod gene, and the same gene from another mod and build, with the same
      identity) and nine invalid ones, each breaking exactly one rule;
    - `CONTRACT.json`, with the identity rule in words, every file's SHA-256 and each fixture's verdict.
  - The consumer pins `CONTRACT.json`'s SHA-256, as it pins `target export`. `bridgeforge gene contract` checks the
    committed folder against what `bridgeforge/genome/contract.py` writes and prints the pin; `--write` rewrites it.
    The sister repositories add their conformance tests when their phase starts (D3); WP3 reports pin drift.
  - Tests: `tests/test_gene_contract.py` (the committed folder is current; fixture verdicts follow `validate`; each invalid
    fixture breaks one rule; equal identities across mods; the schema requires what `validate` requires; every file listed
    by hash; `check` names a changed, missing or extra file). Mutation-checked: an unsorted identity and a dropped duplicate
    check each fail the tests.
  **WP3 Done 2026-11-19** (GR-4: `trace` and the cross-repository check with pin drift).
  - `bridgeforge gene trace ID` (`bridgeforge/genome/trace.py`) lists what cites a roadmap id: commits on HEAD, the pull
    requests whose merge brought them in, test files and documents. It is read-only and offline. An id matches only whole:
    `94.G2` is not `94.G21`, `96.1` is not `96.10`, and a full stop after it still counts. `trace 94.G1` lists the four
    citing commits, PRs #86, #110, #162 and #163, both gene test files and the documents.
  - `bridgeforge gene sisters` (`bridgeforge/genome/sisters.py`) reads section 12 of docs/FEATURE_GENOME_ROADMAP.md and each
    sister's linked entry, through `gh api`, or from `--clone REPO=DIR`. Failures:
    - an entry that does not cite a phase section 12 lists for it;
    - a 94.Gn that ROADMAP-3 lacks;
    - a missing GD-2, GR-1 or GR-4, or a missing link to the genome document;
    - an unreadable entry;
    - pin drift: a sister's `bridgeforge-pins/gene-contract.sha256` that differs from `gene contract`'s pin.

    Other phases an entry mentions (the track's "94.G1-94.G7") and a missing pin are reported as notes: D3 adds the
    conformance test when the sister's phase starts.
  - First live run, 2026-11-19: all six sister repositories OK (RevenantLib, Project-Salvor, Project-VoidSmith, SpriteForge,
    Project-Go, SPW). None pins the contract yet.
  - Tests: `tests/test_gene_trace.py`:
    - whole-id matching;
    - trace over a scratch git repository with a pull-request merge (commit, PR #7, test and document found; `94.G21` not);
    - section 12 parsed;
    - each broken promise is a problem; the track range only a note;
    - pin drift a problem, a current pin a note;
    - `check_sisters` reads through the given reader;
    - the real section 12 has six linked rows (listed in `tests/doc_tests.json`).

    Mutation-checked: dropping the id's trailing boundary, or the pin comparison, fails a test.
  **WP4 Done 2026-11-19** (GR-6: one licence ledger per mod, read in one place).
  - `bridgeforge/licence_ledger.py` answers what a mod's licence allows. `release_policy.json` and its fragments stay the
    only record, and `release.py` keeps the file format and its writers. Every other reader asks the ledger: `vendor-copy`,
    `vendor-plan`'s copy, dependency-substitutes, `revival_licence` (and through it `gene describe` and the archive note),
    case qualification and `release-policy show`.
  - `licence_allows(mod, use, paths=, target=)` covers three uses:
    - `local`: always allowed (GD-2);
    - `vendor`: a local-only source, or a local-only path of a releasable one, goes only into a local-only target, which
      must then stay local-only;
    - `distribute`: needs an explicit RELEASABLE decision and no local-only path among those given.
  - Path exceptions: a mod's entry may list `paths` (`prefix`, `local_only`, `reason`) for another author's sprites or a
    bundled library. A prefix is relative to the mod root, in posix form, and matches whole segments (`graphics/foo` is not
    `graphics/foobar`). A member matches by its file: `jars/x.jar!a/B.class` by the jar, a CSV row by its table. The
    policy load refuses `..`, absolute paths, drive letters and backslashes.
  - New: `release-policy path MOD PREFIX --reason R` (or `--remove`). It needs a recorded decision and keeps it. A new
    decision, and the standing licence that `archive` applies, keep the exceptions: a fragment replaces the whole entry, so
    `paths` is carried over.
  - Both copy paths pass the paths they copy. `vendor-copy` refuses a script under a local-only path of a releasable mod.
  - `revival_licence`'s answer is unchanged, so `gene describe` writes the same manifest. Schema 2 (PR B) takes the
    ledger's path verdicts into `gene.json`.
  - An independent review the same day found a real bug and four gaps, all fixed here:
    - A prefix that could never match (`./graphics/x`, `graphics//x`, surrounding spaces, `.`) was stored and protected
      nothing. It is now refused, and matching ignores case, since mods ship for Windows.
    - vendor-plan names a jar member by the jar's file name only (`x.jar!a/B.class`). An exception on any jar of that name
      now covers it, so it errs towards protecting too much.
    - A file name containing `!` or ` [` is no longer cut short. Only `<file>.jar!...` and `<file>.csv [id]` are member
      forms.
    - A fragment written by a checkout older than WP4 has no `paths` key. It now keeps the exceptions already recorded,
      and removing the last exception leaves `paths: []`.
    - Two mods whose keys differ only in punctuation (`a b`, `a_b`) shared one fragment file, a fault older than WP4.
      The second now gets a hashed name.
  - **Not covered yet:** the release gate does not look at path exceptions. `release` still packages a releasable mod
    with its local-only paths; only the copy paths and `distribute` refuse them. Wiring `distribute` into the release gate
    goes with the owner question below.
  - **Owner question answered 2026-11-19:** an UNRECORDED mod got two answers: the release gate passed it, while
    `distribute` refused it, as GD-2 read. The owner said "Go ahead and mark unmarked mods as releasable" and chose,
    of the options put to them, "Rule only: no decision = releasable". So:
    - `distribute` now allows a mod with no recorded decision, matching the release gate;
    - no records are written: 328 mods had none on Test1 that day, 176 in `Done/` (mostly raw folders of current
      third-party mods) and 152 workspaces in `In operation/`;
    - a recorded LOCAL_ONLY decision and a local-only path still refuse;
    - archiving still records the standing local-only decision for a revival (owner 2026-09-27).

    GD-2 is amended to match (docs/FEATURE_GENOME_ROADMAP.md section 11). Test: `UseTests` in
    `tests/test_licence_ledger.py` (red before the change).
  - Tests: `tests/test_licence_ledger.py` (14; `ReviewTests` covers the review's points, each mutation-checked):
    - an exception survives a new decision and the standing licence;
    - whole-segment matching for files, jar classes and CSV rows;
    - prefixes that leave the mod are refused;
    - the three uses, and a local-only path vendored only into a local-only target;
    - `vendor-copy` refuses a script under a local-only path;
    - `revival_licence` is unchanged;
    - the CLI;
    - an AST check that no module other than `release.py` and the ledger imports the policy internals.

    Mutation-checked: dropping the carry-over, matching by plain prefix, or `vendor-copy`'s path check each fails a test.
  **Schema 2 Done 2026-11-19** (advisor review the same day: settle the shapes G2-G4 need before any sister pins the
  contract; WP3's live run found none pins it yet).
  - `gene.json` schema 2 replaces schema 1, which is withdrawn (`CONTRACT.json` `withdrawn_versions: [1]`). WP1's 18
    acceptance manifests were local output, and no sister had pinned schema 1.
  - Archaeology elements have fixed core fields, so G2 can fill them without another version. An element may carry more
    (`additionalProperties` open in the JSON Schema):
    - a registration is `{locus, statement}`;
    - a condition is `{kind, subject}`;
    - a persistent-state entry is `{name, via}`.
  - `derived_from` is null, or `{identity, by, from_build}` for a gene that G4 adapted. `src-to-jar`, `relink` and remaps
    change class bytes and so the identity; this field keeps the lineage that G3 records. It is not part of the identity.
  - `licence` is the ledger's answer: `mod_decision`, `local_only_members` (the members a local-only path exception covers)
    and `decision`, which is LOCAL_ONLY whenever that list is not empty. A listed member must be a member.
  - Contract: `valid-adapted-gene.json` (derived, filled elements, a local-only member of a releasable mod) and four new
    invalid fixtures, each breaking one new rule. The new pin is `14dd2ff7…` (`gene contract` prints it in full).
  - Tests: `tests/test_gene.py`:
    - element, `derived_from` and licence shapes, each malformed case giving exactly one problem;
    - a member under a local-only path makes the gene LOCAL_ONLY while the mod stays RELEASABLE;
    - withdrawn schema 1 is refused.

    Plus `tests/test_gene_contract.py` over the new fixtures. Mutation-checked: dropping the licence narrowing, the
    element check, the `derived_from` check or the local-only rule each fails a test.
  **WP5 Done 2026-11-19** (the evidence header). A second advisor review the same day corrected the first: `gene.json` is
  what evidence is *about*, so the header is not put into it, and schema 2 stays as it is.
  - `bridgeforge/genome/evidence.py` defines the header every evidence file about a gene carries: G2's proofs, G6's
    phenotype runs, Salvor's save results and SPW's cost. It is its own small schema (`bridgeforge-gene-evidence`
    schema 1), versioned apart from gene.json, and it points at a gene by `{identity, schema_version}`.
  - Required core: `evidence`, `schema_version`, `kind`, `gene`, `produced_by {tool, version}`, `created_at`,
    `build {game_version}`, `inputs [{role, path, sha256}]` and `verdict`. A producer may add fields. The names follow what
    the suite already writes: gates.json and the run manifests (`schema_version`, `kind`, `created_at` in UTC), gene.json
    (`build.game_version`), and the interop design's gate states PASS/FAIL/NOT_RUN/UNKNOWN.
  - An input's path is relative to the folder the evidence was made from, in posix form. Absolute paths, drive letters,
    backslashes, and `.`, `..` or empty segments are refused: the repository is public, and the header names no machine
    path.
  - `header()` is the writer G2 calls. `gene evidence check FILE --gene GENE.json [--root DIR]` checks that the evidence is
    about that gene: same identity, same gene schema, not a withdrawn one. With `--root` it re-hashes each input and names
    one that changed or is gone.
  - The contract folder gains `evidence-header.schema.json` and `evidence/` (two valid fixtures, one with a producer's own
    fields, and six invalid ones, one rule each), judged against `fixtures/valid-hullmod.json`. One pin still covers it
    all (GR-1). The pin becomes `eb1120bf…`.
  - Tests: `tests/test_gene_evidence.py`:
    - a written header validates, checks clean, then reports a changed and a removed input;
    - another gene, another gene schema and withdrawn schema 1;
    - machine paths refused;
    - malformed shapes give problems;
    - the fixtures and the contract record;
    - the CLI.

    Mutation-checked: the identity comparison, the re-hash, the withdrawn rule and the path rule each fail a test when
    removed.
  **WP6 Done 2026-11-19** (the duplication audit). It is a report only: BridgeForge stays Salvor's save-diagnosis
  provider (D4), and no shared package is added. It ends in a baseline that can only shrink, as the advisor review asked.
  - A read-only survey that day mapped, by hand, where the package re-implements four things instead of calling the
    canonical function: class indexing, mod identity, save reading and lenient JSON. `bridgeforge/duplication_audit.py`
    turns that map into six per-function AST rules. `duplication-audit` prints them, with the canonical function each
    one should call:
    | Rule | Re-implementations | Canonical |
    |---|---|---|
    | `classfile-pool` | 9 | `scan/scan_classfile.py::_parse_class_file_uncached` |
    | `jar-class-walk` | 42 | `scan/scan_classfile.py::iter_class_files_in_jars` |
    | `mod-info-read` | 104 | `mod_files.py::read_mod_info` |
    | `version-text` | 14 | `corpus/corpus_releases.py::version_text` |
    | `save-xml-read` | 9 | `save/save_reader.py::parse_descriptor`, `iter_elements` |
    | `json-comment-strip` | 3 | `scan/scan_json.py::_parse_json_uncached` |

    Lenient JSON is the most consolidated; mod identity and jar class indexing are the most duplicated.
  - The rules are approximate by design. A zip writer that must walk every entry is not counted. A save tokenizer is
    a `*TAG*` regex applied in a `save/` module. Some span-editing walkers are missed (`build_tag._structural_depths`,
    `fixers/presets._object_bounds`). The baseline counts what the rules see, and they stop new copies of the common
    shapes.
  - `tests/duplication_baseline.json` lists all 185 functions found. `tests/test_duplication_audit.py` fails on a new
    one, naming the canonical function to call instead, and on one that is gone, so the baseline shrinks with each
    consolidation. After a deliberate change: `python -m tests.test_duplication_audit --write`.
  - Found by the survey and confirmed in the code, not fixed here:
    - `save/save_inspect.py::_mod_version_lookup` records a `{major, minor, patch}` version as None.
    - `content_parity.py::mod_id_of` takes the first `"id"` in mod_info.json by regex. If the dependencies come first,
      it returns a dependency's id.
    - `live/live_trust.py::save_made_with` is a second descriptor parser that resolves `versionInfo ref=` while
      `save_reader.parse_descriptor` does not, so the two can disagree.

    Each is a candidate for the first consolidation PR.
  - Tests:
    - each rule on its shape;
    - the canonical shapes are not flagged: a call to `read_mod_info`, a zip writer, and a `*TAG*` regex outside
      `save/`;
    - a nested function is credited once, and the audit skips its own module;
    - the CLI;
    - the ratchet.

    Mutation-checked: dropping the writer exclusion, nested crediting, the self-exclusion, the `save/` limit or the
    `read_mod_info` exclusion each fails a test.
  **94.G1 Done (verified 2026-11-23):** WP1 to WP6 are each Done 2026-11-19 above (`bridgeforge/genome/gene.py`, `contract.py`, `trace.py` and `sisters.py`, `bridgeforge/licence_ledger.py`, `genome/evidence.py`, `bridgeforge/duplication_audit.py`; `tests/test_gene.py`, `test_gene_contract.py`, `test_gene_trace.py`, `test_licence_ledger.py`, `test_gene_evidence.py`, `test_duplication_audit.py`).
  **GR-2 Done 2026-11-19** (the gene census, before G2).
  - `bridgeforge gene census CORPUS --write OUT` (`bridgeforge/genome/census.py`) counts, per mod:
    - feature kinds: the six content tables, variants, factions, industries, market conditions, abilities and `rules.csv`
      rows, plus code-only star systems and markets (`createStarSystem`, `addMarketplace` in the mod's jars);
    - for each lifecycle hook of the plugin `mod_info.json` names, how many features it sets up together.
  - Following the advisor review, a hook is followed into the plugin's own methods, recording the depth, and keeps raw
    counts plus the callee list, so the score can be redone without walking the corpus again. The counts:
    - registration calls;
    - distinct mod-own classes it builds or calls;
    - distinct game-API state changes (`add*`, `set*`, `create*`, `register*`, `spawn*` on `com/fs/`);
    - all invokes.
  - Loose-script plugins are a separate "source-only" bucket. The command prints one progress line per mod, keeps a
    checkpoint (it is in `LONG_RUNNING_COMMANDS`), counts each mod once by id and version (an archive's working copy wins
    over a raw folder), and skips `_` folders. `atlas_classfile` gains `method_targets`, the (owner, name) of every
    invoke per method.
  - Calibrated by hand against source before the corpus run:
    - Eridani `onNewGame` reaches `generate` at depth 1: the star system's generator class plus faction relations and the
      bounty entry, 3 features;
    - Tania: each hook builds `TaniaGen` and makes at most one inline change;
    - Bultach is monolithic: `onGameLoad` has 6 features;
    - Scrapyard declares no plugin.

    Calibration found a double count, fixed: a registration call such as `addScript` had also counted as an API
    mutation.
  - **Census of Test1's `Done/`, 2026-11-19, 342 mods.** The per-mod output stays on Test1 under
    `C:\Users\exxec\BridgeForge-census\`; only these aggregates are recorded here.

    Kinds (mods with the kind / items):
    | Kind | Mods | Items |
    |---|---|---|
    | faction | 181 | 1045 |
    | variant | 175 | 13701 |
    | hull | 173 | 6868 |
    | hullmod | 162 | 3290 |
    | weapon | 150 | 8390 |
    | wing | 138 | 1237 |
    | rule | 137 | 21357 |
    | shipsystem | 127 | 1794 |
    | code: star system | 82 | 216 |
    | industry | 80 | 448 |
    | condition | 68 | 344 |
    | code: market | 46 | 239 |
    | ability | 29 | 65 |

    Plugins: 208 measured, 111 none, 22 source-only (under a tenth of those that declare one, so the bytecode numbers
    stand), 1 not found.

    Busiest hook, features per mod (mod classes + API mutation kinds + registration calls):
    | Features | Mods |
    |---|---|
    | 0 | 13 |
    | 1 | 44 |
    | 2-3 | 30 |
    | 4-7 | 36 |
    | 8 or more | 81 |

    **147 of the 208 measured plugins (71%) have a hook that sets up two or more features.**
  - **What it means for G2.** Registration slicing is the common case, not the edge case: most campaign genes will have
    to be cut out of a shared hook, and 81 plugins put eight or more features in one hook.
    - G2's order: content kinds first (closure exists), then factions (the most common campaign kind, mostly data), then
      code-built star systems and markets (82 and 46 mods), then rules.csv dialog trees (137 mods, 21k rows: large and
      hardest).
    - The 6-10 session estimate for G2 assumed slicing was the exception. Refusals will be common until slicing works at
      statement level. Re-estimate after the first sliced pilot (P3 Eridani, 3 features).
    - The score counts API kinds, not statements, and a deep helper can inflate it, so the 8+ bucket is an upper bound.
      The callee lists in the per-mod output allow a re-score.
  - Tests: `tests/test_gene_census.py`:
    - a compiled plugin's hook followed one level, with its counts;
    - no plugin and a source-only plugin;
    - each mod once, the archive preferred, `_` folders skipped;
    - an interrupted run resumes from its checkpoint, which goes only once the result is written;
    - the CLI;
    - `method_targets` parallels `method_calls`.

    Mutation-checked: the registration exclusion, in-class following, the archive preference, the `_` skip and the
    checkpoint finish each fail a test when removed.
  - **GR-3 (closure benchmark), checked the same day:** both machines hold at most eight `REMOVALS.json` records and
    eight `PROVENANCE.md` files with SUSPECT decisions, too few for a benchmark. Recommendation, not yet decided: build
    GR-3 from G2's own subtraction and isolation proofs as they accumulate, starting with P1-P3.
  Next: GR-5 (Java probe spike; it needs live testing, paused by the owner 2026-11-19), then 94.G2 starting with P1.
  Status: DONE 2026-11-19
- 94.G2 **Sequencing and proof**: closure for campaign features and registration slicing; subtraction and isolation proofs per
  gene. Project Go exports a gene's strings as one unit. Acceptance adds (WP5): every proof file carries the evidence header
  and passes `gene evidence check` against its gene with `--root`. Started 2026-11-19 on the owner's "Sounds good continue",
  with P1 offline; the boot halves of the proofs wait for live testing (paused by the owner the same day).
  **Done 2026-11-23: acceptance met for all four pilots.**

  | Pilot | Gene | Carrier boot | Subtraction boot |
  |---|---|---|---|
  | P1 | Scrapyard Armories, hull mod | P1B-CAR4-20261123: BOOTED | P1B-SUB3-20261123: BLOCKED_BY_DEPENDENT, which passes under the owner's 2026-11-20 ruling |
  | P2 | Navarchy of Tania, combat plugin | P2B-CAR-20261123: BOOTED | P2B-SUB-20261123: BOOTED |
  | P3 | Eridani Combine, a star system and its 79-gene set | P3B-CAR4-20261123: BOOTED | P3B-SUB-20261123: BOOTED |
  | P4 | Bultach Coalition, custom start | P4B-CAR2-20261123: BOOTED | P4B-SUB-20261123: BOOTED |

  Each boot was judged by `gene boot evaluate` against a fresh proof on Test1 whose identity matched White_Legion's.
  Only P3B-CAR4 and P4B-CAR2 also had their carrier id and tree hash compared; the other six were compared by identity.
  This was corrected 2026-11-23 on the advisor's review; 94.G3 slice 1's cross-machine rebuild is the full check.
  - **Evidence:** `gene evidence check` passed every proof and boot file of those folders: 18 of 18, inputs re-hashed.
    The static proofs are checked against the donor's `working/`, the boot files against their proof folder.
  - **Suspects:** each is listed in the gene's `unknowns`.
  - **Project Go:** it exports a gene's strings (PG #17).
  - **Limits recorded for G6:** a carried star system, industry or custom start reads NOT_OBSERVED. The probe does not
    yet check that these appear in game.
  - **Follow-up before G3:** expand faction tags (slice 24). The owner deferred the question to the advisor, who
    recommended expanding hull and wing tags (2026-11-23).
  **Slice 1 Done 2026-11-19: `gene.json` schema 3 and P1's closure.**
  - Describing P1 (Scrapyard Armories `hullmod:sa_lobster_tanks`) showed two gaps:
    - the seven `sa_lobster_tanks_*` settings keys its script reads were only a SUSPECT covering the whole
      `settings.json`;
    - the vanilla lobster and food commodities it handles were not needs.
  - Schema 3 adds one general member kind, `json-entry`: `<file>#<JSON Pointer>`, hashed as the parsed value in canonical
    JSON, so `5` and `5.0` are one allele. It is general so that later pilots need no schema 4: `sounds.json`,
    `strings.json`, the part of a `.faction` a gene adds to.
  - For now it covers only object keys. A pointer to an array element or `-` is refused, and array membership stays an
    unknown. Schemas 1 and 2 are withdrawn (`WITHDRAWN_VERSIONS`, one list that `contract.py` and `evidence.py` import).
    `gene sisters` confirmed that no sister had pinned either. The new pin is `fea8aa10…`.
  - `bridgeforge/genome/closure.py` adds two rules, both on evidence only:
    - **Settings keys.** A key is a member when a member script passes it to a SettingsAPI getter: as a literal or a
      `static final String` constant in a `.java` file, or as the call's string argument in a jar class. It becomes
      `setting:<key>` in `needs.vanilla` when only the core has it, and missing when neither does. A key that only
      mentions a closure id stays SUSPECT at key level, never by prefix, and the whole-file SUSPECT goes.
    - **Commodities.** `Commodities.X` resolves against the core's own `Commodities` class constants, giving
      `commodity:<id>` when the core's `commodities.csv` has it. An unresolvable constant, or an id the core lacks, is
      missing, never dropped.
  - **P1 now:**
    - members: the row, the script, the sprite and the 7 settings keys;
    - `needs.vanilla`: `commodity:food` and `commodity:lobster`;
    - no SUSPECT and no missing.

    Its identity changed, as intended. Its `persistent_state` stays empty: `DATA_KEY` lives in the combat engine's
    `getCustomData()`, which is transient. The P1 proof files record that as evidence.
  - Tests: `tests/test_gene_closure.py`:
    - keys from literals and constants, not mentions;
    - the canonical value hash;
    - a fixture mod's keys sorted into members, a vanilla need, missing and key-level suspects;
    - commodities resolved against a compiled core class, with a retired id and an unknown constant missing;
    - keys from bytecode, only on SettingsAPI.

    Also new contract fixtures: `valid-settings-entries.json`, plus three invalid `json-entry` paths, each breaking
    one rule. Mutation-checked: 8 mutants killed. Two survived at first and showed real holes, now fixed: a commodity
    id the core lacks was dropped silently, and the bytecode owner filter was untested.
  **Slice 2 Done 2026-11-19: the static halves of the proofs, and P1 passes both.**
  - `bridgeforge gene prove MOD KIND:ID --out DIR` (`bridgeforge/genome/proof.py`) writes `gene.json` and two WP5
    evidence files into a fresh folder outside the repository, the first producer of the header. Each file carries
    `half: static`, and `boot: NOT_RUN` until live testing runs the boot halves.
  - **Subtraction:** a copy of the donor without the gene's members is scanned and compared with the donor's scan. The
    comparison is by the references each finding names, not by finding keys: `content-reference-unresolved` gathers all
    of a mod's unresolved references, so a key diff would hide a new one inside an old finding. Each new reference is
    one of:
    - a **dependent**, which names an id the gene provides: another feature uses the gene, an edge recorded in the proof;
    - a **leak**, which names another part of the gene (its class, a settings key, a sprite): the closure took something
      shared;
    - **unexplained**.

    PASS when every new reference is a dependent (advisor review 2026-11-19, which also set this acceptance).
  - **Isolation:** a carrier mod holding only the gene's members is scanned. A finding the donor has for the same file is
    inherited, and one about the carrier's own `mod_info.json` is the carrier's. Anything else fails it, as does a
    reference left unresolved outside the gene's provides and needs. The rule was chosen against P1's real carrier scan.
  - The copies leave what the gene does not own untouched. A CSV row is cut from the table's text, with the id column
    found from the header. A settings key's line is cut from `settings.json`. A value that spans lines means re-writing
    the file, and the proof says so. Jar members are zip-copied for these static scans only; the boot halves will use the
    JDK `jar` tool.
  - **P1 (`hullmod:sa_lobster_tanks`, gene `bb64ad41…`): subtraction PASS with one dependent, `data/hulls/sa_lobster.ship`
    (the Ebirah's built-in hull mod), no leak and nothing unexplained. Isolation PASS: an inherited Janino risk and the
    carrier's `mod_info` version.** Both files pass `gene evidence check --root` with 4 inputs re-hashed. The record is in
    `In operation/Scrapyard-Armories/genes/p1-sa_lobster_tanks-20261119/`.
  - The licence ledger's `member_file` now knows schema 3's `json-entry` form. Without that, a local-only path
    exception on `settings.json` would have missed the gene's settings keys.
  - Tests: `tests/test_gene_proof.py`:
    - CSV and settings-key cuts byte for byte, including a multi-line cell, the id column found from the header, and a
      refused multi-line value;
    - dependent, leak and unexplained;
    - a new reference inside a finding the donor already had;
    - isolation's inherited, carrier and failing cases;
    - `prove` end to end, leaving the donor untouched and refusing a used folder;
    - the CLI.

    Two bugs were caught before merge: a multi-line array's first line was cut, and a dotted class name hid a leak.
    Mutation-checked: 8 mutants killed.
  **Slice 3 Done 2026-11-19: a gene names the class the game loads.**
  - Describing P2 (`hullmod:tania_junkyard_spawner`) gave `src/data/hullmods/tania_Placebo_For_IDs.java` as a member.
    The game never loads a file under `src/`; it loads `jars/tania.jar!data/hullmods/tania_Placebo_For_IDs.class`.
  - vendor-plan prefers a class's source on purpose: RevenantLib rebuilds what it vendors from source, so `vendor-copy`
    and its copy plan are left unchanged. `gene describe` applies the load rule instead:
    - a loaded jar's class wins, and the source path goes into the member's reason;
    - otherwise a `.java` is a member only at its package path, where the loose-script loader looks;
    - otherwise it is missing ("the game never loads it").

    Members reached twice are one member.
  - P1's identity is unchanged (`bb64ad41…`). P2's member is the jar class.
  - Tests: `tests/test_gene_loaded_class.py`:
    - a jar class beats a source under `src/`, and a loose script of the same name;
    - a loose script at its package path is the member;
    - a source only under `src/` with no jar is missing.

    Mutation-checked: 3 mutants killed. vendor-plan's and vendor-copy's own tests still pass.
  **Slice 4 Done 2026-11-19: gene.json schema 4, combat plugins, and P2's first proofs (static FAIL, causes known).**
  - Schema 4 is meant to be the last bump G2 needs (advisor review). `GENE_KINDS` names every kind G2 will use, each with
    a phenotype obligation: the six content kinds plus faction, star-system, market, industry, condition, ability, rule,
    combat-plugin, campaign-plugin and custom-start. `describe` closes the content kinds and `combat-plugin`. The others
    are refused ("cannot be closed yet") until their pilot closes them. Schemas 1-3 are withdrawn; `gene sisters` showed no
    sister had pinned any. The new pin is `0878a8ed…`.
  - A `combat-plugin:<key>` gene is anchored on a key of `settings.json`'s `plugins` map:
    - that registration is a `json-entry` member, `data/config/settings.json#/plugins/<key>`;
    - it is also the gene's first `registrations` element;
    - vendor-plan gains a `classes=` seed, so the closure starts from the plugin class.
  - **Ids named by code:** a string literal in a gene's code that is exactly an id the mod or the core defines joins the
    closure, and vendor-plan runs again until no new id is named. A plugin's `spawnShipOrWing("x_Var1", …)` and
    `getHullMods().contains("x_spawner")` are its gene. P1's identity is unchanged.
  - **`proof.py`:**
    - nested JSON Pointers: a nested key is removed by re-writing the file, and the proof records it;
    - a jar that loses classes is written fresh from the donor's jar, never copied and then rewritten. A just-copied jar
      was locked on Windows during P2's first run;
    - the donor's users are found from the gene's content ids and registered classes.
  - **P2 = the whole `tania_CombatHandlerSpawner`:** 52 members (9 jar classes, the registration, 21 rows, 21 files) and
    28 provided ids. Those are all three spawner hull mods, the four amalgam hulls and their variants, and
    `tania_no_dp_cost`. The three spawner modes share one jar class, so a junkyard-only gene would need bytecode edits.
    That is a correct refusal, recorded here, not a hand-built narrower gene.
  - **P2's static proofs: both FAIL. The causes are known, and they are the proof tool's, not leaks in the gene:**
    - Subtraction removed the plugin's 9 classes from the jar copy but left their build sources in `src/`, so the scanner
      reports `bundled-source-stale` and `jar-source-not-rebuilt`. The fix: also remove a removed class's build source.
    - Some "unexplained" lines are the scanner's own aggregates (`differ:0`, `source-only:9`, `common prefix: tania_ (3
      ids)`) and name nothing. The fix: classify by the ids a line names and ignore pure counts, with a test.
    - Isolation: the carrier declares every donor dependency, but the plugin's code never touches MagicLib, giving
      `declared-library-unreferenced`. The fix: `needs.mods` lists only the libraries the gene's code references.
    - Subtraction did find three real dependents: `tania_invictus_Standard` (church revenge spawner and
      `tania_addsmods_norefit_luddic`) and `tania_redemption_Holy_Boss` (asteroid spawner).

    The evidence is in `In operation/Navarchy-of-Tania/genes/p2-tania_CombatHandlerSpawner-20261119/`.
  - Tests: `tests/test_gene_schema4.py`:
    - every G2 kind has a phenotype, and unclosable kinds are refused;
    - a plugin gene holds its registration, class and the ids its code names, and not an unrelated row;
    - an unregistered key is refused;
    - pointer tokens unescape;
    - the proofs remove and carry a nested registration;
    - a jar that loses classes is never copied and is written fresh without them.

    Mutation-checked: 8 mutants. Two survived and were handled: one is equivalent (the nested-key guard, which the cut
    regex already covers), and one exposed a test that patched the wrong function and is now fixed.
  **Slice 5 Done 2026-11-19: the three causes fixed; P2 passes both static proofs.**
  - **Build sources:** subtraction also removes the build source of each class it takes out of a jar, found by package
    and name, and the proof lists each one. The donor is untouched.
  - **`reports/` copied:** the subtraction copy keeps `reports/`. The scanner reads `src-to-jar`'s build record there,
    and leaving it out made every edited source read as "not rebuilt". This was a fourth cause, found while fixing the
    first.
  - **Summaries:** a scanner's own totals inside a finding (`differ:0`, `source-only:9`, `common prefix: x_ (3 ids)`)
    are set aside as `summaries` when they name nothing the gene provides. A count line that names a provided id is
    still judged.
  - **`needs.mods`:** only the declared dependencies the gene's code references, by library package (the atlas
    census table; loose-script imports and qualified names, jar class references). A dependency with no known package
    stays, since it cannot be shown unused. P2's needs are now `lw_lazylib`, without MagicLib.
  - **P2 (`combat-plugin:tania_CombatHandlerSpawner`, gene `30b25f83…`): subtraction PASS with three dependents (the
    `tania_invictus_Standard` and `tania_redemption_Holy_Boss` variants) and one summary. Isolation PASS.** Both pass
    `gene evidence check --root` with 26 inputs re-hashed. The record is in
    `In operation/Navarchy-of-Tania/genes/p2-tania_CombatHandlerSpawner-20261119-v2/`; the first FAIL run stays beside
    it. P1 still passes both.
  - Tests: `tests/test_gene_proof_fixes.py`:
    - a removed class takes its build source and keeps the other sources and `reports/`;
    - scanner totals are summaries while a real reference is still judged;
    - a count line naming the gene is not set aside;
    - a known library stays only when referenced, and an unknown one stays.

    Mutation-checked: 5 mutants killed.
  **Slice 6 Done 2026-11-20: `star-system` genes are described; P3 is Eridani's star system (proofs are slice 7).**
  - **The anchor.** `star-system:<name>` is the constant name a loaded mod class passes to `SectorAPI.createStarSystem`,
    as a combat plugin is a key of `plugins`. Eridani passes it through a local holding the constant name, which
    the shared class scanner drops, so `atlas_classfile` gains two read-only helpers. `iter_method_code` gives each
    method's bytecode. `last_argument_constants` gives a call's last argument when the instruction before the call is a
    constant, or a load of a local whose every store is that constant. A call or a store a jump reaches takes no
    constant (`c ? "A" : "B"` puts `ldc "B"` right before the call), and a parameter slot counts as a store of the
    caller's value. A computed name, no class, or several classes are refused, each with its own message. Loose-script
    generators are not closed yet.
  - **The registration is an element, not a member.** Eridani's `onNewGame` reaches `generate`, which calls
    the star system's generator class and also sets faction relations and a bounty entry: three features in one hook
    (GR-2's common case).
    So the plugin class is not a member. Each call site into the generator is a `registrations` element naming the hooks
    that reach it through the mod's own classes (a helper class between the hook and the generator is followed; lambdas
    and reflection are not), and a generator no hook reaches, or that is the plugin itself, is refused. Identity (kind and members) therefore does not cover where
    a star system is registered: a recorded choice, unlike `combat-plugin`.
  - **Campaign ids named by code (`genome/campaign.py`, every kind).** Measured first: the generator's 97 literals
    include its own industry, its faction, four `intel` graphics keys and about 60 vanilla ids. A literal that is exactly
    an id a campaign table defines is typed by that table: industries, market conditions, submarkets, special items,
    commodities, planet, custom-entity and terrain types, factions. A `settings.json` graphics key is typed only when its
    category is also a literal: without that, `nav_buoy` read as a core graphics key in two categories the code never names.
    - The mod's definitions are members: a CSV row with the class and files its cells name (the industry's plugin class
      joins the closure, and vendor-plan runs again from it), a JSON key as a json-entry, a graphics key with its file.
    - The core's are `needs.vanilla` (`industry:farming`, `planet-type:desert`, `graphics:misc/rings_ice0`). An id
      several tables define names every kind, as `ids_named_by_code` does. When one of them is the mod's, it is also a
      suspect.
    - A faction is `needs.genes`: a new optional key, additive within schema 4, so earlier manifests stay valid. The
      faction carries ship lists that are not this gene, and the plugin's relations statements must stay separable. The
      contract pin moves to `1345f51a…`; `gene sisters` shows no sister pins it yet.
  - **Saved state, checked against a save.** A Test1 rig save that ran Eridani (LeonardCallisto, G1R-LIVE-0985a-20261117)
    holds the star system's `<cL cl="Sstm" ...>` entry, markets with computed ids, and the industry as its class name
    inside each market's industries (XStream writes `_` as `__`).
    `persistent_state` names all three. The markets' ids are computed, so no `market:` id is claimed; that is a suspect.
    The star system's name also appears in saves without Eridani, as a vanilla constellation name.
  - **Two bugs found on the way, both older than P3:**
    - The settings-key rule read `getString("scripts", id)`, the string-table lookup, as a missing settings key
      `scripts`. It now counts only one-String getters, through `last_argument_constants`.
    - A jar class with no source under `src/` was named `x.jar!a/B.class` by vendor-plan and silently skipped by
      `code_literals`, so its literals named nothing. `_code_members` now resolves the jar's path in the mod.
    - P1 and P2 are unchanged: same identity, needs, suspects and missing, re-described and compared with their records.
  - **P3, the star system (gene `3ebc89de…`):**
    - 12 members: the generator class; the industry row, its icon and its plugin class; four
      `intel` graphics keys and their illustrations.
    - Provides its industry.
    - 66 vanilla needs; `needs.genes` the faction; `needs.mods` BoxUtil and MagicLib (the industry class).
    - One registration (the mod plugin's `generate`, reached from `onNewGame`) and three saved-state elements; no missing.
    - The manifest is in P3's proof folder of 2026-11-20 (under the mod's `genes` folder). `gene prove` refuses star systems
      until slice 7.
  - Tests: `tests/test_gene_star_system.py` (a compiled fixture mod: plugin, generator through a local, industry with
    plugin and icon, faction, graphics keys, duplicates, a computed name, an unreachable generator):
    - the gene holds the generator, the industry row with its class and icon, and the graphics key with its file, but not
      the plugin;
    - needs are typed by table, the faction is a gene need, and an unnamed graphics category is not a need;
    - the registration names its call site and hook; saved state is listed;
    - several generators, none, or an unreachable one are refused;
    - `getString(category, id)` is not a settings key;
    - an id two mod tables define is named both ways and suspected, and a mod row hides only the core's definition of
      the same kind;
    - a conditional name (directly or through a local) and a parameter reassigned with a constant are computed;
    - a generator reached through a helper class is registered there;
    - a `graphics` value that is not an object names nothing;
    - `gene prove` refuses until slice 7; `needs.genes` is optional but checked; parameter slots count `this`, and two
      for long and double.

    An independent review (one agent, the diff only) found the jump-target and parameter cases, a mod row hiding a
    different core kind, a crash on a non-object `graphics`, unreadable path cells, helper-class call sites refused, and
    an unrecorded 8-round cap. All are fixed with tests; the cap now leaves a suspect. Campaign typing runs for every
    kind, as intended: P1 and P2 are unchanged, and later genes gain vanilla needs their code names. Mutation-checked:
    10 mutants, all killed.
  **Slice 7 Done 2026-11-20: the static proofs of a star-system gene; P3 passes both.**
  - **Subtraction.** The registration is an element, not a member, so the subtracted donor keeps its plugin calling the
    removed generator. A new reference naming the generator is classified as the `registration`, not a leak. The proof
    lists the call sites (`registration_sites`). Its boot note says the donor cannot boot until slice 8 cuts the call.
  - **Isolation.** The carrier gets a generated plugin, `bfgene.CarrierPlugin` (`genome/carrier_plugin.py`). Its hook
    makes the recorded call, `new <generator>().<method>(Global.getSector())`.
    - The class and method names come from mod bytecode, so each must be a plain Java name before it is written into
      source. Registrations that disagree, and hooks with no generated form, are refused.
    - It is compiled by `run_javac` (`--release 17 -proc:none -encoding UTF-8`) against the core's `starfarer.api.jar`.
      A compile error refuses the proof with javac's message: Eridani's fixture `Gen.generate` takes three arguments.
    - A gene need (`needs.genes`) may stay unresolved in the carrier, like a vanilla need. The carrier's boot note says it
      waits for that gene: it cannot take the donor, which would generate the system a second time.
  - **Every carrier lists its jars** in mod_info. The game loads only listed jars, and P2's carrier listed none, so its
    boot would have loaded no class. P2's carrier now lists `jars/tania.jar`.
  - **Found by P3's first proof:** removing a nested key re-wrote `settings.json` with `json.dumps`' default
    `ensure_ascii=True`. Eridani's CJK designTypeColors key became `\u` escapes and stopped matching its manufacturer
    (`design-type-color-unused`). Both rewrites in `proof.py` now keep non-ASCII as text.
  - **The proof module's jar note is corrected.** A jar that loses classes is written by copying each kept entry's
    ZipInfo, the method `patch-jar-class` uses. The jar that loaded no class in 2026-10 came from .NET ZipArchive's Update
    mode. So the boot halves can stage the static copies byte for byte.
  - **P3, the star system (gene `3ebc89de…`): subtraction PASS** (no dependents, no leaks; one registration, the
    unresolved import in the mod plugin's source, and one site, the plugin's `generate`). **Isolation PASS**
    (the carrier plugin compiled; the carrier's own findings are its mod_info). Both pass `gene evidence check --root` with
    8 inputs re-hashed. The record is in P3's proofs-v2 folder of 2026-11-20 (the first run, before the review fixes, stays beside it).
  - P1 and P2 re-proved with this code: both halves still PASS, with the same dependents (1 and 3).
  - Tests: `tests/test_gene_star_system.py` (21 in all):
    - prove passes both halves with a generated carrier plugin; the carrier lists both jars and the call site stays in
      the donor;
    - a generator the carrier cannot call refuses the proof;
    - unsafe names, disagreeing calls and unknown hooks are refused;
    - a nested rewrite keeps non-ASCII text; the boot notes;
    - the registration rule (only for a star system); a gene need may stay unresolved in the carrier.

    An independent review (one agent, the diff only) found four defects, all fixed with tests:
    - the plugin's hook was the alphabetically first one, so `onGameLoad` beat `onNewGame`; it is now the first in
      lifecycle order;
    - the generator's simple name matched any line, a false PASS; it now counts only in an import or class finding;
    - a nested or default-package generator failed in javac; it is now refused by name;
    - the source was written with CRLF while its hash covered LF; a JDK that cannot start is now a refusal.

    Mutation-checked: 10 mutants, all killed.
  - **The boot halves (P1 first).** On Test1, `gene describe` gives P1's and P2's recorded identities, so the boot halves are
    built there. P1 was re-proved into `In operation/Scrapyard-Armories/genes/p1-boot-20261120/` (both PASS; one
    dependent, `data/hulls/sa_lobster.ship`). Its subtraction copy and carrier are staged as the workspaces
    `P1-subtraction` and `P1-carrier` of a separate queue, `In operation/_genes-boot-queue`. A separate rig,
    `In operation/_rig-genes` (the R8 pattern), and the plan `PLAN-P1.json` (two groups) are ready. The first launch
    did not start: Test1 had restarted at 23:43 on 2026-11-19 and no user was logged on. An interactive task needs the
    owner's desktop session. `docs/RC8_BEHAVIOUR.md` has no row yet for a hull whose built-in hull mod is missing, so P1's
    subtraction boot will be that evidence. A boot run is never `probe-group record`ed: the subtraction workspace carries
    the donor's mod id, and an archive step could put a subtracted donor into Done/.
  - Next: P1's two boot runs once Test1 is logged on; then a `gene boot` command, shaped by P1's real log, that stages
    the copies and writes the boot-half evidence beside the static files; then P2.
  **Slice 8 Done 2026-11-20: the registration is cut from the subtraction copy, so P3's subtracted donor can boot.**
  - **Precondition measured first.** Eridani's own mod plugin source, compiled for Java 8 (the jar's
    class version) with LazyLib, MagicLib, GraphicsLib and BoxUtil from the RC8 install's `mods/`, gives the shipped class
    instruction for instruction (javap, pool numbers aside).
  - **`genome/registration_cut.py`** cuts each site only when every step is shown; otherwise the proof keeps its "needs
    the call cut" boot note with the reason:
    1. the donor's build source of the call site compiles to the shipped class (javap);
    2. a line naming the generator may only be its `import` or `new <Generator>().<method>(...);` with the recorded method,
       and the line before such a call must end a statement or open or close a block. So `Gen g = new Gen();`, a guarded
       call, or a call that is the whole body of a bare `if (c)` or `else` refuses it;
    3. the cut source compiles against the copy, which no longer has the generator;
    4. against step 1's class, the cut class only loses lines (a strict alignment) and nothing left names the generator.

    Every site is planned in a temp folder first, writing nothing in the copy. Only when all pass are the jars (written
    fresh by copying each entry's ZipInfo) and then the sources written. A failure puts back what was written, from bytes
    held in memory. A write retries while an indexer holds the file, as `patch-jar-class` does: VS Code's Java extension
    held P3's subtracted mod jar (WinError 5). `gene prove` takes `--provider-root` (repeatable) for the libraries the
    source imports.
  - **javap comparison by meaning.** Removing a call shortens its method, so later jump targets move (`ifnull 110`); and
    javap pads its comment column after the pool index, so `#99` and `#100` pad differently (Eridani's `RepLevel`
    getstatic). `normalise` reads a jump target as a label and any run of spaces as one; both were found on the real class
    before the first cut passed.
  - **P3 (gene `3ebc89de…`):**
    - **Cut:** the generator's import and its `generate(sector)` call from
      the mod plugin's `generate`, release 8, all four checks.
    - **Proofs:** subtraction PASS with no registration left, the site marked cut, and a boot note that needs only the rig;
      isolation PASS.
    - **Evidence:** both pass `gene evidence check --root`. The record is in
      P3's proofs-v3 folder of 2026-11-20.
  - Tests: `tests/test_gene_star_system.py` (30 in all; the fixture now ships its call site's build source):
    - prove cuts the call: the copy's source and class no longer name the generator, and the boot note needs only the rig;
    - a source that is not the shipped class refuses the cut and leaves the copy as subtraction made it;
    - a cut that changes more than the call (a stub that also adds a statement) is refused and the copy is untouched;
    - an unexpected error while planning is a recorded refusal; a failed write puts back the jar already written;
    - only the import and whole call statements are cut; a call that is a bare `if` or `else` body is refused, and so is
      any other mention, and two sites in one class;
    - the cut class may only lose lines; a branch after the cut call still compares equal;
    - a javap line is compared by meaning: Eridani's two padded `getstatic` lines, and a switch table keeping its values.

    An independent review (one agent, the diff only) found the bare-`if` case, which the javap check cannot see because jump
    targets are compared as labels. It also found:
    - a restore by delete-and-copy that a locked jar or a non-`CutRefused` error could break, losing the backup; replaced
      by plan-then-commit;
    - switch-table offset stripping that hid case values;
    - an unguarded missing JDK.

    All are fixed with tests. Mutation-checked: 13 mutants, all killed (the whitespace rule needed its own test: the small
    fixture class never crosses pool index 99).
  - Next: P1's two boot runs once Test1 is logged on, then `gene boot`, then P2's and P3's boot runs (P3's carrier waits for
    the faction gene).
  **P1's boot halves, first runs (Test1, `_rig-genes`, 2026-11-20).**
  - **P1B-SUB-20261120: environmental.** It stalled before either Java agent started (the stdout log held only the JVM's
    flag line). That was the first Java start after Test1's overnight restart and logon; the same command then ran.
  - **P1B-SUB2-20261120, the subtracted donor: blocked by a dependent.** Content loaded, then the title screen showed
    "Fatal: Hullmod sa_lobster_tanks not found!" while building the codex. The fatal names the dependent the static half
    recorded (`data/hulls/sa_lobster.ship` builds the hull mod in). RC8_BEHAVIOUR RC8-44 records the fact. **Owner
    2026-11-20 ("Expected outcome"):** a subtraction boot whose Fatal names only dependents the static half recorded is
    BLOCKED_BY_DEPENDENT and the gene still passes subtraction; anything else in the log still fails it.
  - **P1B-CAR-20261120, the carrier: not valid.** The carrier never loaded (no `description`, 93.65), so the run's PASS
    proves nothing. To be re-run with a re-proved carrier after 93.65.
  - **LOBSTER-SUB-20261120, a diagnostic the owner asked for: the whole lobster ship removed.** The cut was
    `variant:sa_lobster_royal`'s subtraction copy, whose 18 members take in the hull mod gene, the hull and the variant. Its
    static proof listed only the testbed mission as a dependent ("not located"). The boot was Fatal at load: "Ship hull
    variant [sa_lobster_royal] not found!", from a spec asking the variant's fleet-point cost
    (`SpecStore.init_vanilla` -> `getFPCost`). Five files still name the variant:
    - `data/world/factions/default_ship_roles.json` and `data/config/title_screen_variants.csv`, always loaded;
    - `data/config/modFiles/magicBounty_data.json`, with MagicLib;
    - `data/config/exerelinFactionConfig/sindrian_diktat.json`, with Nexerelin;
    - the testbed `MissionDefinition.java`, when that mission starts.

    So the static subtraction proof does not read references from ship roles, title-screen variants or integration
    configs. That is the next G2 slice; this run is its regression check, and it should reach the menu once those
    references are dependents too.
  - **Also found:** the rig's `fast_rendering/fr.rig.vmparams` names the primary rig's
    `_rig-0985a/fast_rendering/fr.jar` as its Java agent and classpath entry. So `_rig-genes` and R8's `_rig-r8` loaded
    Fast Rendering from the primary rig. The earlier relocatability check looked only for backslash paths and missed it,
    and R8's "primary untouched" reading did not cover that folder. A rig builder must rewrite it (candidate).
  **Slice 9 Done 2026-11-20: the subtraction proof lists every file that still names the gene, graded, with a load condition.**
  - **Measured first:** for `variant:sa_lobster_royal`, vendor-plan already listed all five files LOBSTER-SUB-20261120 hit as
    the gene's suspects ("mentions a closure id but nothing in the closure references this file"). The proof never used
    them, so the gap was in `prove`, not in finding the files.
  - **`genome/dependents.py`** turns those suspects, and the dependents the scanner located, into dependents with a `grade`
    (`reference` when the file's loader is evidenced, else `mention`) and a `loaded` condition from evidence only:
    - `always`: the core has the same path (`default_ship_roles.json`, `title_screen_variants.csv`), or the file is a spec in
      a folder the game scans. These are vendor-plan's spec folders: `.wpn` and `.proj` under `data/weapons`, `.ship` and
      `.skin` under `data/hulls`, `.variant` under `data/variants`, `.system` under `data/shipsystems`. So Tania's
      `data/variants/with_script_trigger_hullmods/` counts, and a mod's own `data/config/x.json` does not;
    - `on mission start`: `data/missions/<name>/MissionDefinition.java`;
    - `with <mod id>`: a provider jar (under `--provider-root`) names the path exactly, as a concatenation template, or as
      a specific folder. MagicLib's `MagicBountyLoader` has `data/config/modFiles/magicBounty_data.json`; Nexerelin's
      `NexFactionConfig` has `data/config/exerelinFactionConfig/\x01.json` (measured on MagicLib 1.6.1 and Nexerelin
      0.12.2d). A bare folder literal (AshLib's `data/`, MagicLib's `data/config/`) names nothing; a folder needs three
      segments and names only its direct files. A template needs a fixed folder and a fixed part of the name: a bare
      `"data/config/" + name` would name every config file;
    - `unknown` otherwise.

    A file is read again and a provided id counts only as a whole token: vendor-plan's mentions are substrings, so
    `sa_lobster` was found inside `sa_lobster_royal`. A `(not located)` dependent goes only when a `reference` was found for
    the same id; a mere mention does not explain it.
    `loaded` is what a boot half needs: a dependent explains a Fatal only when its condition held in that run.
  - **One finding's lines are judged together.** When a line names what the gene provides, two kinds of sibling line in the
    same finding become `context`: its location line (ending with the finding's file) and its plain-prose qualifiers ("no mod
    under the provider roots defines it"). The testbed mission's finding had failed the royal proof on exactly those.
    Anything id-like stays unexplained.
  - **The royal variant now lists exactly the five files**, each with its condition: `default_ship_roles.json` and
    `title_screen_variants.csv` always, `magicBounty_data.json` with MagicLib, `exerelinFactionConfig/sindrian_diktat.json`
    with nexerelin, and the testbed mission on mission start. Its subtraction still fails on one unexplained line,
    `Sindrian Diktat`, the designTypeColors key left unused once its only hull is gone. Whether a manufacturer's colour key
    is a gene member is left as a separate decision.
  - **P1, P2 and P3 re-proved:** same identities, both halves PASS.
    - P1's dependent `sa_lobster.ship` is `reference always`.
    - P2 lists its two variants as `reference always` (a scanned spec folder), plus two build sources under `src/` as
      `mention unknown`.
    - P3 has no dependents.
  - Also: 93.65's review nits. A folder name holding `]` is read whole, and the same load error logged twice is one entry.
  - **Candidate, not built:** the shared scanner could report a `default_ship_roles.json` naming a missing variant (Fatal at
    load, RC8_BEHAVIOUR RC8-46, recorded with slice 10). Changing it would shift findings across the whole corpus, so it
    waits for its own item.
  - Tests: `tests/test_gene_dependents.py`:
    - literals, templates and specific folders match, and bare folders do not;
    - conditions from the core, nesting, missions and a compiled provider jar's literal;
    - whole-token mentions and dropping `(not located)`;
    - a finding's sibling lines are context.

    `tests/test_probe_group.py` covers the two nits.

    An independent review (one agent, the diff only) found five defects, all fixed with tests:
    - a core folder holding `settings.json` made a mod's own `data/config/x.json` `always`; now only spec folders or the
      exact path count;
    - the folder search was recursive;
    - a template leaving the whole file name variable matched every file of its folder;
    - a broad finding naming one provided id absolved its id-like sibling lines, a false PASS;
    - a mere mention hid a `(not located)` reference.

    Mutation-checked: 12 mutants, all killed.
  **Slice 10 Done 2026-11-20: faction genes, described.** P3's star system needs its faction, so faction is
  the next closable kind (`genome/faction.py`; boundary from the advisor the same day, inside schema 4).
  - **What a faction gene is:** a `.faction` file the mod ships for an id the core lacks. A mod's file for a core id
    (`hegemony`) merges into the core faction, so it is refused by name; so is an id the mod has no file for.
  - **Members:**
    - the `.faction` file whole, so a faction that knows one more ship is a new allele. Element-level membership would
      need the array member kind schema 4 refuses, a recorded choice;
    - its `factions.csv` row. RC7's SpecStore reads that table with the key column `faction`, the file's path (javap
      2026-11-20), so `gene.keyed_rows` keys it that way; other tables stay keyed by `id`;
    - the mod files its `logo`, `crest` and `portraits` name.
  - **Needs:** every id its content lists and sell maps name. One the mod defines is `needs.genes` (the faction carries
    none of them), one the core defines is `needs.vanilla`, one neither defines is `missing`. A named file the core has
    is a `file:` vanilla need. Tags (`tritachyon`, a blueprint tag) are suspects, not expanded.
  - **Registrations:** code that passes the id as a constant to `getFaction` or `addParticipatingFaction` is an element
    with its hooks. A `setRelationship` call in such a method is a suspect, because which faction's relations it sets is
    not tracked.
  - **Saved state:** a saved `Faction` keeps its lists (RC8-43).
  - **`gene prove` refuses a faction for now.** Its proofs need a `factions.csv` row cut keyed by the `faction` column and
    a carrier holding every listed gene.
  - **Eridani measured** (P3's faction proof folder of 2026-11-20, identity 54e5e03e):
    - 4 members: the file, its row, two logo files;
    - `needs.genes` 54 (20 weapons, 17 hulls, 12 hull mods, 5 wings);
    - `needs.vanilla` 66 (32 weapons, 25 portrait files, 5 hull mods, 4 hulls);
    - nothing missing;
    - one registration, the mod plugin's `generate` from `onNewGame`, which also calls `setRelationship`;
    - tags (one of the mod's own, `standard` and `tritachyon`) as suspects.

    So P3's carrier boot needs most of Eridani's content genes. A faction trimmed to fewer ships would be a derived gene,
    later.
  - **Also:** RC8_BEHAVIOUR RC8-46 records LOBSTER-SUB-20261120's cause from javap: `default_ship_roles.json` is read into
    a spec that asks each variant's fleet-point cost at load. P1, P2 and P3 keep their identities.
  - Tests: `tests/test_gene_faction.py`:
    - members and needs;
    - a faction without its row;
    - core and unknown ids refused;
    - `factions.csv` keyed by `faction`;
    - a compiled `getFaction` registration beside another faction's call, which must not register;
    - a registering method with and without `setRelationship`;
    - prove refusing.

    An independent review (one agent, the diff only) found three defects and two weak points, all fixed with tests:
    - `tests/test_gene.py` still expected `faction:x` to be unclosable;
    - a list field holding a bare string was read letter by letter (`"hulls": "wolf"` listed `hull:w`, `hull:o`, ...);
    - a `logo` such as `../other_mod/x.png` was read from outside the mod and became a member. Named files now go through
      `campaign._inside_file`, which also refuses absolute and backslash paths;
    - without `--vanilla-core` a core faction's merge fragment passed for a gene, so describe now refuses;
    - a `setRelationship` suspect's path was a method name, which a later dependent check would read as a file. It is now
      the class's `jar!entry`.

    Its other points are left open: a `factions.csv` cell written with backslashes or `./` is reported as a missing row,
    and whether the game reads such a cell is unchecked. A faction file in a subfolder is not found, and of two files with
    one id the first by path is taken.

    Mutation-checked: 13 mutants, all killed (the any-constant mutant needed the second faction's call; the note mutant
    needed a registering method that sets no relations).
  **Slice 10 follow-up Done 2026-11-20 (advisor): every key of a `.faction` file is read or flagged.**
  - **Why:** the slice-10 javap of SpecStore also showed, per faction, `shipRoles` built into the same spec as
    `default_ship_roles.json`, which looks each entry up at load (RC8-46, extended). The faction never read that key.
  - **Every key of the 22 core faction files and Eridani's was listed.** Now read as needs:
    - `shipRoles`: an id ending in `_wing` is a wing (`V$Oo.isFighterWing`), any other a variant. `includeDefault`,
      `fallback` and `fallback2` are not entries, and a `doctrine` role is skipped, all per javap of `V`;
    - `variantOverrides`, `hullFrequency.hulls` and `shipSellFrequency`;
    - `illegalCommodities`, as `commodity:` vanilla needs. A commodity only the mod defines is a suspect.
  - **Suspects:** any other key that is not plain display data is a suspect at its JSON pointer, with the strings it may
    name. So is a read key in a shape describe does not read (`"shipRoles": [...]`, a `hullFrequency` key besides `hulls`
    and `tags`). A key naming no string is none.
  - **`custom` is not plain:** the core's pirates and Luddic Path name station hulls in it.
  - **Eridani:** identity unchanged, gene needs still 54, vanilla needs 66 -> 69 (three commodities). The new suspects
    are `music` (its own music tracks, which the faction does not carry), `voices`, `names`,
    `shipNameSources`, `internalComms` and `factionDoctrine` (six commander skills).
  - **P3's whole closure, measured** (every `needs.genes` described in turn from the star system):
    - 56 genes: the system, the faction, 17 hulls, 12 hull mods, 20 weapons and 5 wings;
    - no refused kind and nothing missing; 107 suspects;
    - 154 distinct vanilla needs; mods BoxUtil, MagicLib and LazyLib;
    - 183 of Eridani's 471 shipped files and 26 of its jar's 36 classes.

    So P3 separates without taking the whole mod, and a gene-set carrier (the closure in one carrier, with its static
    isolation proof) is next.
  - **Also:** P1 was re-proved on Test1 with 93.65's carrier (identity bb64ad41, both static halves PASS) and staged in
    `_genes-boot-queue\P1-carrier`. The old carrier is kept as `P1-carrier-pre9365`. The group plan must be re-made from
    the queue before that boot runs.
  - Tests: `tests/test_gene_faction.py`:
    - exact needs from roles (a variant, a wing, the non-entries), the weight maps and commodities;
    - unread keys with their mentions (`custom`'s station, `voices`, a boolean-only key giving none);
    - misshapen read keys, and pointer escaping.

    An independent review found two defects, both fixed: role wings typed as variants, and misshapen read keys dropped
    silently. It also raised `custom` holding ids and suspects naming nothing, both changed. Mutation-checked: 19 mutants,
    all killed.
  **Slice 11 Done 2026-11-20: a gene set's carrier and its static isolation proof (`gene prove-set`, `genome/gene_set.py`).**
  P3's system needs the faction and the faction needs 54 genes, so P3's boot needs one carrier for the whole closure (advisor
  2026-11-20; static half only, faction `prove` stays refused).
  - **Walk:** from the anchor, every `needs.genes` gene is described once, breadth first. A need `describe` refuses is
    kept and FAILs the set. There is one progress line per gene and a checkpoint beside `--out`; `gene prove-set` is in
    `progress.LONG_RUNNING_COMMANDS`.
  - **Carrier:** built by `proof.build_carrier` from the merged members:
    - a path several genes hold is written once, and one path with two contents is refused, never last-wins;
    - its id comes from the sorted identities of the carried genes;
    - it makes only a star system's registration (one star system per set). Every other recorded registration is listed
      as not made;
    - `cut_csv_row` takes the table's key column (`gene.TABLE_KEYS`), so the faction's `factions.csv` row is carried. The
      subtraction copy still cuts by `id`, since faction `prove` is refused.
  - **Isolation:** unresolved references may name only the set's `provides` and its vanilla needs; the single gene's
    `needs.genes` allowance is dropped.
  - **Evidence:** one file, `set-isolation-proof.json`, under the anchor's header. The header allows added fields, so
    `carried` lists anchors and identities, and every carried member file is an input; the contract is unchanged. Each
    carried manifest is kept under `closure/`. Suspects are bucketed by file. `not_carried` lists the ids they mention
    that the set does not provide and no carried gene lists as a vanilla need. Mentions are untyped, so a core id no gene
    lists still appears.
  - **P3** (`In operation/Eridani-Combine/genes/p3-set-20261120/`, about 13 minutes): **PASS**.
    - 56 genes carried, none refused, no unresolved reference;
    - carrier `gene_carrier_b9e6470362d7`: 321 members, 184 input files, Eridani's jar (26 classes) plus the generated
      plugin; it depends on BoxUtil, MagicLib and LazyLib;
    - not made: the faction's `getFaction` and `addParticipatingFaction` in the mod plugin's `generate`;
    - `not_carried`: 32 ids, all named by the faction file (its music tracks, voices, name sets, commander skills,
      tags).
  - **The 13 hull mods are one unit.** Each Eridani hull mod gene holds the same 43 members: every hull mod's row, sprite
    and class, because they all extend the faction's hull-mod base class, which imports a constants class naming all 13 ids.
    Every hull holds those 43 too. So the 56 genes are fewer separable pieces: taking one Eridani hull or hull mod takes
    all 13 hull mods. Telling "names an id as a constant" from "needs that content" is a later closure refinement.
    **Correction 2026-11-20 (slice 13):** the constants class holds three strings (the faction id and two design types), not the hull
    mod ids. The hull mods were joined by `hasHullMod` checks for one hull mod. Vendor-plan's same-package rule read
    that string as a use of that hull mod's class, whose lookup table names the rest. See slice 13.
  - **Regression:** P1's and P2's carriers are unchanged, file for file (P2's jar entries are identical; only `writestr`'s
    zip dates differ, as before).
  - Tests: `tests/test_gene_set.py`:
    - merging and conflicts, the set identity, registrations not made, suspect buckets, the faction row cut;
    - the walk, with a cycle, a refusal, progress lines and a resumed checkpoint;
    - a fixture faction carried with its weapon and hull mod, whose proof passes `evidence check`;
    - a refused need FAILing the set;
    - two star systems, a member conflict, a used folder, no core and a refused anchor, each refused.

    An independent review found no defect in the carrier or the header. Five points were fixed with tests:
    - **The anchor-first test could not fail:** the anchor already sorted first. `carried_order` is now tested with an
      anchor that sorts last.
    - **Several genes writing one table, one settings file and one jar was untested.** It now is: rows in order,
      entries merged, a shared class written once.
    - **A checkpoint resumed after the mod changed would replay old manifests.** Its header now carries a fingerprint
      (paths, sizes, times) of `working/` and of the core. It covers `working/` only, because P3's checkpoint sits in the
      workspace beside it.
    - **A file one gene holds whole and another in part** (a row, a JSON entry, a class) is now a conflict. P3's 56
      genes merge with none.
    - **The `not_carried` wording now says what is checked.**

    Mutation-checked: 17 mutants, all killed (the anchor refusal and the workspace fingerprint each needed a new test).
  **Slice 12 Done 2026-11-20: the set proof checks that the carrier defines what the set provides and needs.**
  - **Why (advisor knock-out, 2026-11-20):** P3's set carrier was rebuilt with one carried gene removed, and the
    scan-based isolation still passed each time:
    - a weapon;
    - a hull;
    - the faction itself.

    The scanner checks neither the ids a faction lists nor whether a faction exists, so P3's first PASS was not evidence of
    separation.
  - **Resolution:** after the build, `gene_set.unresolved_in_carrier` takes every anchor a carried gene provides or names
    in `needs.genes`, and asks whether the built carrier defines it:
    - a table row or spec (`vendor_plan._Index`);
    - a `.faction` file that the carrier's `factions.csv` lists;
    - a star system's generator among the carrier's loaded classes;
    - a combat plugin's key and class;
    - a campaign table row or JSON key.

    A kind it does not know is reported, not passed. Any unresolved anchor FAILs the set; the proof lists each one with
    the genes naming it.
  - **P3, re-checked on the recorded carrier and the three knock-out carriers:**
    - the full set: nothing unresolved;
    - without the weapon: FAIL, the weapon named by the faction;
    - without the hull: FAIL, the hull named by the faction;
    - without the faction: FAIL, named by the hulls and the system.
  - **Also on record:**
    - **Test1 agrees:** its own `prove-set` run gave the same gene (3ebc89de) and carrier (`gene_carrier_b9e6470362d7`,
      56 genes, 321 members), and its evidence check passed.
    - **What binds Eridani:** 56 anchors are 45 distinct genes, because the 12 hull mod genes share one identity. One
      strongly connected group holds 30: the faction, 17 hulls and 12 hull mods. Weapons and wings need no gene.
    - **Hulls and hull mods to the faction:** an artifact of following source imports. The loaded hull-mod base class
      never references the constants class. A config class keeps only an unused constant-pool entry for it, because the strings are
      inlined. The constants class holds three strings, not the hull mod ids.
    - **Hull mods to each other:** their classes use other hull mod ids as stat-modifier source keys, map keys and
      `contains` checks. That names an id without needing it.

    Fixing the first is a closure fix (follow loaded classes). The second is a closure-boundary decision put to the owner
    the same day.
    **Correction 2026-11-20 (slice 13):** following the loaded classes does not fix the first. A scratch run with jar
    classes read as bytecode only still needed the faction, because a config class keeps an unused constant-pool entry for
    the constants class. Both links are "a constant names an id", which the owner's ruling and slice 13 settle.
  - Tests: `tests/test_gene_set.py`:
    - every kind resolved or not, with its reason;
    - a weapon or a hull mod knocked out of the fixture set FAILs, naming it and the faction.

    An independent review found no crash and no false result on the normal path. It found one test gap, now closed:
    most kinds had no resolving case. Every kind except star-system now has one; star-system's needs a compiled class.

    Left open from the review:
    - a `factions.csv` cell is compared exactly; a backslash or `./` form reads as unlisted, and what the game accepts
      is unchecked (also open since slice 10);
    - `_Index.defines` counts a `.wpn` or `.ship` with no table row as defined;
    - a combat plugin's class counts in any carried jar, not only listed ones. `build_carrier` lists every jar it
      writes, so this cannot happen in a carrier today.

    Mutation-checked: 15 mutants, all killed.
  **Slice 13 Done 2026-11-20: a literal that only names an id is a suspect, not a need (owner ruling).**
  - **Owner 2026-11-20** (asked with the numbers, chose "Mention = suspect"): a literal that only names another id, as a
    key, a label or an "is it installed?" check, is recorded as a suspect. Only code that adds or uses the content is a
    need.
  - **The trace** (every closure edge of one hull mod and one hull, by mechanism) showed three causes:
    - every hull mod tests `hasHullMod` for one hull mod and `getHullMods().contains(...)`;
    - vendor-plan's same-package rule read that string as a use of that hull mod's class;
    - that class's lookup table names the other hull mods.

    The hull-mod base class's source imports the constants class. That class holds the faction id as a constant, which no instruction
    loads.
  - **`genome/literal_sinks.py`:** in a jar class, each string `ldc` is followed on the operand stack to the instruction
    that pops it (`owner.method#argument`). Anything it cannot follow is `unknown`: a jump target, a store, a `dup` of
    the value, or an unmodelled opcode. A literal is a need unless every occurrence ends in a mention sink, so one use
    among mentions keeps it. Unknown sinks stay needs, and so do `Map.put` and `Set.add`. A `static final` string its
    class never loads is a mention. Loose `.java` scripts are unchanged.
  - **The mention sinks** are only those the trace of Eridani's and Tania's jars showed (javap of RC7, 2026-11-20):
    - `Collection.contains`, `LinkedHashSet.contains`, `String.contains`;
    - `ShipVariantAPI.hasHullMod` (`HullVariantSpec`: `getHullMods().contains`) and `removeMod` (set remove);
    - `MutableStat.modifyMult`/`modifyPercent`/`modifyFlat`/`unmodify` and `StatBonus.modifyPercent` (HashMaps keyed
      by the source id);
    - `CombatEngineAPI.maintainStatusForPlayerShip` (a UI status entry keyed by it);
    - `WeaponSpecAPI.hasTag` (`Set.contains`).

    `DynamicStatsAPI.getMod` stays a need: its implementation was not found.
  - **Code changes:**
    - `closure.code_literals` uses the classifier, for both `ids_named_by_code` and `campaign_ids`;
    - `describe` records each mention as a suspect ("a mention, not a need");
    - vendor-plan's same-package rule now searches code with its strings blanked.
  - **Results:**
    - P1 unchanged (bb64ad41). P3's identity is unchanged too (3ebc89de), and P3 still needs the faction, through its
      generator's real use.
    - **P2 changed as the ruling says.** Its plugin only checks `getHullMods().contains("tania_*_spawner")`, so four
      spawner hull mod rows and two classes became suspects. Re-proved: identity 89e207d1, both static halves PASS
      (`genes/p2-tania_CombatHandlerSpawner-20261120-s13/`).
      **Correction 2026-11-20 (slice 15):** three of the four rows are spawners, each left by its `Collection.contains`
      check. The fourth, `tania_addsmods_norefit_luddic`, left because of the spawners, with no sink of its own: it was
      requested only because `tania_Placebo_For_IDs`, the spawner rows' script class, names it. No `removeMod` was
      involved.
    - Hulls keep their built-in hull mods (one hull: `hiressensors`, `surveying_equipment` and one of the mod's own hull mods).
    - **P3's set** (`genes/p3-set-20261120-s13/`): PASS. 56 genes, carrier `gene_carrier_da1d29484d73`, nothing
      unresolved. The three knock-outs still FAIL on the new closure. The faction knock-out is now named by the system
      alone.
    - **The binding is gone:** 56 distinct identities (was 45), and the largest strongly connected group is 1 (was 30).
      Only the system needs the faction. 32 genes need nothing and provide only themselves: 12 hull mods and 20 weapons.
  - **Left for the owner:** one hull mod still provides 11 hull mods through its own `Map.put` lookup
    table. Hulls that build it in take that table too. Whether a map key that is only looked up is a mention needs
    data-flow evidence, so it is left as a need.
  - Tests: `tests/test_literal_sinks.py`:
    - a compiled probe's sinks: a check, a stat key, a use, both, a stored value, a map key, a branch, a `dup`, an
      unloaded constant;
    - a hull mod that only checks another does not bring it, and records the suspect;
    - vendor-plan ignores a string equal to a same-package class but keeps a real use.

    An independent review found no defect in the stack arithmetic, so no path drops a real need. Five points were fixed
    with tests:
    - **A truncated method crashed `describe`:** `struct.error` was not caught. Such a class now keeps every literal a
      need.
    - **A mentioned campaign id was lost:** an industry id, for example, left the campaign closure without becoming a
      suspect. `mention_suspects` now also checks the campaign tables.
    - **Suspects listed ids the gene needs elsewhere, or its own ids:** both are now left out.
    - **A char literal `'"'` hid the rest of its line** from the same-package rule. The pattern now matches char literals
      first.
    - **Ten of the twelve mention sinks were untested:** a probe now calls each one and must reach exactly its table
      entry.

    Mutation-checked: 14 mutants, all killed (the `dup` case needed its own probe method).
  **Slice 14 Done 2026-11-20: keys of a map that is only looked up are mentions (owner ruling).**
  - **Owner 2026-11-20** (asked with the numbers, chose "Lookup-only keys = suspect"): one hull mod keeps a public
    points table of 10 other hull mod ids. Its code only looks entries up (javap: `containsKey`, `get`), yet the
    table made that hull mod, and every hull that builds it in, carry all 10.
  - **The rule** (`literal_sinks`):
    - a literal put as a map key is tagged with the map field when that field's load comes right before it
      (`Map.put#0@owner.field`);
    - `lookup_only_maps` reads every load of each map-typed field in the mod's loaded classes. A field qualifies only
      when every load ends in `get`, `containsKey` or `put`;
    - iterating, storing or passing the map keeps its keys as needs, and so does a class it cannot read. A map in a local
      or behind a cast is never tagged.

    `closure.lookup_only` caches the answer per root by the loaded jars' paths, sizes and times. `instructions()` now
    also returns the pool index of field instructions.
  - **Results:**
    - P1, P2 (89e207d1) and P3 (3ebc89de) keep their slice-13 identities;
    - Eridani's lookup-only maps are two (a points table and a recorder);
    - that hull mod is 7 members, providing only itself;
    - the hull is 11 members, providing itself and the hull mod it builds in.
    - **P3's set** (`genes/p3-set-20261120-s14/`): PASS. 56 genes, carrier `gene_carrier_7e9378bdc19e`, nothing
      unresolved.
    - **Binding:** 56 distinct genes, largest strongly connected group 1, 32 standalone. The largest hull gene now
      provides 7 anchors (was 17): the hull, its own built-in hull mods, systems and modules.
  - Tests: `tests/test_literal_sinks.py`:
    - a table only looked up, beside one another class iterates into `addMod`;
    - a local map and an `Object` field read through a cast;
    - one class alone against the whole mod, and an unreadable class;
    - `describe` leaving the looked-up key behind as a suspect while the iterated one is a need.

    An independent review found no crash, but three ways a real need could be dropped. All are fixed with tests, each
    falling back to "a need":
    - **A jar or class the reader skipped** (it failed to open, was oversized, or had a bad CRC) went unseen. Any such
      jar or class now makes the answer empty.
    - **Loose `.java` scripts were never read.** A field whose name a loose script contains as a word is never
      lookup-only; a jar class's shipped source does not count.
    - **javac names the qualifying type** (`Sub.MAP` for `Base.MAP`). So a field name loaded under two owners is never
      lookup-only.

    By the ruling's scope, another mod or reflection reading a public table is not seen. Mutation-checked: 13 mutants,
    all killed (a local map and a cast field each needed their own case).
  **Slice 15 Done 2026-11-20: an id a gene checks for is a condition, and a single gene's carrier is checked too.**
  - **Why (advisor):** a gene that loads alone may not act alone.
    - One hull mod's `isApplicableToShip` is `getHullMods().contains(<another hull mod's id>)` (javap). It installs only on
      a ship that has that hull mod, which means an Eridani hull that builds it in.
    - P2's plugin acts only on ships carrying the spawner hull mods.

    Both ids are mentions under the ruling (suspects, not members), but they gate the effect.
  - **Conditions:** a mention some occurrence of which is a check (`literal_sinks.CHECK_SINKS`: `Collection.contains`,
    `LinkedHashSet.contains`, `hasHullMod`, `hasTag`) is also recorded in the manifest's `conditions`, as
    `{kind: checks-for, subject: <kind>:<id>, locus, via}`. FEATURE_GENOME_ROADMAP defines `conditions` as regulators,
    "what switches a gene on or off". Its elements already allow these fields, so the schema and the contract are
    unchanged. Identity hashes members only, so no identity changes.
  - **Single-gene `prove`:** the isolation half now also runs slice 12's resolution check on the carrier: the gene's
    `provides`, not its `needs.genes`, which a single gene's carrier does not hold by design. An unresolved anchor
    FAILs it. P1, P2 and P3 still PASS with nothing unresolved.
  - **Results:**
    - all 12 Eridani hull mods record `checks-for` one hull mod;
    - P2 records `checks-for` its three spawner hull mods;
    - P1 and P3 have none.

    So "32 genes stand alone" (slice 13) holds for loading. A hull mod spliced alone is installable only where
    that hull mod is present, and P2's boot needs a host ship carrying a spawner hull mod.
  - **WP5 sweep:** `gene evidence check --root` passes on every current P1–P3 proof:
    - P1: `genes/p1-sa_lobster_tanks-20261120-s14/`, re-proved here, because the 2026-11-19 record carries withdrawn
      gene schema 3;
    - P2: `-20261120-s13`;
    - P3: `proofs-v3` and set `-s14`.

    Each superseded folder now holds a `SUPERSEDED.txt` naming its successor. Nothing was deleted.
  - **Test1:** both its `prove-set` runs (slice 13 and 14 code) matched White_Legion's carriers
    (`gene_carrier_da1d29484d73`, `gene_carrier_7e9378bdc19e`).
  - Tests:
    - `tests/test_literal_sinks.py`: a checked id (through `hasHullMod` or a `contains`) is a condition, a key-only id is
      not, and every check sink is a mention sink;
    - `tests/test_gene_proof.py`: a carrier missing the gene's row FAILs, and a needed gene is not asked of the carrier.

    An independent review found one defect and two smaller points, all fixed with tests:
    - **A graphics condition named its key alone**, while the rest of the code writes `graphics:<category>/<key>`.
      Its category may also be a literal the code uses for real, so that counts now too.
    - **An id defined as two kinds** gives one condition per kind, each with a note that which one is meant is not
      known, as campaign_ids already does.
    - **`via` is sorted by the short sink names.**

    The same subject checked from two classes stays one condition per class (its `locus`).

    Mutation-checked: 8 mutants, all killed (a `contains` check needed its own case).

  **Project Go P9 item 1 Done 2026-11-22: a gene's strings export as one unit** (Project-Go PRs #15 contract pin, #16
  Java number suffixes, #17 `ssmt-cli gene-strings`).
  - **P3's set:** 739 distinct units (288 data strings, 451 raw jar constants; Eridani has no reviewed bytecode catalog),
    verdict PASS. `gene evidence check --root` accepts the export, with 184 inputs re-hashed. The export stays in the
    proof folder, since Eridani is LOCAL_ONLY.
  - **Candidate: the faction gene lacks its description.** The export's only uncovered unit is the FACTION row of
    `descriptions.csv` for the faction: no member names it. Closed by slice 16.
  - **Candidate: commented rows as members.** The weapon genes `atropos`, `heavyblaster` and `plasma` each carry a
    `weapon_data.csv` row whose line starts with `#` (in the `name` column). Project Go skips such a row as a comment;
    `vendor_plan._rows` treats a row as a comment only when its `id` starts with `#`. Closed by slice 16: javap shows
    the game drops the row (RC8-47), so the three were phantom genes.
  - **Mutation check fix:** `.claude/skills/bridgeforge-pr/scripts/mutate_check.py` changed in four ways:
    - It runs the selector unmutated first, and stops unless that run passes with a test that is not skipped.
    - A mutant that stops the test module loading is reported INVALID.
    - Each run compiles from source under an empty bytecode cache.
    - Each verdict has its own exit code.

    The trigger: Project Go's first drivers ran `cmd /c gradlew.bat`, which never started
    (`NoDefaultCurrentDirectoryInExePath`), so every mutant printed as killed. Re-run properly, one of #15's mutants
    survived; #17 adds the test.

    An independent review found a deeper flaw in the old script: Python trusts a `.pyc` whose whole-second mtime and size
    match. A same-length mutant written or restored within the second of a compile therefore ran the wrong code
    (reproduced on a scratch package: a real mutant read PASSES). The review also found that an all-skipped selector
    passed the baseline.

    Checked by hand:
    - a mistyped selector and an all-skipped selector stop at the baseline;
    - a real mutant FAILS, three runs in a row, same-length included;
    - a syntax-breaking mutant is INVALID;
    - a harmless edit PASSES.
    Past BridgeForge claims used the old script and were not re-run. Its gaps were narrower than Project Go's:
    - a mistyped selector or an import-breaking mutant counted as caught;
    - a same-length mutant applied within a second of a compile could run unmutated.
  - **Mutation re-run, Done 2026-11-22 (owner: "Yes").** All 54 claims of 2026-11-17 to 2026-11-22 made with the old
    script were re-run with the fixed one: every "mutation-checked" line of those days, except the two made with the fixed
    script (this item's own fix note, and slice 16).
    - **Method:**
      - three dedicated worktrees at main `2d8115e`, mutants run one at a time through the new
        `scripts/mutate_batch.py`;
      - the checkout was checked clean after every mutant;
      - the wiring was proved first with one real and one harmless mutant.
    - **Where the mutants came from:**
      - from the old session transcripts where they survived and still matched the code;
      - otherwise rebuilt from each claim's named guards and tests, and labelled so.
    - **The specs**, with each verdict, are in `.claude/skills/bridgeforge-pr/mutations/2026-11-22-rerun/`, ready to
      replay.
    - **Result:** 309 mutants: 303 caught, 6 missed, none invalid, none timed out, and no claim superseded.
    - **Five misses were real test gaps.** Each now has a test, and each mutant was re-run and caught:
      - 93.46, the found-jar control-character guard in `_mod_jars`: never exercised, because Windows cannot create such
        a name. Now tested with a mocked walk;
      - 96.5 C4, the registry guard's HKEY_CURRENT_USER requirement: now checked without opening a key;
      - 96.5 A2, `tests/support`'s drop of `BRIDGEFORGE_DATA_ROOT`: now checked in a subprocess that has the variable;
      - GR-2, an archive seen before its raw copy: the old test always met the raw copy first;
      - slice 2, `cut_csv_row` on a row whose own cell spans lines: only neighbouring rows did before.
    - **The sixth miss** is slice 4's nested-key guard, already recorded above as equivalent; the re-run confirms it.
    - **Counts that differ from the claims:**
      - slice 8 ran 11 of 13: one mutant targets code since redesigned, and one cannot be found in the transcripts;
      - slice 9's final 12 exclude two mutants of a folder search that a review fix in that slice removed;
      - GR-2 and slice 5 each ran one guard both ways.
    - **The script, two changes:**
      - `mutate_check.py` now reads `@FILE` snippets byte for byte. Before, a multi-line snippet never matched a CRLF
        module: SPW's working tree, 2026-11-22;
      - `mutate_batch.py` runs and records a spec, and the skill says to keep the spec with the claim.
    - **Tests:**
      - `tests/test_untrusted_input.py` `test_a_found_jar_with_a_control_character_is_left_off_the_classpath`;
      - `tests/test_registry_guard.py` `test_the_test_root_under_another_hive_is_refused`;
      - `tests/test_paths.py` `test_importing_the_test_support_drops_the_variable`;
      - `tests/test_gene_census.py` `test_an_archive_seen_before_its_raw_copy_is_still_kept`;
      - `tests/test_gene_proof.py`, the spanning cut row.

  **Slice 16 Done 2026-11-22: a row the game drops is not a member, and a faction gene carries its description.**
  - **Evidence (RC8_BEHAVIOUR RC8-47):** the game drops a CSV row whose raw line starts with `#`, whatever its id.
    - RC7's parser `com.fs.starfarer.loading.void.o00000(String)` sets a comment flag when a row's first character is
      `#` (`bipush 35`), and the flag skips `JSONArray.put`.
    - The weapon, hull and wing spreadsheet loaders all reach it through `LoadingUtils.Object(String,String)`.
    - RC8's `com.fs.starfarer.loading.G` is the same code.
    - It matches the Navarchy live run (G4-LIVE-0985a-20261117).
    - The test is on the raw character: vanilla's `"#Light Mortar ...",lightmortar_fighter` is kept.
    - Vanilla RC7 defines `pdintegration` only on a `#` line, so RC7 has no such hull mod. BridgeForge believed vanilla
      provided it.
  - **`bridgeforge/game_csv.py`:**
    - `records(text)` gives each record's lines and comment flag, counting lines as `csv` does.
    - `game_rows(path)` gives the rows the game keeps, cell for cell as `csv.DictReader` gives them (newline='').
      Row hashes and identities therefore do not move.
    - `vendor_plan._rows` (which feeds the closure, census, campaign and faction code), `gene.keyed_rows` and
      `proof.cut_csv_row` use them.
    - `cut_csv_row` now counts lines as `csv` does, not by `str.splitlines`, which also breaks at a form feed inside a
      quoted cell.
  - **Faction description:**
    - The intel screen reads a faction's FACTION row (`SelectedFactionInfo` calls `SpecStore.super(faction.getId(),
      Description.Type.FACTION)`, javap RC7), so `describe_faction` adds the row as a member.
    - When the id's first row in `descriptions.csv` has another type, a csv-row path cannot name the FACTION row, so it
      is a suspect instead.
    - A code-set `descIdOverride` is not followed.
  - **Results:**
    - **P1, P2 and P3's own manifests:** byte-identical before and after.
    - **The faction gene:** identity 54e5e03e -> 6e29aca1. It gains its description row, and `atropos`, `heavyblaster`
      and `plasma` move from `needs.genes` to `needs.vanilla`.
    - **Commented duplicates:** of 177 csv-row members in the current P1-P3 proofs, only those three phantoms had a
      commented record. No earlier subtraction proof cut a wrong row.
    - **P3 set:** re-proved as `genes/p3-set-20261122-s16`, PASS with 53 genes, carrier `gene_carrier_92b783705cff` (319
      members). It has 53 distinct identities, largest strongly connected group 1, and 29 standalone (12 hull mods, 17
      weapons); that corrects slice 13's 56 and 32. `gene evidence check --root` passes.
    - **Superseded folders:** `p3-set-20261120-s14` and P3's faction proof folder of 2026-11-20 now hold `SUPERSEDED.txt`.
    - **Project Go's export of s16:** 740 units (289 data, 451 raw jar), 0 uncovered, 11 `no_units` (6 jar classes,
      4 settings entries, the `factions.csv` row). It confirms both fixes independently.
  - **Tests:**
    - `tests/test_game_csv.py`:
      - a `#` line with a clean id is dropped;
      - a quoted or indented `#` is kept;
      - a `#` row after a blank line is dropped, while a `#` line inside a quoted cell is not a row;
      - the cells equal the lenient reader's, with CRLF endings, extra cells and short rows;
      - a leading blank line (with and without a BOM, with CRLF);
      - record line spans.
    - `test_gene_proof`: the live row is cut, not the commented duplicate; a form feed inside a cell.
    - `test_vendor_plan`: a commented mod row falls to vanilla or to the mod's `.wpn`; a commented vanilla row
      provides nothing.
    - `test_gene_faction`: the description is a member; another type first makes a suspect; with no FACTION row, nothing;
      a `#` line before the key column in `factions.csv`.
  - **Mutation-checked** with the fixed `mutate_check.py`: 11 mutants, all killed after a passing baseline.
  - **Independent review:** one defect, fixed with a test that failed first. `csv.DictReader` takes the first record as
    the header even when it is blank, but `game_rows` paired its rows with the non-blank records, so a file starting
    with a blank line raised ValueError. The review found nothing wrong in the line counting, `cut_csv_row` or the
    faction description logic.
  - **Candidates:** other readers still test only the id or a stripped, unquoted first cell. Examples are
    `conversion_checks.live` (92.28), `probe_config._csv_ids`, `renamed_ids` and `provider_renamed_ids`. Project Go's
    `CsvExtractor` skips a parsed first cell starting `#` after `stripLeading`, so it drops vanilla's quoted
    `"#Light Mortar ..."` row and any row starting ` #`, both of which the game keeps.
  **Slice 17 Done 2026-11-22: `gene boot stage` and `gene boot evaluate`, the boot halves as a command.** P1's two boots
  were staged and read by hand; P2's and P3's go through this. `bridgeforge/genome/boot.py`:
  - **`stage PROOF HALF --queue Q --rig RIG`** copies the half's work copy to `<queue>/<proof>-<half>/working` with a
    `GENE_BOOT_STAGED.json` marker (proof, half, mod id, gene identity, tree hash), written before the copy so a copy that
    failed part-way is still marked. An older copy moves to `<queue>/_replaced-<date>/`. It refuses a half whose static proof is not PASS, a static proof about another gene, and a
    rig without a mod the gene's `needs.mods` names. A gene set's `set-isolation-proof.json` serves the carrier half.
  - **`evaluate PROOF HALF TESTID --rig RIG`** refuses, writing nothing, unless the run is bound to the proof:
    - its manifest names the half's mod;
    - the staged hash equals the proof's work copy;
    - the shared evaluator finds the log is this run's, released, with nothing drifted since launch. The manifest pins the
      enabled list and the probe config, so evaluate before the next install, as with `report`.
    - the half's static proof still reads PASS.

    Both halves need the game to have read the copy: RC7's launcher logs `ModManager - Found mod: <id> [..\mods\<folder>]`
    for each folder whose mod_info it read (P034-TANIA-20261122, P1B-SUB2-20261120, P1B-CAR3-20261122), and no
    `Error loading mod` may name it (93.65). They also need the window watcher's `<TESTID>.windows.txt`: P1B-SUB2's Fatal was
    on screen, so without the dialog log a run cannot pass.
  - **Carrier:** PASS when the game loaded it (93.65), it reached the main menu, the probe report passes it, and the log
    has no Fatal and no mod error. Each provided id is listed as OBSERVED (in the probe's list for its kind, no FAIL) or
    NOT_OBSERVED; the probe has no check of hull mods, weapons or systems.
  - **Subtraction:** BOOTED when the donor loaded and reached the main menu with no Fatal or mod error.
    BLOCKED_BY_DEPENDENT (header PASS) when every Fatal and mod error names, as a whole token, an id the gene provides
    through a recorded dependent whose load condition held: `always`, or `with <mod>` with that mod enabled. A mission's
    dependent never holds, since the probe starts its own. A dependent counts only when its target is an id the gene
    provides. This is the owner's 2026-11-20 rule. Anything else fails it. UNKNOWN: neither the main menu nor a Fatal, no
    dialog log, or another enabled mod that did not load. Errors triage attributes to no mod are counted, not judged.
  - The log, the dialog log and the manifest are copied to `<proof>/boot/<TESTID>/`, and
    `<proof>/boot-<half>-<TESTID>.json` carries the common header (kind `gene-boot`). A failure part-way removes the copies,
    so the run can be evaluated again. The static proofs are not changed.
  - `probe-group record` and `archive` refuse a workspace with the marker: a gene boot run is never recorded or archived. A
    subtraction copy carries the donor's `reports/`, so it could otherwise read as validated.
  - **Real logs (Test1, read only, judged with the module's rules before merge):**
    - P1B-SUB2-20261120 against the re-proved `p1-boot-20261120-v2`: BLOCKED_BY_DEPENDENT. Two Fatal lines (the
      RuntimeException and the dialog), both naming `sa_lobster_tanks`; no mod error.
    - The same log against the pre-slice-9 proof, whose dependent has no `loaded`: FAIL.
    - LOBSTER-SUB-20261120: FAIL against both lobster proofs (the Fatal names `sa_lobster_royal`, which no recorded
      dependent explains).
    - P1B-CAR3-20261122 cannot be judged now: RevenantLib's live test has since replaced `_rig-genes`' probe config.
  - **Independent review** (before merge): no critical finding. Fixed, each with a test:
    - the marker was written after the copy;
    - `archive` did not refuse a boot copy;
    - a failure after the copies left a run that could never be evaluated again;
    - a missing dialog log let a run pass;
    - evaluate did not re-check the static half;
    - a dependent with an empty or unprovided target explained every line;
    - a line was cut to 300 characters before it was matched (now only the evidence keeps 300).
    - **Found later (advisor, 2026-11-23):** a carrier's provided ids read OBSERVED even when the probe never ran.
      P2B-CAR-20261122 stalled at load, yet its evidence listed ten variants OBSERVED. `_observed` now also requires the
      probe's content check to have run (`test_nothing_is_observed_when_the_probe_never_ran`). The two FAIL verdicts stand;
      their evidence files are left as written.

    Its first finding, that the record refusal misses a boot copy the mod-id lookup cannot resolve, does not hold: such a
    workspace is not recorded either.
  - **Tests:** `tests/test_gene_boot.py`, 37 tests on synthetic proofs and bound runs. Mutation-checked with
    `mutate_batch.py`: the first 18 mutants all caught; after the review, 30, of which 2 survived (a `Found mod` line of
    another id, and the main-menu branch behind the load check) until two tests were added, then all 30 caught.
  **Slice 18 (P4) built 2026-11-22: `custom-start` genes, and a jar class brings its nested classes.** Bultach Coalition's
  custom start, a regulated gene: it exists only when Nexerelin loads it.
  - **Evidence (javap of Nexerelin 0.12.2d and 0.12.3's `ExerelinCore.jar`):**
    - `CustomStartDefs.CONFIG_FILE` is `data/config/exerelin/customStarts.json`. Its static init reads it with
      `SettingsAPI.getMergedJSONForMod(path, "nexerelin")`, so each mod's copy merges into Nexerelin's, and a mod without the
      file adds nothing. That makes removing the file from a subtraction copy safe.
    - Per start it reads `id`, `name`, `desc` and `className` with `getString`, and `requiredModId`, `difficulty`,
      `factionId` and `randomSector` with `opt*`.
    - The class loads only when the new-game dialog builds its custom-start menu
      (`Nex_NGCCustomStart.addCustomStartOptions` -> `CustomStartDefs.validateCustomStart` -> `Class.forName`). It runs on
      selection (`loadCustomStart` -> `CustomStart.execute`).
  - **`describe custom-start:<id>`:**
    - The whole registration file is a member. The start is an element of the `starts` array, and the gene contract pins an
      array element as an invalid json-entry (fixture `invalid-json-entry-array-element.json`). So a file holding more than
      one start, or any other key, is refused; the contract and its pin (1345f51a) are unchanged.
    - The file is read leniently: Bultach's has trailing commas.
    - The start's class seeds the closure, as a combat plugin's does.
    - `needs.mods` gains `nexerelin`, and `conditions` gains `mod-enabled`/`nexerelin`. Bultach declares no Nexerelin, so
      neither `mods_needed` nor a carrier would have had it.
    - The carrier resolution check knows a start: the carrier's file registers it and the carrier holds its class.
  - **Nested classes:** a jar class brings its nested and anonymous classes from the same jar (`_nested_classes`).
    - Where a mod ships its source, vendor-plan follows the source's imports, which never name them.
    - `bt_murtach_start$1`, the `Script` its `execute()` adds, was missing. So were 7 nested classes of P3's set closure, so P3's set
      carrier lacked them.
    - P1, P2 and P3's anchor identities are unchanged (bb64ad41, 89e207d1, 3ebc89de). P3's set carrier becomes
      `gene_carrier_93f4646e00d1` (326 members, was 319; still PASS).
  - **Bultach (local, read only):** `custom-start:murtachStart` describes with 85 members, including 7 nested classes;
    static isolation PASS.
    - The static subtraction FAILs on one leak: `data.scripts.utils.bultach_utils`, a utility class the start's ship
      closure takes and other donor code imports.
    - The cause is the boundary question below, not the custom-start code.
  - **Open, the owner's call: does the starting ship belong to the start?** The start's code passes
    `ork_murtach_CDL-01` to `NGCAddStartingShipsByFleetType.generateFleetFromVariantIds`, a use call. By P2's precedent (a
    combat plugin's spawned variants are its gene), the ship's closure is a member.
    - Described alone, that variant closes over 76 members and 14 ids: the hull, 5 hull mods, 1 ship system and 4
      weapons.
    - Its static subtraction lists 177 dependents (169 references) in 109 files: 57 hull files and 48 variant files. The
      most named are weapon `ork_rotary_pd` (49), hull mod `ork_redfasta` (45) and `bt_shieldArching` (40).
    - So subtracting the start would take faction-wide parts out of the donor.
    - P3's precedent (a star system's faction is `needs.genes`) would keep the ship a gene of its own, which the start needs.
  - **Boot limits:** the probe has no check that a start is offered. A carrier boot can show at most that Nexerelin read
    the file and nothing broke. The class loads only in the custom-start menu, which a probe run does not open.
  - **Tests:** `tests/test_gene_custom_start.py`:
    - the start gene: the file, the class, the ship its code names, the Nexerelin need and condition;
    - the four refusals, and a missing file;
    - the proofs: the file leaves the donor and the carrier depends on Nexerelin;
    - carrier resolution;
    - `_nested_classes`;
    - a jar start class with an anonymous class and its source under `src/`.

    Mutation-checked: 13 mutants. One survived: `describe` adding the nested classes was untested, because a jar class
    without source is followed through its bytecode, which names its anonymous class. All 13 were caught once the test
    shipped its source under `src/`, as Bultach does.
  - **Independent review:** no critical or high finding. Fixed, with tests:
    - `_nested_classes` now walks through `scan_classfile.iter_class_files_in_jars` (the duplication audit's
      `jar-class-walk` rule). A nested class that cannot be read stops the gene.
    - Nested classes are code too: `_code_members` includes them, so their literals are followed.
    - `Outer$.class` is not nested, and a class nested twice names its nearest outer member.
    - An unreadable or non-object `customStarts.json` says so.

    Identities after the fixes: P1-P3 anchors unchanged, P4 `ffd69b5e`, P3's set carrier `gene_carrier_93f4646e00d1`.
  **P2's and P3's boots, 2026-11-22 (Test1, `_rig-genes`, `gene boot` from slice 17; P2 and P3 re-proved on Test1 with
  main's code, identities equal to White_Legion's).**
  - **P2B-SUB-20261122,** P2's subtracted donor: PASS, BOOTED (main menu, no Fatal, no mod error).
  - **P2B-CAR-20261122 and P3B-CAR-20261122,** P2's carrier and P3's set carrier (`gene_carrier_92b783705cff`, built
    before slice 18): FAIL, the same Fatal at load. `ResourceLoaderState.initSpecStore` threw an NPE because
    `getHullStyle()` returned null.
    - The carriers' hulls use `TANIA_ASTEROID` and one Eridani style, styles defined only in each donor's
      `data/config/hull_styles.json`, which no carrier holds.
    - **Next (G2):** a hull's `style` names a hull style. A mod-defined style travels with the gene as a json-entry
      (an object key, so the contract allows it).
    - A style other donor hulls also use must stay in the subtraction copy: it is needed and shared, not owned. Design
      with the advisor first.
    - P4's carrier has the same gap.
  - **Diagnostic boots, 2026-11-23** (never evaluated, recorded or archived). Copies of the two carriers had the donor's
    `hull_styles.json` added by hand, in their own queue `_genes-diag-queue`. P3's copy came from a fresh Test1 re-proof
    with slice 18, carrier `gene_carrier_93f4646e00d1`, the same as White_Legion's.
    - **DIAG-P2-STYLES-20261123: LIVE_DONE** (main menu, campaign, combat). For P2 the style was the only load gap.
    - **DIAG-P3-STYLES-20261123:** past the styles, a new Fatal at load: one weapon-slot cover image, which the style
      names and the carrier lacks. So a style brings the files it names too (RC8_BEHAVIOUR RC8-49).
    - **Owner 2026-11-23 ("Separate, needed"):** a part the gene's hulls share with other donor content, such as a hull
      style, is a need, not a member. A carrier gets a copy, and the subtraction copy keeps it. The same ruling settles P4's
      starting ship (slice 18): the start's gene is its registration and classes, and the ship is a need.
    - **Owner 2026-11-23 ("Counts only, scrub"):** the public repository describes Eridani Combine by counts, never by
      its identifiers. A follow-up PR replaces the names already on main.
  **Slice 19 Done 2026-11-23: the carrier check sees what the game needs to load it.** Static isolation passed P2's and
  P3's carriers, which were then Fatal at load (RC8_BEHAVIOUR RC8-49). So the check comes first, as slice 12's did, and
  the closure change (styles as needs, owner 2026-11-23) follows in the next slice.
  - **`genome/carrier_load.load_gaps(carrier, core)`** lists, all at once:
    - each hull or skin whose `style` neither the carrier's nor the core's `hull_styles.json` defines
      (`hull-style-undefined`);
    - each image or sound file a carried style names that neither holds (`hull-style-file-missing`).

    Vanilla RC7's six styles name files under 13 keys, all `.png`, and two vanilla skins set a style (read 2026-11-23).
  - `gene prove` and `gene prove-set` fail isolation on any gap and record them (`load_gaps`).
  - **On the real carriers (local, read only):**
    - P2's: 2 gaps, and none once the donor's styles are added (DIAG-P2-STYLES-20261123 booted).
    - P3's set: 23 gaps; once the styles are added, 8 missing files of one style. The diagnostic boot showed only the
      first.
  - **Re-proved:** P1 still passes. P2, P3's set and P4 now fail isolation on style gaps until the next slice. The anchor
    identities are unchanged.
  - **Tests:** `tests/test_carrier_load.py`:
    - undefined styles in a `.ship` and a `.skin`, with the core's style accepted;
    - a carried style's files, found in the carrier, in the core, or missing;
    - which strings name files;
    - a hull gene's proof and a gene set's proof failing.

    Mutation-checked: 7 mutants. The set proof's one survived until its test was added; then all were caught.
  - **Independent review:** no critical finding. Fixed, with tests:
    - without `--vanilla-core` every hull with a vanilla style read as undefined; the check now records itself NOT_RUN;
    - a style or file from a declared dependency (a library in `--provider-root` whose id is in `needs.mods`) counts as
      present, since the game merges that mod's files too;
    - an unreadable hull, skin or styles file is its own gap (`hull-file-unreadable`, `hull-styles-unreadable`), not
      taken for undefined styles;
    - a leading `/` is dropped, a backslash path and an upper-case suffix are read, and a path with `..` is never looked
      up outside its folders.

    The real carriers measure the same. The review's 4 mutants were all caught, once the `..` test placed a file that the
    path would reach.
  **Slice 20 Done 2026-11-23: shared parts are needs (owner 2026-11-23, "Separate, needed").**
  - **Hull styles:** a style the gene's hulls use that the mod defines goes into a new `needs.donor` list, with the style's
    own image and sound files (`data/config/hull_styles.json#/<style>` plus file paths). It is not a member.
    - The carrier gets a copy: `build_carrier` copies donor parts through its member branches, and a set carrier unites
      its genes' lists. The subtraction copy keeps them.
    - Each donor path is an input of the static proofs. Needs are not part of the identity, so a changed style would
      otherwise leave the evidence looking valid.
    - A style only this gene's hulls use is kept a need and flagged as a suspect, because the ruling covers shared ones.
    - A style defined nowhere is in `unknowns.missing`. Without the core, only the mod's own styles are judged.
  - **Contract:** `needs.donor` is optional and appears only when there is a need, so earlier manifests stay
    byte-identical.
    - The schema allows extra `needs` keys. BridgeForge's `validate()` and Project Go's reader check only
      `vanilla`, `mods` and `genes` (checked 2026-11-23).
    - `validate()` now checks `needs.donor` when present. The pin (1345f51a) is unchanged.
  - **Custom start:** the content ids its code names are genes it needs (`needs.genes`), not closure seeds. P4's start
    is its registration file and two classes; the ship is its own gene, and `gene prove-set` carries both.
  - **Re-proved locally:**
    - P1 still passes both halves (bb64ad41).
    - P2 passes both halves (89e207d1), with its style as one donor need.
    - P3's set passes, with 0 load gaps (anchor 3ebc89de, carrier `gene_carrier_93f4646e00d1`).
    - P4 is now 7fba89ed, 3 members, needing `variant:ork_murtach_CDL-01`. Its static subtraction PASSes with no leak, and
      its set passes (2 genes, carrier `gene_carrier_b5bb5b5aeffe`, 85 members, 0 gaps).
  - **Tests:** `tests/test_gene_shared_needs.py`:
    - a shared style and its own files as needs (the core's files are not);
    - a style only this gene uses, flagged;
    - a vanilla style, and an undefined one;
    - the carrier copy, the subtraction keeping the style, and the proof input;
    - a set carrier;
    - a start's ship needed, left in the donor, and carried by the set;
    - a malformed `needs.donor` failing `validate()`.

    The slice-18 and slice-19 tests changed with the rule: the start's ship is now a need, and the load-gap tests use an
    undefined style.

    Mutation-checked: 12 mutants. Two survived (a vanilla style also read as missing; `needs.donor` validation skipped)
    until their tests were added; then all were caught.
  - **Independent review:** no critical finding. Fixed, with tests:
    - **A vanilla id a start names became a gene need.** `ids_named_by_code` names core ids too, so a start naming `wolf_CS`
      had a gene the set refused and could not carry. Only ids the mod defines are needs now; a core id stays a seed and
      is filed as vanilla, as before.
    - **A member that is also a need was subtracted.** An example is the gene's sprite that a shared style names as a cover.
      The subtraction now keeps it and says so.
    - **The subtraction copy is load-checked too.** Any load gap the donor itself lacks fails the subtraction proof. This
      catches a gene file named by a style only other hulls use, which is not a need.
    - **A style file outside the mod was copied outside the carrier.** A path with `..` or an absolute path is now not
      carried; it goes to `unknowns.missing`, and slice 19's check fails the carrier on it.
    - **A `#` in a style's file name crashed the proof.** It was read as a JSON entry; donor paths are now classed by
      `member_file`.
    - **`validate()` checks `needs.donor` on its own,** so a bad `needs.genes` cannot hide it, and refuses paths outside
      the mod.

    After the fixes, the mutation check ran again: 20 mutants (the earlier 12 re-pointed, plus 8 for the review's fixes),
    all caught. Re-proved after the fixes: P1 to P4 and both sets give the same identities, carriers and verdicts, and no
    subtraction copy has a load gap. Full suite: 3485 tests, OK (skipped=13); hermeticity PASS.

    Not changed, and recorded here:
    - A mod's override of a core style is not carried, so the carrier shows the vanilla look. This loses fidelity but
      still loads.
    - A style defined only by a declared dependency reads as missing in `unknowns.missing`. Nothing acts on that list;
      `load_gaps` counts dependencies.
    - Hull files are re-read once per style. This costs speed only.
    - The rule covers every content id the start's code names that the mod defines, not only its ship. For P4 that is
      the ship alone.
  **Boot halves of the slice-20 proofs, 2026-11-23** (Test1 `_rig-genes`, after #229). Each proof was re-made on Test1 and
  matched White_Legion's identities; each run was evaluated before the next install.
  - **P2: proven, both halves.**
    - P2B-SUB-20261123: BOOTED.
    - P2B-CAR-20261123: BOOTED. Both LIVE_DONE, and the log shows the game reading the carrier's own `hull_styles.json`.
  - **P3B-CAR-20261123 is void.** The setup reused a folder of the same name, which held the slice-18 diagnostic re-proof.
    Needs are not part of the identity, so the identity check could not tell. The folder carries a `SUPERSEDED.txt`.
  - **P3B-CAR2-20261123:** the fresh slice-20 set carrier got past the hull styles. It was then Fatal at load on a phase
    sprite of one of its hulls (`<sprite>_glow1.png`). This is a new gap (RC8-51), and slice 21 detects it.
  - **P4B-SUB-20261123:** BOOTED, with Nexerelin enabled.
    - Its live run stalled at combat round 2. The screenshot shows the mission screen with the probe mission selected
      and not started. This is a harness stall like 93.37, and it does not affect the gene's verdict.
  - **P4B-CAR-20261123:** Fatal at load: `graphics/ships/ork_murtach_glow1.png` not found, the same gap.
  - **Lesson for the setup scripts:** prove into a fresh folder and refuse an existing one. Compare content-bound values
    as well as identities: the carrier's tree hash, or the carrier id once a member changes.
  **Slice 21 built 2026-11-23: phase sprites (RC8_BEHAVIOUR RC8-51).** Branch `feat/g2-s21-phase-sprites`.
  - **Evidence:** javap of RC7's `starfarer_obf.jar` (`SpecStore`, `specs.M`, `specs.O00o.isPhase`) gives the rule. It
    was confirmed by two Fatals: P4B-CAR above, and P3B-CAR2 on a hull that matched only through its `PHASE` shield.
    - Ship systems that count are those whose `.system` sets both `phaseHighlight` and `phaseDiffuse`.
    - A phase hull has the `PHASE` hint, or a `PHASE` shield with defense id `phasecloak`.
    - It takes a system's suffixes when its ship system is that system, or when its shield type is `PHASE`. That second
      case covers every such system.
    - The game queues `spriteName[:-4] + suffix + ".png"` for each suffix that is not empty.
  - **`bridgeforge/phase_sprites.py`** holds the rule. A skin takes its base hull's row with its own `spriteName`,
    `systemId`, `addHints` and `removeHints`.
    - **vendor-plan:** the hull closure queues each derived image as a file: a member when the mod has it, vanilla when
      the core does, missing otherwise.
    - **`carrier_load`:** reports `hull-phase-sprite-missing` when neither the carrier, a declared dependency nor the
      core holds one.
  - **Measured locally:** slice 20's P4 set carrier has exactly the two murtach glows as gaps, and P3's set carrier has 6,
    all present in its donor. With slice 21:
    - both sets PASS with 0 load gaps;
    - P4's carrier holds 87 members (`gene_carrier_97b590f11c53`), and P3's holds 332 (`gene_carrier_44b293d8f5f8`);
    - P1 to P4's anchor identities are unchanged, and P1, P2 and P4 still pass both static halves.
  - **Shared files:** the advisor's case of a glow that a donor decorative weapon also uses as its sprite.
    - The subtraction removes it, and the scan reports the weapon's `asset-reference-missing` as a leak. The proof FAILs
      rather than passing silently.
    - Under the owner's "Separate, needed", such a file is a need. That is left for a slice of its own.
    - None of P1 to P4's anchor genes has a member image that another donor file names (measured 2026-11-23).
  - **Tests:** `tests/test_phase_sprites.py`:
    - which hulls are phase hulls;
    - systems that need both keys, and an empty suffix;
    - the system match against the `PHASE`-shield match;
    - skins;
    - the closure's member and missing image;
    - the load gap, with the core's copy counted;
    - a hull gene's proof carrying its glows;
    - the shared-glow leak;
    - a mod's system replacing the core's of the same id;
    - a skin that removes the `PHASE` hint.

    Mutation-checked: 14 mutants, five of them taken from the javap facts. Two survived (a mod's system id losing to the
    core's; `removeHints` ignored) until the last two tests were added; then all were caught.
  - **Independent review:** no critical finding. It confirmed the javap rule. In particular, the defense type is the
    shield type, and skins load before the system loop. Fixed, with tests:
    - **Without `--vanilla-core`, the closure never learned phasecloak's suffixes,** so a hull with a `PHASE` shield
      lost its glows and the proof passed. When no core is given, the core's value from RC8-51 now applies.
    - **Hint order:** the game's skin loader removes hints, then adds them.
    - **Fail closed:** a phase system or base hull defined only in a dependency the proof was not given made the check
      pass. Such a carrier hull is now `hull-phase-unresolved`: a skin whose base hull is defined nowhere, or a phase
      hull whose ship system is defined nowhere.
    - **Ratchets:** `vendor_plan()` had passed the 200-line limit, so the queueing moved to `_phase_sprite_files` and
      `_Index.phase_systems`. `tests/module_timings.json` was refreshed from a full timed run: 358 modules, 36 of which
      had no weight.

    Recorded, not changed:
    - only carrier hulls are checked. A carried `.system` with unusual suffixes would also apply to the core's phase
      hulls; 66 of 67 phase systems in the installed mods use `_glow1`/`_glow2`;
    - a hull defined only by a CSV row is not checked;
    - `gene prove-set` takes no `--provider-root`, so a dependency's phase systems reach its check only through the
      unresolved gap.

    Mutation check after the fixes: 18 mutants, all caught. Full suite: 3499 tests, OK (skipped=13); hermeticity PASS.
  - **Diagnostic boots, 2026-11-23** (never evaluated, recorded or archived). These were the slice-21 set carriers, built
    on White_Legion and copied to `_genes-diag-queue`, with matching tree hashes.
    - **DIAG-P3-S21 and DIAG-P4-S21** reached the main menu and the campaign: the load gaps are closed. Both were Fatal
      in the probe's first battle, when a ship was built for combat:
      - P3: an engine slot's `CUSTOM` engine style, which only the donor's `engine_styles.json` defines.
      - P4: the flux tracker looking up the hull style's `*Set` sound ids, which only the donor's `sounds.json`
        defines.
    - **DIAG-P3-S22A,** with the one engine style and its 2 files added by hand: **LIVE_DONE** (main menu, campaign,
      combat). For P3 that completes the list: hull styles, phase sprites and an engine style. *Corrected 2026-11-23
      (slice 23): it did not. The diagnostic printed only dialogs and ERROR lines, not the probe's own FAIL lines, and
      the carrier's faction fielded no fleet (P3B-CAR3 below).*
    - **DIAG-P4-S22A,** with 2 engine styles, 5 style sounds and their files added: the battle ran, then a weapon's
      every-frame script played a mod sound id the carrier lacks, and `playSound` was Fatal.
    - **DIAG-P4-S22B,** with all 12 mod sound ids its specs and code name (4 in jar classes, 5 style sets, 2 in
      `.system` files, 1 in a `.wpn`) and their files: **LIVE_DONE**.
    - **Next, slice 22: engine styles and sounds as needs.**
      - Each `CUSTOM` engine style a gene's hulls use, and each mod sound id that its specs, carried hull styles or
        code name, goes into `needs.donor` as a `engine_styles.json` or `sounds.json` entry with its files.
      - The carrier check gets matching gaps.
      - Two RC8_BEHAVIOUR rows to write, from these runs.
  **Slice 22 built 2026-11-23: engine styles and sounds (RC8_BEHAVIOUR RC8-52, RC8-53).** Branch
  `feat/g2-s22-engine-sounds`. The advisor's design: carry broadly, fail narrowly.
  - **`bridgeforge/genome/combat_needs.py`.** Each entry the gene uses becomes a `needs.donor` entry: a copy in the
    carrier, kept by the subtraction. Needs are not members, because the subtraction scan cannot see a sound id used from
    code.
    - **Engine styles:** each one a gene's hull or skin engine slot names, if the mod defines it. The entry is
      `data/config/engine_styles.json#/<id>`, plus the image files it names. The javap of `ShipHullSpecLoader` gives the
      rule:
      - a `CUSTOM` slot's `styleId`, or any `style` outside the engine enum, names one;
      - an inline `styleSpec` or an enum name needs nothing.
    - **Sounds:** each mod sound id that is named by the gene's member specs (`.ship`, `.wpn`, `.system` and the
      rest), by its hulls' styles (`*Set` keys), by a carried engine style, or by its code's literals. The entry is
      `data/config/sounds.json#/<id>`, plus its sound files. The core's own ids are not carried.
    - **Missing:** an engine style or a style's `*Set` sound id that nothing defines is in `unknowns.missing`. Without
      the core nothing is called missing.
  - **Carrier check (`load_gaps`):** it fails only on what a run showed to be Fatal:
    - `engine-style-undefined`;
    - `hull-style-sound-undefined`;
    - `sound-play-undefined`, for an id that carried code passes to a `SoundPlayerAPI` play method. Jar classes are
      judged by literal sinks and loose scripts by text.

    Weapon and system sounds are carried but never fail the check, and neither do missing `.ogg` files. The subtraction's
    check skips the code walk, which would walk the whole donor twice.
  - **Measured locally:**
    - On the slice-21 carriers, the new gaps match the diagnostics exactly: P3 has 1 engine style, and P4 has 2 engine
      styles, 5 style sounds and 4 sounds played by code.
    - With slice 22, both sets PASS with 0 gaps. Identities, carrier ids and member counts are unchanged, as expected:
      needs are not members.
    - P4's carrier holds the same 77 files and the same JSON entries as DIAG-P4-S22B, which was LIVE_DONE. P3's holds
      DIAG-P3-S22A's files plus 3 weapon sounds and their 4 files.
    - P1, P2 and P4 still pass both static halves.
  - **Tests:** `tests/test_combat_needs.py`:
    - which engine slots name a style;
    - the donor needs, and what is left out;
    - missing styles and sounds, with and without the core;
    - the proof carrying the entries, the subtraction keeping them, and an id with a space;
    - the three gaps, and the code walk turned off;
    - a javac-compiled jar class playing an undefined sound;
    - the core's own engine styles and sounds, which are not carried.

    Mutation-checked: 20 mutants, five of them taken from the javap facts. Two survived (a core engine style carried,
    a core sound carried) until their test was added; then all were caught. Recorded: a mod that re-defines a core
    engine style or sound id keeps the core's in the carrier. That loses fidelity, as with hull styles, and the carrier
    still loads.
  - **Independent review:** no critical finding. Its scratch scripts covered the RC7 core and about 200 installed mods. Fixed,
    with tests:
    - **Missile engine slots:** a `.proj`'s engine slots name engine styles too; RC7's weapon loader holds the same keys,
      and Tania's flare missile uses one. They are now carried. A missing missile style is not shown to be Fatal, so it is
      no carrier gap.
    - **Subtraction:** a `*Set` gap named the first hull using the style, so removing that hull moved the gap and failed
      the subtraction on a gap the donor already had. It now names the styles file.
    - **Comments:** commented-out `playSound` calls made a carrier fail; two real mods name undefined ids that way.
      Comments are stripped first.
    - **Set proofs:** `gene prove-set` took no dependencies, so a set whose hulls use a library's engine style failed
      (Sephira Conclave and DME). `gene prove-set` has `--provider-root` now, like `gene prove`.
    - **CSV-row and JSON-entry members** name sounds too, for example `abilities.csv`'s `uiOn` and `commodities.csv`'s
      `sound id`. Their strings now count.

    Recorded, not changed:
    - `donor_needs` does not read dependencies, so a dependency's style or sound reads as missing in `unknowns.missing`,
      which nothing acts on;
    - a loose script shadowed by a jar class of the same name is still read for play calls;
    - a skin's `engineSlotChanges` entry with a `styleId` but no `style` is missed. No installed mod has one.

    The review also checked, and found right:
    - ids with `/`, `~`, `#` or a space, end to end;
    - no installed mod has an undefined hull-style sound, so the check should not fail a working mod;
    - no mod re-defines an engine enum name.

    Mutation check after the fixes: 25 mutants (the earlier 20 plus 5 for the review's fixes), all caught. Full suite: 3511
    tests, OK (skipped=13); hermeticity PASS.
  **Boot halves after slice 22, 2026-11-23** (Test1 `_rig-genes`, after #231). Both sets were proved on Test1 into fresh
  `-s22-t1` folders and matched White_Legion's identity, carrier id and tree hash. The tree hash reads a jar by its
  entries, because every proof rewrites the carrier's jars with new zip timestamps.
  - **P4B-CAR2-20261123: BOOTED** (LIVE_DONE: main menu, campaign, combat). The custom start reads NOT_OBSERVED, as
    designed: Nexerelin loads it only when the new-game dialog builds its start menu (slice 18), which the probe never
    opens. With P4B-SUB-20261123 (BOOTED), **P4 is proven on both halves.**
  - **P3B-CAR3-20261123:** LIVE_DONE with no Fatal, so the carrier loads and its ships fight. `gene boot evaluate` reads
    FAIL on one probe line: `faction-fleet-gen` FAIL, because the fleet factory built an empty patrol for the carried
    faction.
    - The carried `.faction` knows 21 hulls; the carrier holds 17 of them and 6 variants.
    - The donor's `data/world/factions/default_ship_roles.json`, which gives those hulls variants to field, is not
      carried.
    - The faction gene reads its `.faction`'s own `shipRoles`, but not this shared file.
    - So the carried faction exists but cannot field a fleet.
    - **Owner question (2026-11-23):** is a faction's fleet part of its gene? Under "Separate, needed", the shared role
      entries for its known hulls would be `needs.donor`, and the variants they name would be genes the faction needs,
      as a custom start's ship is. That grows P3's set by every variant of its known hulls.
  **Slice 23 built 2026-11-23: a faction's fleet is part of its gene** (owner 2026-11-23: "Yes, as needs"). Branch
  `feat/g2-s23-faction-fleet`.
  - **`bridgeforge/genome/faction_fleet.py`.** A faction gene's needs now include what its fleet is built from:
    - each entry of the donor's `data/world/factions/default_ship_roles.json` that names a variant of a hull the faction
      knows (`knownShips`, `priorityShips`) or a wing it knows (`knownFighters`, `priorityFighters`) is `needs.donor`, with
      its role block's `includeDefault` and `fallback` keys;
    - the variants and wings those entries name are `needs.genes`, carried by `gene prove-set`, or `needs.vanilla` when
      the core defines them;
    - the role-file shape is RC8-46's: `doctrine` skipped, a `_wing` suffix for wings.
  - **Carrier check:** `ship-role-variant-missing` is a role entry of the carrier's roles file, or of a carried
    `.faction`'s `shipRoles`, whose variant or wing nothing defines (RC8-46: Fatal at load).
    - It runs on the carrier only: `load_gaps(..., carrier_only=False)` skips it with the code walk.
    - A variant gene's subtraction rightly leaves its role entries in the donor, as a recorded dependent (advisor
      2026-11-23).
  - **Measured locally, P3:** the faction gets 85 role entries for 26 variants, all the mod's. Its set now carries 79
    genes (was 53), with 0 refused, 0 unresolved and 0 load gaps; the carrier has 358 members (`gene_carrier_6c106fd6a134`)
    and 32 variants. 4 of the faction's 21 known hulls have no role variant in the donor either.
  - **DIAG-P3-S23-20261123** (never evaluated, recorded or archived): the locally built carrier was LIVE_DONE, with no
    dialog and no probe FAIL or WARN line. `faction-fleet-gen OK`: 7 members in a generated patrol, where P3B-CAR3 had
    none.
  - **Diagnostics print the probe's FAIL and WARN lines now.** A LIVE_DONE run can still fail a gene on one, which is how
    DIAG-P3-S22A read as complete (the `gene-boot-run` skill's generator, 2026-11-23).
  - **Tests:** `tests/test_faction_fleet.py`:
    - the roles of known hulls and wings as needs, and their variants as genes;
    - a core variant as vanilla;
    - unknown hulls, unknown wings and `doctrine` left out;
    - a faction without a role file, whose manifest shape is unchanged;
    - the carrier gap for the roles file and for `shipRoles`, and the subtraction check skipping it.

    Mutation-checked: 14 mutants, all caught on the first run.
  - **Independent review:** no critical finding. Checked against 65 local role files and the RC7 core. Fixed, with tests:
    - **Hulls and wings known by tag.** These get no fleet needs, because tags are not expanded (a slice-10 decision).
      Most vanilla factions, and several revived mods' factions, know their ships that way. P3's faction does not. The gene
      now records a suspect naming the fleet gap.
      **Owner question:** expand tags against the hull and wing `tags` columns, so such factions carry their fleets too?
    - **Undefined role variants.** A role entry whose variant nothing defines, perhaps a dependency's, was dropped
      silently. It is now a suspect.
    - **Unreadable files.** An unreadable roles or `.faction` file read as empty. It is now `ship-roles-unreadable`,
      failing closed.
    - **Tests** now cover `priorityShips`, the core's object-shaped `fallback` and `fallback2`, and a set proof end to
      end.
    - **Duplicate helper.** The copied JSON reader was dropped.

    Recorded, not changed: a variant whose `hullId` is a skin the faction does not list, while it lists the base hull,
    is not taken. That matches vanilla data (core factions list skin ids), but the game's check is not javap-verified.

    Mutation check after the fixes: 17 mutants, all caught. Full suite: 3518 tests, OK (skipped=13); hermeticity PASS.
  **Slice 24 built 2026-11-23: faction hull and wing tags are expanded** (RC8_BEHAVIOUR RC8-55). The owner deferred the
  question to the advisor ("I can't tell if I would see tags or not and how it would affect gameplay vs. testing"). The
  advisor recommended expanding hull and wing tags: tags are a data-file detail invisible in game, and without them a
  tag-known faction's carrier fields no fleet. Branch `feat/g2-s24-faction-tags`.
  - **Evidence (javap of RC7, 2026-11-23):**
    - `SpecStore`'s faction-list loader adds every hull whose spec `hasTag` any of the block's `tags`, then the named ids.
    - A hull's tags are `ship_data.csv`'s comma-separated `tags` column (`ShipHullSpreadsheetLoader`).
    - A skin clones its base hull's spec, clears the tags, and has only its own `.skin` `tags`.
  - **`faction_fleet.known`** expands the `knownShips`, `priorityShips`, `knownFighters` and `priorityFighters` tags against
    the mod's and the core's hulls, skins and wings; a mod's row wins over the core's for the same id.
    - A hull or wing reached only through a tag is a needed gene when the mod defines it. One the core defines counts
      for role matching only.
    - A tag nothing carries is a suspect. Ship and fighter lists share the tag set, so a tag counts as matched when
      either kind carries it.
    - Weapon and hull mod tags stay recorded and unexpanded.
  - **Measured locally:**
    - Bultach's `gestalt`: 0 to 11 role entries. Its set goes from 8 to 27 genes and from 70 to 331 carrier members, and
      still passes with 0 gaps.
    - Bultach's `orks`: 15 to 44 role entries.
    - KoC's four factions: 0 to 8-25 entries each.
    - Regression guard: P3's and P4's carriers keep their tree hashes (235 / `714ec91411e728be`, 77 / `fce4e6f71d178675`).
  - **Diagnostic boots on Test1** (never evaluated, recorded or archived):
    - DIAG-GESTALT-BEFORE-20261123, slice 23's carrier: LIVE_DONE, but the probe read `gestalt knownShips=0`, and
      `faction-fleet-gen` was skipped because "the faction knows no ships".
    - DIAG-GESTALT-AFTER-20261123, this slice's carrier: `knownShips=11` and `faction-fleet-gen OK`, 5 members in a
      generated patrol.
    - Both runs logged GraphicsLib normal-map cache errors for the `GESTALT` covers, which are routine: the donor's own
      P036-BULTACH run logs 375 such lines.
  - **Probe candidate found:** a carried faction that knows no ships only gets an INFO "skipped" from the fleet check.
    The before carrier would have passed `gene boot evaluate` with an empty faction.
  - **Tests:** `tests/test_faction_fleet.py` `TagTests`:
    - tagged hulls, a skin by its own tags only, and wings;
    - a mod row winning over the core's;
    - a core hull reached by tag, which is not a gene;
    - a tag named by both lists;
    - a tag-known faction's needed hulls and role variants.

    Mutation-checked: 10 mutants, three of them from the javap facts. One survived until the core-hull test was
    added; then all were caught.
  - **Independent review:** no critical, high or medium finding. It confirmed the code against javap, including wing
    tags, the unused `base_bp` default and a mod row replacing the core's, and showed P3's faction needs unchanged.
    Bultach's `orks` set proved PASS with 89 genes and 0 gaps. Fixed, with tests:
    - **Priority lists:** the game fields only hulls a faction knows (`Faction`'s picks check `knowsShip` before
      `isShipPriority`), so `priorityShips` and `priorityFighters` no longer pull role entries. This corrects slice 23's
      choice.
    - **Content the game never loads:** a skin outside `data/hulls/skins`, and a `ship_data.csv` row without a `.ship`,
      are not reached.
    - **Unmatched tags** are judged per kind: a fighters tag that no wing carries is flagged even when a hull carries it.
    - **The tag suspect** names the faction file.
    - **RC8-55** carries the review's javap.

    After the fixes:
    - the `gestalt` carrier is identical to the one DIAG-GESTALT-AFTER booted (228 / `30163b35745425be`), and P3's and
      P4's carriers are unchanged;
    - mutation check: 14 mutants, all caught;
    - full suite: 3521 tests, OK (skipped=13); hermeticity PASS.
  Status: DONE 2026-11-23
- 94.G3 **Gene bank**: content-addressed store, alleles across the corpus, lineage, licence state; RevenantLib distributes genes
  from vanished authors (GD-3). The store's payloads live under `data_root()`, like `Done/`, never in this public
  repository; only manifests of the owner's own or permitted content become committed fixtures (2026-11-19).
  **Started 2026-11-23,** after 94.G2 was accepted, under GD-1. The design is `docs/GENE_BANK_DESIGN.md`, with keys set
  with the advisor:
  - manifests stored by the hash of their canonical bytes, because needs are not in the identity;
  - a describer stamp and the core build on every record;
  - blobs that are exactly the bytes each member's `sha256` covers;
  - no machine paths or timestamps, so a rebuild gives one ROOT anywhere.

  **Slice 1 Done 2026-11-23: store, put, verify, rebuild, list.** Branch `feat/g3-bank-slice1`.
  - **`bridgeforge/genome/bank.py`** stores under `<data root>/Genes` (gitignored).
    - `gene bank put` describes a gene and every gene its needs name (`gene_set.walk`, with its checkpoint and progress
      lines), then stores the manifests, their member and donor-need blobs, and one record per manifest, source and build.
    - `entries.json` maps each line of `sources.json` to the records its last put produced. A record no line holds is
      history: kept and verified, but outside the ROOT.
    - The ROOT covers `entries.json`, the current records' bytes, and the manifests and blobs they name.
    - `verify` re-hashes every blob and manifest, and checks each record's blobs and file name. It checks that each
      source has an entries row holding its anchor, and that each needed gene of a current record resolves to a current
      record from the same source. Then it recomputes the ROOT.
    - `rebuild` puts every `sources.json` line again, into the bank as it is, and deletes nothing. It refuses before
      writing anything when the core reports another build or a source is missing. It is resumable.
    - `list` shows the current records; `--history` adds the rest.
  - **The pilots, banked against RC7:** each from `working/` and from its original release, its first second allele. That
    gives 166 records: P1 1+1, P2 1+1, P3 79+79, P4 2+2. All three runs gave ROOT `6aa8f7bdac6a1c07...e770c`, with 0
    problems:
    - White_Legion, into an empty folder seeded with `sources.json`: 1123 s.
    - White_Legion again, in place: 1249 s; `entries.json` identical.
    - Test1, into an empty folder from the same `sources.json` and the committed package (0.4.2): 166 current records,
      and `entries.json` hashes the same (`d985f95c...`).

    The first draft's bank, from before the review, is kept locally, not deleted.
  - **Found while banking:** records were filed by manifest alone, so an unchanged gene in a second release would have
    overwritten the first source's record. They are now filed by manifest, source and build.
  - **Independent review:** one critical, three high and three medium findings, each reproduced; all fixed.
    - *Critical.* `rebuild` wiped the folder `--bank` named, with the bank's parent as the allowed root: `--bank <data
      root>` deleted `In operation/`, `Done/` and `bridgeforge-state/`. Fix:
      - rebuild deletes nothing;
      - `put` and `rebuild` refuse a folder holding anything a bank does not, and a bank inside its source;
      - `bank.py` holds no `rmtree`.
    - *High.* `rebuild` wiped before checking the sources, and a missing one left only `sources.json`. It now refuses
      before writing anything.
    - *High.* A source changed and changed back left no current record, and `verify` reported nothing.
    - *High.* The ROOT could not be reproduced once anything was superseded. Records no longer carry history state; the
      `entries.json` design above replaces it.
    - *Medium.* Refusal reasons held absolute paths. They now read `<source>`, `<core>` and `<data root>`.
    - *Medium.* A strict JSON read refused bytes that describe had hashed, and the CLI crashed on a corrupt record.
    - *Medium.* The checkpoint sat beside the bank, in the data root. It now lives inside the bank.
    - *Low, also fixed:* `put` had no progress lines or checkpoint (it is now listed as long-running); a workspace was
      accepted as `--folder original`; two tests checked nothing; the design doc and the code disagreed.
  - **Tests:** `tests/test_gene_bank.py`:
    - a put and a clean ROOT;
    - a rebuild into an empty folder at another data root, with another core and a refused need naming both, giving the
      same ROOT;
    - history kept, with a rebuild in place matching a fresh one;
    - a source changed and changed back;
    - tampering, an unreadable record, a missing need, a missing entries row and a stale ROOT, reported;
    - two sources of one manifest;
    - refused: a source outside the data root, a workspace as `original`, a core of another build, a source changed after
      describe, a bank folder holding anything else, a bank inside its source, a missing source (bank unchanged);
    - the CLI's list, `--history`, verify and exit code 2;
    - each member kind's bytes hashing as its member does, including a stray Latin-1 byte.
  - **Mutation check:** 25 mutants, all caught, eleven of them for the review's findings. The first version's 13 were
    caught too, one only after its test was added.
  - **Full suite:** 3534 tests, OK (skipped=13); hermeticity PASS.

  **Slice 2a built 2026-11-23: `gene bank alleles`, the allele denominator (plan only).** Branch `feat/g3-bank-slice2a`.
  The design, set with the advisor, is in `docs/GENE_BANK_DESIGN.md` ("Slice 2"). `corpus-index` knows no definitions and
  holds no database of `Done/`; the census keeps only an archive's working copy. So a scan writes the denominator, and
  nothing is put: no command removes a `sources.json` line.
  - **`bridgeforge/genome/alleles.py`:**
    - *Roots:* the layouts BridgeForge writes. In an archive, `<Mod>/` is `archive`, the roots under `original/` are
      `original`, and `alt-original-descriptions/` is listed as skipped. In a workspace, `working/` and `original/` count,
      and every other copy (proof carriers, scratch) is listed as skipped. `_replaced-*` archives are kept.
    - *Zips:* read for `mod_info.json` only. A zip is a packaged copy only when those bytes equal a scanned copy's.
    - *Defines:* the describer's own tables, kind by kind.
    - *Mentions:* a whole-word search of every text file and jar entry. Class files go through
      `iter_class_files_in_jars`, which now skips and lists a Deflate64 or encrypted entry instead of ending the walk.
    - *Errors:* recorded per root and per zip; the run goes on and exits 1.
    - *Checkpoint:* rows are keyed by path and `mod_info.json` hash, behind a header holding digests.
  - **Calibration, White_Legion's `In operation/` (rig excluded):** 16 roots. The four pilot anchors are defined by exactly
    the eight banked sources, and no other root defines a banked anchor. 0 errors, 0 unreadable files; 74 BridgeForge
    copies listed as skipped.
  - **Test1's `Done/`:** 616 roots (196 `archive`, 420 `original`) in about 20 minutes.
    - Each pilot anchor is defined by 3 copies of one release: the archived revival, its original, and a release folder.
      That makes 12 roots.
    - No root outside the pilot families defines any banked anchor.
    - 12 roots only mention P3's star-system name, a common word that other mods also use.
    - 0 errors, 0 unreadable files; 43 skipped copies.
    - 474 zips: 454 are packaged copies; 19 are archive only, none of them a pilot mod; 1 holds no mod.
    - 4 `.7z`/`.rar` files are unread, none of them a pilot mod.
    - The plan stays on Test1; only these counts are recorded here.
  - **Independent review:** four high and three medium findings, each reproduced by a probe; all fixed.
    - The archive layout was unknown: the revival read as an author's copy, and the alt-descriptions copy as an allele.
    - A resume reused rows after the anchors changed.
    - An author's zip read as covered by a revival with the same id and version.
    - One Deflate64 zip ended the run; one bad jar entry hid the rest of its jar; skipped copies were dropped silently.
    - Low, also fixed: class constants are matched without the leading word check, because their length byte may be a
      letter.
  - **Tests:** `tests/test_gene_alleles.py`, 10 tests:
    - the archive and workspace layouts, links, excludes and zip depth;
    - every kind's definition;
    - the plan's rows, zips, skipped copies and unreadable entries;
    - an error per root and per zip;
    - the refusals;
    - resume, restart on new anchors, a refreshed copy and an error retried.
  - **Mutation check:** 41 mutants, all caught.
  - **Full suite:** 3544 tests, OK (skipped=13); hermeticity PASS.
  - **Next, slice 2b:**
    - refusal rows in `entries.json`;
    - folder kind `archive`;
    - putting the plan's pilot roots, into a scratch bank first, then into Test1's bank, which becomes the bank's home.

  **Slice 2 Done 2026-11-25 (2b: refusal rows, folder kind `archive`, `gene bank put-plan`).** Branch `feat/g3-bank-slice2b`.
  The pilots' copies in Test1's `Done/` are banked, and Test1's bank rebuilds to one ROOT. The design is in
  `docs/GENE_BANK_DESIGN.md` ("Slice 2"), set with the advisor.
  - **`bridgeforge/genome/bank.py`:**
    - `put(..., record_refusal=True)` turns describe's refusal of the anchor into the source's line and an entries row with
      no records and the scrubbed reason (`<source>`, `<core>`, `<data root>`, forward slashes). A plain put still refuses
      and writes nothing, so a mistyped anchor never becomes a line.
    - `verify` accepts such a row, flags one holding records, and flags a machine path left in any reason.
    - `rebuild` replays with `record_refusal` and lists every refused line. A source that held records and is refused now is
      "newly refused", and the CLI exits 1.
    - `checked_build` refuses a core reporting no build, or a build other than the bank's: one bank holds one build.
    - `FOLDER_KINDS` gains `archive`.
  - **`bridgeforge/genome/bank_plan.py`, `gene bank put-plan PLAN --vanilla-core CORE --report OUT`:** puts every pilot copy
    an alleles plan names.
    - *Refused before any put:* a plan for other pilots, a malformed plan, a wrong core.
    - *Per copy:* a copy changed since the plan is an error; a failure other than a refusal is reported, never banked, and
      says "partly written" when its line was written.
    - *Report:* per pilot anchor, the copies stored, refused and failed, and the distinct manifests (alleles) and identities
      among them and in the bank. A manifest carries the mod's version, so two releases of one feature are two manifests
      but one identity.
    - *Long-running rule:* progress lines, a checkpoint kept while errors remain (so the next run retries only those),
      `--quiet`.
  - **On Test1, against RC7 (the owner: "Finish on RC7, re-bank later"):**
    - *Scratch bank first:* all 12 pilot copies in `Done/` stored, 0 refused, 0 errors.
    - *Real bank:* the same 12 copies stored, ROOT `0f1c4f9c57794f84...`, identical to the scratch run's, with 415 records
      and 0 problems. A closed console window interrupted it once; `put-plan` resumed from its checkpoint.
    - *Rebuilds:* in place and into an empty folder seeded with `sources.json`, both on all 20 sources. Both gave the same
      ROOT, 0 refused, 0 problems, and `entries.json` hashing the same (`cdc5ce57...`).
    - *Alleles per pilot (manifests / identities):*

      | Pilot | Among the 3 `Done/` copies | In the bank |
      |---|---|---|
      | Tania's plugin | 2 / 2 | 3 / 2 |
      | Bultach's custom start | 2 / 1 | 3 / 1 |
      | Scrapyard's hull mod | 2 / 2 | 2 / 2 |
      | P3's star system | 2 / 2 | 3 / 2 |

      Bultach's copies differ only in version and provenance. The other three revivals changed the feature itself.
  - **Independent review:** one critical and one high finding, both reproduced; all fixed.
    - *Critical:* a wrong core (Test1's RC3 folder, or a mistyped path) would have stored every copy under that build, and
      rebuild would then refuse every core, permanently. Fixed by `checked_build`.
    - *High:* rebuild hid a stored source that is now refused. Fixed by the newly-refused list and exit code.
    - *Medium, also fixed:*
      - identities counted beside manifests;
      - a plan for other pilots refused;
      - a stale copy reported as an error;
      - tests pin that a stored row has no `refused` key, and pin the not-described counts.
    - *Low, also fixed:*
      - the folder kind follows the data root's `Done/`, not the corpus name;
      - the doubled-backslash path form is scrubbed;
      - "partly written" errors are reported as such;
      - a plan's keys are checked before any put;
      - the checkpoint is kept while errors remain.
  - **Tests:** `tests/test_gene_bank_put_plan.py`, 10 tests, and one more in `tests/test_gene_alleles.py`.
  - **Mutation check:** 34 mutants, all caught. One timed out once, when the machine slept, and was caught on its re-run.
  - **Full suite:** 3555 tests, OK (skipped=13); hermeticity PASS.
  - **Next:** slice 3, lineage, the licence report and `atlas` over the bank. A re-bank on RC9 is item 98.6. `Done/` held no
    copy of a needed gene outside the pilot families, so lineage starts from the corpus beyond `Done/`.

  **Slice 3a Done 2026-11-26: read-only lineage and licence reports over the bank.** Branch `feat/g3-bank-slice3`. The
  design is in `docs/GENE_BANK_DESIGN.md` ("Slice 3"), set with the advisor. Slice 3 is split: 3a is built; 3b (beyond the
  bank) is plan-only and not started; 3c (`atlas` over the bank) has two readings and waits for the owner.
  - **Counted first,** read-only, on Test1's bank: 4 blobs were held by two mod ids, all one-byte JSON numbers, a member on
    one side and a donor need on the other. So lineage over the bank as it stands is zero.
  - **`bridgeforge/genome/bank_reports.py`:**
    - `gene bank lineage --out OUT [--vanilla-core CORE]`: member blobs that the current records of two or more mods
      hold as members, one group per set of mods, "shared by", never "copied from". Counted apart: the same mod across
      releases or folder kinds (`across_copies_of_one_mod`, an allele; two genes of one release are neither); a blob two
      or more mods hold but fewer than two as a member (`donor_side`); a trivial JSON value (empty, a number, boolean or
      null, an empty container, a string of at most 32 characters); and with a core, a blob equal to one of its data files
      hashed the way members are. A source with no mod id counts as its own mod, keyed by its path.
    - `gene bank licences --out OUT`: each current record's banked decision with its manifest's reason, mod decision and
      local-only members; the genes a local-only path narrows; drift where today's ledger answers otherwise, flagged only.
    - Both count unreadable current records, name `verify` for a missing shared blob, and refuse an output path inside
      the bank (also by file identity, for Windows' trailing-space and `\\?\` spellings), since `put` and `rebuild` refuse
      a bank holding a foreign entry. The reports name mods and members, so they stay on the machine.
  - **On Test1, against the RC7 bank,** with the final module: ROOT `0f1c4f9c...` and `verify` (0 problems) the same before
    and after.
    - *Lineage:* 0 shared blobs over 415 current records of 4 mod ids; of 530 member blobs, 496 are shared across copies of
      one mod; 4 excluded as donor-side, none as trivial or vanilla.
    - *Licences:* all 415 records LOCAL_ONLY, 0 narrowed, 0 drift.
  - **Independent review:** eight problems, all fixed with a test.
    - *High:* an output path naming the bank with a trailing space, or a `\\?\` prefix, was written into the bank.
    - *Medium:* a blob three mods hold is one group (the text said "per pair"); id-less sources were merged into one mod.
    - *Low:* two genes of one release counted as an allele; an empty blob was not trivial; an unreadable record was
      dropped silently, and a missing blob or a null source crashed; two tests passed against wrong code (path spellings,
      raw vanilla hashing).
  - **Tests:** `tests/test_gene_bank_reports.py`, 13 tests (one Windows-only). Synthetic banks cover every classification,
    the trivial-string boundary, normalised vanilla text, id-less and broken records, narrowing and drift both ways, every
    output refusal and the CLI. One bank built by the real `put` shows the reports leave its ROOT and `verify` unchanged.
  - **Mutation check:** 17 mutants, all caught. The first run missed one (the resolved-path refusal, covered by file
    identity whenever the bank exists); a test for a bank folder not yet created now catches it.
  - **Full suite:** 3573 tests, OK (skipped=13); hermeticity PASS.
  - **Next:** 3b, starting from the 2a plan's hits on needed-gene ids under other mod ids; which corpus "beyond `Done/`"
    means comes from that plan or from the owner. 3c is the owner's question (answered 2026-11-27: moved to 94.G5, below).

  **Slice 3b planned 2026-11-26 (plan only; waits for the owner to name the corpus).** The plan is in
  `docs/GENE_BANK_DESIGN.md` ("3b"). Checked read-only first:
  - The 2a plan names no corpus beyond `Done/`: no root outside the pilot families defines a banked anchor.
  - `supersession` and `sibling-assets` compare ids, versions or files, never member hashes.
  - `gene bank alleles` reads only a corpus under the data root, and only a zip's `mod_info.json`.
  - *Plan:* run 2a over the corpus the owner names. A new read-only `gene bank lineage-scan PLAN` then describes each root
    that defines a banked anchor under another mod id in memory, and intersects its member hashes with the bank's, using
    3a's exclusions.
  - *Corpus:* the Downloads archive (mostly zips, outside the data root) would be its own slice of bounded zip reads.
  - *For the owner:* the corpus: `In operation/`, the Downloads archive, or both.
  **Owner 2026-11-27:** Test1's `In operation/` (the recommended option: 350 folders, including the 264 mods intaken from
  the Ironclads archive on 2026-09-14, no new reader needed), "that sounds fine. you can expand search to include white
  legion's mod folder as well if needed." The Downloads archive itself (zips) was not chosen.
  **Slice 3b built 2026-11-27: `gene bank lineage-scan PLAN --out OUT --vanilla-core CORE`** (`bridgeforge/genome/lineage_scan.py`),
  read-only.
  - *Candidates:* each plan root that defines banked anchors under a mod the bank does not hold them for; a root with no
    mod id is keyed by its path, as 3a keys an id-less source.
  - *Each candidate root* is described in memory once, walking each of its candidate anchors with the walk `put` uses
    (after checking its `mod_info.json` is still the plan's), and the member hashes of every gene reached are compared
    with the bank's member blobs. Each blob is classified once, in order: `donor_side` (the bank holds it only as a donor
    need), `same_mod` (only the candidate's own mod holds it), `trivial_value`, `vanilla_file`, else shared, with the
    bank's holders of other mods, as "shared by". Counts are of distinct blobs; refused anchors and refused needs are
    recorded per root.
  - *Bounds:* the core must report the bank's build, and so must the current records; the plan must come from this data
    root and cover every anchor the bank holds now; one progress line per root and a checkpoint keyed by the plan, the
    bank's ROOT, the build and the core's data files, kept while errors remain; a root changed or gone since the plan, or
    a describe that fails, is that root's error only. The CLI refuses an output or checkpoint inside the bank before it
    starts, and the report goes through 3a's `write_report`; it names mods, so it stays on the machine.
  - *Independent review:* with `--out` inside the bank, the first version wrote its checkpoint into the bank and refused
    only after the scan, which left a file that made `put` and `verify` fail (HIGH). It also compared an id-less banked
    root with itself, did not notice a plan older than the bank, dropped refused needs, walked and counted a root once per
    anchor, and resumed a scan made with another core's data. All fixed with tests.
  - *Second review, of the reworked module:*
    - A resumed scan replayed a root changed or gone after its row was saved. The checkpoint key held the plan's
      `mod_info.json` hash, which the plan's digest already fixes. It now holds the hash read at scan time, as
      `gene bank alleles` keys its rows, so such a root is described again and fails the plan check, as in a fresh scan.
    - The core's digest held content hashes without paths, so a renamed data file resumed. It now digests path and hash
      (`bank_reports.vanilla_file_hashes`).
    - The resume test compared counts that were 0 in both runs. It now compares the resumed report with a fresh one.
  - *Tests:* `tests/test_gene_lineage_scan.py` (26), over banks built by the real `put`: a full copy under another mod id
    shares both its members, a copy whose ship file was edited shares exactly the unchanged CSV row, a plan with only the
    banked mod finds nothing, and the bank's files and `verify` are unchanged; plus id-less roots, a root with two anchors
    (walked once), refused needs, each bucket and its order, a blob classified once, distinct counts, errors, resume
    (equal to a fresh scan; a root changed after its row was saved; a failed describe retried), every refusal, and the CLI.
  - *Mutation check:* 28 mutants of the reworked module; the first batch missed 5 (the walk-once skip, a blob two genes
    hold, trivial before vanilla, distinct bucket counts, a plan without anchors). A test now catches each; the re-run caught
    all 28. After the second review, 31 (three for its fixes, including both old lines): 30 caught. The 31st, a failed row
    saved to the checkpoint, survived because the new key no longer matches a gone root; a test of a failed describe on an
    unchanged root now catches it (re-run at that commit; the module was unchanged).
  - *The runs (counts only; the plans and reports stay on their machines):*
    - Test1's `In operation/`, `gene bank alleles --exclude "_*"`: 715 roots, 0 errors; 8 define a banked anchor, all
      the pilots' own working and original copies. 0 candidates.
    - White_Legion's RC8 install `mods/` (the owner's "if needed"; its RC9 install's `mods/` is empty), the same plan
      read against a copy of Test1's bank: 205 roots, 0 errors; 4 define a banked anchor, all the four pilots' own
      installed copies. 0 candidates.
    - So no other mod in either corpus defines a banked gene: lineage beyond the bank is 0. *Limit:* only roots that
      define a banked anchor's id are compared; content copied under a new id is not looked for (a raw file-hash sweep
      would be another slice, the owner's call).

  **Slice 3c moved to 94.G5 (owner 2026-11-27).** "`atlas` over the bank" had three readings for the owner: (A) a read-only
  join of Mod Atlas facts to banked genes, (B) the bank's genes indexed as atlas entries, so the conflict rules run over
  them, or (C) neither as a G3 slice. The owner chose C after an advisor check: "Follow C but double check with advisor
  first as i want to make sure the overall goal is reached vs forking then turning around to reach original goal."
  - *The advisor's check:* C is the straight path, not a fork. The end-goal line the atlas serves ("collisions with the
    host ... found and resolved, or refused", `docs/FEATURE_GENOME_ROADMAP.md` section 1) is G5's; the phase graph runs
    G3 -> G5; G3's Accept does not name the atlas, and nothing in G4 needs it.
  - *So nothing is dropped; it moves:* A's join becomes G5's first collision slice (under 94.G5 below, with its own
    acceptance), and B is reconsidered only if that join proves too thin. RevenantLib's copy of its G3 portion does not
    mention the atlas, so it is unchanged.

  **94.G3 Done 2026-11-27 in BridgeForge: its Accept is met** ("the bank holds the pilots and every allele of them in the
  corpus; licence state per gene; rebuildable from sources"). **RevenantLib's G3 part is open** (corrected the same day,
  read-only check of `Exxec/RevenantLib`): its ROADMAP item 1 (94.G3, 94.G5; GD-3) is "approved ... not yet implemented".
  - *Overdue under D3:* the gene-contract pin (`bridgeforge-pins/gene-contract.sha256`, `bridgeforge gene contract` prints
    `1345f51a...`) and its conformance test, due "when this item's first phase, BridgeForge 94.G3, starts" (2026-11-23).
    Neither was in the repository. Project Go's P9 is the worked example. **Done the same day, RevenantLib #8 (merged
    4fd0918):**
    - the pin;
    - `fixtures/gene-contract/`, the same git tree as BridgeForge's `docs/contracts/gene` (`7a253936...`);
    - a Python reader of the contract's rules;
    - `tests/test_gene_contract.py`, which judges every published fixture against `CONTRACT.json`'s verdicts and fails
      on a drifted pin or copy. A changed pin was shown to fail.
    CI passed on Ubuntu and Windows. The fold-in acceptance below stays open until G5.
  - *Its acceptance spans G3 and G5:* one gene from a vanished author's mod folded through a gene package, with provenance
    and credit recorded and `revenantlib-check` passing. It needs a carrier (G5) and a gene RevenantLib may distribute
    (GD-2, GD-3).
  - The evidence of the check below is filed, local only, in `bridgeforge-state/genes/g3-accept-20261127/` on both
    machines. Besides the 12 copies the plan banked, each pilot also has a release-named folder in Test1's `Done/`; the
    installed copies are byte-identical to those 4, so they add no allele.
  - *The pilots and their alleles:* the bank holds the 12 pilot copies in `Done/` (slice 2b: ROOT `0f1c4f9c...`, 415
    records). Beyond `Done/`, a read-only check the same day (the advisor: 3b skips a mod's own copies, so it says nothing
    about whether they are banked):
    - Test1's `In operation/`: the 8 roots that define banked anchors under the pilots' own ids (each pilot's original
      and working copy) were described in memory, gene by gene. All 166 genes equal a current record's members: 0 differ,
      0 absent, 0 refused, 0 errors.
    - White_Legion's RC8 install: its 4 pilot folders are byte-identical to the original releases on Test1, apart from 7
      junk files intake strips (`desktop.ini`, `.png~` backups), which no gene holds.
    So no copy in either corpus holds an allele the bank lacks.
  - *Licence state per gene:* slice 3a's `gene bank licences` (415 records, all LOCAL_ONLY, 0 narrowed, 0 drift).
  - *Rebuildable from sources:* slice 2b's rebuilds, in place and into an empty folder, gave the same ROOT.
  - *Lineage:* 0 shared blobs across mods, in the bank (3a) and beyond it (3b). 3c moved to G5. Re-banking on RC9 is 98.6.
  Status: DONE 2026-11-23
- 94.G4 **Adaptation**: target-impact, gated fixers and `src-to-jar` at gene scope; Project Go carries translations; SpriteForge
  validates sprites and slots.
  **Project Go's part, slice 1 (2026-11-22, Project-Go #19): `ssmt-cli gene-carry`, a read-only report.**
  - **What it does:** for a gene set's `gene-strings` export and a host folder, it selects the host's units by the same
    member rule. String-diff then says per unit ADDED / REMOVED / CHANGED / UNCHANGED, plus carry verdicts given a
    pack.
  - **Flags:** host text still in CJK, and CSV cells that differ only in CRLF against LF. The verdict judges data units
    only.
  - **P3 across builds** (the original Chinese build into `working/`): 271 unchanged and 18 changed. PASS.
    - **Corrected 2026-11-22:** 17 of the 18 were Chinese. The 18th, a `hull_mods.csv` description, changed only a
      full-width comma to `, `: the hand fix that `reports/ESCALATION_REVIEW.md` records.
  - **P3 into the s16 carrier:** 35 data cells changed, every one only in line endings. `gene prove-set`'s carrier writes
    LF inside multi-line quoted cells, where the donor had CRLF. To the game that is the same text: RC7's CSV parser
    begins with `replaceAll("\r\n", "\n")` (`com.fs.starfarer.loading.void.o00000`, javap 2026-11-22). Nothing to fix.
  - **Both reports pass** `gene evidence check --root`.
  - **Open:** writing or approving carried translations. Eridani has no Project Go pack, and one derived from
    `original/` against `working/` would be inferred, so that is the owner's call. The exit criterion waits on a real
    host (94.G5).
  **Slice 2 (2026-11-22, Project-Go #20): P3's pack.**
  - **The owner's ruling (2026-11-22):** "1 and 2, consult advisor then follow recommendation". The advisor's
    recommendation was to build the pack narrowly.
  - **Its source:** not inferred, as feared. BridgeForge's translate-batch record of 2026-11-16
    (`scratch/translate-work/translations.json`) holds each unit's source and translation, recorded as reviewed.
  - **What it holds:** 33 entries (17 data, 16 jar), each a unit whose original text has CJK and whose working text has
    none. Every translation equals `working/`'s text.
  - **Where it lives:** the pack and its `PROVENANCE.json` (inputs and hashes, the rule, "NOT APPROVED") stay in the
    LOCAL_ONLY workspace. Nothing is approved, and nothing is written into a mod.
  - **The run it made possible:** given with the translated build's export, the pack's entries do not apply. Every one
    read NEEDS_TRANSLATION, and the report did not say why. Project Go now flags `pack_for_other_text` per unit.
  **SpriteForge's part, 2026-12-30 (SpriteForge #7): `spriteforge gene-check`.** Judges the sprite and slots of every hull a gene put into a mod
  and writes evidence with this contract's header; what it cannot judge is UNKNOWN. Pilot P2's four amalgam hulls and two composed carriers PASS
  with warnings. SpriteForge now pins the gene contract, and `contract-check` and `suite-impact` know it (tests/gene-contract). It is private, so
  the GitHub job names it unchecked, as RevenantLib and Salvor; the check passes on this machine (2026-12-30).
  Status: DONE 2026-12-18 (#304) (BridgeForge's gene-scope part; Project Go's pack approval moves to G5's first host slice)
- 94.G5 **Insertion**: carrier mod first, then integration on workspace copies (GD-5); collision checks; XStream aliases
  (`ModPlugin.configureXStream`, 0.98.5a API) proven with Salvor; VoidSmith variants and faction-knowledge proposals;
  SpriteForge restyles on request.
  **First collision slice (moved from 94.G3 slice 3c, owner 2026-11-27):** a read-only join of Mod Atlas facts to banked
  genes. For a gene's anchor and every id in its closure, `atlas id` lists the other mods that define, read or mutate that
  id, so an insertion sees its id collisions with a host before anything is written.
  - *Accept:* a planted id collision between a banked gene and a host is found, and the bank's ROOT and the atlas
    database are unchanged.
  - *Invariant:* atlas rows hold paths and modification times, which never enter the bank.
  - *Limit:* ids only. Classes, shadowed files and duplicate registrations, G5's other collisions, are separate G5 checks.
    Indexing genes as atlas entries (3c's reading B) is reconsidered only if the join proves too thin.
  **Built 2026-12-19 (slice 1): `bridgeforge gene collisions GENE [--host MOD] [--bank] [--db] [--json]`**
  (`genome/collisions.py`).
  - *What it joins:* the banked gene's current records are chosen as `gene impact` chooses them (`impact.bank_genes`: an
    anchor, or 8 or more characters of a manifest hash; an anchor held by several copies unions their manifests). Its ids
    are each manifest's `provides` (the anchor and its closure, computed at describe) plus its `settings.json` json-entry
    keys. Each id goes through the atlas's own `atlas id` query (`atlas_report.id_data`, latest version per mod).
  - *How a row is labelled:* *defines* (another mod defines, overrides, patches or sets the same id of the same kind),
    *uses* (it reads, mutates or references it), or *cross-kind* (the same text as another kind's id; listed apart, not
    counted). Gene kind `shipsystem` is atlas kind `system` and `special-item` is `special_item`; a hull's `hull-file` row
    counts as a hull.
  - *Hosts:* without `--host`, every indexed mod but the gene's own (its records' mod ids); `--host` takes a mod as
    `atlas show` does. Exit 1 when any id collides.
  - *Not checked, never "clean":* every kind the atlas does not index (an allowlist of `atlas_data.DATA_KINDS` plus top-level
    settings keys; so `combat-plugin`, `star-system`, `custom-start`, `entity-type`, `terrain-type`) and a nested settings
    pointer. The independent review found the first version's exclusion list joined `special-item` under a name the atlas
    does not use, so a planted collision read as cross-kind and exited 0 (HIGH, fixed with a test). The first real run joined `/graphics/...` and `/plugins/...` pointers on their top-level key,
    and every mod with such a block "set" it: 148 mods for each of three pilots. Those pointers are now `setting-path:` ids,
    not checked.
  - *Read-only:* the atlas is opened with SQLite `mode=ro`. `atlas.connect` would create its folder and run the schema
    script, which adds tables to an older atlas. The bank is only read. The report carries no atlas `mods.path`, and nothing
    from the atlas (paths, modification times) is written anywhere.
  - *Tests:* `tests/test_gene_collisions.py`, 11 cases.
    - `test_a_planted_id_collision_with_a_host_is_found_and_neither_the_bank_nor_the_atlas_changes` is the Accept. It uses a
      real `put` bank and a real atlas build with one index dropped, so a write-mode open would change the file. It hashes
      the bank folder, its `root_hash()` and the atlas file, and lists the atlas folder, before and after.
    - The other ten cover the closure id and donor exclusion, the host filter, `shipsystem`, `special-item` and settings
      keys, the unindexed kinds, nested pointers, a clean gene's exit 0, refusals (unknown gene, missing atlas, a malformed
      record or manifest) and `gene_ids`.
  - *Mutants:* 15 of 15 caught (`.claude/skills/bridgeforge-pr/mutations/2026-12-19-94-g5/spec.json`). They break the
    donor exclusion, the closure ids, the host filter, the read-only open, the `system` mapping, the settings keys, the
    not-checked kinds, uses/defines, cross-kind, the exit code, the `mods.path` scrub, nested pointers, the `special_item`
    mapping, the allowlist and the malformed-bank refusal.
  - *Real data (White_Legion, read-only):* all 83 current anchors of the bank (ROOT `0f1c4f9c...`, 415 records) were run.
    - Against the 2026-10-12 atlas (352 mods; no pilot indexed): 423 ids, 414 checked, 9 not checked (6 nested settings
      pointers, one combat plugin, one custom start, one star system), 0 collisions.
    - Against a scratch atlas freshly built over `Done/` (353 mods, the four pilots among them; written only to the session
      scratchpad): the same 423 ids, 0 collisions, 0 cross-kind. Every pilot id the atlas holds belongs to its own pilot
      alone. `gene collisions hullmod:sa_lobster_tanks --host IndEvo` gives 8 ids (the hull mod and 7 settings keys) and 0
      collisions.
    - Before and after, the bank ROOT, a SHA-256 over every bank file (1240 files, with sizes and mtimes) and the atlas
      file's SHA-256 and mtime were identical. No sidecar file appeared.
    - *What that does and does not show:* 0 collisions among the 414 checked ids, so no other `Done/` mod defines or reads
      a checked pilot id. But only P1's anchor was itself joined. The 9 unchecked ids are the anchors of P2
      (combat-plugin), P3 (star-system) and P4 (custom-start) and 6 nested `/plugins/...` and `/graphics/...` settings
      keys of those three pilots. A host registering the same `plugins` key is the collision a combat-plugin gene cares
      about most, and this join cannot see it. Whether that makes the join too thin (3c's reading B) is the owner's
      call; this is the evidence for it, not a conclusion. The fixtures prove the check finds a collision it can see.
    - *Scope of the hash proof:* the bank and the real atlas were hashed. The scratch atlas build read `Done/` and the
      RC9 core at `Starsector985a` and wrote only to the scratchpad; `Done/` itself was not hashed.
  - *Next G5 collision slice, two candidates for the owner:* (a) the class check (a gene's jar classes and loose scripts
    against the host's, by binary name, from the atlas's `class defines` facts); (b) making the unjoinable ids checkable:
    nested settings keys (the atlas would index `plugins`/`graphics` sub-keys) and the anchors of combat-plugin,
    star-system and custom-start genes (by their registration: a `plugins` key, a generator class, a `customStarts.json`
    id). The real data points at (b) first. Shadowed files and duplicate registrations follow.
  - *Left from the review (LOW, open):* `--host` uses `atlas show`'s matching, whose last tier is a substring, so a short
    query can join several mods (each is listed under `hosts`); an atlas on a UNC path is refused (exit 2); a record whose
    source has no mod id excludes no donor. The shard weight of `test_gene_collisions` in `tests/module_timings.json` is a
    hand measurement (10 s), not `tools/module-timings.py` output, and the guard is at its limit again.
  **Built 2026-12-19 (slice 2, candidate (b), owner order of 2026-12-18, item 103): the ids slice 1 could not check.**
  The atlas indexes what registers each one (`atlas/atlas_registrations.py`); `gene collisions` joins them.
  - *`setting-path` facts:* every leaf under settings.json's `plugins` map (`/plugins/<key>`) and under a `graphics`
    category (`/graphics/<category>/<key>`), under its full JSON Pointer, escaped as `genome.closure.pointer` escapes it.
    Category objects are not facts, so the 148-mod noise of joining on `graphics` or `plugins` does not come back. A nested
    pointer of any other shape (`/graphics/ships`, `/designTypeColors/x`) stays not checked, with that reason.
  - *`star-system` facts:* the name passed to `SectorAPI.createStarSystem`.
    - In a jar it is read as the gene describer reads it (`atlas_classfile.last_argument_constants`, which follows a local
      assigned from one constant, Eridani's case). It does not use the atlas's call scan, which drops a constant at a store
      and refuses names with spaces.
    - In a loose script a string-literal argument is the name.
    - A computed name, a loose non-literal argument, or a class naming createStarSystem that cannot be read is a
      `<dynamic>` fact (UNKNOWN).
    - Vanilla is read for its systems alone; the atlas still indexes no other vanilla code. Its loose `data/scripts` create
      24 (`Corvus` in `SectorGen.java`). Its `starfarer.api.jar` creates `Limbo`, `Unknown Location`, `Deep Space` (from
      three classes) and one computed name in `procgen/StarSystemGenerator` (RC10 and RC9, 2026-12-19).
  - *`custom-start` facts:* each `starts[].id` of Nexerelin's `data/config/exerelin/customStarts.json` (every id; the gene
    describer refuses a file of several, the atlas does not). Vanilla registers none: RC10's `data/` has no customStarts
    file (checked 2026-12-19).
  - *The join:* `combat-plugin:<key>` is looked up as `/plugins/<key>`, `star-system:<name>` and `custom-start:<id>` by their
    ids, `setting-path:<pointer>` by its pointer.
    - A combat-plugin gene also carries its `plugins` entry as a member, so a host registering the same key shows on two
      rows (the anchor and the member) and counts as two colliding ids.
    - A duplicate is labelled *defines*. What the game does when two mods register the same key, system name or start id
      is not proven here; vanilla itself creates `Deep Space` from three classes.
  - *Never clean when the atlas cannot answer:*
    - Every indexed mod carries one `atlas-index` marker fact. If a mod in scope (all mods but the donor's, or the
      `--host`) lacks it, the new kinds are not checked: "N indexed mod(s) were indexed before these facts (...); rebuild
      the atlas". The slice-1 kinds are joined as before.
    - A `star-system` id is not checked when a mod in scope has a star-system `<dynamic>` fact or an unreadable jar: that
      mod may create any system. Hits among the other mods are still listed.
    - An unchecked row has a `reason`; the report schema is 2.
    - `atlas_data.DATA_KINDS` is unchanged, so `rule_dup_define` and the `overrides` rewrite do not see the new kinds. The
      atlas verdict no longer counts a computed system name as a non-literal id lookup.
  - *Vanilla discovery fixed:* `atlas build` took any folder named `starsector-core` with `data/` and no `mod_info.json` for
    vanilla. `Done/DDSCache/starsector-core` (missions only) was indexed as vanilla, and the real core, listed after `Done/`,
    was dropped as a duplicate; slice 1's scratch atlas was built that way. A core now needs `data/config/settings.json`.
  - *Needs an atlas rebuild:* the real atlas (2026-10-12) has none of these facts. Until `bridgeforge atlas build` runs, the
    9 ids stay not checked, now with the rebuild reason. The extractor digest changed, so the rebuild re-reads every mod.
  - *Independent review:* it found two HIGH and two lesser issues, all fixed with tests:
    - HIGH: star-system ids read clean against a mod creating systems under unreadable names;
    - HIGH: vanilla's jar systems were missing;
    - MEDIUM: a class with a malformed method descriptor aborted the atlas build (`ValueError` from `parameter_slots`);
    - LOW: the atlas verdict counted computed system names as lookups.
  - *Tests:*
    - `tests/test_atlas_registrations.py`, 9 cases: the settings leaves, their pointer text and indexed shapes, custom
      starts, a jar generator through a local and a computed name (hand-assembled bytecode), an unreadable and a refused
      class, vanilla's API jar and a missions-only `starsector-core`, loose and vanilla generators (commented-out and
      non-literal calls), the marker, and the verdict.
    - `tests/test_gene_collisions.py`, 16 cases: combat-plugin, star-system (jar, loose, vanilla), custom-start and graphics
      collisions, the unindexed-shape reason, an atlas built before these facts, and
      `test_a_host_that_may_create_a_system_under_an_unreadable_name_leaves_star_system_ids_not_checked`.
  - *Mutants:* 26 of 26 caught (`.claude/skills/bridgeforge-pr/mutations/2026-12-19-94-g5-slice2/spec.json`). They break the
    graphics depth, the pointer escape, the indexed shapes, multi-start files, the jar wiring, `<dynamic>`, the loose
    wiring, vanilla's systems, vanilla's comment blanking, the marker, the stale check and its `--host` scope, the
    combat-plugin pointer, the setting-path shape check, the star-system and custom-start joins, and the rendered reason.
    Nine more cover the review fixes: the unreadable-name check, unreadable jars, loose non-literal calls, unreadable and
    refused classes, the malformed descriptor, vanilla's jar, the stub core and the verdict.
  - *Real data (read-only):* the bank and the real atlas were hashed before the first run and after the last, identical.
    That covers the bank ROOT `0f1c4f9c...`, a SHA-256 over all 1240 bank files with sizes and mtimes, and the atlas
    file's SHA-256 and mtime. No sidecar file appeared.
    - Against the real atlas: 423 ids, 414 checked, the same 9 not checked, now all with the rebuild reason (341 mods
      unmarked).
    - Against a scratch atlas over `Done/` then the RC9 core (`C:/Games/Starsector-0.98.5a-RC9`), in the default order,
      written only to the session scratchpad: the real core is now vanilla. 422 of 423 ids are checked, with 0 collisions
      and 0 cross-kind.
    - Each of the 9 ids is found in its donor's own facts and in no other `Done/` mod or vanilla. P3's `Pantheon` comes
      from `jars/ECE.jar!data/scripts/world/systems/ECE_StarSystem.class`, through the local.
    - So these collide with nothing: P2's plugins key, P3's four intel graphics keys, P4's start and its `/graphics/fx/...`
      key.
    - The one unchecked id is P3's anchor `star-system:Pantheon`: 19 indexed mods, vanilla among them, create systems
      under names the scan cannot read. With `--host` it is checked against a host that has none (`--host "Adjusted
      Sector"`: 0 collisions). Against vanilla, IndEvo or Nexerelin it stays not checked.
    - The same facts find real duplicates among other `Done/` mods, so the check sees collisions where they exist:
      `/plugins/FX_plugin` in RevenantLib and Xenoargh FX Core; vanilla's `Corvus` and `Yma` re-created by Adjusted Sector
      and Everybody loves KoC; `/plugins/newGameSectorProcGen` set by four mods.
  - *Next G5 collision slice:* (a), the class check: a gene's jar classes and loose scripts against the host's, by binary
    name, from the atlas's `class defines` facts. It also covers a host registering the same plugin class under another
    `plugins` key. Then shadowed files and duplicate registrations. A star-system gene against a host with a computed
    generator needs that generator's names (procgen tables or a strings file) before it can be cleared.
  **Built 2026-12-20 (slice 3, candidate (a), item 103's order): the class check.** `gene collisions` adds one
  `class:<top-level binary name>` row per class a gene carries (`genome/class_collisions.py`), against the other mods in
  scope and vanilla; the atlas indexes what it needs (`atlas/atlas_class_names.py`).
  - *The gene's names:* a `jar-class` member's binary name is its entry path (a multi-release `META-INF/versions/N/` prefix
    dropped), the name the JVM looks it up by. A loose `.java` member gives its `package` line (spaces allowed) and file stem,
    and every other top-level class it declares (Janino compiles each under its own name), read from the banked blob with
    comments and strings blanked.
  - *The join:* names are grouped under their top-level class, one row per top-level name listing its members, so a gene
    carrying only `A$B` collides with a host defining `A` (571 of the bank's 1729 jar-class members are nested). Each `$`
    name is looked up in full too: the atlas holds a `$` class whose outer class is not in its jar as a top-level class
    (generated or obfuscated code).
  - *Scope:* the mods `collisions` already checks (every mod but the donor's, or `--host`), and vanilla always, with or
    without `--host`. A hit is *defines* whether or not the bytes match; `same_bytes` says which, for jar against jar. What
    the game does with two copies of one class is not proven here.
  - *Atlas facts added (marker `registrations-2`; an atlas built before is "rebuild the atlas" for every class row):*
    vanilla's class names, from the entry names of every jar in the core folder and the declarations of its loose
    `data/**/*.java` (names only; nothing else of vanilla's code is read); a jar class entry the extractor cannot read or
    parse, named from its entry (UNKNOWN); a loose script whose class header the regex misses (UNKNOWN); a second top-level
    class in a loose script (REVIEW); an orphan `$` class.
  - *Never clean when the atlas cannot answer:* every class row is not checked when a mod in scope or vanilla lacks the
    marker, when the atlas holds no vanilla core, or when a donor has no mod id (its own classes would read as collisions).
    A row is listed but not counted as checked when a mod in scope has a jar the atlas could not open. A loose member whose
    blob is missing, or a jar-class member whose path names no class entry, is not checked, with its reason.
  - *Exit codes:* 1 a collision; 3 (new) none found but some id was not checked; 0 every id checked and none collides. Exit 0
    with unchecked rows had been the normal answer against every existing atlas (review). The report schema is 3.
  - *Crashes fixed on the way (untrusted jars):* a corrupt deflate stream or an unsupported compression method in a mod's jar
    ended the whole `atlas build` in the census reader (`atlas_census.read_jar_classes`; found by this slice's own fixture),
    and a name flagged UTF-8 that is not made `ZipFile()` raise `UnicodeDecodeError` past `extract_jar`, the census reader and
    `scan_classfile.iter_class_files_in_jars` (review). All three now record the jar or entry as unread.
  - *Independent review:* no way found for a current atlas to miss an ordinary class collision; four MEDIUM gaps, all fixed
    with tests: the exit code above, top-level `$` classes, second top-level classes in a loose script, and the
    `UnicodeDecodeError` crash. Of the LOW items, the vanilla skipped-entry name parsing, `package a. b;`, the misleading
    reason for a bad jar-class path and multi-release entries were fixed; left open: a mod `atlas build` marks UNREADABLE is
    absent from the scope (predates this slice, id rows too), and the vanilla walk reads class bytes only for their names.
  - *Tests:* `tests/test_gene_class_collisions.py`, 15 cases: names (entry, top-level, nested or orphan, multi-release, loose
    declarations and spaced package), vanilla's names from every core jar and loose script with an unopenable jar and an
    unreadable entry, jar against jar with identical and different bytes and the donor left out, loose against jar both
    ways, a nested-only gene, vanilla against a named host, host classes refused by the parser or unread (bad CRC, method
    99, bad deflate) and a header-less loose script, an orphan `$` class and second loose classes on both sides, exit 0/1/3,
    the bank and atlas unchanged, a missing blob, a bad jar-class path, a donor without a mod id, an unopenable host jar
    (truncated, and a bad UTF-8 name), an atlas built before slice 3 (no marker, or the `registrations-1` marker) and one
    without vanilla.
  - *Mutants:* 36 of 36 caught: the unread-entry, refused-class, header-less, second-class, orphan `$` and vanilla facts, the marker, the nested join and lookup, package spacing and blanking, multi-release names, the digest, vanilla's scope, the donor exclusion, the unopenable-jar, stale, no-vanilla and no-mod-id reasons, the missing blob and bad path, exit 3, and the three build crashes; two first-round survivors were test gaps and one an equivalent mutant, all closed (`.claude/skills/bridgeforge-pr/mutations/2026-12-20-94-g5-slice3/spec.json`).
  - *Real data (read-only, Test1):* a scratch atlas freshly built over `Done/` then the RC10 core (353 mods, 406 s, written
    only to the session scratchpad): 29,281 class facts over 254 mods, 5,102 of them vanilla's, 6 UNKNOWN, 3 second loose
    classes, no unreadable jar. All 83 current anchors of the bank (ROOT `0f1c4f9c...`): 387 class rows, all checked, 0
    collisions. The bank ROOT, a SHA-256 over every bank file with sizes and mtimes, and the real atlas's SHA-256 and mtime
    were identical before and after. The same atlas finds real duplicates elsewhere, so the check sees a class collision
    where one exists: 214 class names defined by more than one `Done/` mod, and 49 classes in 14 mods that carry vanilla's
    names (Ironclads' `data.hullmods.AdvancedOptics`, NSP's `com.fs.starfarer.api.impl.combat.MoteAIScript`). Those are
    findings about the archived mods, not about any gene; whether they matter at load is not proven here.
  - *Needs an atlas rebuild:* the real atlas (2026-10-12) carries no marker, so every class row against it is not checked
    (exit 3) until `bridgeforge atlas build` runs.
  **Built 2026-12-22 (slice 4): the shadowed-file check.** `gene collisions` adds one `file:<path>` row per file a gene carries
  (`genome/file_collisions.py`): sprites, `.ship`, `.wpn`, `.proj`, `.variant`, `.system`, `.faction`, and the donor's files a
  carrier copies with it (engine sprites, weapon covers, sounds; `needs.donor`, with no digest to compare). Each path is looked for
  in the folder the atlas recorded for every mod in scope, and in vanilla always, with or without `--host`.
  - *No atlas facts, so no rebuild:* the atlas holds no list of files. The hosts' folders are read as they are today.
  - *A hit is defines* whether or not the contents match; `same_content` says which, by the bank's own digest. Which of the two
    files the game reads, or whether it merges them, is not claimed.
  - *Left to the checks that own them:* loose `.java` (the class check), Nexerelin's customStarts.json (each start's id), and rows
    or keys inside a shared file.
  - *Never clean when a folder cannot answer:* a recorded folder that no longer holds that mod leaves every row listed but not
    checked; a folder that denies access leaves the rows it refuses not checked; no vanilla, or a donor without a mod id, leaves
    every row not checked; a path that is no plain one inside a mod folder is never looked up. The exit codes are slice 3's. The report schema is 4.
  - *Limits:* a folder whose mod was swapped for another version since the atlas build is read as it is now, under the old version.
    On a case-sensitive file system a path that differs only in letter case is not found. Keys a carrier copies from the donor (a
    hull style, a sound, a ship role) get no row yet: they are the next slice's.
  - *Independent review:* four ways to read clean without looking, all fixed with tests: a folder that denied access, one emptied or
    moved since the atlas build, the donor's files, and a `.JAVA` member neither check took.
  - *Tests:* `tests/test_gene_file_collisions.py`, 11 cases. 25 mutants, all caught.
  - *Real data (read-only, Test1):* all 83 anchors of the bank (ROOT `0f1c4f9c...`) against the real atlas (802 indexed versions,
    every folder present): 1,393 file rows, all checked, 178 s with other work running. One collision: `variant:ork_murtach_CDL-01` carries
    `graphics/hullmods/low_maintenance.png`, and RC10 ships a different image at that path, so inserting it may change vanilla's
    icon. The bank's files and the atlas were unchanged (sizes, times, the atlas's SHA-256).
  **Built 2026-12-22 (slice 5): the duplicate-registration check.** `gene collisions` adds one `entry:<file> [key]` or
  `entry:<file>#/<pointer>` row per row or key a gene puts into a shared file and the id join does not cover
  (`genome/entry_collisions.py`): `descriptions.csv` and `factions.csv` rows, a row of a joined table whose key is none of the
  gene's ids, and the donor keys a carrier copies (hull styles, engine styles, sounds, ship roles).
  - *How:* as slice 4, in the hosts' own folders and vanilla's (`file_collisions.Hosts`, now shared), so no atlas rebuild.
    `same_content` compares a row's cells with the banked digest; a donor key has none.
  - *Not checked, never clean:* a host's copy that denies access, does not parse, is over the size limit or has no key column.
  - *A ship role's own settings* (`fallback`, `fallback2`, `includeDefault`) are a hit only where the value differs from the
    donor's, read from the donor's folder; without it the row is not checked. Most faction mods repeat vanilla's (441 of 564
    `fallback` blocks in the indexed mods).
  - *Independent review:* the first version left those settings out and read clean against mods that set another fallback (Exigency
    and others). Fixed with tests, as were a row key holding `#/`, a row that Python's csv and the game split differently (now not
    checked), a row skipped because an id of another kind had its name, and a bad file parsed once per key.
  - *Limits:* a description is matched by id alone, so another type's row of the same id is a hit. What the game does with two
    rows or keys is not claimed. The report schema is 5.
  - *Tests:* `tests/test_gene_entry_collisions.py`, 13 cases. 22 mutants over two rounds, all caught.
  - *Real data (read-only, Test1):* all 83 anchors: 380 entry rows, all checked. Five collide, all of `faction:EridaniCombine`:
    its ship-role fallbacks against the nine mods that set another value. Bank and atlas unchanged.
  - *What the collision checks still cannot answer* (not checked, exit 3): a star-system gene against a host with a computed
    generator, and planet, entity and terrain types, whose ids the atlas does not index (no banked gene has one). Next in G5: the carrier and the integration on a workspace copy.
  **Built 2026-12-23 (slice 6): `gene insert GENE --host MOD --out DIR`, integration into a copy of a host**
  (`genome/insertion.py`).
  - *What it does:* copies the host to a new folder and writes the gene there from the bank's blobs: files, rows under the
    host's own table header, and top-level JSON keys after the host's opening brace. The host is only read. The author's credit
    goes into `BRIDGEFORGE_CREDITS.txt` (GD-2).
  - *Gate (GD-5):* `--carrier-boot` must be a passing `gene boot evaluate` record of this gene's carrier, its inputs unchanged,
    whose own log names the bank's build.
  - *Refused, never guessed:* genes with registrations, conditions, saved state, needed genes, shared donor parts, compiled
    classes or nested keys; a mod the host does not declare; a licence that does not allow it; a file, row, key, loose class or
    declared hull, weapon, projectile, variant or system id the host or vanilla has; a table without a column the row fills.
    20 of the bank's 225 gene manifests can be placed so far: 18 weapons and P1's two versions.
  - *Proof:* the gene is described again from the copy; its members must hash as banked, and the files that differ from the host
    must be exactly the ones written. A copy that fails is removed.
  - *Independent review:* two HIGH (an id declared in a file of another name was accepted; a `#` in a value could make the game
    reject the host's settings.json, RC8-74) and five MEDIUM (it could delete a folder it had not made; read-only files; the
    build read from a core folder that may have been upgraded; an edited manifest passed the licence gate; a lone carriage
    return). All fixed with tests.
  - *Tests:* `tests/test_gene_insertion.py`, 33 cases. 34 mutants, all caught.
  - *Real data (Test1, scratch copies, boot gate bypassed for the trial):* P1 went into Unusually Gullible Hullmods, RogueSynth,
    Tritachyon and Eridani Combine; Scrapyard Armories refused, as it already has it.
  - *P1's carrier on RC10:* re-proved (identity `bb64ad41...`, both static halves PASS). Its boot P1B-RC10-20261223 PASSED
    (BOOTED: LIVE_DONE through the campaign and one battle, no Fatal, no mod error; Prepatcher 0.23.0 clean, 84 patches on 52
    classes). The hull mod itself is NOT_OBSERVED: no ship carries it.
  - *First real insertion:* behind that boot record, P1 went into a copy of RogueSynth (five files written, proved, LOCAL_ONLY).
    P1INS-RS-RC10-20261223, the copy with the carrier not enabled: LIVE_DONE, menu, campaign and one battle, no Fatal; the game
    compiled the gene's script. The probe's three class-sweep FAILs are RogueSynth's own Console Commands classes (that mod was
    not enabled), and the unmodified RogueSynth has the same three in RC10LV-G28-0985a-20261221. A diagnostic run: never
    recorded or archived. It shows the gene loads beside a host, not that it works in play (94.G6).
  **Built 2026-12-23 (slice 7): `bridgeforge gene rename-class MOD --class OLD=NEW --out DIR --vanilla-core CORE [--save SAVE]`**
  (`genome/rename.py`): a class renamed in a new copy of a mod, its saves still loadable. Guardrail 5 asks for this when a
  collision forces a rename.
  - *What it does:* the class and its nested classes are renamed in every loaded jar (constant pools only; code is untouched) and
    wherever a file under `data/` gives the full class name. A generated plugin, which extends the mod's own and has a name of
    its own (all mods share one class loader, RC8-68), registers each old name with the game's XStream, for reading and writing.
  - *Refused, never guessed:* a declared jar that is missing or outside the mod; another package; a name the mod, the game, its
    loose scripts or a mod in a provider root has; the mod's own plugin; loose scripts or rule commands that name the class; the
    name as a word of a longer text or in a file inside a jar; package aliases; a signed or multi-release jar; a plugin outside
    the jars.
  - *Proof:* nothing the game loads names an old class but the generated plugin, and no other file differs. With `--save` the
    whole save is read, compressed or not (104.24). A renamed class may appear only where XStream resolves it through a
    registered alias; any other mention is refused, whatever stands beside it.
  - *Limits:* classes only; content ids have no alias in the game. No alias helps a class name saved as text or used in a memory
    key. Changed literals, literals that may build the name and files outside `data/` that hold it are listed. The copy must not
    be enabled beside a mod that still has the old class.
  - *Independent reviews, two:* the first found one CRITICAL (a jar named outside the mod was rewritten in place), two HIGH (every
    renamed mod got the same plugin name; the save check read only tags and `cl`) and seven MEDIUM. The second found one HIGH (a
    name beside `$` or `_`, as in a memory key, passed the save check) and four MEDIUM. All fixed with tests.
  - *Real data (Test1, scratch copy):* three classes of Navarchy of Tania 1.0.1+bf.2 that a rig save of 2026-11-23 holds (a
    submarket, an intel entry, a campaign script) were renamed. All nine of the mod's classes in the save are still found. The
    game's own XStream 1.4.10 resolves the three old names to the renamed classes, a nested anonymous one included, and writes the old names; without the
    generated plugin it throws CannotResolveClassException.
  - *Salvor's part, 2026-12-30:* `salvor gene-check --phase renamed --rename RECEIPT` reads what the enabled mods really register and judges a
    save made before the rename. It needed one fix here: a name registered with `Class.forName("...")`, as the generated plugin does, was
    known as registered but not for which class. A class name that is not a plain text there stays unknown, and a name registered for two
    classes is marked (`twice_registered`); both came from an independent review (#469). Tried on a rig save holding one LunaLib class: PASS against the renamed copy, FAIL against
    the original. Pilot P3's save after a forced rename still needs a load in the game.
  - *Kotlin mods, 2026-12-30 (#470):* a mod whose plugin class is final (every plain Kotlin class, LunaLib's too) was refused, since the
    generated plugin extends it. The copy's class now loses that one flag, and the report says so. LunaLib 2.0.5 is renamed as it is; its
    jars equal those of the trial above, whose plugin had been opened by hand. A plugin whose own configureXStream is final is still refused.
  - *Tests:* `tests/test_gene_rename.py`, 39 cases, with jars compiled there; one runs the generated plugin.
  - *P2 and P3 on RC10:* both re-proved 2026-12-23, static halves PASS (P3's set: 79 genes carried, none refused). Boots
    P2B-RC10-20261223 and P3B-RC10-20261223 PASSED (BOOTED: LIVE_DONE through menu, campaign and one battle, no Fatal, no mod
    error; Prepatcher clean, 84 patches on 52 classes). The combat plugin and the star system themselves were NOT_OBSERVED (94.G6).
  - *The renamed copy loads a donor save in the game:* RENAME3-TANIA-RC10-20261223 (Test1, diagnostic, never recorded or
    archived). The first launch ran Navarchy of Tania 1.0.1+bf.2 as it is and saved; the save holds the three classes. The
    second launch had the renamed copy in its place and loaded that save with Continue: LIVE_DONE, no dialog, no unresolved class,
    Prepatcher clean. Seven of the eight fingerprint sections match, the mod's own content among them. `systems` differs in one
    system's entity count (carina 384 to 302, 21% fewer), which RC8-41 records for every reload, with or without mods. An
    earlier try, RENAME-TANIA-RC10-20261223, was stopped at the second launch because a person used the machine.
  **G5's Accept is met (2026-12-23):** P1 to P3 boot as carriers on RC10, P1 is integrated into a second mod, and a donor save
  loads after a forced rename.
  **Closed 2026-12-25 (owner 2026-12-25: "yes to all").** Every slice is built; the LOW notes left from the reviews stay as written.
  Status: DONE 2026-12-25 (#371)
- 94.G6 **Expression qualification**: per-kind probe obligations (S3), live runs on the 0.98.5a rig (item 93), SPW per-gene cost,
  Salvor add and remove on save copies.
  **Built 2026-12-23 (slice 1): does a carried gene work in play?** (`genome/expression.py`, probe 0.3.7 `GeneChecks`,
  `GeneExpressionProbe`, `GeneCombatCheck`.) `gene boot stage` derives the probe's checks from the gene manifest and writes them
  beside the carrier's copy; `gene boot evaluate` records what the probe saw as `expression`, apart from the boot's own verdict.
  - *What must be seen:* a star system exactly once and with planets; an industry whose effect changes its market's numbers when it
    is taken off and put back; for a hull mod, cargo its gene names that holds still on a control day and changes on a day aboard a
    fleet with it; for a combat plugin, the plugin running and the gene's own hulls appearing only after a ship with a hull mod its
    code looks for joins the enemy's reserves.
  - *Never claimed:* an anchor the probe has no check for is listed as `unchecked` and keeps the gene from OBSERVED. A check the run
    was not staged with was not made.
  - *Live, Test1, RC10, Prepatcher clean, never recorded or archived:*
    - P3G6-RC10-20261223: Pantheon once, 5 planets, 4 markets; `ECE_PlanetaryCommandCenter` takes `ground_defenses_mod` from 4691.7
      to 14075.1.
    - P1G6-RC10-20261223: food 100, 100, 75 and lobster 100, 100, 105 at the start, after the day without the hull mod and after the
      day with it: 25 and 5, as its code works out for a frigate.
    - P2G6B-RC10-20261223: all three triggers acted, nothing before them. Asteroids 163 and junkyard amalgams 29 are the gene's own
      hulls; the church revenge brings vanilla ships, 36, so it reads 2 of 3.
    - P2G6-RC10-20261223 had ended early: the asteroid field took one frame of 3154 ms and the probe's runaway guard stopped the
      battle. The two frames in which a trigger acts are no longer metered, and the slowest frame after each is reported.
  - *Independent review:* no CRITICAL, four HIGH, each a way to a false OBSERVED (wreck pieces and launched fighters counted, an
    unchecked anchor ignored, two hull mods vouching for each other, a plugin not seen running). All fixed.
  - *Limits:* a plugin that looks for its trigger on a timer may miss the one frame. The probe checks four kinds of anchor; hulls,
    weapons, wings, factions, abilities, rules and custom starts wait for a gene that needs them.
  - *Tests:* `tests/test_gene_expression.py`, 17 cases.
  **Cost (2026-12-23, SPW `gene-cost`; RC10, one new game, campaign days and one battle each).** Share of the main thread's
  execution samples with a gene class in the stack; "at most" counts stacks the recording cut short:

  | Gene | Run | Samples | Share | At most |
  |---|---|---|---|---|
  | P1 hull mod | P1COST-RC10-20261223 | 1 of 8121 | 0.01% | 0.32% |
  | P2 combat plugin | P2COSTB-RC10-20261223 | 76 of 7650 | 0.99% | 0.99% |
  | P3 star system and industry | P3COST-RC10-20261223 | 8 of 7516 | 0.11% | 1.36% |

  P2's share is an average: its asteroid field arrives in one frame of 2.7 to 4.2 s. What a gene causes elsewhere (its ships'
  AI, its markets) is not in its share.
  **Save add and remove (2026-12-23, RC10, live, never recorded or archived).** Each gene was added to a campaign begun without
  it, saved, taken out by Salvor (`repair --gene`) and the result loaded without it; the probe compares eight sections of the game
  before and after.

  | Gene | Added to a running campaign | Taken out |
  |---|---|---|
  | P1 | works: 50 food used, 10 lobsters added (P1CYCD) | hull mod off the ship; loads, 8 of 8 sections equal (P1CYCD) |
  | P2 | loads and saves (P2CYCC) | nothing of it in the save; loads, 8 of 8 equal (P2CYCC) |
  | P3 | loads, but no system appears: its generator runs only in `onNewGame` (P3CYCC) | from a campaign begun with it: industry and its three bonuses gone; loads; the system stays (P3CYCE) |

  - P3's removal ran against the donor less its star system (`gene prove` with `--provider-root`, so the plugin's call is cut;
    without it the copy is Fatal at New Game, P3CYC). Three sections differ: the industry in `markets` and `mod`, and corvus' entity
    count in `systems`, 2 fewer (RC8-41 records such counts moving on every reload).
  - A star system stays in the save as the game's own objects. Salvor reports it as left behind.
  - *Found on the way:* 104.25; RC8-79 and RC8-80. The probe (0.3.8) now fits a hull mod as a refit does, or the game does not save it.
  - *Evidence:* `gene-cost-*.json`, `gene-save-added.json` and `gene-save-removed.json` beside each proof (Test1, local); each
    passes `gene evidence check`.
  **G6's Accept is met (2026-12-23):** a live PASS for P1 to P3 on the 0.98.5a rig, with recorded cost and save add and remove results.
  Status: DONE 2026-12-23 (#376, #377; SPW #10 and #11, Project-Salvor #31 and #32)
- 94.G7 **Engineering**: composed carriers (VoidSmith checks fleet roles), agent-edited genes with independent verification,
  recipes; owner designs labelled as departures.
  **Owner 2026-12-23** ("For now yeah that mod sounds good."): the first composition is Eridani Combine's Neraid with its weapons and
  fighters, flown by the Independents, with Scrapyard Armories' lobster tanks built in. Local use only.
  **Built 2026-12-23: `bridgeforge gene compose DESIGN.json --out DIR --vanilla-core CORE --provider-root MODS`** (`genome/compose.py`,
  `compose_checks.py`).
  - *The design* names who asked, the genes with their mods, and each departure with its reason: `built-in-hull-mod`, `faction-fields`
    (a vanilla faction knows hulls, weapons and wings; ship roles offer the variants) and `edit`.
  - *Joined, never renamed:* each donor's genes become one part (`gene_set.walk`, `proof.build_carrier`), and the parts one mod.
    Refused: two donors' different file or key of one name; a row, class or id defined twice; a file, row, key or id vanilla has.
  - *Checked before the departures:* every member is hashed again in the joined mod and must be the donor's. This found that
    `build_carrier` turned CRLF inside a quoted cell into LF; it now copies the row as it is.
  - *After them:* only the files the departures name may differ. Then the scan, load, resolution and dependency checks, credits for
    each author with a list of the changes, and LOCAL_ONLY when any donor is. The release gate holds every `bf_comp_` id local-only.
  - *Probe 0.3.10:* the faction knows them and flies the hull in 40 generated patrols; the ship is in a battle and fires at least one
    of the named weapons; the built-in hull mod changes the cargo it should. What the probe cannot check is listed as unchecked.
  - *Refused for now:* star systems, factions, custom starts and plugins, which need code to register them.
  **An edited gene: the `edit` departure and `gene verify-edit CONTROL RUN EDITED RUN`** (`genome/edit.py`). One passage of one gene
  file is replaced once, and the design says beforehand what the cargo does without and with the edit. That promise is staged with
  the run. The verdict comes from two boot runs, one per build: the mods differ only in the edit, the runs had the same conditions,
  each amount is as promised, and no other measured cargo moved differently.
  **A recipe** (`genome/recipe.py`) is a design with blanks: `gene compose RECIPE --set NAME=VALUE`. The record keeps its hash and values.
  **Live 2026-12-24 (RC10, Prepatcher clean, no Fatal, no mod error):**

  | Run | Mod | Seen |
  |---|---|---|
  | G7PLAIN4 | Neraid, from the recipe | in 10 of 545 patrol ships; fired both its weapons; food 100 to 75, lobsters 100 to 105 in a day |
  | G7MORS4 | Mors cruiser, same recipe | 11 of 540; fired both its weapons; food 100 to 75, lobsters 100 to 105 |
  | G7DOUBLE4 | Neraid, tanks edited to eat twice as much | food 100 to 50, lobsters 100 to 105: `verify-edit` PASS |
  | G7HALF4 | Neraid, tanks edited to eat half as much | food 100 to 88, not the 87.5 promised: `verify-edit` FAIL, kept (RC8-81) |

  - *Two independent reviews* (2026-12-23 and 24) found compose or `verify-edit` could say PASS wrongly: vanilla rows and projectile ids
    replaced, a sprite path with `..` written (and in `subtract`, deleted) outside the folder, a promise changed after the run. Fixed.
  - *Limits:* the cargo check names the ship's other hull mods but cannot rule them out; classes are not compared with the game's own
    jars; an edit is verified only through a hull mod's cargo.
  - *Tests:* `tests/test_gene_compose.py` and `tests/test_gene_edit.py`, 27 cases. *Evidence:* `In operation/_compositions/` (Test1, local).
  **G7's Accept is met (2026-12-24):** a composed mod qualified live, an agent-edited gene verified, a recipe reused for a second ship.
  Status: DONE 2026-12-24 (#380)
- Pilots (GD-4): P1 Scrapyard Armories `sa_lobster_tanks`, P2 Navarchy of Tania junkyard spawner, P3 Eridani Combine star
  system, P4 Bultach Coalition custom start. Local-only under GD-2.
- Multi-agent mode (owner asked 2026-11-17 "should we turn on ultracode for the genome phase?"; recommendation, not a decision): an
  eight-agent read-only assessment (two readers, two opposing assessors, a judge, a fact check and a policy check, a synthesis; 32
  corrections applied) recommends no standing ultracode: the track's pace is set by its one-at-a-time rig runs and the owner's
  hours, which workflows do not shorten. Use a workflow for single steps instead: 94.G2's per-donor reference hunts and the
  refutation round before a gene's first proof boot, and 94.G5's collision gap hunt before a carrier's first boot; owner decisions,
  rig runs and the other phases stay solo. Revisit after measuring the first 94.G2 workflow on pilot P1. It also found the
  unbounded jar reads of 93.33.

**93. Test rigs, probe targets and library dependencies (owner 2026-11-17: "yes, also bridgeforge is supposed to check for undeclared libraries and add them. If not implement it and continue to make suggestions").**
**Approved; 93.1-93.2 and 93.26 done, the rest queued after the six live tests.** Found preparing Test1 for the six-mod live run (2026-11-17).
**Live tests paused by the owner 2026-11-17** ("lets pause live testing for now. I will sort that out later"): Test1 has no
licence key stored (93.20). 93.20-93.25 were found that day and added under the owner's standing instruction to keep adding
findings (2026-11-16); queued with the rest. **Resumed the same day** once the owner supplied the key; all four groups reached
LIVE_DONE on Test1 through `bridgeforge-state/live-wrappers/` (direct start at 1920x1440, window client top -200), after the first-run
fixes of 93.28. 93.26-93.35 are that day's findings.
- 93.1 **Done 2026-11-17.** **Optional library use misread as required.** Undeclared-library detection and its fixer already existed
  (`undeclared-library-dependency`, unguarded use declared from `LIBRARY_DEPENDENCY_IDS`; guarded use left alone, Exigency
  2026-09-28), and the batch's mods declare their libraries. But Navarchy of Tania's and Bultach Coalition's Nexerelin use became
  REVIEW agent packets that failed twice each: Tania because two jar classes import Nexerelin types they never use, Bultach because
  it mixes an isModEnabled-guarded plugin with a custom start registered in `customStarts.json`. Built: a source whose shipped
  class (in the mod's jar) references nothing of the library is not counted (judged from bytecode: a loose script the game
  compiles can fail on an unused import, so it still counts); a registered custom-start class counts as guarded. Both mods now
  get the SAFE `optional-library-integration` note. Tests: `tests/test_batch_lessons.py` (incl. the loose-script counter-case).
  Status: DONE 2026-11-17
- 93.2 **Done 2026-11-17.** **Libraries the check did not know.** BoxUtil (id `BoxUtil`, `org/boxutil/`; Eridani depends on it)
  and AshLib (id `ashlib`, `ashlib/`) were in neither table, read from zz BoxUtil-1.4.9 and Ashlib-2.2.3. Added to
  `BUNDLED_LIBRARY_PACKAGE_PREFIXES` and `LIBRARY_DEPENDENCY_IDS`, so an undeclared use is found and declared. Tests:
  `tests/test_batch_lessons.py`.
  Status: DONE 2026-11-17
- 93.3 **One command to make a test rig.** `_rig-0985a` on Test1 was built by hand (junction to the core, launcher copied, four
  folders, six libraries copied). `rig-create-test --core <starsector-core> --libs-from <mods folder> --name _rig-<build>`: create
  the folders and junction, write launchers, record the core's build in `rig_up_state.json`, never touch an existing rig.
  **Owner 2026-11-22:** parked ("For everything else I will follow your recommendations."): one working rig; parked until a
  new machine or game build.
  **Owner 2026-11-27: "Move 93.3 to standard rather than park it."** Queued again. A second rig was built by hand that day,
  White_Legion's `_rig-0985a`: libraries hash-checked against Test1's, the JDK copied with a manifest, the launchers copied,
  Mikohime set up by `setup_j28_miko.py`, and rig-doctor's baselines written. That is the command's specification.
  **Built 2026-12-19** as `rig-create-test` (`bridgeforge/rig/rig_create.py`). It is a new command, not an extension of
  `rig-create`, which registers a P10 historical reference rig and builds nothing. It refuses before making anything when the
  folder exists (an empty one or a dangling junction too), when the rig would sit inside the game install, or when the core
  reports no build. It then makes the four folders, the junction and an empty `enabled_mods.json`, and copies hash-checked
  libraries (93.5). `--copy-jdk` copies the JDK into `<rig>/jdk/` with a SHA-256 manifest. It writes `run-j<major>-direct.bat`
  through `java_matrix`. `--fast-rendering` writes `fr.rig.vmparams` and `run-j<major>-frpp.bat` the way `setup_frpp.py` did
  (93.42), and the launcher self-test now treats `-frpp.bat` as a Prepatcher launcher. It records `core_build` and a `created`
  block in `rig_up_state.json`; `rig-up` keeps both. It runs rig-doctor, which writes its shared baselines only with
  `--write-baselines`. A failure part way removes only the new folder, the junction as a link. Still by hand: Mikohime
  (`setup_j28_miko.py`), the licence key (the owner, in the launcher), the probe (`rig-up --probe-config`).
  Version text from a mod or a download is made plain before it reaches a launcher, so it cannot run a command there or add a
  JVM option. A link inside a library, the JDK or the Fast Rendering folder is refused rather than followed. A JDK or rig path
  that is non-ASCII or holds a character cmd.exe acts on (`"`, `%`, `!`) is refused (93.47's rule).
  Real runs on White_Legion against RC10's core, into a scratch folder:
  - the libraries and Prepatcher matched `_rig-0985a`'s byte for byte;
  - without `--copy-jdk`, `run-j25-direct.bat` was byte-identical to the hand-built one;
  - `fr.rig.vmparams` differs only in its header line and in quotes around the Prepatcher agent path;
  - `--copy-jdk` produced a copy that matched its source;
  - after each scratch rig was removed, the core's 5598 files were unchanged.
  Tests: `tests/test_rig_create.py` (22 mutants, all caught once the hash-check test was added).
  Owner 2026-12-19 ("yes your recommendations sound good"):
  - rig-doctor baselines are written only with `--write-baselines`, because they are shared files;
  - the launcher keeps the name `run-j<major>-frpp.bat`, which the live commands use;
  - a failure after the rig is complete leaves the rig in place and a re-run is refused; a `--replace` option may come later.
  Still by hand: Mikohime (`setup_j28_miko.py`), the licence key (the owner's), the probe (`rig-up --probe-config`).
  Status: CLOSED (owner 2026-12-20: "yes mark them done and close 93.3"; code merged 2026-12-19; Mikohime, the licence key and the probe config stay by hand)
- 93.4 **Every rig states its build and refuses the wrong one.** Test1's `_rig` pointed at RC8 while the target was 0.98.5a, and
  `C:\Games\Starsector-0.98.5a-RC3` turned out to be RC3 (92.40). `rig-doctor`, `probe-group install|smoke|live` print the build
  the rig's core reports and refuse when it is not the target build (override with a flag and a reason).
  **Built 2026-12-24:** `probe-group install`, `smoke`, `live`, `live-queue`, `regress` and `duel` print the rig's build and the target's and
  refuse when they differ, unless `--other-build REASON`. `rig-doctor` has a `rig_build` check. On Test1 `_rig-0985a` is on the target;
  `_rig` and `_rig-vacuum` (RC8) and `_rig-genes` (RC7) are not. A build that cannot be read is only said. `rig-doctor` warns rather than
  fails, as an older rig may be kept on purpose. *Not covered:* `boot-test`, `prepare-test`, `java-matrix` and `rig-up`. The reason is
  printed, not stored; a run's record names the build. Test: `tests/test_rig_build_gate.py`.
  Status: DONE 2026-12-24 (#386)
- 93.5 **Rig libraries from the mods' dependencies.** BoxUtil was missing from the rig and noticed only by reading Eridani's
  mod_info. `probe-group install` resolves each declared (and 93.1-detected undeclared) dependency by id from a libraries folder,
  copies it, picks one version when several exist (MagicLib 1.5.6 and 1.6.1 side by side), and flags a library whose own
  `gameVersion` predates the target.
  **Built so far 2026-12-19 (93.3's `rig-create-test`):** `--lib ID` and `--deps-of MOD` resolve ids from `--libs-from`. The
  resolver follows dependencies of dependencies, takes the highest version when one id has several folders (and refuses a tie),
  and notes a `gameVersion` that predates the core's build or has another major (`rig_create.resolve_libraries`,
  `tests/test_rig_create.py`).
  **Built 2026-12-24:** `probe-group install` and `rig-up` take `--libs-from MODS_FOLDER` (`bridgeforge/rig/rig_libraries.py`). They
  work out what the members, their staged providers and `--also-enable` need before the rig changes, and refuse by name when the rig
  lacks a library and no folder gives it; before, `install` enabled the rest and said nothing. Libraries are copied beside `mods/`,
  checked by hash and moved in whole. `probe-group plan` takes the higher of two copies in one source; two copies of that version are
  still a problem to settle by hand. An undeclared dependency (93.1) is covered once its fixer has declared it: the install reads the
  working copy's `mod_info.json`. One still undeclared is not looked for. Test: `tests/test_rig_libraries.py`.
  *Independent review, same day, all fixed and tested (12 mutants, all caught):* the rig's older copy of a member, or the plan's older
  dependency list, decided what was needed; a failed copy with read-only files blocked every later install; a library the build's
  launcher will not enable was taken over a usable one, and a release candidate over its release; GraphicsLib came without LunaLib
  (RC8-25), and nothing said so when the rig had none; the copy ran after the saves were moved. `live-queue` takes
  `--libs-from` too. *Not covered:* `regress` does not, so a missing library there ends that group with an error naming it.
  Status: DONE 2026-12-24 (#388)
- 93.6 **Name-faithful copies.** `tar | ssh tar` turned Eridani's CJK file names into code-page mojibake (92.40); file counts and
  content hashes still matched. Rig sync and any cross-machine copy compare names byte for byte.
  **Owner 2026-11-22:** closed as covered ("For everything else I will follow your recommendations."): the Test1 procedure
  and the memory mirror cover it.
  Status: CLOSED (covered by the Test1 procedure and the memory mirror, owner 2026-11-22)
- 93.7 **Run where there is a desktop, or refuse.** A game started from an SSH command lands in a non-interactive session.
  `smoke`/`live` detect it and either refuse with the remedy or launch through an interactive scheduled task in the logged-on
  user's session (`schtasks /IT`), streaming the log back. Delete the task after its run: a one-off task created with
  `/SC ONCE /ST 23:59` and started at once with `/Run` also fires by itself at 23:59 that day (three such tasks were found and
  deleted on Test1, 2026-11-17).
  **Owner 2026-11-22:** parked ("For everything else I will follow your recommendations."): the skills work around it.
  Status: PARKED (owner 2026-11-22)
- 93.8 **Pre-flight before clicks.** User logged on and unlocked, expected resolution, no other Starsector/java process
  (`who-locks`), rig not held by another run manifest; today all by hand.
  **Parked 2026-11-23 (owner, roadmap reassessment: "Park Exotica + minor items").**
  Status: PARKED (owner 2026-11-23)
- 93.9 **Launchers that travel with the rig.** `run-j25-direct.bat` hard-codes `_rig\jdk-25...`; a new rig works only by borrowing
  it. Resolve the JDK relative to the rig or from one shared JDK location.
  **Owner 2026-11-22:** parked ("For everything else I will follow your recommendations."): one working rig; parked until a
  new machine or game build.
  **Unparked and built 2026-12-23** (owner: "Approve all but 4", which included fixing the launchers now).
  - `java_matrix.launcher_jdk` names a JDK in the rig, or in a folder beside it such as `_rig/jdk-*`, relative to the launcher
    (`%RT%..\_rig\jdk-...`). Any other JDK stays absolute. `java-matrix` and `rig-create-test` both use it, and the Fast
    Rendering argument file names `../fast_rendering/fr.jar`.
  - `env_check.expand_java` turns such a path back into the absolute one, for `env-check` and for the run manifest, which
    would otherwise have stopped recording the Java version. It expands `%RT%` only where every line that sets RT sets it to the
    launcher's folder, the first of them before Java starts.
  - `env-check` reports a launcher whose Java does not exist (`launcher-java-missing`), as a rig moved without its JDK has.
  - *Independent review:* two MEDIUM (a second `SET RT` gave a confident wrong Java version; the missing-Java case) and five
    LOW, all handled but one: a rig folder that is itself a junction is read by its real path, where cmd uses the link's.
    BridgeForge's own launches resolve the rig first, so only a hand start by the link is affected.
  - *Tests:* `tests/test_portable_launchers.py`; one case runs a moved rig's launcher through cmd.exe.
  - *This machine's rigs:* rewritten the same way 2026-12-23, the old files kept beside them (`*.pre-939`). P2B-RC10-20261223 and
    P3B-RC10-20261223 ran on them: LIVE_DONE.
  Status: DONE 2026-12-23 (#372)
- 93.10 **Probe targets from the applied fixes.** Generate probe checks from the revive ledger: Tania's junk-fleet spawn in combat
  with an AI-replacement mod (the captain fix), Lobster tanks on two ships, Bultach's per-ship hull mods, KoC's `dual_apmg` load
  line, Eridani's translated rules lines, crafted descriptions present in the codex.
  **First slice built 2026-12-25: `probe-group fix-coverage WORKSPACE TESTID`.** It needs no new probe check. The changes are read from the
  files, original/ against working/, because the revive ledger holds the last pass only (12 applied fixes in 329 ledgers). Each changed
  hull, variant, weapon, wing, ship system, hull mod and class gets the strongest evidence in the run's log: FOUGHT, ABOARD (on a ship that
  fought, never shown to run), LOADED or NOT_SEEN; an item whose shown text alone changed is counted apart. Why it matters: FSF ExtendPack's
  passing retest was read as proof of its crash fix, and the build before the fix passed too (88.4). On that run the tool says
  `aEP_WeaponReset` was aboard and that nothing shows it running. Edmunds Church: 4 real changes, 1 not seen (`btemporalshell`).
  - *Not judged:* rules, texts, factions, planets and other files are listed by name, loose code and unnamed jars first. A skin's base hull is
    not followed.
  - *Independent review, same day, fixed:* classes removed from a jar, unreadable files, comment rows and dropped columns went missing or were
    called text changes; a change to an inner class alone read as loaded; modules and fighters were not followed. *Second review, fixed:* of two
    named jars holding one class only the last was compared (both United Aurora Federation workspaces have seven such classes), one damaged
    entry stopped the command (Nightcross), and `mod_info.json`'s own changes went unsaid. Over 328 workspaces every differing file is traceable, but for the
    old path of four moved spec files.
  **Second slice, 2026-12-25: probe 0.3.14 logs what was used in battle** (`CombatUse.java`): each ship system's first start and first end at
  once, so a battle that crashes still shows them; totals, the weapons that fired and a closing `combat-use` line at the end. `fix-coverage`
  reads them as USED, with how often a system ran to its end, and says "not used" only of a run whose probe looked.
  - *Live, RC10USE-20261225-G8 (FSF ExtendPack 3.19rc2+bf.4, PASS):* 24 systems, 52 weapons, no problem, and the same 18 ms a frame as
    before. FSF's fixed `aEP_WeaponReset` ended once without the crash (`aEP_WeaponResetCL` started 1, ended 1; `XL` started 1, not ended;
    `ZL`, aboard too, not used). The crash was in the first frame after that end, so the spot was passed. Whether the hull's edge was missing
    that time, the case the fix handles, is not known. So few uses a battle may be why the crash came and went.
  - *Independent review, same day, fixed:* a system that starts and ends within a frame (vanilla's flare launchers) was never seen and called
    "not used" (RC10USE2-20261225-G8, PASS, lists `flarelauncher`: 28 systems, 58 weapons, and `aEP_WeaponReset` ended four times without
    the crash, twice each on `CL` and `ZL`); "not used" was also said of a battle the probe had not watched to its end; a class was called used because the weapon naming it
    had fired.
  - *Left:* a hull mod's or a campaign class's own code still cannot be shown to run, and nothing makes the AI use a system it does not choose.
  Tests: `tests/test_fix_coverage.py`.
  Status: DONE 2026-12-25 (#401)
- 93.11 **AI-replacement compat set.** The owner runs AI Tweaks, and the module/spawned-ship captain crash is AI-replacement specific
  (RC8 report pending confirmation); a standard compat set with it turns that risk into a tested one.
  **Partly built (verified 2026-11-23):** `bridgeforge/compat_sets/standard.json` includes `aitweaks` (`tests/test_compat_sets.py`); left: a run on RC7 with that set.
  **Done 2026-12-24: AI Tweaks 2.2.11 with SEEKER 0.6 on RC10, and a hole in every live battle found on the way.**
  - DIAG-AITW-SEEKER-0985a-20261224 ended LIVE_DONE with nothing in the log to show AI Tweaks had flown a ship. Probe 0.3.12's new
    `combat-ai` line counts the ships per AI class; DIAG-AITW2 read `ExtendedShipAI=71` of 71.
  - SK-13's crash needs a ship that carries modules, and none of SEEKER's five was in the battle. `_hull_inventory` looked for
    `MODULE` as text in a hull's hints, and a parent ship's hint is `SHIP_WITH_MODULES`, so **every parent ship was left out of
    every probe battle, unlisted, since 2026-09-11**: 115 hulls of 23 LIVE_VALIDATED mods. Hints are compared as whole names now.
    (28 of the 115, Vanilla-Armatura's and Roider-Armatura's, were left out by `FIGHTER` in `PLAY_FIGHTER_OVERLOAD_SOUNDS` instead.)
    *Independent review, same day, fixed:* rows an author commented out (`#Name,id,...`) got battle slots, which the game fills with a
    Nebula; a parent takes its variant with the most modules, not the first by name.
  - DIAG-AITW3-SEEKER-0985a-20261224: the five parents fought with their 17 modules, `ExtendedShipAI=76` of 76, FATAL 0.
  - Owner 2026-12-24, on the 23 mods: "yes retest them, then continue roadmap work".
  Tests: `test_a_ship_that_carries_modules_fights_and_its_module_does_not`.
  - **Retest, 2026-12-25** (`RC10MS-20261224-G6` to `-G28`): 22 of 23 passed. In 21 every planned ship and module was in battle; they are
    recorded and archived. Scrapyard Armories stopped in round 2 (93.69). Epta Consortium passed its report, but the Proelefsi's four
    modules never appeared (as authored: the variant is the original's), so it is not recorded. Probe 0.3.13 logs a
    `combat-modules` line per parent ship (listed, built, wrecks, fought), WARN when fewer fought than its variant lists.
  - Scrapyard Armories passed with probe 0.3.13 (93.69). Epta's modules are never built, by the game's own rule (RC8-82): its hull lacks
    the hint in the author's release too.
  - **Epta, 2026-12-25** (owner: "yes to both", "yes accept both and archive Epta"): 2.1.3+bf.4 adds the hint. RC10MS4-20261225-G10: the
    Proelefsi listed, built and fought with 4 of 4 modules; recorded and archived. All 23 mods are done.
  Status: DONE 2026-12-25 (#396)
- 93.12 **Paired before/after runs.** The same probe scenario on the RC8 rig with the original mod and on the 0.98.5a rig with the
  revived one, diffed (`behavior-diff` exists; nothing pairs the runs).
  **Owner 2026-11-22:** parked ("For everything else I will follow your recommendations."): it doubles every run for little
  gain.
  Status: PARKED (owner 2026-11-22)
- 93.13 **Known-noise baseline per build.** Log lines a clean rig with only the libraries produces on each build, so `log-triage`
  reports what the mods add.
  **Done 2026-12-24, without a new mechanism.** The first modless RC10 run (DIAG-VANILLA-0985a-20261224: Prepatcher and the probe
  only, `rig-up --vanilla`) logs five WARN and ERROR lines, and `log-triage` already names all five as known noise (MOD-ERROR 0,
  OTHER 0). A library's own lines are ruled one at a time (104.13). For a new build, run `rig-up --vanilla`, play it and triage the
  log: what is not KNOWN-NOISE is that build's own. Test: `test_every_line_a_modless_rc10_start_logs_is_known_noise`.
  Status: DONE 2026-12-24 (#391)
- 93.14 **One command for a batch.** The six-mod batch ran intake -> revive -> standard approvals -> agent packets -> src-to-jar ->
  descriptions -> translation -> revive by hand, per mod. `revive-queue` chains it and stops only at owner decisions, gathered
  into one decisions sheet for the batch (`escalation sheet` builds one).
  **Closed 2026-11-19 (roadmap review): superseded by 95.3.**
  Status: CLOSED (superseded by 95.3, 2026-11-19)
- 93.15 **Rebuild the jar right after an agent fix.** `src-to-jar` runs only in an approved revive. `escalation run --apply` runs it
  when a jar mod's source fix verifies, taking library jars from the reference install's `mods/` so `--lib` is not needed.
  **Built 2026-12-24** (`revive_jars.rebuild_after_fix`): when `escalation run --apply` applies a verified fix to a jar-backed source, it runs
  `src-to-jar` at once, for this packet's sources and fields only. The core the mod was made for and the library jars are those `revive`
  used, or `--reference-core` and `--lib`. On Test1 `revive` finds that core by itself for the 0.98.5a builds only, so an older mod
  needs `--reference-core`. `src-to-jar`'s own proof decides. When it refuses, or the jar's class was changed apart from its source, the
  run says the game still runs the old class and why, and exits 1; the source keeps the fix. Test: `tests/test_src_to_jar.py`
  `test_an_applied_agent_fix_reaches_the_jar_or_says_why_not`.
  Status: DONE 2026-12-24 (#387)
- 93.16 **Packets say the source is jar-backed.** Bultach's agents also removed `readResolve` and moved unlisted fields
  (`rightArm`, `nearbyShips`); a packet for a jar-backed source says "compiled into jars/X.jar and rebuilt by src-to-jar" and
  lists every field the fix may move.
  **Built 2026-12-24** (`bridgeforge/jar_backed.py`): a packet on a source whose class is in one of the mod's jars says which jar, that the
  game runs the jar, which fields the fix may move, and to keep every other member, serialization methods by name. `src-to-jar` now
  reads the allowed fields from merged packets too. Test: `tests/test_jar_backed.py`.
  Status: DONE 2026-12-24 (#387)
- 93.17 **Parallel agent packets.** Bultach's 33 packets ran one after another (about 40 minutes); packets on different files are
  independent and can run a few at a time (bounded, item 76's E3).
  **Built 2026-12-24.** `escalation run --all --jobs N` runs N packets side by side (default 1), each with its own agent, copy and worker
  process (`parallel.side_by_side`). It is refused with `--apply`: a packet is judged by comparing its copy with `working/`, and
  another packet's fix there would read as a change outside the packet; the verified ones are applied afterwards, one at a time.
  Only the parent process writes the ledger and the checkpoint. Tests: `tests/test_parallel_packets.py`. Not yet tried with real agents.
  An independent review (2026-12-25) killed a run and saw its workers start new attempts on a workspace whose lock read as free: every
  `side_by_side` worker now ends with the process that started it (`tests/test_parallel.py`
  `test_workers_end_when_the_process_that_started_them_is_killed`). The agent already running is left, as in a run one at a time.
  Status: DONE 2026-12-25 (#393)
- 93.18 **A machine-independent workspace bundle.** Move workspaces as a zip with UTF-8 names (zip's language-encoding flag; tar
  through the Windows console mangled them, 92.40), and keep paths in workspace reports relative: Test1's packets and REVIVE.json
  still name White_Legion paths.
  **Owner 2026-11-22:** closed as covered ("For everything else I will follow your recommendations."): the Test1 procedure
  and the memory mirror cover it.
  Status: CLOSED (covered by the Test1 procedure and the memory mirror, owner 2026-11-22)
- 93.19 **Warn about a stale installed copy.** The project `.venv` holds an old non-editable `bridgeforge` in `site-packages`; a
  script run outside the checkout imported it and got old code (2026-11-17). `doctor` warns when the installed copy and the
  checkout differ.
  **Closed 2026-11-19 (roadmap review): already built.** `hygiene.py` `installed_package` check (96.5 A2).
  Status: DONE 2026-11-19 (closed as already built)
- 93.20 **No licence key on the rig machine (owner to sort out).** Group 1's smoke on Test1 (G1-SMOKE-0985a-20261117) sat at
  the launcher for 240 s (its log ends at the launcher's fonts) and was reported SUSPECT_FATAL_DIALOG. Test1's Java preferences
  for the game (`HKCU\Software\JavaSoft\Prefs\com\fs\starfarer`) are empty: no `serial`, and none of the values a played game
  leaves (`first/Game/Run`, `controls1`, `resolution`); White_Legion's hold them. RC7's launcher-preferences class reads the key
  there (`Preferences.userRoot().node("/com/fs/starfarer").get("serial", null)`, javap 2026-11-17), and both the launcher and the
  direct start (93.21) check it. `rig-doctor` and `smoke`/`live` check that the value exists (never read out, print or copy it)
  and refuse at once with the remedy: start the launcher on that machine once and enter the key.
  **Done (verified 2026-11-23):** `rig-doctor` checks that the licence key is stored, without reading it (`bridgeforge/rig/rig_doctor.py` `_check_launcher_prefs`, built under 93.28; `tests/test_rig_prefs.py`).
  Status: DONE 2026-11-23
- 93.21 **Start the game without the launcher.** RC7's `StarfarerLauncher.main` checks the system property `launchDirect`; when
  it is set and the stored key validates, it starts the game at `startRes` (`WxH`), `startFS` and `startSound` and never builds
  the launcher (javap 2026-11-17; RC8's jar has the same four names in the same classes, not disassembled). The launcher's own
  JVM restart uses the same properties: on Play, when `GLLauncher` gets true from `shouldRestartOnLaunch` (settings.json
  `allowJVMRestartFromLauncher` on and the launcher's memory above the running JVM's), `Utils` rebuilds the command line (the
  running JVM's arguments with `-Xms`/`-Xmx` replaced, plus `-DlaunchDirect` and `-DstartRes=... -DstartFS=...
  -DstartSound=...`), runs it from a shutdown hook (`Utils$2`, `Runtime.exec`) and calls `System.exit`, which would end the
  process the harness watches and leave the new JVM's console output in pipes, not the run's log. RC7 ships the setting false,
  so Play normally starts the game in the same JVM (`goToState("launch_game")`); a mod that turns it on would bring the restart
  back. `launch.start_game` passes the four properties through `JAVA_TOOL_OPTIONS` when the core has them and keeps the click
  for cores without: no click to miss and no restart. `startSound=true`, because the main-menu marker is a music line. Test1
  2026-11-17 (G1-DIRECT-0985a-20261117): the JVM picked the properties up and exited with 0 right after "Loading settings", the
  key check having failed (93.20). Proven live 2026-11-17 once the key was stored: G1-SMOKE-direct-0985a-20261117 reached the main
  menu in 96 s, and every group's live run started this way through `bridgeforge-state/live-wrappers/`; the harness itself still
  clicks the launcher until this is built.
  **Closed 2026-11-19 (roadmap review): superseded by 95.4.**
  Status: CLOSED (superseded by 95.4, 2026-11-19)
- 93.22 **The rig window must fit the desktop.** The live click fractions were measured in a 1920x1440 window
  (`rig_prefs.RIG_RESOLUTION`); Test1's desktop is 1920x1080 at 96 DPI (2026-11-17), so that window runs off the screen.
  Pre-flight (93.8) compares the desktop with the pinned size and refuses with the remedy (a larger desktop mode, or click
  fractions measured at another size).
  **Owner 2026-11-22:** parked ("For everything else I will follow your recommendations."): the skills work around it.
  Status: PARKED (owner 2026-11-22)
- 93.23 **A launcher click that misses is retried and recorded.** `launcher_click.click_launcher_once` posts one click at
  50%/68% of the window (measured on RC8's launcher) and never again; on Test1 the run then waited out its timeout. Retry until
  the log moves past the launcher and capture the launcher window at each try. Lower priority once 93.21 lands.
  **Closed 2026-11-19 (roadmap review): culled.** The item itself says lower priority once 93.21 lands; 95.4's direct start removes the launcher click.
  Status: CLOSED (culled, 2026-11-19)
- 93.24 **Captures that show the game window.** On Test1 the full-screen capture (`window_watch.save_screenshot`) showed the
  scheduled task's console where the launcher was, although the launcher was the foreground window and set topmost, and the
  taskbar clock in both captures was 12 hours old (G1-SMOKE-0985a-20261117-no-main-menu.png and the G1-PEEK-0985a-20261117
  experiment, 2026-11-17). Capture the game's own window (`PrintWindow` with `PW_RENDERFULLCONTENT`), start the task's console
  minimised, and record the desktop size with each capture.
  **Owner 2026-11-22:** parked ("For everything else I will follow your recommendations."): the skills work around it.
  **Done 2026-11-27, the capture half.** The owner asked for live tests on White_Legion, the owner's own desktop ("run live
  testing on white legion"), and the standing rule is that the owner's desktop is never captured. The window watcher took
  the whole virtual screen for every second or error-titled window and for the 180 s no-main-menu shot.
  - `window_watch.save_screenshot(path, handle)` now captures one window, drawn by the window itself (`PrintWindow` with
    `PW_RENDERFULLCONTENT`, sized by a DPI-aware `GetWindowRect`). The handle goes in an environment variable, as 93.47
    requires. Without a window it captures nothing.
  - The watcher passes each new window's own handle. For the no-menu shot it uses the game's window as it is at that moment,
    and takes no shot if there is none. A failed shot leaves a `shot:` line in `windows.txt`, which log-triage ignores.
  - *Independent review* found two defects, both fixed:
    - The first version copied the window's rectangle from the screen, so a window in front of the game (the owner's)
      would have been captured too.
    - It kept the first window it saw for the no-menu shot. With a launcher start that is the launcher, which is destroyed
      before the game opens its own window: RC9's `GLLauncher$2` calls `Display.destroy()` before Play's
      `actionPerformed`.
  - Tests:
    - `tests/test_one_launcher.py`: the dialog's own window; the launcher-to-game hand-off; no window means no capture;
      a failed shot is noted and not read as a dialog.
    - `tests/test_command_line_names.py`: no handle or a null one runs nothing; the script uses `PrintWindow` and neither
      the virtual screen nor `CopyFromScreen`.
    - The script was run against an invalid window: it compiled, refused the handle (exit 3) and wrote nothing.
  - The minimised console of 93.24's first half stays open.
  Status: PARKED (owner 2026-11-22: minimised-console half; capture half done 2026-11-27)
- 93.25 **Two stale notes.** `probe_group.smoke_group` says `run-j25-direct.bat` starts java "so there is no launcher to
  click"; the bat starts `StarfarerLauncher`, which shows the launcher ("direct" means without `starsector.exe`). The
  `signature_rewrites`/`jar_call_rewrites` notes that 0.98.5a has only `ShipAIConfig(ShipAPI)` hold for RC3: `api-diff` RC3 ->
  RC7 (2026-11-17: 3172 classes, none added or removed, two changed) shows RC7 restored the public `ShipAIConfig()` and added
  `SettingsAPI.getAllMissileSpecs()`, so the gated `ShipAIConfig` rules stay closed on RC7, as designed (`_gate_open`). The same
  diff keeps RevenantLib's RC3 target (its PR #4, merged 2026-11-17) valid for RC7: `ShipAPI` is identical (312 methods).
  **Done 2026-11-17.** Corrected: `smoke_group`'s docstring now says the bat shows the launcher and the boot clicks Play; the
  `signature_rewrites` and `jar_call_rewrites` notes now say "0.98.5a-RC3", with RC7's restored constructor. Test:
  `tests/test_signature_rewrites.py` `test_a_core_with_both_ship_ai_config_constructors_keeps_that_gate_closed` (RC7's shape:
  `new ShipAIConfig()` left alone, `isBeingIgnored()` still rewritten).
  Status: DONE 2026-11-17
- 93.26 **Done 2026-11-17.** **Owner acceptances reach content parity.** `probe_accepted.json` entries never applied to
  content-parity lines (`group_report` added `parity_failure_lines` after the per-line acceptance), so Musashi's four CSV rows with
  no .ship/.wpn file (owner: "keep them and ignore warning if it doesn't affect anything"), Bultach's two and Tania's two stayed
  FAIL. An entry `{"check": "content-parity", "subject": "<kind>:<id>"}` now removes exactly that id
  (`live_content_parity.apply_acceptances`); a bare kind accepts nothing, a capped list keeps failing for the ids it did not list,
  and the verdict lists what was accepted. The expected ids also skip a CSV row whose first cell starts with `#`, as the game does
  (Tania 1.0.1's `#Weapon Name,id,...` template had been expected as a weapon "id"). Tests: `tests/test_live_content_parity.py`.
  Extended the same day to `probe-group record --accept`: `group_accept.assess_group` keys the probe's raw line as
  `content-parity|mod=<id>`, which no per-id entry matched, so Tania's passing re-run G4B-LIVE-0985a-20261117 still stopped
  ("findings no earlier acceptance of the same mod version covers"). `group_accept._parity_entries` covers that key when every id of
  the mod's content-parity FAIL lines is accepted and no list was capped. Tests: `tests/test_group_accept.py`.
  Status: DONE 2026-11-17
- 93.27 **Reuse run-manifest hashes.** Every live run hashed each enabled mod folder whole before the game started (about 5 minutes
  on Test1: wrapper 08:14:20, game 08:19:16 for group 1, with GraphicsLib and Scrapyard) and again at release. Keep (path, size,
  mtime, hash) per rig, re-read only changed files, hash in parallel. Owner 2026-11-17 followed the recommendation to build it after
  the six live tests, so the batch's evidence stays one method.
  **Closed 2026-11-19 (roadmap review): superseded by 95.5.**
  Status: CLOSED (superseded by 95.5, 2026-11-19)
- 93.28 **First-run game preferences.** A Windows user who never played shows "Key configuration options have changed" over the
  main menu and cannot skip the tutorial (rules.csv `ngcSkipTutorialNoSkip`, "Need to start at least one game with the tutorial in
  order to be able to skip it"; `NGCCanSkipTutorial` is `!isNewPlayer()`, backed by the Java preference `canSkipTutorial`). Test1
  needed both besides the licence key (93.20). Pre-flight lists them; `rig_prefs` pins `canSkipTutorial=true` for an unattended New
  Game and restores it.
  **Done 2026-11-17 (code; first live run with it still to come).**
  - `rig_prefs.LIVE_PINNED` adds `can/Skip/Tutorial=true` to the resolution pins. Java stores each capital as "/" plus the letter;
    the names were read from both machines' registries. `probe-group live` pins it and restores the owner's state, absent included.
  - `rig-doctor` has a `launcher_prefs` check: FAIL with no licence key, WARN with no stored controls (`controls/Version`, the
    key-configuration dialog), a note when canSkipTutorial is unset.
  - `rig_prefs.has_pref` asks the registry for a value's size only, so the licence key is checked for presence and never read.
  - Tests: `tests/test_rig_prefs.py` (the pin and restore, `FirstRunPreflightTests`) and `tests/test_one_launcher.py` (the live run
    passes `LIVE_PINNED`).
  - Review fixes, the same day: rig-doctor's tests no longer depend on the Windows user's preferences (a CI runner has none,
    which would FAIL the check). `HasPrefTests` runs the presence check against a throwaway registry key and fails if any value
    is read.
  Status: DONE 2026-11-17
- 93.29 **A report reads its own run's probe config.** `probe-group report` uses the rig's current config, so group 3's report after
  `install 4` named Tania instead of KoC (2026-11-17). Keep the config, or its hash, with the run manifest and read that.
  **Closed 2026-11-19 (roadmap review): superseded by 95.4.**
  **Reopened 2026-11-23 (owner, roadmap reassessment): LIVE-001 is not fixed.** probe-group report still reads the rig's current probe config, not the run's own: `cmd_probe_group._probe_report` loads `<rig>/saves/common/<CONFIG_FILE>` (checked 2026-11-23). `live` and `record` bind the run manifest; `report` does not.
  **Done 2026-11-27.**
  - *The run keeps its config:* `run_manifest.prepare_run` writes a byte copy of the probe config each run starts with,
    `logs/<run>.probe-config.data`, before the manifest, and refuses a config that changed after it was hashed (the
    manifest's `probe_config_sha256` is the copy's hash). A repeat prepare of the same manifest writes a missing copy.
  - *Report and record read it:* `probe-group report` and `probe-group record` judge a run through
    `run_manifest.run_inputs`: the run's own config, and its enabled mod ids from the manifest (which `group_report` uses to
    attribute mod-load failures and optional integrations), not the rig's current ones. The run id is the log's name, any
    case of `.stdout.log`, so a reload's log finds the reload's copy. Both print, and put in their JSON, which config they
    read.
  - *Fallbacks:* a run from before this (no copy) reads the rig's current config only while its hash is still the one
    recorded at launch; a log with no manifest reads the current config and says so. They refuse, naming the remedies
    (`report --config FILE`, a re-install with the group's options, or a new run), when the run's config is gone, when the
    run started with none, and when its manifest exists but cannot be trusted. `report --config FILE` judges with a given
    config.
  - *Seen again 2026-11-26:* the `live-run` skill's post-run report of RC9NC-LIVE6 (Neutrino) read Station Augments' group
    and printed "PASS niko_stationAugments".
  - *Review (2026-11-27):* `record` without `--accept` (the next step `live` prints) still judged with the current config
    and, after the next install, wrote LIVE_VALIDATED into the next group's reports; the report read the current enabled
    list; an untrusted manifest fell back silently; `--json` did not say which config; the copy could be missing after a
    failure or a repeat prepare. All fixed. Not covered: the log is matched to its run by file name, and the mods' own
    folders are read as they are now.
  - *Tests:* `tests/test_run_config.py`. Mutation check: 13 mutants through `mutate_batch.py`, all caught.
  Status: DONE 2026-11-27
- 93.30 **Scenario testbed (owner design 2026-11-17).** Hidden mission factions whose fleets the code builds by hand (Tania's Blood
  Trail and Frost Fire: `createEmptyFleet` then `addFleetMember("tania_blood_stork_main_Death_Special")`, spawned by
  `tania_mission_unlocker_per_rep` at WELCOMING/FRIENDLY standing) cannot be exercised by `faction-fleet-gen`. Owner: "start a new
  game as usual but then save then modify save to either advance in time or modify it to trigger shortly after start", instead of
  waiting in-game days; and (approved) field such fleets' named variants in the probe's combat rounds. Not only Tania: find
  `createEmptyFleet`/`addFleetMember` calls and their triggers, propose the save edit (Salvor), reload, check the spawned fleet.
  Tania was archived before this exists (owner: "For now archive Tania and we can create the testbed after").
  **Kept in the queue (owner 2026-11-22: "I want to be able to test all ships hidden or not. If you deem it not necessary then
  we can park it").** Recommended against parking: hidden factions' code-built fleets are the ships 93.66's hull coverage
  cannot reach. 93.66 covers every hull and skin the mod ships.
  **Owner 2026-11-22:** kept queued ("I want to be able to test all ships hidden or not."); 93.66 covers every ship fighting.
  **Owner 2026-12-25: "yes build the extra battles, park the save-editing approach".** Counted first over 358 archived mods: 28 build fleets by
  hand, and 8 of them name 48 loadouts the probe never fought (Sunrider 17, Navarchy of Tania 12, FSF ExtendPack 8).
  - *Built, probe 0.3.15:* `probe/code_loadouts.py` finds the mod's own variants that a class or loose script which builds fleet members names as
    a string (`addFleetMember`, `createEmptyFleet`, `createFleetMember`, `flagshipVariantId`, `spawnShipOrWing`, MagicLib's `setFlagshipVariant`
    and `setSupportFleet`) and the plan does not deploy, on vanilla's hulls too.
    They go into the config as `extra_loadouts`; the probe appends each to the battle plan, so the rounds take them in, as a ship named
    `<hull> as <variant>`. It finds 115 loadouts in 14 mods (Tania 23, 10 of them on vanilla
    ships; SEEKER 0.6, Sunrider and United Aurora Federation 0.8.4c1 20 each; Kadur Remnant 11; FSF 8). Many are in faction or role lists too,
    but none had fought. The report says how many fought and names the rest; `fix-coverage` counts them as FOUGHT.
  - *Not seen:* a name put together at run time, one read from a data file, and one named in a class that leaves the building to another.
    MagicLib bounties have their own check.
  - *Independent review, same day, fixed:* an extra ship's hull vouched for the planned variant that had not fought; MagicLib's fleet builder and
    the mod's variants of vanilla hulls were missed; one odd class file stopped the plan; commented-out code counted.
  - *Parked:* the save edit that makes the real fleet appear, which would also test the mod's spawning code.
  Tests: `tests/test_code_loadouts.py`.
  - *Live 2026-12-25, RC10HIDA/B/C-20261225:* 12 of the 14 mods PASS with every extra loadout in battle, 90 in all, and none crashed or logged a
    new fault. Nightcross, superseded, stopped at New Game on its known `addStableLocations` call. Navarchy of Tania fought 6 of 23: its
    hidden fleets bring 245 fighters, the first frame took 5267 ms, and the probe's runaway guard ended the battle at t=0.
  - *Probe 0.3.16:* the guard needs three slow frames in a row, or 400 wrecks as before; a single one is a `slow-frame` WARN.
  - *Live 2026-12-25, RC10HIDT-20261225-G16 (probe 0.3.16):* Navarchy of Tania PASS with all 23 extra loadouts in battle. Its first frame took
    3944 ms with 217 ships and was logged as a `slow-frame`; the battle went on.
  Status: DONE 2026-12-25 (#402)
- 93.31 **Sound files the game cannot load.** Bultach 1.1.7's `melta_fire.ogg` is FLAC in an Ogg container and the game decodes only
  Vorbis ("This Ogg bitstream does not contain Vorbis audio data"); re-encoded with ffmpeg libvorbis on the owner's word ("Fix it"),
  explained in SHIPPED_CHANGES.json (no file of the mod plays it). Add a scanner check for non-Vorbis and empty `.ogg` files and a
  fixer that re-encodes when ffmpeg is present.
  **Built 2026-12-24:** the scan's `sound-file-not-vorbis` names an empty `.ogg` and one that is not Vorbis (`scan/scan_sounds.py`). No
  fixer: of the 2,951 `.ogg` files in `Done/` one is bad, Bultach's empty `bt_holy_aura_charge.ogg`; the finding gives the ffmpeg
  command. All 834 of RC10's own are Vorbis. Test: `tests/test_sound_files.py`.
  Status: DONE 2026-12-24 (#386)
- 93.32 **Fewer acceptances: content the game cannot load is information.** CSV rows with no .ship/.wpn/.system file (Musashi 4,
  Bultach 2) and systems a mod creates only under a condition (Tania's `Zufalliger Krieg`, Nexerelin random mode only) are not
  shortfalls: report them as INFO with the reason, so the owner rules only on what can matter.
  **Closed 2026-11-19 (roadmap review): superseded by 95.1.**
  Status: CLOSED (superseded by 95.1, 2026-11-19)
- 93.33 **Bounded jar reads (hardening gap, found 2026-11-17).** `scan_classfile.iter_class_files_in_jars` (`archive.open(item)`
  then `.read()`) and `behavior_discovery.py` line 182 (`archive.read(member)`) read class entries of untrusted jars unbounded, against
  the `zipsafe.read_limited` rule, and `tests/test_safeio_ratchet.py` does not count zip reads. Found by the 2026-11-17 ultracode
  assessment and verified.
  **Done 2026-11-17.** A check over the whole package found 35 such reads in 25 modules, not two. Each now goes through
  `zipsafe.read_limited` (class entries at `MAX_CLASS_BYTES`) or `zipsafe.entry_sha256`, a streamed hash used by intake's
  written-file check and by done-audit. Tests: `tests/test_safeio_ratchet.py` `BoundedZipReadTests` fails on any new
  `ZipFile.read`, or `.open(...).read()` without a size (an AST check over the package, with detector cases);
  `tests/test_untrusted_input.py` covers the streamed hash and an oversize class.
  An independent review the same day found three more problems, fixed in the same PR:
  - Per-entry skips had gone into `unreadable`, which made verify-shadow's `jars_checked` wrong. They now go to their own
    `skipped_entries` list (verify-shadow reports `skipped_classes`).
  - `supersession.py` still read a corpus zip entry whole: its handle came from `cache.get(s) or cache.setdefault(s, ZipFile(...))`.
    The detector now follows such expressions, checks each function separately, and covers chained `.open(x).read()`.
  - Seven walks catch errors per jar, so one oversize class ended the walk of its jar. They use `zipsafe.read_class`, which
    returns None for that class, and read on.
  Status: DONE 2026-11-17
- 93.34 **Findings that are already so on the previous build.** UAF 0.8.4c runs in the owner's RC8 game, yet its first revive listed
  115 findings: most (over-budget variants, oversized weapons, missing descriptions, unused weapon files, hull-mod instance state,
  the `fearless` personality no vanilla build defines) are identical on RC8. Mark each finding the reference build shares as
  "pre-existing, unchanged on <build>" and separate it from what the target build changes, so a mod that works does not read as
  broken (owner 2026-11-17: "UAF works fine under RC8, I'm surprised these are all detected issues?"). Check the
  `script-sandbox-forbidden-api` rule against UAF's live boot: its mod plugin loads on RC8.
  **Closed 2026-11-19 (roadmap review): superseded by 95.2.**
  Status: CLOSED (superseded by 95.2, 2026-11-19)
- 93.35 **Fast Rendering and Prepatcher on 0.98.5a.** The installed Fast Rendering v1.0.0rc1 (readme: "Starsector 0.98a-RC8 Windows")
  and StarsectorPrepatcher 0.18.4 (gameVersion 0.98a-RC8) are RC8 builds; Fast Rendering patches game classes with an ASM agent.
  `java-matrix setup` already has the `fr` launcher and `--prepatcher`; add them to the 0.98.5a rig once 0.98.5a builds exist and a
  smoke boot proves them.
  **Closed 2026-11-19 (roadmap review): superseded by 93.42.**
  Status: CLOSED (superseded by 93.42, 2026-11-19)
- 93.36 **The report draft cannot be told where the libraries are.** `revive --draft-report` checks the compile against the queue
  folder and `_rig/mods` only; White_Legion has no rig, so Sunrider's draft stayed BLOCKED on "5 javac error(s)" that were only
  LazyLib and MagicLib not found, although `revive --providers` named a mods folder holding both (it feeds missing-content packets,
  not the compile check). `revival-report-draft --providers <RC8 mods>` then drafted READY_FOR_LIVE_TEST (compile-check: 0 errors in
  14 loose scripts, Janino 14/14). Pass the providers through, or fall back to the reference install's `mods/`.
  **Done 2026-11-17.** Both: `revive._provider_roots` now serves revive's scan and `--draft-report` alike (rig, queue,
  `PROVIDER_SOURCES.json`, the reference install's `mods/`), and the draft adds the `--providers` folders. Test:
  `tests/test_revive.py` `test_the_report_draft_resolves_libraries_where_the_scan_does_and_in_named_providers` (fails on the old code).
  Status: DONE 2026-11-17
- 93.37 **The live harness misses the probe mission in a long mission list.** United Aurora Federation adds its own missions; in
  UAF-LIVE-0985a-20261117 combat round 1 started and ended, round 2's line was logged ("hulls 61-86 of 86; restart the mission"), and
  no `combat|START` followed, so the click back into the mission list did not start the probe mission. Read the list from the screen
  before each round's click (as the main menu already is), and re-run UAF's round 2 once fixed.
  SR3-LIVE-0985a-20261117 (Bultach Coalition alone) stopped the same way: round 1 ended at 231.7 s, the game defined round 2 at 234.1 s,
  and no battle followed in the next 220 s. So a long list is not established as the cause.
  **Done 2026-11-17 (95.12(a); the cause is still not shown).** After its clicks each round waits for the probe's `combat|START`
  (`COMBAT_START_TIMEOUT`, 45 s). If none comes it saves `<TESTID>.round<N>-no-start.png` beside the log (`Hands.capture`), clicks
  Continue again for a later round, and plays the mission once more. A second miss ends as LIVE_STUCK at `combat-round-<N>`, with
  "also after one retry" and the screenshot's path. After a battle, Continue now waits for the game's own re-definition of the mission
  (its combat-round line, 1.8 to 2.4 s after END in the 2026-11-17 runs) instead of clicking into the transition. Tests:
  `tests/test_live_run.py` `test_a_restart_that_starts_nothing_is_retried_once_after_a_screenshot`,
  `test_a_mission_that_never_starts_is_stuck_at_its_round_naming_the_retry`,
  `test_a_first_round_that_starts_nothing_is_retried_without_a_continue_click`,
  `test_continue_waits_for_the_game_to_define_the_mission_again` (each fails on the old loop). Screen-reading the list stays open if
  a screenshot shows the click itself misses. Next: re-run UAF and Bultach.
  Status: DONE 2026-11-17
- 93.39 **The second of two combat rounds re-ran the first, so its hulls never fought.** Probe 0.2.13 advanced its round counter on
  every `defineMission`. The game calls that once when a battle ends as well as when the next one starts, so the counter rose twice
  per battle, and with two rounds every second battle was round 1 again. Every two-round live run on Test1 shows it:
  - G1-LIVE3 (Eridani Combine, Scrapyard Armories, Musashi Manufactorum): hulls 61-113 never fought; both battles logged 28 ships;
  - G2 and G2B (Bultach Coalition): hulls 61-105 never fought.
  Runs of one round are unaffected (Tania, KoC, the Sunrider group, Templars). Found 2026-11-17 from the order of the logs' round
  lines: round 1, END, round 2, round 1, START.
  **Done 2026-11-17 (probe 0.3.3).** `MissionDefinition` only reads the counter (`ProbeFiles.currentCombatRound`), and the battle's
  end advances it (`ProbeDone.combatEnded` → `ProbeFiles.advanceCombatRound`); the last-round check uses the round that ended.
  Rebuilt jar: 6 of 54 classes differ, the 3 edited ones and 3 that inline `ProbeLog.VERSION`. `probe-group report` now carries
  `combat_rounds` (`planned`, `started`, `missing`, `missing_hulls`: the round the game defined last before each START) and prints
  a WARN for a round that never started a battle. This is coverage, not a verdict. Tests: `tests/test_probe_group.py`
  `CombatRoundsTests` (G1-LIVE3's and SR3's shapes, 0.3.3's, the report field) and `tests/test_probe_config.py`
  `CombatRoundCounterTests` (source, release copy and both jars). Owner's call: re-run Eridani and Scrapyard (archived 2026-11-17 on
  "archive all") so their round-2 hulls fight, and re-run Bultach before it is recorded.
  An independent review the same day found two problems, fixed in the same PR:
  - `combat_rounds` raised `KeyError` for a round the game never defined (a run stuck or crashed in an earlier round). Such a
    round now shows `?` for its hulls. Test: `test_a_run_stopped_before_a_round_was_defined_names_no_hulls_for_it`.
  - A game that exited while a round loaded was retried, and the retry clicked into the closed window (`RuntimeError`). It now
    ends as LIVE_STUCK "the game exited before the probe mission's battle started", with no retry. Test:
    `test_a_game_that_exits_while_a_round_loads_is_stuck_without_a_retry` (fails on the first version).
  **Live-validated 2026-11-17 on Test1's 0.98.5a-RC7 rig.** In both runs below, the post-battle definition and the restart
  both defined round 2, and `report` showed no combat WARN:
  - G1R-LIVE-0985a-20261117 (Eridani, Musashi and Scrapyard; 113 hulls; JDK 25 direct): round 1 fought hulls 1-60
    (29 ships), round 2 fought hulls 61-113 (53 ships). FATAL 0, MOD-ERROR 0, all three PASS; recorded LIVE_VALIDATED in the
    workspaces. Eridani's and Scrapyard's 2026-11-17 archives predate this run. Owner 2026-11-17: keep them as they are ("No" to
    refreshing them with this run).
  - SR5-LIVE-0985a-20261117 (Bultach Coalition; 105 hulls; Fast Rendering + Prepatcher, 93.42): round 1 fought hulls 1-60
    (30 ships), round 2 fought hulls 61-105 (41 ships). PASS, with the owner's two accepted content-parity ids; recorded
    LIVE_VALIDATED. Archive refused (93.41, 93.44).
  Status: DONE 2026-11-17
- 93.40 **A battle that starts and never ends leaves no evidence.** SR4-LIVE-0985a-20261117 (Bultach Coalition alone, probe
  0.3.3, the first run after 93.39):
  - round 1 was defined at 241.9 s; the probe logged `combat|START` at 244.6 s and battle music started at 245.8 s;
  - the log then stayed silent for six minutes: no ship logged, no END. The run ended LIVE_STUCK at `combat-round-1`.

  SR3 fought the same slice normally. A deployment dialog left open (the battle stays paused) and a frozen game look the same
  in the log.
  **Done 2026-11-17 (evidence only; the cause is not shown).** When no END comes, the harness now saves
  `<TESTID>.round<N>-no-end.png` beside the log and names it in the stuck detail. A game that exited mid-battle is named as
  such, with no screenshot. Tests: `tests/test_live_run.py` `test_a_battle_that_never_ends_leaves_a_screenshot`,
  `test_a_game_that_exits_mid_battle_is_named_and_not_photographed` (both fail on the old driver).
  Next: re-run Bultach and read the screenshot if it stops again. Check that Test1's desktop is idle before a run
  (GetLastInputInfo), since a person using it takes the clicks and key presses.
  The next Bultach run (SR5, with Fast Rendering) fought both rounds, so SR4's stall has not recurred and its cause is unknown.
  Status: DONE 2026-11-17
- 93.41 (S) **A run under Prepatcher records as UNBOUND.**
  - SR5-LIVE-0985a-20261117 passed, but its evidence was REFUSED: "staged inputs drifted during the run: staged files of
    starsector_prepatcher changed since launch".
  - The Prepatcher agent writes `mods/StarsectorPrepatcher/logs/prepatcher.log` while the game runs, so the run manifest's
    staged-input check sees its own mod change. The live result reads UNBOUND and the archive gate refuses.
  - Fix: leave a mod's known runtime output out of the staged fileset (a per-mod ignore list, Prepatcher's `logs/` first),
    or move Prepatcher's log out of the mod folder if `prepatcher.properties` allows it.
  - Then re-record SR5; the run itself needs no repeat.
  **Done 2026-11-17 (code).** `run_manifest.RUNTIME_OUTPUT_DIRS` (`starsector_prepatcher`: `logs`) keeps a mod's own runtime
  output out of that mod's staged hash. Every other mod hashes exactly as before, so older manifests stay valid. SR5's
  manifest hashed the old log, so it cannot be re-recorded under this fix. Bultach needs one re-run once live testing
  resumes (93.44 first). Test: `tests/test_run_manifest.py` `test_a_mods_own_runtime_log_is_not_drift_but_its_payload_is`
  (fails on the old hash).
  Status: DONE 2026-11-17
- 93.42 (M) **Fast Rendering and Prepatcher in every live test, built in.**
  - Owner 2026-11-17: "please copy, send and setup the following with each live test" (StarsectorPrepatcher 0.18.8,
    fast_rendering v1.0.2rc1).
  - Done by hand on Test1:
    - Prepatcher in the rig's `mods/`;
    - Fast Rendering rig-local in `_rig-0985a/fast_rendering/`, because the rig's `starsector-core` is a junction to the
      real install, which stays read-only;
    - `fast_rendering/fr.rig.vmparams`: FR's own file, with absolute agent and classpath paths, logs in the rig, the
      Prepatcher agent last and `ShowMessageBoxOnError` dropped;
    - `run-j25-frpp.bat`;
    - the local live wrappers default to it, and each install gets `--also-enable starsector_prepatcher`;
    - `bridgeforge-state/live-wrappers/setup_frpp.py` re-creates the setup.
  - Observed:
    - FR v1.0.2rc1 loads from the rig-local path (SR5's smoke reached the main menu in 21 s).
    - Prepatcher 0.18.8 refuses RC7 ("Unknown Starsector bytecode namespace; refusing guessed names") and the game runs
      unpatched. Its release notes list RC8, 0.98.5a-RC3 and RC5 only, so RC7 needs a Prepatcher release that knows its
      names.
  - To do in BridgeForge: `java-matrix setup --launcher fr` reads `fr.vmparams` and `fr.jar` from the install's core. It
    should accept a rig-local FR folder, and `probe-group smoke|live` should use the FR + Prepatcher launcher when the rig
    has one (with 95.4's direct start).
  - **Owner 2026-11-22:** parked ("For everything else I will follow your recommendations."): one working rig; parked until a
    new machine or game build.
  **Restated and built 2026-12-24.** The rig runs Fast Rendering v1.0.10 and Prepatcher 0.23.0 on RC10, and `rig-create-test
  --fast-rendering` writes the rig-local launcher. What was left: `probe-group live`, `smoke`, `regress`, `live-queue` and the
  save-reload launch started the plain Java 25 launcher unless `--bat` named the other. Without `--bat` they now start
  `run-j25-frpp.bat` when the rig has it and enables Prepatcher (`rig/default_launcher.py`). `duel` keeps the plain launcher, because
  it measures frame cost against earlier duels. `java-matrix`'s `fr` launcher still reads the install's own files: it compares
  launchers, and is not a live test. `regress` and `live-queue`
  enable Prepatcher in each group themselves; for `live` and `smoke`, `install --also-enable starsector_prepatcher` does it, and
  `live` prints the launcher it starts. Tests: `tests/test_default_launcher.py`. **Seen live the same day** without `--bat`:
  DIAG-AITW-SEEKER-0985a-20261224 started `run-j25-frpp.bat`.
  Status: DONE 2026-12-24 (#391)
- 93.43 (S) **JDK 27 on the rig** (owner asked 2026-11-17 "Should we add java 27?"; recommended; waits while live testing
  is paused).
  - Prepatcher 0.18.8 supports "Java 17 or Java 27+", so the rig's JDK 25 is outside its range.
  - `fr.jar` is compiled for Java 17 (class major 61, no preview), so Fast Rendering runs on 27.
  - Add a rig-local Temurin 27 beside `_rig/jdk-25.0.4.1+1` and a `run-j27-frpp.bat` without `--enable-preview` (nothing needs
    it; 88.24's save crash came with it on a newer JDK).
  - Make one comparison run against JDK 25, then switch, keeping JDK 25 as the fallback.
  **Set up 2026-11-17; the comparison run waits on live testing.**
  - Owner 2026-11-17: "yes you can copy Java 27 from" the `jdk-27+22` folder of White_Legion's RC8 install. It was copied at
    22:32 UTC.
  - At 22:37-22:38 UTC that install's JDK folders changed: `jdk-27+22` was gone, replaced by `jdk-27.0.2+0` and `jdk-28+24`
    (`28-beta`, early access).
  - Owner, the same evening: replace the rig's copy with `jdk-27.0.2+0` ("yes since its newer"). Later the owner will add
    JDK 28 and the Mikohime setup, so both can be tested.

  On Test1:
  - `In operation\_rig\jdk-27.0.2+0`, beside JDK 25, is a copy of that folder: 415 files, each checked against a SHA-256
    manifest after the copy.
    - `java -version` reports `27.0.2-beta`, Temurin-27.0.2+0 (build `27.0.2-beta-ea`, a nightly of 2026-11-14). It is an
      early-access build, not a general release.
    - The first copy, `jdk-27+22` (`27-beta+22-ea`), was moved to `_rig-0985a\_addons\retired\`.
  - `_rig-0985a\fast_rendering\fr.rig.j27.vmparams` is `fr.rig.vmparams` without two flags:
    - `--enable-preview`;
    - `-XX:+UseVectorStubs`, which 27.0.2 refuses and 27+22 accepted. `java_matrix.flags_to_drop` found it.
  - `_rig-0985a\run-j27-frpp.bat` launches it.
    - The live wrappers still default to `run-j25-frpp.bat`; `BF_RIG_BAT=run-j27-frpp.bat` selects JDK 27.
    - `bridgeforge-state/live-wrappers/setup_j27.py [JDK folder]` re-creates both files.
  - BridgeForge's own tools still use JDK 25: `java_toolchain.find_jdk` takes the first `In operation\_rig\jdk-*` by name, and
    `jdk-25.0.4.1+1` sorts first.
  - **Owner 2026-11-22:** the comparison run is skipped until a Prepatcher release supports RC7 ("For everything else I will
    follow your recommendations.").
  **Closed 2026-12-25 (owner 2026-12-25: "yes to all").** The owner plays on Java 28 with Mikohime, which 98.21 covers.
  Status: CLOSED (superseded by 98.21, owner 2026-12-25)
- 93.44 (S) **Bultach's archive: an unexplained `star_gen_data.csv`.** `audit-shipped` lists
  `data/campaign/procgen/star_gen_data.csv` as added and UNEXPLAINED (not in the original). Find the step that added it (the
  RC7 revive's records, an escalation, or a hand edit) and explain it from that record. Then re-record SR5 (after 93.41) and
  archive on the owner's "archive all".
  **Done 2026-11-17 (tooling).** The record exists: Bultach's escalation ledger has
  `{"finding": "procgen-star-row-missing", "files": ["data/campaign/procgen/star_gen_data.csv"], "runner": "fixer", "outcome":
  "APPLIED"}`. The fixer added the `bt_divine_star` row that the mod's planets.json star and campaign code need. The
  shipped-copy audit read only a ledger entry's single `file`, never a fixer run's `files` list; KoC's moved work files had
  the same shape. `live_trust._recorded_changes` now reads both, explaining a fixer entry as
  "fixer <finding> (escalation ledger)", and it skips ledger lines that are not objects (the old code raised on them). Test:
  `tests/test_live_trust.py` `test_a_fixer_run_in_the_escalation_ledger_explains_the_files_it_lists` (fails on the old
  reader). Bultach's archive now waits only on its re-run (93.41).
  Status: DONE 2026-11-17
- 93.45 (S) **A jar entry's name reached javap's JVM as an option.** Found 2026-11-17 while batching javap for 96.5 P1.
  - **Where:** `settings_keys.jar_reads` (the settings-key check) and `procgen_args.jar_suspects` (the procgen-argument check)
    gave javap each selected class as `entry[:-6].replace("/", ".")`.
  - **The problem:** javap's launcher reads an argument starting with `-J` as a JVM option, wherever it stands. So a mod's
    jar could put any JVM option on the command line, including ones that load an agent or run a command.
  - **Shown with a harmless option:** a jar whose entry `-J-version.class` holds the SettingsAPI marker made the JVM print its
    version instead of running javap (JDK 25). javap also reads `@file` as an argument file, `x.class` as a path and `a:b` as
    a URL.
  - **Reach:** a scan runs javap whenever `find_jdk` finds a JDK, which is always the case on both machines. Both call sites
    came with items 34.34-34.36 (2026-10-04), so the published v0.4.0 has the problem, and v0.2.0 does not.

  **Done 2026-11-17.** `zipsafe.javap_class_name` returns an entry's class name only when it is a plain binary name: ASCII
  letters, digits, `_` and `$`, separated by single dots, and not ending in `.class`. Both walks skip any other entry.
  Tests: `tests/test_untrusted_input.py` `JavapClassNameTests`:
  - the name rule, including U+FF0D, which reached javap as "?" on cp1252;
  - both walks give javap only `a.B` from a jar full of hostile names.

  Each test fails with its guard removed (mutation-checked).
  Status: DONE 2026-11-17
- 93.46 (S) **A line break in a mod's jar path reached javac's argument file, and javac ran the mod's annotation
  processor.** Found 2026-11-17 by the independent security review of 93.45. Reproduced with the real
  `compile_check.compile_loose_scripts` on JDK 25.0.5.
  - **Where:** two pieces of code combined:
    - `java_toolchain._mod_jars` kept any mod_info.json `"jars"` entry whose joined path passed `is_file()`;
    - `run_javac` and `build.run_compile` wrote each argument quoted into a javac `@` file, escaping only `\` and `"`.
  - **The problem:** javac's argument-file reader ends a token at a line break, even inside quotes.
    - The entry `"x\n-proc:full\n-Afoo=/../jars/lib.jar"` passed `is_file()` on Windows, because the `..` cancels the
      line-break component.
    - It put `-proc:full` on the command line after the default `-proc:none`.
    - compile-check then ran an annotation processor from the mod's own jar: the test processor wrote its marker file, and
      compile-check reported PASS.
  - **Reach:** everything that assembles a mod's classpath:
    - compile-check, so also `scan --compile-check`, the portfolio worker, `corpus-recheck` and the revival report draft;
    - `patch-jar-class` and `rebuild-jar`;
    - a declared dependency's mod_info.json.
  - **Related:** on Linux a `.java` or jar file name may hold a line break itself. `build` and the probe's javac runner
    passed no `-proc:none`, so a JDK 17 or 21 javac would run a processor that a classpath jar declares (the probe's classpath
    holds MagicLib, the raid check's Nexerelin).

  **Done 2026-11-17.**
  - `java_toolchain.javac_argument_line` writes one argument-file line and refuses (ValueError) an argument with a line
    break. `run_javac` and `build.run_compile` use it before writing anything.
  - `_mod_jars` leaves out a declared or found jar whose path holds a control character.
  - `build-plan` writes `-proc:none` into the javac command. `run_compile` adds it to an older profile that names no `-proc:`
    option, and the probe's `_run_javac` passes it too.

  Tests: `tests/test_untrusted_input.py` `JavacArgumentFileTests`:
  - the line rule;
  - both writers refuse before starting javac;
  - `_mod_jars` leaves the entry out;
  - `build` turns processing off, also for an older profile, and so does the probe build;
  - the reviewer's case end to end, which ran the processor before the fix.

  Each guard's test fails with the guard removed (mutation-checked).
  Status: DONE 2026-11-17
- 93.47 (S) **A mod's id reached cmd.exe and PowerShell.** Found 2026-11-17 by the security review of 93.45, which ran an
  injected command through each in a copy of the code; the flow was then confirmed in the source.
  - **Where:** `mass_test` named each boot's log `mass-<mod id>`, taken from the mod's mod_info.json. Through `java_matrix`
    and `boot_test` that name reached:
    - `launch.command_line`, which builds the raw `cmd.exe /c ""bat" > "log" 2> "err""` line. An id such as
      `x" & <command> & rem ` runs the command;
    - the window watcher's screenshot path, written into a PowerShell single-quoted string that doubled only `'`.
      PowerShell also ends such a string at U+2018-U+201B.
  - **Reach:** `mass-test` over archives in `Done/`. Every other launch passes a test id from the command line.

  **Done 2026-11-17.**
  - `mass_test.log_name_for` keeps only ASCII letters, digits, `.`, `_` and `-` of the id.
  - `launch.command_line` refuses a path holding `"`, `%`, `!` or a control character. These are what cmd.exe acts on inside
    the quotes.
  - `window_watch.save_screenshot` and `game_click.capture_client` give PowerShell the path in an environment variable
    (`BF_IMAGE_PATH`), never inside the script.

  Tests: `tests/test_command_line_names.py`:
  - the launch line refuses such paths;
  - `start_game` starts nothing;
  - a hostile id becomes a plain log name;
  - both screenshot scripts carry no path.

  All 5 fail on the old code.
  Status: DONE 2026-11-17
- 93.48 (S) **`src-to-jar` could write a mod's bytes over any existing file.** A lead from the 93.45 security review,
  reproduced 2026-11-17.
  - **Where:** `src_to_jar.prove_authoritative` compares the jar's classes with those the original sources compile to. It
    wrote each shipped inner class to `<scratch>/shipped/<entry name>`, checking only that `<scratch>/ref/<entry name>`
    existed. Both paths climb out by the same number of `..`.
  - **With `/` separators,** javac refused the jar ("cannot access data.scripts": Java's zip reader rejects `..` parts), so
    the proof stopped before writing.
  - **Stored with backslashes** (`data/scripts/Spawner$\..\..\..\..\..\..\victim.class`), the entry is a plain file name to
    javac, which compiled. Python's zipfile on Windows reads `\` as `/`, so the write left the scratch folder and replaced
    an existing file with the entry's bytes. The proof reported no problem.
  - **Reach:** `src-to-jar` on a mod whose jar ships such an entry. Any existing file the user can write, at a guessable
    place relative to the temp folder, was in reach, such as BridgeForge's cached helper classes there, which it runs
    later.

  **Done 2026-11-17.**
  - `_class_entries` counts only entries with a plain binary class name (`zipsafe.javap_class_name`).
  - The write loop also refuses a path that resolves outside the scratch folder.

  Tests: `tests/test_src_to_jar.py`:
  - `test_a_jar_entry_cannot_write_outside_the_proofs_folder`: the backslash entry, end to end;
  - `test_the_proof_writes_nothing_outside_its_folder_even_past_the_name_filter`: the second guard alone;
  - `test_only_plain_class_entries_are_read_for_the_proof`.

  Each fails with its guard removed. The first failed on the old code with `b'hostile bytes' != b'untouched'`.
  The review's other leads, read 2026-11-17:
  - `research_decompile` already refuses `..` and `:` in entry names, and on Windows zipfile turns `\` into `/` before
    that check;
  - `corpus-index` checks 7-Zip members, and `corpus_releases` extracts them into memory;
  - `sibling-assets` refuses `..`, and its escape cases copy a file onto itself;
  - `delegate-method` takes its class names from the user's own spec.
  Status: DONE 2026-11-17
- 93.49 (S/M) **A probe battle can stall, so its round never ends.** SR6-LIVE-0985a-20261117 (Bultach Coalition, probe 0.3.3,
  Fast Rendering + Prepatcher, JDK 25, the setup SR5 passed with) ended LIVE_STUCK at `combat-round-1`.
  - **Timeline:** round 1 started at 203.6 s. For about 100 s after that the log shows only repeated LunaLib settings errors
    (shaderLib's `enableFullExplosionEffects`), then nothing until the harness gave up.
  - **93.40's screenshot** (`SR6-LIVE-0985a-20261117.round1-no-end.png`) shows the game running, not frozen. The HUD says
    "NO ENEMY PRESENCE" and "SHUTTLE READY FOR COMMAND TRANSFER": the player's flagship is gone, and no enemy is near.
  - **Coverage:** `report` showed FATAL 0 and MOD-ERROR 0, with ORK PASS and the owner's two accepted ids, but round 2's hulls
    (61-105) never fought. The run was not recorded.
  - **Reading:** nothing in the probe mission ends a battle whose remaining ships never meet. This is likely what SR4 hit
    too (93.40). Which ships were left is not shown; the log does not name them.
  - **Proposal:** the probe's combat plugin ends a battle after a quiet spell (no hull damaged or destroyed for N seconds).
    It logs `combat|END` with the reason and the ships still alive per side, so the run goes on to the next round; `report`
    shows such a round as fought with a WARN. This needs probe 0.3.4 and a live run.
  **Closed 2026-11-22: the reading was wrong; nothing to build in the probe.**
  - **The probe already ends every battle:** it ends combat once `combatSeconds` of running combat have passed
    (`DEFAULT_COMBAT_SECONDS` 60).
  - **SR6's own log shows the cause:**
    - combat START at 203.6 s;
    - the first ship deployed at 268.0 s (about 64 s paused: the unpause press was lost);
    - the log ends at 304.7 s, about 37 s into running combat, before the probe's 60 s were up.
  - **So the harness gave up first.** Its combat wait was too short for a lost press plus a round. 93.62 (Done
    2026-11-19) fixed exactly that: `combat_wait()` is 255 s, covering two 90 s unpause retries and a round.
  - **What this item proposed:** a quiet-spell end would only have added a second clock. The early-end lines it asked for
    (why the battle ended, who was left) come with 96.13's probe 0.3.4.
  - **Live 2026-11-22:** see 96.13: P034-TANIA-20261122 and P034-BULTACH-20261122 ended every battle with `combat-end` reason
    `time`.
  Status: CLOSED (the reading was wrong; nothing to build in the probe, 2026-11-22)
- 93.50 (S) **A vanished game window ends a live run with an exception.** SR7-LIVE-0985a-20261117 (Bultach again, after SR6)
  passed its smoke. Then, during New Game:
  - the game read the newest save (log line 30197 at 120.4 s: `Reading save data from [..\saves\save_HekaWillis_...]`,
    written by SR6);
  - the log then ends with the JVM's code-cache summary; there is no hs_err file, and `windows.txt` lists no dialog;
  - the harness raised `RuntimeError: the game window is gone` from `new_game`'s click, with no verdict.
  - **Two parts:**
    - The harness should end any stage whose window is gone as LIVE_STUCK, naming the stage and the log's last lines, as
      93.37 does for a battle.
    - Why a save was read during New Game is not shown. The rig's `saves/` held 14 saves from the day's runs, and
      `probe-group install` leaves them. Moving the rig's saves aside before each run would make every run start the same
      way.
  **Done 2026-11-22.**
  - **The window:** `real_hands` raises `GameWindowGone` (still a `RuntimeError`, in `bridgeforge/live/window_gone.py`),
    and `drive` turns it into LIVE_STUCK at the stage in progress (`new-game`, `leave-campaign` or `combat-round-N`; the
    stages between only wait on the log, which reports a game that exited). The verdict quotes the log's last three lines.
    The reload's own driver (`save_reload_run.drive_reload`) does the same since 88.19/88.22.
  - **The saves:** `probe-group install` moves the rig's `saves/save_*` folders into `<rig>/_saves-moved/<UTC time>/`,
    never deleting one, and says so.
    - `saves/common` (the probe's config and marker) stays.
    - A `saves` folder that is a junction or link is the owner's, so it is left alone and reported.
    - `--keep-saves` keeps them. `live-queue` and `regress` always move them.
    - Only `save_*` folders move: a `save_*` file, or a `save_*` entry that is a link, stays.
    - It moves at install only: a save-reload run's reload still finds the save its first launch wrote.
  - **Tests:**
    - `tests/test_live_run.py`: the window vanishing at New Game (the log's last line quoted), while leaving the campaign,
      and at the first and second battles' deploy; `detail` quoting exactly the last three lines, and an empty log;
    - `tests/test_probe_group.py`: saves moved and `common` kept, `--keep-saves`, a linked `saves` left alone, only real
      save folders moved, two batches in one second kept apart.
  - **Mutation-checked** with `mutate_batch.py`: 10 mutants, all caught after a passing baseline.
  - Not covered by a test: that `real_hands` raises `GameWindowGone`, because it needs a real game window.
  Status: DONE 2026-11-22
- 93.58 (S) **The display goes dark mid-run.** Test1's power plan turns the display off after 180 s without input
  (`powercfg` VIDEOIDLE 0xb4, read 2026-11-19). The 96.2 runs P962KR and P962KR2 (Kadur Remnant) reached the campaign, then the
  harness's Escape and menu clicks never reached the game: LIVE_STUCK at the first combat round, the log silent after the
  probe's checks. P962KR3 passed with a background process holding the display on.
  **Done 2026-11-19.** `live_run` holds the display and system on for the whole run (`live/display_awake.py`,
  `SetThreadExecutionState` with ES_DISPLAY_REQUIRED, reset to the plan's timeouts afterwards; a no-op off Windows).
  This is the likely cause, not a proven one: Broken Star still stalled at the same step with the display held on
  (P962BS4), so that one has another cause, under 96.2. Tests: `tests/test_display_awake.py` (held inside and released
  after, also on error; nothing released when nothing was held; `live_run` holds it around the game; Windows accepts the
  request).
  Status: DONE 2026-11-19
- 93.59 (S) **The harness leaves the campaign while the probe saves.** With `--save-after-checks` the probe calls `cmdSave()`
  right after its first `campaign END`, and the harness pressed Escape about a second after that line. From END to the probe's
  `save|campaign|cmdSave returned true`: P962KR3 (Kadur Remnant, passed) 2.3 s; P962BS4 (Broken Star) 27.8 s and P962YC2
  (YunruCore, display held on by 93.58) 20.3 s, both LIVE_STUCK at combat round 1 with the game still on the campaign map and
  the fleet moved by the Exit click (screenshot `P962YC2-...round1-no-start.png`). The keys and clicks sent during the save
  were lost. P962KR and P962KR2 (93.58) may have been the same.
  **Done 2026-11-19.** When the rig's probe config has `save_after_checks: true` (`live_run.probe_saves_after_checks`), `drive`
  waits up to 180 s for the probe's save line (INFO or FAIL), settles 3 s, then leaves the campaign; stage `probe-saved`. No
  line: LIVE_STUCK at `probe-save`, with nothing pressed. Tests: `tests/test_live_run.py` (a fake game that loses input during
  the save: the run waits and loses nothing; without the wait the Escape is lost; a save that never reports is stuck at
  probe-save; the config flag read strictly). Without the wait two tests fail (mutation-checked). Live confirmation: the
  YunruCore and Broken Star re-runs on Test1 (96.2).
  Confirmed live 2026-11-19: P962VY (Vayra's Sector, YunruCore), P962BS5/BS6 (Broken Star) and P962NC (Neutrino) all
  reached `probe-saved` before `combat-1` and ended LIVE_DONE.
  Status: DONE 2026-11-19
- 93.60 (S) **GraphicsLib's cache read as drift.** P962NC-LIVE-0985a-20261119 (Neutrino Corporation, PASS) was refused at
  record: "staged files of shaderLib changed since launch". GraphicsLib 1.12.1 writes generated normal maps into its own
  `cache/` while the game runs: 182 files, all under `cache/`, dated during the run. The same class as Prepatcher's
  `logs/` (93.41).
  **Done 2026-11-19.** `run_manifest.RUNTIME_OUTPUT_DIRS` gains `"shaderLib": ("cache",)`, so `cache/` stays out of
  GraphicsLib's staged hash. Any other change to GraphicsLib is still drift. Tests: `tests/test_run_manifest.py`: a cache
  file written during the run is not drift, a changed shader is. Without the entry the test fails (mutation-checked). Live
  confirmation: the Neutrino re-run on Test1 (96.2).
  Status: DONE 2026-11-19
- 93.51 (S) **Two lower-risk leads from the 93.45 security review,** read 2026-11-17, not yet fixed:
  - BridgeForge's helper classes are cached in the temp folder and reused without a check (`bytecode.py`, `java_ast.py`,
    `delegate_method.py`). On a shared POSIX `/tmp` another local user could plant one. Windows' temp folder is per user.
  - `decompiler-review --execute` with a `.bat` adapter: Python quotes an argument only when it holds a space, so an input
    path without spaces reaches cmd.exe unquoted, and an `&` in it would act. The owner's paths all hold spaces.

  **Done 2026-11-19.**
  - `bridgeforge/bytecode/helper_cache.py` gives the four compiled helpers (AST, bytecode, bytecode rewrite, delegate
    method) one private folder per user, `<temp>/bridgeforge-helpers-<uid or user>/<kind>/<digest>`. On POSIX it is
    created with mode 0700 and refused when it is a link, another user's, or open to others; Windows' temp folder is
    already per user. The helpers recompile once into the new folder. An unsafe folder raises the caller's own
    `AstUnavailable`/`BytecodeUnavailable`, so a scan degrades as it does without a JDK instead of ending.
  - `decompiler-review --execute` with a `.bat` or `.cmd` adapter (a trailing dot or space included, which Windows strips)
    refuses any argument, the adapter's own path included, holding `& | < > ^ " % !` or a control character, before
    anything runs. An `.exe` adapter is not run through cmd.exe and is unchanged.
  Tests: `tests/test_security_93_51.py` (the per-user root, 0700 on POSIX; another user's, an open and a linked folder
  refused, faked so they run on Windows too, plus a real symlink and a real 0755 folder on POSIX; every helper uses it;
  an unsafe folder is the caller's unavailable error; every metacharacter refused in any argument without running;
  a plain path and an `.exe` adapter still run). Removing either check fails its tests. An independent security review
  found both holes closed; its points (the scan-ending error, the message, the trailing dot, more tests) are taken.
  Status: DONE 2026-11-19
- 93.61 (S) **`descriptions draft` crashed on a CSV row with extra cells.** Station Augments' 96.2 port (owner 2026-11-19:
  "Accept 1-3, draft descriptions") stopped with `AttributeError: 'list' object has no attribute 'strip'` in
  `sibling_assets._read_rows`: a sibling mod's descriptions.csv had a row with more cells than its header, which
  `csv.DictReader` puts in a list under the None key.
  **Done 2026-11-19.** `_read_rows` keeps only named columns and reads a missing cell as blank. Cells past the header are
  not part of the row the game reads, the rule `gene.py` already follows for CSV members. Tests:
  `tests/test_descriptions_draft.py` (a row with extra cells and a short row are read, trimmed). Without the fix the test
  errors as above.
  Status: DONE 2026-11-19
- 93.62 (S) **The combat wait was shorter than its own retries plus a round.** SA-SR2-20261119 (Station Augments' 96.2
  save-reload gate) ended LIVE_STUCK at combat-round-1, "no 'combat END' probe line after the probe mission started"; the
  screenshot `SA-SR2-20261119.round1-no-end.png` showed the mission list. `wait_for_combat_end` presses SPACE again after
  each silent 90 s (`COMBAT_UNPAUSE_RETRY`), but `drive` waited a flat 240 s. The press after deploying and the 90 s retry
  were lost; the 180 s retry started the round; its running time, about 62 s (SA-SR-20261119's round took 168 s wall for
  about 62 s of running combat), ended near 242 s, after the wait. Combat START was at 329.2 s and no END was logged
  before the harness gave up.
  **Done 2026-11-19.** `drive`'s combat wait defaults to `combat_wait()`: `(COMBAT_UNPAUSE_TRIES - 1) *
  COMBAT_UNPAUSE_RETRY + COMBAT_ROUND_SECONDS`, which is 2 x 90 + 75 = 255 s (a round is about 60 s once unpaused, 3,596
  frames, plus margin). It is read at call time, so the constants decide it. Tests: `tests/test_live_run.py`: `FakeGame`
  loses SPACE presses (`lost_spaces`) and runs a round for a time (`round_seconds`). With the default wait a run whose
  third press starts the round is LIVE_DONE, with three presses. A wait shorter than the retries plus a round is
  LIVE_STUCK at combat-round-1, as SA-SR2 was. `combat_wait()` is 255 s and exceeds 180 + 62 s.
  Status: DONE 2026-11-19
- 93.63 (S) **The save-reload hint named a command that does not exist.** After SA-SR3-20261119's reload, `probe-group live
  --save-reload` printed "Next: bridgeforge run-manifest evaluate for SA-SR3-20261119-reload"; `run-manifest` has only
  `prepare`, `release` and `check`, so it failed with "invalid choice: 'evaluate'". The same name stood in
  `save_reload_run.py`, `save_upgrade.py` (`--fingerprint-record` help) and `probe-mod/README.md`. The reload's only diff,
  `systems` (galatia 285 to 243 entities), is the RC8-41 shape, and nothing said so.
  **Done 2026-11-19.** `cmd_probe_group.reload_next_step` prints `run-manifest check "<rig>" <id>-reload --json`, and when
  `systems` is the only differing section it points at RC8-41. The other mentions now say `run-manifest check`. Tests:
  `tests/test_probe_group.py` `ReloadNextStepTests`: the hinted command parses with the real CLI parser (`check`, the reload
  run id, `--json`), and only a lone `systems` diff names RC8-41.
  Status: DONE 2026-11-19
- 93.65 (S) **The probe report passed a member the game never loaded.** P1B-CAR-20261120 booted P1's gene carrier on Test1:
  LIVE_DONE, report PASS, `run-manifest check` ACCEPTABLE. But at 607 ms the game had logged `ModManager - Error loading mod
  from [..\mods\P1-carrier]` and `JSONObject["description"] not found.` RC7 skipped the mod and ran vanilla plus the probe,
  and the carrier's probe config had no content ids to miss, so the PASS was vacuous. The carrier's mod_info lacked
  `description`, which RC7's `ModManager.loadModSpec` reads with `getString` (javap; RC8_BEHAVIOUR RC8-45).
  **Done 2026-11-20.**
  - `probe_record.mod_load_failures` reads each `Error loading mod from [...]` and its reason. `group_report` fails a member
    whose rig folder it names (`mod-load|<folder>|<reason>`); another enabled mod that did not load is the group's, which
    makes the members UNCLEAR. A folder that is not enabled is left out: RC7 reads every folder's mod_info, and
    LOBSTER-SUB-20261120 logged the disabled old carrier's failure too.
  - `proof.build_carrier` writes `description` and `author`.
  - A sweep of all 573 rig logs on Test1 found no other load failure, so no earlier validation passed a mod that never loaded.
  - Tests: `tests/test_probe_group.py` (a member that did not load fails, a library that did not load is the group's);
    `tests/test_gene_star_system.py` (the carrier's mod_info has `id`, `name` and `description`). Mutation-checked: 2
    mutants, both killed.
  **P1's carrier boot, re-run 2026-11-22 (owner: "live test in-between"):**
  - **P1B-CAR2-20261122:** LIVE_STUCK at main-menu. The game was still loading textures at 212 s: 438 in about 130 s,
    against P1B-SUB2's 2,697 in 98 s. Windows Search indexing was the busiest process on Test1 (not proven the cause).
  - **P1B-CAR3-20261122,** the same install with `--menu-timeout 600`: LIVE_DONE.
    - The carrier loaded (no `Error loading mod`), and the hull mod script `data.hullmods.sa_lobster_tanks` compiled.
    - `report`: FATAL 0, MOD-ERROR 0, member PASS. `run-manifest check`: ACCEPTABLE. Not recorded: a gene boot run.
    - This boot proves the carrier loads and its hull mod compiles. No ship fought with the hull mod: the filler
      ships fought.
  - **P1's boot halves are both done:** this one, and the subtraction boot, BLOCKED_BY_DEPENDENT, which the owner ruled
    the expected outcome on 2026-11-20.
  Status: DONE 2026-11-20
- 93.66 (M) **Every ship fights, hidden or not** (owner 2026-11-22: "I want to be able to test all ships hidden or not").
  - **Measured first** (BridgeForge's own selection, read-only, five revived mods):
    - every deployable hull with a variant file already fought, hidden or restricted tags included (UAF 34 of 47 tagged,
      Bultach 49 of 72; the rest are modules or fighters);
    - **skins never fought:** they are not in `ship_data.csv` (Navarchy of Tania has two, with variants);
    - **a hull with no variant file never fought:** UAF 7, Bultach 3, Sunrider 1;
    - only one variant per hull fights (UAF has 147 more): not changed here.
  - **Evidence:** RC7's own code builds `<hullId>_Hull` variant ids for any hull, a skin included (`starfarer.api.zip`,
    2026-11-22): `CodexDataV2` (`spec.getHullId() + "_Hull"`), `CustomProductionContract`
    (`addFleetMember(getSpecId() + "_Hull")`) and `BaseSubmarketPlugin`.
  **Done 2026-11-22 (code; live proof with the first probe 0.3.4 run).**
  - **Skins:** `probe_config._skin_hulls` adds every `data/hulls/**/*.skin` whose base hull is deployable, or not one of
    the mod's own (a vanilla base). A skin of the mod's own module, fighter or wreck stays out (PRB-FIGHTER-01).
  - **Hulls with no variant** fight unarmed as `<id>_Hull`, listed in `hulls_empty_variant`; `hulls_skipped_no_variant`
    stays empty.
  - **Coverage on the five mods:** Tania 13 -> 15, UAF 86 -> 93, Bultach 105 -> 108, Sunrider 22 -> 24, Eridani 17.
  - **Tests:** `tests/test_probe_config.py`:
    - a hull without a variant fights as `<id>_Hull`;
    - skins fight, with their own variant or `<id>_Hull`, unless the base is the mod's module or fighter.

    The probe contract lists `hulls_empty_variant` as Python-only. Mutation-checked: 5 mutants, all caught.
  - **Review of #217:**
    - **Substitution check:** `content_ship_hulls` covers the deployable list too, so a skin's variant gets the check
      for a ship swapped for a default hull.
    - **Fighter and module skins stay out:** a skin a wing flies (`wing_data.csv`), or that another variant mounts as
      a module, stays out whatever its base. A vanilla fighter's skin is not one of the mod's hulls, so only its use
      shows it.
    - **Skin chains:** a skin of a skin is judged by its first real base.
    - **Tests and coverage:** 3 more mutants, all caught. Coverage on the five mods is unchanged.
  - **Left:**
    - fighting every variant, not only the first, would mean more rounds; the owner's call;
    - modules fight only attached to their parent;
    - code-built fleets of hidden factions stay 93.30's scenario testbed, which the owner un-parked on 2026-11-22.
  - **Live 2026-11-22:** same runs (probe 0.3.4). Tania deployed 14 of 15 planned hulls (`tania_wader_main` did not). Bultach
    deployed 67 of 108, none of its three empty-variant hulls (`ork_aithris`, `ork_sgoltadh`, `ork_sledgehammer`). No
    `addToFleet` failure for any hull. The pass condition (every planned hull deploys) is not met; the cause is 93.67, not
    the config.
  - **Live 2026-11-22, probe 0.3.5 (P035-BULTACH-20261122): `<id>_Hull` proven.** `ork_sgoltadh` logged `combat-deployment`.
    No `.variant` file in the mod names that hull, and no variant lists one as a module, so only `ork_sgoltadh_Hull` could
    field it (RC8_BEHAVIOUR RC8-48). The other two empty-variant hulls stayed in reserve (93.67).
  **Done 2026-11-23: the pass condition is met with probe 0.3.6 (93.67, 93.68).** P036-BULTACH-20261123 and
  P036-TANIA-20261123 on Test1's RC7 rig: every planned hull, hidden or not, logged `combat-deployment`.
  Status: DONE 2026-11-22
- 93.67 (M) **Reserves never deploy before a probe battle's 60 s end, so not every planned hull fights.**
  P034-BULTACH-20261122 (Test1, RC7 rig, probe 0.3.4) had 108 planned hulls in 2 rounds of 60 (30 a side). Every one was
  added to a fleet with no `addToFleet` failure, but only 67 logged `combat-deployment`. Round 1 deployed 34 ships (modules
  included), all in its first 1.6 s, and no more. Round 2 deployed 41, the last at 53 s, as losses freed deployment points.
  Both battles ended `reason=time` at 60 s with ships still in reserve. P034-TANIA-20261122: 14 of 15 (`tania_wader_main`
  stayed in reserve). None of Bultach's three `<id>_Hull` hulls deployed, so the RC8_BEHAVIOUR row for `_Hull` waits for this
  item. The limit predates 93.66, which made it visible. **Proposed fix:** once both sides are seen, raise each side's
  deployment limit with `CombatFleetManagerAPI.modifyFlatMax(String, int)` so the game's own deployment brings every reserve
  in; failing that, spawn the reserves (`getReservesCopy()`, `spawnFleetMember(FleetMemberAPI, Vector2f, float, float)`).
  javap of RC7's starfarer.api.jar (2026-11-22) shows all three, and `SettingsAPI.getBattleSize()`. Pass condition: a
  `combat-deployment` line for every planned hull.
  **Built 2026-11-22, probe 0.3.5; open until a live run passes.**
  - **`BfProbeCombatPlugin`:**
    - It raises each side's limit by 100000 through `modifyFlatMax("bf_probe_deploy_all", ...)` twice: at `init()`, before
      the opening deployment, and when both sides are first seen.
    - Each raise logs `combat-deploy-limit|INFO|owner=N|at <when>: max A -> B curr=C reserves=R`, so the live run shows which
      raise brought the reserves in.
    - At the end, `combat-reserves|WARN|owner=N|never deployed: <hull ids>` lists what stayed in reserve
      (`FleetMemberAPI.getHullId()`, javap RC7).
    - Rebuilt with `build-probe-mod` against RC7 (54 classes, class version 61); release copy 0.3.5.
    - If the raised limit does not bring the reserves in, the fallback is to spawn them.
  - **The report:** `probe_record.combat_undeployed` lists the planned hulls (the config's `hulls`) with no
    `combat-deployment` line, and `probe-group report` prints `WARN combat: N of M planned hulls never deployed`. Coverage
    is reported, not a verdict. Tests: `tests/test_probe_group.py` `CombatUndeployedTests`; mutation-checked, 4 mutants,
    all caught.
  - **Independent review:** no critical finding. Fixed:
    - the new combat-plugin calls were unguarded, so an exception would have been a Fatal dialog, or a battle with no END
      from `finish()`; both helpers now catch everything and log it, as `trackLaunches` does;
    - a ship first seen on the battle's last frame got no deployment line; `finish()` now logs new ships first;
    - a hull listed twice in `hulls` counted twice;
    - the WARN line now also names a round that never started, and has a test.
  - **Live 2026-11-22, probe 0.3.5 (P035-TANIA-20261122, P035-BULTACH-20261122 on Test1's RC7 rig): not passed.** Both
    LIVE_DONE; every battle ended `reason=time` at 60 s; report FATAL 0, members PASS, manifest ACCEPTABLE.
    - **Coverage:** Bultach 59 of 108 planned hulls deployed, Tania 14 of 15. Tania's owner 0 emptied its reserves; owner
      1 kept `tania_wader_main`. Bultach's sides kept ships on both sides in both rounds.
    - **The raise did not persist.** At init the limit rose (`max 202 -> 100202`). When both sides were first seen, the
      second line read `max 202 -> 100202` again: the raise made at init was gone by then, so the opening deployment ran
      under the original limit. Whether the limit is what keeps the rest in reserve is unknown.
    - Round 2's "owner 1 at 120 of 299" was read with 23 of 24 still in reserve, while deployment was probably still under
      way. It does not show the AI holding ships back.
    - **Ship sections:** 32 of Bultach's 108 planned hulls are sections, hulls of a variant another variant lists under
      `modules`. Of the 49 that never deployed, 10 are sections and 39 are ships.
      - A section fights with its parent, yet the plan gives it a standalone fleet slot, and it may never deploy alone.
    - **Next (probe 0.3.6):**
      - spawn what is still in reserve (`spawnFleetMember`), and check that a spawned member leaves the reserves, so it
        cannot deploy twice;
      - log `getMaxStrength()` in the end line;
      - plan a section through its parent, and count it deployed when its parent deployed.
  **Built 2026-11-23, probe 0.3.6; open until a live run passes.**
  - **`BfProbeCombatPlugin`:** 5 s after both sides are first seen, once the opening deployment is done, it spawns what
    is still in reserve with `CombatFleetManagerAPI.spawnFleetMember`.
    - The spawned ships go in a spread line on each side's half of the map (`CombatEngineAPI.getMapWidth/getMapHeight`).
    - A member still in reserve after its spawn is removed by the probe (`removeFromReserves`), so it cannot deploy twice.
    - `combat-reserves-spawn` counts spawned and removed members and gives the maximum strength; the end line
      (`combat-reserves`) gives it too.
    - javap of RC7's `starfarer.api.jar`, 2026-11-23. The calls are guarded like the other helpers.
  - The 0.3.5 raise stays: its lines show whether the game ever keeps it.
  - **Independent review:** no critical finding. Fixed:
    - all spawns in one frame could stall past the runaway limit and end the round, so they are planned once and made 4
      per frame, and a spawn frame is not metered as slow;
    - a spawn that returns null leaves the member in reserve, and the line names its hull;
    - the plan line gives the first spawn position and facing, so the next run shows the sides' convention.
  - Rebuilt with `build-probe-mod` against RC7 (55 classes, class version 61); release copy 0.3.6.
  **Done 2026-11-23: passed live.** P036-BULTACH-20261123 and P036-TANIA-20261123 (Test1, RC7 rig, probe 0.3.6), both
  LIVE_DONE:
    - Bultach: 108 of 108 planned hulls logged `combat-deployment`, its 5 sections (through their parents) and its three
      empty-variant hulls included. No hull deployed twice in a round. The spawns brought 30 ships in round 1 and 18 in
      round 2. The worst frame was 660 ms, under the 2,000 ms runaway limit.
    - Tania: 15 of 15; `tania_wader_main` came in by spawn.
    - Every battle ended `reason=time` at 60 s; report FATAL 0, MOD-ERROR 0, members PASS.
    - "removed from reserves by the probe 0" every time: `spawnFleetMember` takes the member out of the reserves itself
      (RC8_BEHAVIOUR RC8-50).
  Status: DONE 2026-11-23
- 93.68 (S) **A ship section takes a standalone slot in the probe plan.** See 93.67's live result: 32 of Bultach's 108
  planned hulls are sections other variants list under `modules`. Plan them through their parent (the parent's variant
  brings them), and judge their coverage by the parent's deployment.
  **Built 2026-11-23 with probe 0.3.6.**
  - A hull that the variant the plan deploys for its parent lists under `modules` stays in `hulls`, so the content check
    still covers its spec. It gets no fleet slot (no entry in `variants`); `hulls_sections` lists it, and group configs
    keep the list. Review of 0.3.6: a parent deployed through a variant without modules leaves its section a ship of its
    own (`test_a_section_whose_parent_deploys_without_modules_keeps_its_own_slot`).
  - The probe logs every ship it sees, modules included, so a section logs its deployment when its parent's ship appears,
    and the report's undeployed list then leaves it out.
  - Tests: `tests/test_probe_config.py` `test_a_ship_section_is_checked_but_fights_only_with_its_parent`;
    `tests/test_probe_group.py` `MergedHullListsTests`; `test_probe_contract` (`hulls_sections` is Python-only).
  - Mutation-checked: 4 mutants. The group-config one survived until `MergedHullListsTests` was added; then all were
    caught.
  **Done 2026-11-23: passed live with 93.67** (P036-BULTACH-20261123: 5 sections planned through their parents, all
  logged).
  Status: DONE 2026-11-23
- 93.69 (S) **A deployment window left open was never clicked again.** RC10MS-20261224-G20 (Scrapyard Armories) ended LIVE_STUCK at
  `combat-round-2`. Round 1 (hulls 1-60) passed. Round 2 had one ship a side:
  - the probe logged `combat|START` and then nothing, not one `combat-deployment` line (round 1's came 9.6 s after its START);
  - the screenshot shows the deployment window open with its one ship counted (100/300); the harness had clicked All and Deploy once,
    and its two later retries pressed only SPACE.

  **Built 2026-12-25.** When a retry comes due and the probe has named no ship, the harness keeps a picture
  (`<TESTID>.round<R>-no-ships-<N>.png`) and clicks Deploy again before SPACE; from the second retry it clicks All first
  (`live/deploy_retry.py`). A battle that runs is never clicked. One that is deployed
  but still paused also names no ship (the probe logs ships only while unpaused), so it gets the clicks too, on its map, before
  SPACE. Not shown: what those clicks do on a paused map, and why the first Deploy click did not take.
  Tests: `tests/test_live_run.py` `test_a_deployment_window_left_open_is_clicked_again`,
  `test_a_window_left_open_in_round_two_is_clicked_again_though_round_one_named_ships`, `test_a_running_battle_gets_no_deploy_click`.
  **Rerun 2026-12-25, not cured:** RC10MS2-20261225-G20 clicked Deploy twice more and ended the same way. All three pictures show the ship
  selected and Deploy greyed out. That ship is `sa_remstation_t3`, a star fortress (`STATION` hint) and the player's only ship in round
  2; in round 1 a smaller station deployed beside other ships. Probe 0.3.13 adds vanilla ships to a side made up only of stations. The
  repeated click stays, for a click that is really lost.
  **Live 2026-12-25:** RC10MS3-20261225-G20 PASS, both rounds; all 77 hulls and 15 modules in battle (RC8-83). Recorded and archived.
  Status: DONE 2026-12-25 (#394)
- 93.70 (S) **A check for ships whose modules the game never builds.** RC8-82: a variant that lists modules on a hull with neither `STATION`
  nor `SHIP_WITH_MODULES` deploys without them, silently. Epta's `seven_proelefsi` listed 4 modules and built 0 (RC10MS3-20261225-G10).
  **Done 2026-12-25.** `ship-modules-never-built` (REVIEW, medium; `scan/scan_unbuilt_modules.py`): one finding per hull, with its
  variants; files of one path are merged over vanilla's, and a vanilla variant counts when the mod changes its hull or skin.
  Hints follow the game: a skin takes its base's, drops `removeHints`, adds `addHints`, and is not loaded when a `.ship` has its id (LTA's
  Brawler Thunderbirds is both; javap of `ShipHullSpecLoader`). A hull no given folder defines is not judged. Adding the hint changes
  how the ship fights, so no fixer. Over 326 workspaces (2026-12-25): Epta `seven_proelefsi`, Edmunds Church `aDM_zelu`, FSF ExtendPack
  `aEP_cru_lengshe` and `aEP_des_yonglang_mk2`, Maelstrom's Neutrino expansion `neutrino_colossus_v2`, Omega Trauma `IIRT_Omega_Station_move`.
  Correction: Bultach's `ork_station_arms`, first written off here because it is itself a module, never gets its own 4 modules either. The
  module builder (`loading.specs.oooo`) does not call itself and combat calls it only for a deployed ship, so modules go one level deep;
  a hint does not help there, and the check reports it as low. *Independent review, same day, fixed:* a non-text id stopped the whole
  scan; partial files, a nested module with the hint, a vanilla variant on a hull the mod changed and a ship of its own on a module
  hull were misjudged. *Known limits:* `<hull>_default_D` hulls are not judged, two skins with one id (the game keeps the first), and
  a script's `setShipWithModules` is not seen. Neutrino's `neutrino_colossus_v2` has the hint in its `number` column, a slip. Epta
  2.1.3+bf.4 has the hint now (owner 2026-12-25: "yes to both"). Tests: `tests/test_unbuilt_modules.py`.
  **The other four, live on RC10 and archived 2026-12-25** (owner: "yes fix all four"): Omega Trauma 0.1.1+bf.6 (7 of 7 modules built and
  fought), Neutrino expansion 1.5.7+bf.2 (1 of 1), FSF ExtendPack 3.19rc2+bf.4 (3 of 3 and 1 of 1), Edmunds Church 2.5+bf.4 (2 of 2). FSF's first
  run crashed in its own `aEP_WeaponReset`: LazyLib's `getCollisionPoint` reads a hull outline without refreshing it, found no edge and
  the smoke effect used the null (RC10HINT-20261225-G8). It refreshes the outline first now and skips a puff without an edge. *Not proven
  live:* the crash comes and goes. The build before the fix also finished combat, with all three ships that have the system
  (AB-FSF-20261225-crash), so a passing run says little; the fix rests on the code, which no longer uses a missing edge, backed a little by
  RC10USE-20261225-G8 and RC10USE2-20261225-G8, where the fixed system ended five times without it (93.10). That a stale
  outline is what made it missing is read from LazyLib's code, not observed.
  Status: DONE 2026-12-25 (#395)
- 93.64 (S) **A gate whose subject left Done/ had no state to close it.** bf-0b-15 (SEEKER Betelgeuse modules survive save
  and reload) tests SEEKER 0.3.0+bf.5's Betelgeuse and TWIG code. That archive moved to `Done/_replaced-2026-11-17/` when
  SEEKER 0.6.6 replaced it, and 0.6.6 has neither. The owner ruled 2026-11-19: "Close as superseded". `gates.json` allowed
  only PASS, FAIL, NOT_TESTED, LIVE_PENDING and BLOCKED.
  **Done 2026-11-19.** New state SUPERSEDED: recordable with `gates record --state SUPERSEDED`, needs evidence like PASS,
  and is left out of the live-pending plan. bf-0b-15 is SUPERSEDED with the two archives as evidence;
  bf-strag-station-augments is PASS (SA-SR3-20261119 and its reload, item 93.62). Tests: `tests/test_gates.py`
  (a SUPERSEDED record needs evidence and validates; a superseded gate is not planned).
  Status: DONE 2026-11-19
- 93.52 (S) **save-doctor reported equal versions as changed.** Found testing Salvor's provider on real saves (owner
  2026-11-17: "improve/test Salvor" between CI waits). `save_doctor.installed_mods`, the provider contract Salvor imports,
  stored mod_info's `{"major", "minor", "patch"}` version as its Python repr. A save made with 1.20.0 then read as
  VERSION_CHANGED against the same 1.20.0.
  - 16 of 61 VERSION_CHANGED on one of the owner's RC8 saves were this.
  - 32 of 43 on the 16 saves Test1's 0.98.5a rig wrote on 2026-11-17 were this. The other 11 are real: probe 0.3.2 saves
    against the installed 0.3.3.

  **Done 2026-11-17.** The version goes through `corpus_releases.version_text`.
  - With it, the rig saves' diagnosis matches the runs that wrote them:
    - each save's enabled mods match its run's manifest;
    - no false MOD_MISSING or CLASS_UNRESOLVED;
    - the 0.98.5a-RC7 game version is read.
  - The owner's seven RC8 saves were read in place and not changed.

  Test: `tests/test_save_doctor.py` (an object version against the dotted one, and a real change still reported);
  mutation-checked.
  Status: DONE 2026-11-17
- 93.53 (S) **save-doctor called three loadable saves WILL_LIKELY_FAIL.** Three of the owner's seven RC8 saves (Warren
  Koyamatsu) had six CLASS_UNRESOLVED packages each with no mod missing.
  - **Aliases:** the names are XStream aliases. Star Lords' `LordsModPlugin.configureXStream` registers
    `faction.LawProposal`, `ai.LordAI` and more for its `starlords.*` classes, and the game writes the alias into the
    save. The class index knew only jar entry names.
  - **Loose scripts:** in two more saves, Emergent Threats' loose `.java` scripts (`data/scripts/vice/listeners`) read as
    unresolved, because loose scripts the game compiles at load were not indexed.

  **Done 2026-11-17.** `save_compat.ModClassIndex` now indexes two more kinds of name:
  - the aliases a mod's `modPlugin` class declares when it overrides `configureXStream`: its string literals shaped like
    dotted class names, read with a bounded read of that one class. A plugin that registers them in a helper class is
    not seen.
  - each loose `.java` script's class, by its package line, for mods and the core alike.

  Result: the Warren Koyamatsu saves read NO_KNOWN_PROBLEM. The two saves still WILL_LIKELY_FAIL list mods that really are
  missing (`Starlight1130`, `QualityCaptains`, `Red_stripe`), and their remaining unresolved packages belong to no
  installed mod.

  - The rule that skips the game's own aliases (`WSR.V`) skipped every name starting with a capital. That also hid a
    mod package that starts with one (`Jaydee8652.JaydeePiracy`). Only an all-capitals first part is skipped now; found
    porting the rule to Salvor's version-check.

  Tests: `tests/test_save_doctor.py`:
  - a plugin compiled with javac whose aliases, and their package, resolve;
  - a mod whose loose script's class resolves;
  - a capital-led package that is reported while `WSR.V` is not.

  Each fails with its guard removed (mutation-checked).
  Status: DONE 2026-11-17
- 93.54 (S) **The main menu reader counted two buttons twice at 1920x1080.** Found by Salvor's rig step R2 on Test1
  (0.98.5a-RC7, fullscreen 1920x1080): the automatic Continue click opened the Missions screen. `screen_read.main_menu_buttons`
  samples four columns and keeps the one with the most button rows. At x 0.70 the text of New Game and Load Game breaks
  their fill into two short bands each, so that column read 11 rows and won. The names are counted from the bottom, so
  Continue resolved to Missions. Columns 0.66 and 0.68 read all nine rows.
  **Done 2026-11-17.** A band shorter than 0.8 of its column's tallest band is a cut button and no longer counts, unless it
  touches an end of the scanned rows (clipped there, not cut). The run's screenshot now reads nine rows, with Continue at
  y 372 and Missions at y 452, which matches the screen. Test: `tests/test_screen_read.py`
  `test_a_column_where_text_cuts_buttons_in_two_is_not_chosen` (fails without the fix: 11 rows).
  Status: DONE 2026-11-17
- 93.55 (S) **save-doctor passed a save holding a faction no enabled mod defines.** Salvor's RC7 rig run on Test1
  (2026-11-17), once 93.54 let the Continue click land: the candidate was a Templars save with Templars removed (Salvor
  dropped `TemCrusadeManager` and the mod entry; static checks said NO_KNOWN_PROBLEM). The game stopped loading in
  `com.fs.starfarer.campaign.Faction.readResolve()` with `this.spec` null, at the `templars` Faction (campaign.xml line
  2485; 94 Templars references, the Antioch system among them).
  Evidence (RC7 `starfarer_obf.jar`, javap): `spec` is transient and looked up by `id` in `readResolve`, and
  `readResolve` always calls `updateDoctrineAndKnown`, whose `isPlayerFaction()` calls `spec.getId()` with no null check.
  So any Faction element with no spec stops the load.
  **Done 2026-11-17.** `save_doctor.diagnose` reports FACTION_UNDEFINED (blocking) for each Faction id that no `.faction`
  file defines, in the core or an enabled installed mod, subfolders included (Roider Union keeps
  `roider_mining/roider_dust.faction`). A Faction element is an element with an `id` leaf beside a
  `secondaryColorSegmentsOverride` leaf: a byte search of every RC7 core jar found that field name only in `Faction`.
  The check needs the core; without it the result lists the check as skipped.
  Results:
  - Salvor's candidate: `templars` only, in 0.8 s for 11 MB.
  - The owner's seven RC8 saves (read-only, RC8 core and mods): two read NO_KNOWN_PROBLEM as before.
    - The three Warren Koyamatsu saves name `eidolon`. Wide Horizons Content defines it, and those saves no longer
      enable that mod. By the bytecode above they would not load with today's mod set; no run has shown that either way.
    - The two saves that already list missing mods also name `Azure_Federation`, `cinis_of_crusaders`, `red_stripe` and
      `red_stripe_vower`.
  Tests: `tests/test_save_doctor.py`:
  - an undefined faction is reported, while a core faction and an enabled mod's faction one folder down are not, and
    neither are nested `id` leaves;
  - with no core, the check is skipped and the result says so;
  - an installed but disabled mod's faction is undefined.
  Status: DONE 2026-11-17
- 93.56 (S) **save-doctor passed a save whose vanilla factions still list a removed mod's content.** Salvor's R4 run
  7890f07c on Test1 (2026-11-18), the first with a removal that adds no faction: LeonardCallisto's save without Scrapyard
  Armories, repaired to NO_KNOWN_PROBLEM with 0 objects removed. The launch was observed; the load stopped at "Fatal: Ship
  hull spec [sa_manticore_remnant] not found!". The candidate still names Scrapyard hulls, weapons and wings in vanilla
  factions' `knownShips`, `shipsWhenImporting`, `knownWeapons`, `knownFighters` and `priorityShips`: id strings inside
  `Faction` objects, put there by the mod's `default_ship_roles.json` and faction merges, not objects of the mod.
  Evidence (RC7 `starfarer_obf.jar`, javap): `readResolve` calls `updateDoctrineAndKnown(for.new() && !isPlayerFaction())`;
  it clears and rebuilds those lists from the faction spec only when the argument is true, so in play the saved ids stay
  (RC8_BEHAVIOUR RC8-43).
  **Done 2026-11-18.** `save_doctor.diagnose` reports FACTION_LIST_UNDEFINED (blocking), per faction and list, for the ids
  in a Faction's content lists (`FACTION_LISTS`: the ship, weapon, fighter and hull mod lists, known and priority) that
  neither the core nor an enabled mod defines. `substitutes.data_ids` (factored out of `provider_for`) reads the ids from a
  `data/` folder: the CSV rows and the .ship/.skin/.wpn specs. `knownIndustries` and the weighted `e` map entries are not
  checked: the run did not show how the game resolves them. Needs the core, like FACTION_UNDEFINED.
  Results on Test1: the failed candidate reports 50 lists in 14 factions, 65 distinct ids, every one Scrapyard's `sa_`; the
  original save, Scrapyard present, stays NO_KNOWN_PROBLEM (no false positive across the other mods' lists).
  Tests: `tests/test_save_doctor.py` (each list kind, a skin's hull id and a mod's hull defined, `knownIndustries` and a
  non-faction element ignored, the check skipped without a core). Collecting nothing, or collecting outside a Faction, fails
  it (mutation-checked). Next: Salvor's `repair` drops those ids from the lists, and the candidate is run again.
  Status: DONE 2026-11-18
- 93.57 (S) **A MagicLib bounty line went to the group, not its mod.** YunruCore's 96.2 live run (P962YC-LIVE-0985a-20261119)
  read UNCLEAR: its eight bounty lines (`bounty|yunrucore/<id>|MagicLib has no bounty data for this id (not loaded)`) were
  attributed to no member, because `group_report` matches a line's subject against content ids and a bounty names
  `<mod id>/<bounty id>`. Each of the eight lists `required_mods_id` naming sibling Yunru mods the solo run did not enable,
  so MagicLib was right not to load them, but the mod's own `probe_accepted.json` could not apply to a group line.
  **Done 2026-11-19.** A bounty line whose subject starts with a member's mod id belongs to that member, so it fails that
  member or is cleared by its acceptance. Tests: `tests/test_probe_group.py`
  (`test_a_bounty_line_belongs_to_the_mod_it_names_and_its_acceptance_applies`; fails without the change).
  Status: DONE 2026-11-19
- 93.38 **A group record describes another run's save.** `record_group` takes `save_made_with` from the rig's newest save
  (`_newest_save_made_with`, by modification time), so G3-LIVE-0985a-20261117 (Everybody loves KoC), recorded after group 4's live
  run, lists `navarchy_of_tania` and not KoC among its save's mods. Take the save the run's own log names, or none, and correct
  G3's record on the owner's word.
  **Done 2026-11-17 (code; G3's record not yet corrected, owner's call).** `probe_group.run_save_made_with` reads the last folder
  the run's log says the game saved to (`CampaignGameManager - Saving to ..\saves/save_X...`, from G3's own log), only a plain
  `save_*` name inside the rig's `saves/`, and None when the run saved nothing. Test: `tests/test_probe_group.py`
  `test_record_describes_the_save_its_own_log_wrote` (another run's newer save present; no save; a name escaping `saves/`).
  Status: DONE 2026-11-17

**92. Less hand work found reviving six mods against 0.98.5a-RC7 (owner 2026-11-16: "add these improvements to roadmap we will implement in queue after these mods are revived but not yet live tested").**
**Approved, queued: start once Scrapyard Armories, Bultach Coalition, Eridani Combine, Everybody loves KoC, Musashi
Manufactorum and Navarchy of Tania are revived (UNATTENDED_DONE), before their live tests.** Found 2026-11-16 by running
`intake` + `revive --vanilla-core <Starsector985a core>` on those six (findings 107/128/24/46/63/119). Ordered by hand work saved.
- 92.1 **Done 2026-11-16.** **`description-missing` cascades from an undecodable descriptions.csv.** `scan/scan_references.py`
  `_scan_description_missing` reads vanilla's file leniently (`_read_csv_rows_lenient`) but the mod's own with `_read_csv_rows`,
  so one cp1252 byte (0x92, line 57) made ~34 Scrapyard hulls with rows read as undescribed; after the approved
  `data-file-not-utf8` fix only `emp_station` (genuinely blank) remained. Musashi shows the same pair. Read the mod's file
  leniently too, or suppress `description-missing` on that file while `data-file-not-utf8`/`csv-encoding-unverified` is open.
  Test: a cp1252 descriptions.csv with a described hull yields no `description-missing`.
  Built: the mod's descriptions.csv is read leniently like vanilla's (`scan_references.py`). Tests: `tests/test_false_positives_92.py`.
  Status: DONE 2026-11-16
- 92.2 **Done 2026-11-16.** **Fixer for return-type-only jar linkage when source ships.** Navarchy of Tania: 3 `jar-linkage-unresolved` classes
  (`tania_mustafar_system`, `tania_requiem_system`, `tania_random_mode_fodder`) all call
  `StarSystemGenerator.addStableLocations(StarSystemAPI, int)`, `V` before, `List` in 0.98.5a. The packet itself says recompiling
  relinks with no source change, and the mod ships `src/`. When every unresolved member differs only in return type and a
  matching source exists, recompile (`jar-packets` + `patch-jar-class`) as a gated fixer instead of a code-tier packet.
  Built: subsumed by 92.25: `src-to-jar --relink path/Class` rebuilds return-type-only classes from shipped source after the same proof (Tania's three systems).
  Status: DONE 2026-11-16
- 92.3 **Done 2026-11-16.** **One packet per hullmod for jar + src duplicates.** Bultach Coalition: 6 hullmods flagged `hullmod-instance-state` twice,
  once as `jars/ORKS.jar!…class` and once as `src/….java` (33 agent packets). Merge into one packet ("fix the source, rebuild the
  jar class") so the two copies cannot be fixed differently.
  Built: `revive.build_packets` drops a jar-class finding when the same finding is raised on that class's shipped source; `jar-source-not-rebuilt` then holds the mod until `src-to-jar` runs. Tests: `tests/test_small_fixes_92.py`.
  Status: DONE 2026-11-16
- 92.4 **Done 2026-11-16.** **`intake --strip-junk`.** 2 of 6 intakes (Scrapyard: 4 `*.png~`; Tania: 2 `*.png~` + `desktop.ini`) were blocked by
  `archive-junk-member` and needed a hand-rebuilt `-clean.zip`. Drop exactly the members that finding names into a derived zip,
  keep the raw zip, record the dropped list in `intake.json`.
  Built: `intake --strip-junk` writes `<name>-clean.zip` without exactly the members `archive-junk-member` names (only when those are the sole blocking hazards; never over an existing file), keeps the raw archive, records `raw_archive`, its sha256 and `stripped_members` in intake.json; the blocked message now names the hazards and suggests the flag. Tests: `tests/test_intake_strip_junk.py`.
  Status: DONE 2026-11-16
- 92.5 **Done 2026-11-16.** **Batch intake by mod-folder name.** `intake` takes one archive; six mods meant six calls, each needing the exact folder name
  ("koch" was `Everybody loves KoC-1.05.49a`, "eridiani" `Eridani Combine-1.0.3.6`). Accept several sources and
  `--from-mods DIR NAME...` with fuzzy matching that shows the match and refuses ambiguity.
  Built: `intake` takes several sources; `--from-mods DIR` resolves loose names by word similarity (`intake.resolve_mod_folder`: all six batch names resolve on the real mods folder, MagicLib x2 and 'navarchy' alone are refused as ties); one failing source does not stop the rest. Tests: `tests/test_intake_strip_junk.py`.
  Status: DONE 2026-11-16
- 92.6 **Done 2026-11-16.** **Dry-run diffs for owner approvals.** `revive` lists owner packets but not what each approval would write; the Scrapyard
  `variant-op-over-budget` trim (dropped `heavyarmor` and all 13 flux capacitors, 98 -> 72 OP) was only visible by diffing
  afterwards. Show the per-file diff each approvable fixer would apply, and give `variant-op-over-budget` a trim strategy
  (capacitors/vents first vs hullmods first).
  Built: correction, each owner packet's markdown already carried the ready fixer's diff (`render_packet`, a ```diff block the session's summaries had stripped); REVIVE.md now points to it with the changed-file count. Trim strategy not added: 92.17 leaves only regression trims. Tests: `tests/test_small_fixes_92.py`.
  Status: DONE 2026-11-16
- 92.7 **Done 2026-11-16.** **Approve fixer families across the queue at once.** The same auto-tier owner packets recur across the five queued mods
  (`variant-op-over-budget`, `variant-wings-exceed-bays`, `variant-weapon-slot-mismatch`, `shippable-work-file`,
  `data-file-not-utf8`, `procgen-star-row-missing`). One command to approve chosen families for chosen workspaces, previewing 92.6's
  diffs, then revive each.
  Built: correction, already present: `escalation rule <finding> <queue> --approve-fixer` records a standing approval in AUTOMATION_POLICY.json and `revive-queue` applies it. Nothing new built.
  Status: DONE 2026-11-16
- 92.8 **Done 2026-11-16.** **`escalation run --agent` discovery.** No `claude` on PATH on this machine (sessions run in the VS Code extension); the
  first `--all` run failed with only the shell's error. Fall back to the extension's `resources/native-binary/claude.exe`, or fail
  before starting with what is missing. Also: `--watch-dir` reported the parent session's own memory writes as the agent's
  (same folder, concurrent); attribute by process or warn that concurrent writers are included.
  Built: correction, BridgeForge already resolves a `claude` missing from PATH to the extension's bundled binary (`escalation.resolve_agent_command`, P15 20.13); the first run failed because the session prefixed its own `which claude &&`. `escalation run --agent` now defaults to `claude -p --permission-mode acceptEdits`. Tests: `tests/test_small_fixes_92.py`.
  **2026-12-24:** `--watch-dir` now says the change may be the agent's or anyone else's writing there meanwhile: two snapshots cannot
  name the writer. Test: `tests/test_revive.py`.
  Status: DONE 2026-12-24 (#390)
- 92.9 **Done 2026-11-16.** **Local target set-up and target-aware wording.** `target show` is empty here and CLAUDE.md names
  `C:\Games\Starsector-0.98.5a-RC3`, absent on this machine; the installed 0.98.5 core is
  `C:\Program Files (x86)\Fractal Softworks\Starsector985a` (`starfarer_obf.jar`: 0.98.5a-RC7), so `@target` does not resolve.
  `target set` it (RC7 > RC3) and update CLAUDE.md; have `revive` warn when `--vanilla-core`'s build differs from the registry's.
  Packet text still says "RC8" when the target is RC7; name the build from the target.
  Built (part): `target show` prints `target_core_reports`, the build read from the core, and a warning when it differs from the registry (no local path printed). Open: finding texts that say "RC8" for reference behaviour. Tests: `tests/test_revive_target_92.py`.
  **Remainder 2026-12-24:** the texts that called the core being checked "RC8" now say the game's or the given core (loose-script
  compile and Janino errors, jar relinking, rows whose id the game already defines, removed vanilla ids). A text stating behaviour
  proven on RC8 keeps the name: that is where the evidence is from. `content_diff`'s evidence line still says RC8, because the first
  evidence line is part of an accepted finding's key and a new wording would revoke the acceptance.
  Status: DONE 2026-12-24 (#388)
- 92.10 **Done 2026-11-16.** **Readme files in the mod root are information only.** Scrapyard's `Changelog.json` and `Special Thanks.json` (prose, never
  loaded by the game) became UNKNOWN `unverified-json-syntax` agent packets; the agent could only wrap the prose in JSON arrays
  (its note: renaming to `.txt` would be natural but was outside the allowed files). Classify root files other than
  `mod_info.json` as information, or let the packet allow a rename.
  Built: `scan_mod` ends with `_demote_root_readme_json`: any JSON-syntax finding on a mod-root file (not mod_info.json) that no .java/.jar/.json/.csv/.kt in the mod names becomes SAFE with evidence `root-file-unreferenced`, so revive treats it as a note. Real data: Scrapyard's Changelog.json and Special Thanks.json -> SAFE. Tests: `tests/test_false_positives_92.py` (a root file the mod's code loads keeps its classification).
  Status: DONE 2026-11-16
- 92.11 **Done 2026-11-16.** **Say what still blocks UNATTENDED_DONE.** After every fix Scrapyard's only remaining packet was one cosmetic
  `description-missing` (`emp_station`), which alone holds back the `gameVersion` bump and the live probe; the output did not say
  so. Print the remaining blockers and the one action that clears each (draft text, `baseline-accept`).
  Built: REVIVE.md gains `## Blocking UNATTENDED_DONE (N)` with one action per packet (`revive.next_action`). Tests: `tests/test_small_fixes_92.py`.
  Status: DONE 2026-11-16
- 92.12 **Done 2026-11-16.** **`psutil` imported at module load.** `case_qualification.py` (and `portfolio*.py`) import `psutil` at top level, so with
  system Python (no psutil) even `bridgeforge intake --help` dies in `register_all`. Import it lazily in the functions that need
  it, or have `cli.main` name the `.venv` when a dependency is missing.
  Built: `cli.main` names the missing module and the fix (`.venv` or `pip install -e .`) instead of a traceback; psutil stays a declared dependency. Tests: `tests/test_small_fixes_92.py`.
  Status: DONE 2026-11-16
- 92.13 **Done 2026-11-16.** **`revive` scans with `0.98.x`, so `gameVersion` is never bumped (highest priority of 92).** `revive --vanilla-core
  <985a>` resolves its target to `0.98.5a-RC7` (REVIVE.json `target`) but its scans record `target.starsector: "0.98.x"`
  (`reports/scan-*-revive/bridgeforge.compat.json`). `scan/scan_libraries.py` `_scan_mod_info_game_version` returns early when
  the declared series equals the generic target's, so Scrapyard's `"gameVersion": "0.98"` reached UNATTENDED_DONE unchanged,
  although that check's own text says the launcher unchecks a mod whose base version differs (`0.98` vs `0.98.5a`). Fixed by hand
  with `fix --finding mod-info-game-version-inexact --target-game-version 0.98.5a-RC7 --apply`. Pass revive's resolved target into
  every scan it runs; test: a `"0.98"` mod revived against an 0.98.5a core gets `mod-info-game-version-inexact` and the bump.
  Built: every revive scan uses `TargetProfile(starsector=<resolved target>)` (`revive._target_profile`). Tests: `tests/test_revive_target_92.py`.
  Status: DONE 2026-11-16
- 92.14 **Done 2026-11-16.** **`fix` rescan ignores `--target-game-version`.** The same fix reported "Finding 'mod-info-game-version-inexact' STILL
  PRESENT after rescan" although `mod_info.json` then read `0.98.5a-RC7`: the verifying rescan does not use the option the fix
  was given. Rescan with the fix's own target options.
  Built: `fix` rescans with its `--target-game-version` and `--vanilla-core`. Tests: `tests/test_fixers_92.py`.
  Status: DONE 2026-11-16
- 92.15 **Done 2026-11-16.** **Crafted descriptions must be grounded in the spec.** `descriptions draft` crafted for Scrapyard's `emp_station` "a
  short-range electromagnetic pulse ... shields, weapons, and engines disrupted ... draws on flux reserves"; the `.system` is
  `"type":"EMP"` (vanilla's arc emitter), range 800, 700 EMP + 300 energy per arc, used only by the station `sa_tesla_spike`.
  Rewritten by hand from vanilla's `emp` SHIP_SYSTEM row. Put the spec's key fields, the user hulls/tags (e.g. `HIDE_IN_CODEX`
  station) and vanilla's row for the same system/weapon `type` into the crafting prompt; flag claims about mechanics absent from
  the spec.
  Built: see 92.30.
  Status: DONE 2026-11-16
- 92.16 **Done 2026-11-16.** **Credits text names the old target.** `descriptions.py` `_credits` writes "Revival for Starsector 0.98a-RC8" into
  `BRIDGEFORGE_CREDITS.txt` regardless of target (Scrapyard, revived for 0.98.5a-RC7). Use the workspace's revive target (ties in
  with 92.9).
  Built: `_credits` writes the revived mod_info gameVersion. Tests: `tests/test_small_fixes_92.py`.
  Status: DONE 2026-11-16
- 92.17 **Done 2026-11-16.** **`revive --approve variant-op-over-budget` bypasses the owner ruling without `--reference-core` (high priority).**
  RC8-06 / owner ruling 2026-09-27 option 2: trim only what the new game's costs pushed over; variants authored over budget stay.
  `fixers/variants.py` applies that filter only `if reference`, and `revive` passes no reference core unless given one, so the
  first batch run trimmed everything over budget: Navarchy of Tania's boss `tania_redemption_Holy` lost 43 of 49 vents, Scrapyard's
  `sa_trocar_rammer` lost `heavyarmor` and 13 caps, 0-OP armour plates lost their vents (50 variant files over five mods).
  Reverted from `original/` and re-run with `--reference-core <RC8 core>`. Resolve the reference core from the mod's declared
  `gameVersion` (all six declare 0.98a/RC8; RC8 is the registry's previous build) and refuse to apply this fixer when none
  resolves. Test: an over-budget variant that is over budget on the reference core too is left alone by `revive`.
  Built: `game_version.reference_core_for` / `revive._resolve_reference_core` find the installed core whose own version has the original mod_info's base version among the installs beside the target core; `revive` passes it to fixers, records it in REVIVE.json, and refuses `variant-op-over-budget` without one (the standalone `fix` path is unchanged). Tests: `tests/test_revive_target_92.py`.
  Status: DONE 2026-11-16
- 92.18 **Done 2026-11-16.** **`shippable-work-file` creates its own `fixer-backup-orphaned`.** Musashi: the fixer moved `graphics/mm/ships/isetsu/debug.log`
  to `scratch/work-files/` (by design) and left `debug.log.pre-bf-fix-shippable-work-file.bak` (0 bytes) beside the now-absent
  file; the next scan raised `fixer-backup-orphaned` (inspect, "archive refuses until resolved"). A fixer that removes a file on
  purpose should not leave a backup in `working/` (scratch holds the copy), or the check should skip backups whose fixer removes.
  Built: root cause was an empty file: Musashi's `isetsu/debug.log` was 0 bytes, got no scratch copy, and the removal fell back to a 0-byte .bak; `apply_fix` keeps no backup of an empty removed file. Tests: `tests/test_fixers_92.py`.
  Status: DONE 2026-11-16
- 92.19 **Done 2026-11-16.** **`data-file-not-utf8` refuses unambiguous cp1252.** Musashi `data/strings/descriptions.csv`: the only high bytes are
  0xA0 (NBSP), 0xAB/0xBB (« »), 8 lines, none valid multi-byte UTF-8, yet the fixer wants `fix --encoding FILE=ENC` by hand
  because they are not "CP-1252 punctuation". When no line is valid multi-byte UTF-8 and every bad byte maps to a printable
  cp1252/Latin-1 character, apply cp1252.
  Built: 0xAB/0xBB count as CP-1252 typography when they appear in matched pairs (an unpaired one is still refused: Shift-JIS/Mac Roman). Tests: `tests/test_fixers_92.py`.
  Status: DONE 2026-11-16
- 92.20 **Audit archived OP trims against the ruling (after 92.17; needs the machine with the full `Done/`).** On this machine
  `Done/` holds six empty `original/` stubs (checked 2026-11-16), so nothing could be checked here. Archives trimmed via
  `fix --reference-core` followed the ruling; ones trimmed by `revive` without a reference core may not have (92.17). A read-only
  sweep: for every archive whose records show a `variant-op-over-budget` fix, rescan each trimmed variant's `original/` copy
  against the mod's reference core (from its declared `gameVersion`) and classify REGRESSION (fits on the reference, over on the
  target: trim stays) or AUTHORED (over on the reference too: the trim broke the ruling). Then, per mod with AUTHORED trims:
  restore those variant files from `original/`, `revise prepare`/`finalize` as `+bf.N`, `mod-changelog add`, and
  `archive --refresh` (old archive to `Done/_replaced-<date>/`). Batch the live checks into one probe session per group.
  Done when the sweep lists every archive as CLEAN/RESTORED with its counts.
  **Swept 2026-12-24 (Test1, read-only).** Every shipped variant was compared with the author's `original/`, and every backup the trimming
  fixer left (`*.pre-bf-fix-variant-op-over-budget`) with what is archived.
  - *83 archives with an unpacked original and variants:* no shipped variant has fewer vents or capacitors than the author's. Of 13 that
    keep the original as a ZIP, only Nightcross and Omega Trauma do. The other archives without one are mostly installed copies.
  - *Seven mods had backups.* Eridani Combine, Navarchy of Tania and Scrapyard Armories ship the author's loadouts again. Nightcross is
    superseded. ICE (`sun_ice_eidolon_Support`) and Xenoargh Rebal (`omen_PD`) are trimmed in their workspaces and not archived.
  - *Omega Trauma 0.1.1+bf.4 is the one archive still trimmed:* `IIRT_Lab_Coveye_Assault` has 2 capacitors for the author's 6,
    `IIRT_Lab_Obscurity_Support` 5 for 13, `IIRT_Lab_Pessimism_Assault` 9 for 13. As authored they cost 79 of 75, 58 of 50 and 64 of 60
    points, on 0.98a-RC8 and on RC10 alike, and every game part in them costs the same in both. The mod was made for 0.97a-RC11, which is
    not installed on either machine, so whether they fitted there is not shown. The same archive already ships four other
    variants over budget as the author made them, accepted in its baseline.
  **Owner 2026-12-24** ("yes restore them, then continue roadmap work"): restored in 0.1.1+bf.5, in both editions.
  Live RC10-OMEGA5-0985a-20261224 PASSED (menu, campaign, two battles; no Fatal, no mod error; Prepatcher clean; 92 of 93 planned hulls
  deployed), recorded and archived the same day; the earlier archive is in `Done/_replaced-2026-12-24/`.
  Status: DONE 2026-12-24 (#387)
- 92.21 **Done 2026-11-16.** **92.13 also inverts once the version is right.** After `fix --target-game-version 0.98.5a-RC7` set the correct value,
  the next `revive` scan (generic `0.98.x`, normalised to `0.98a`) raised `mod-info-game-version-inexact` on all six mods
  ("declared 0.98.5a-RC7 ... target 0.98a"), while the fixer, given revive's real target, refused ("already '0.98.5a-RC7'").
  Worked around with `escalation accept ... --reason "... 92.13"` per mod; drop those acceptances when 92.13 lands.
  Also confirmed `revive --reference-core` is used only for substitution proposals (`revive.py:278`), never passed to fixers.
  Built: covered by 92.13 (a correctly bumped mod is not flagged). Tests: `tests/test_revive_target_92.py`.
  Status: DONE 2026-11-16
- 92.22 **Done 2026-11-16.** **`baseline-accept-finding` scans without the vanilla core.** `baseline_accept_finding.py:107` calls
  `scan_mod(working)` with no `vanilla_core`, so findings that need vanilla data (`variant-op-over-budget` priced with vanilla
  weapons/hull mods) do not exist for it: "no finding matches" on 4 of 5 mods, while Bultach (own-weapon variants) matched 3 of 15.
  `escalation accept` on the packet worked. Take `--vanilla-core` (default `@target`) or reuse the latest stored revive scan.
  Built: `baseline-accept-finding --vanilla-core` (works with @target). Tests: `tests/test_small_fixes_92.py`.
  Status: DONE 2026-11-16
- 92.23 **Done 2026-11-16.** **Revive reference scan as a report, every run.** The decisive evidence for the OP question (per mod: over on RC8 vs over on
  0.98.5a, regressions = the difference; this batch 1/22/15/3/1 authored, 0 regressions) took an ad-hoc script over
  `_scan_variant_validity`. Have `revive` write that comparison for each value-type finding (OP, wings, slots) when a reference core
  is known, and use it for 92.17.
  Built: REVIVE.json `reference_comparison` (variant-op-over-budget on the reference vs the target, regressions = the difference), shown in REVIVE.md. Real data: Tania 22/22/0, auto-resolved RC8 reference. Tests: `tests/test_revive_target_92.py`.
  Status: DONE 2026-11-16
- 92.24 **Done 2026-11-16.** **Detect empty workspace skeletons.** On this machine `Done/` (6 mods) and the older `In operation/` projects (Scy-Nation,
  Hiigaran-Descendants, ...) are directory trees with zero files, all created 2026-11-02 11:51-12:01 (a copy that carried folders
  but no files); nothing reported it. `board`/`hygiene`/`done-audit` should flag a workspace or archive with no files (and a
  `working/` without `mod_info.json`) as BROKEN, not unknown.
  Built: `board` stage `EMPTY_SKELETON` for a folder tree with no files (real repo: 12 In operation projects and the Done/ stubs). Tests: `tests/test_board_92.py`.
  Status: DONE 2026-11-16
- 92.25 **Done 2026-11-16.** **CRITICAL: agent fixes to `src/` never reach the jar the game loads.** `escalation run --apply` edits `src/**/*.java` and
  verifies by rescanning the source; nothing rebuilds the jar. Navarchy of Tania: 8 applied agent fixes (hull-mod state, hard-coded
  entity/system references, orbit guard) were inert in `jars/tania.jar`; the scan still flagged the jar copy
  (`jars/tania.jar!data/hullmods/tania_Cautious_Personality.class`). Eridani: 1 (the star system's generator class). Done by hand 2026-11-16 with a
  scratch `src_to_jar.py`: (1) changed sources = `working/src` vs `original/.../src`, plus relink-only classes; (2) prove `src/`
  is authoritative: each ORIGINAL source compiled against the reference core at the jar class's own release (Tania 61/Java 17,
  Eridani 52/Java 8) gives bytecode identical to the jar's (javap -c -p, constant-pool indexes stripped), else refuse (it refused
  Eridani until the release matched, and refused a class already patched until given the pre-patch jar); (3) compile the fixed
  sources against the target; (4) back up the jar to `scratch/jar-patch-<date>/`, `jar uf` all produced classes (inner classes
  too), check entries. Productize as `bridgeforge src-to-jar` and run it inside `escalation run --apply` / `revive` whenever an
  applied change touches a jar-backed source; the packet is not done until the jar class is rebuilt. Subsumes 92.2's relink and
  92.3's dedupe. Test: an agent edit to `src/X.java` of a jar mod changes `X.class` in the jar.
  Built: `bytecode/src_to_jar.py` and `bridgeforge src-to-jar` (changed sources vs original/, javap proof against the reference core at the shipped release, `patch_jar_classes` install, ledger `working/reports/src-to-jar.json`); check `jar-source-not-rebuilt` (tier code, like jar-linkage-unresolved: an approved revive step, not a SUPPORTED_FINDINGS fixer); `revive` runs it when `jar-source-not-rebuilt` is approved (`--lib` for undeclared libraries). Real data, dry run: Tania 9 sources/15 classes PASS, Eridani (Java 8) PASS, proof against an already-patched jar REFUSED. Tests: `tests/test_src_to_jar.py`.
  Open: sources are compiled as UTF-8; an author who built with a platform default (cp1252 on Windows with JDK 8-17) would be
  refused by the proof (safe, but a manual step). Try the platform encodings after UTF-8 and compile the patch with the one that
  matched. Found by CI 2026-11-17: the non-ASCII test's own javac read its source as cp1252 on the Windows runner.
  **The remainder tried and not built, 2026-12-23 (#367).** Support for sources compiled in a platform encoding was written twice and
  reviewed twice. Both versions could install wrong text with status PASS, because javap shows neither concatenation recipes nor
  annotation values, a char is only a number in the class, and code javac drops is in no class at all. The refusal stays the safe
  answer: of 328 workspaces checked, none has a jar source saved in anything but UTF-8, so no current mod is blocked. Such a jar is
  patched by hand. **Closed unbuilt 2026-12-23 (owner: "Yes close 92.25.").**
  **Fixed on the way (older than that work):**
  - `src-to-jar` took a javac failure that names no source line (`error: file not found`) for a passed proof, and patched a jar built
    from other source (reproduced with the RC10 core's JDK 17 and a Cyrillic folder). It is a refusal now.
  - `run_javac` tells javac to speak UTF-8 and reads it so. A folder such as `José` crashed the error parser, and JDK 17 did not find
    sources in it.
  - `compile-check` says UNAVAILABLE, not PASS, when javac fails and no script can be blamed; the report draft is then BLOCKED.
  - The proof's javap prints UTF-8 on JDK 17 too, where different strings could compare equal.
  Status: DONE 2026-12-23 (#367; the platform-encoding remainder closed unbuilt)
- 92.26 **Done 2026-11-16.** **`patch-jar-class` cannot compile against library mods or old class versions.** Tania's spawner imports LazyLib; there is
  no option for dependency jars ("package org.lazywizard.lazylib does not exist"). Resolve dependency jars from `mod_info.json`
  dependencies via the provider index / mods folder (Tania: LazyLib, MagicLib, Nexerelin `ExerelinCore.jar`; Eridani: LazyLib,
  MagicLib, GraphicsLib `Graphics.jar`, BoxUtil `BoxUtilMod.jar`); compile at the jar class's major version, not always 17; pass
  `-implicit:none -sourcepath ""` (MagicLib.jar ships `.java` sources that javac otherwise compiles and fails on).
  Built: `patch-jar-class --lib`, `run_javac(release=)`, `jar_patch.shipped_release` (class major version -> --release); `-sourcepath ""` was already in DEFAULT_JAVAC_ARGS. Tests: `tests/test_src_to_jar.py` (Java 8 jar stays 52).
  Status: DONE 2026-11-16
- 92.27 **Done 2026-11-16.** **`spawned-ship-captain-personality-risk` fixer refuses jar sources.** Tania had 16 3-argument `spawnShipOrWing` calls in a
  jar-backed source (11 amalgam ships, 5 neutral giant asteroids); the fixer's own template (5-argument overload with
  `bfSpawnCaptain()`, STEADY; javap confirms the overload in 0.98.5a) applied cleanly by hand. Allow it on `src/` once 92.25 rebuilds
  the jar. The packet excerpt showed 2 of the 16 calls; print the count.
  Built: the captain fixer edits a jar mod's `src/` (still refuses `jars/...`); its backup raises `jar-source-not-rebuilt`. Real data: Tania's original source gets the 16 calls rewritten as done by hand. Tests: `tests/test_fixers_92.py`.
  Status: DONE 2026-11-16
- 92.28 **Done 2026-11-16.** **False positives found in this batch** (each accepted with evidence; fix the check, add a test per case):
  `csv-vanilla-row-override` counts commented rows: all 27 "overrides" (Musashi 17 ship_data + 6 weapon_data, Eridani 4) are
  `#Name,id,...` rows the loader skips. `star-type-undefined` matched a faction id: Tania's `star_federation` is
  `setRelationship("star_federation", ...)`. `system-generation-unguarded` misses a caller-level guard: Tania's ModPlugin calls
  `TaniaGen.generate` only when `getEntityById("carina_system") == null` (the star `Carinasystem.initStar` creates), yet it reported
  four systems "called from onGameLoad" unguarded.
  Built: `csv-vanilla-row-override` skips rows whose first cell starts with '#'; `star-type-undefined` blanks faction-call arguments; `system-generation-unguarded` (caller-level guard) not yet. Tests: `tests/test_false_positives_92.py`.
  Built (2026-11-16, second pass): `system-generation-unguarded` treats a generation call inside `if (... getEntityById("x") == null ...) { }` or getStarSystem in the plugin method as guarded (`scan_campaign._inside_existence_check`); Tania's original now has no finding, an unguarded plugin is still reported. Tests: `tests/test_false_positives_92.py`.
  Status: DONE 2026-11-16
- 92.29 **Done 2026-11-16.** **Acceptances keyed by evidence lapse when an agent edits the file.** Tania's accepted `system-generation-unguarded` came
  back after the Carinasystem agent fix changed the finding's evidence list; it had to be accepted again. Key mod-level
  acceptances by finding id + subject (system name, file), not the full evidence.
  Built: baseline keys drop line numbers from the evidence part (`baseline.stable_evidence`), applied to stored keys on load so older baselines still match; a different subject still counts as new. Tests: `tests/test_small_fixes_92.py`; 1111 baseline/escalation/archive tests pass.
  Status: DONE 2026-11-16
- 92.31 **Done 2026-11-16.** **`player-text-non-english` counts JSON `#` comments.** Eridani Combine after `translate-batch` (59 units translated,
  2189 -> 761 CJK characters): 753 of the 761 were `#` comments in the mod's `.faction` file, `engine_styles.json`,
  `hull_styles.json` (Starsector JSON allows `#` comments) and a `designTypeColors` key that is never displayed. Blank `#`
  comments (as `_load_lenient_json_file` does) and skip JSON keys before counting.
  Built: JSON-style data files are counted without trailing `#`/`//` comments and object keys (`scan_text._json_player_part`). Real data: Eridani working copy now clean, the untranslated original still flagged (1431 characters, was 2189 with comments). Tests: `tests/test_fixers_92.py`.
  Status: DONE 2026-11-16
- 92.32 **Done 2026-11-16.** **Full-width punctuation fixer.** The real leftovers were `：` (U+FF1A, x2 in the `mod_info.json` author line) and `，`
  (U+FF0C, a hull-mod tooltip in `hull_mods.csv`), outside the game font; replaced by hand with `:` and `, `. A SAFE fixer for
  full-width ASCII punctuation (U+FF01-FF5E, U+3001/3002) in English player text, after translation.
  Built: check `fullwidth-punctuation-in-text` (SAFE, auto) and its fixer (`fixers.encoding._fix_fullwidth_punctuation`, shared rule `scan_text.fullwidth_punctuation_fixed`): lines still holding other CJK are left to translation, line endings and BOM kept. Real data: Eridani's pre-fix files give exactly the two hand-fixed lines. Tests: `tests/test_fixers_92.py`.
  Status: DONE 2026-11-16
- 92.33 **Done 2026-11-16.** **Translating jar strings leaves `src/` untranslated.** `translate-batch --in-place` patched 18 strings in Eridani's
  mod jar (19:49) but `src/` keeps the Chinese, so a later `src-to-jar` rebuild of such a class would revert the
  translation; the 92.25 proof now refuses (the jar no longer matches the source), which is safe but blocks the rebuild.
  Apply translations to the matching `src/` string literals too, and record the jar classes changed in the src-to-jar ledger.
  Built: `translate-apply` mirrors each translated jar string into the matching `src/<class>.java` literal (raw or \u-escaped form); `src-to-jar` proves against the jar in `original/` by default, so neither a translated nor an already-patched working jar blocks the proof. Tests: `tests/test_translation_92.py`, `tests/test_src_to_jar.py`.
  Status: DONE 2026-11-16
- 92.34 **Done 2026-11-16.** **`hullmod-instance-state` misses fields set only at declaration but mutated.** Bultach Coalition: the agents also (rightly)
  moved `bt_puncher.rightArm` (`new bt_SinuousSegment[2]`, filled per ship) and `bt_stolen_blastdampeners.nearbyShips`
  (`new HashSet<>()`, add/remove per ship), and removed `readResolve` (it only re-created a moved field), but the packets did not list
  them, so `src-to-jar`'s automatic allowance (the packets' `field:` names) refused until `--allow-removed` named them. Flag a
  collection/array field whose elements are written in `advanceInCombat`/`applyEffects*`, and allow `readResolve` when every field it
  touches moved. The same run showed `javap` output must be read as bytes (cp1252 'è' constants left `_javap_stats` stdout None);
  fixed in `jar_patch._javap_stats` and `src_to_jar._javap_text` (test: `test_non_ascii_string_constants_do_not_break_the_proof`).
  Built (part): the evidence cap of 12 fields is gone (bt_puncher.rightArm was the 13th; real data now lists 16). Collections stay excluded on purpose (a Map keyed by ship is the correct per-ship pattern), so `nearbyShips` and `readResolve` still need `--allow-removed`. Tests: existing hullmod-instance-state suites (159).
  Status: DONE 2026-11-16
- 92.35 **Done 2026-11-16.** **Library-provided classes in the vanilla namespace.** Bultach's `jar-linkage-unresolved` on `bt_murtach_start` named
  `rulecmd.newgame.NGCAddStartingShipsByFleetType.generateFleetFromVariantIds` "class missing"; Nexerelin 0.12.2d's
  `ExerelinCore.jar` ships that class (javap), and the start extends Nexerelin's `CustomStart`, registered only in
  `data/config/exerelin/customStarts.json`. Resolve linkage against the jars of libraries the mod uses even when undeclared (here
  via its `exerelin` imports), and treat classes only reachable through a library's config as optional.
  Built: `_scan_jar_linkage`/`_scan_jar_interface_methods` take the scan's provider roots (incl. queue workspaces' working/), and `revive` adds the reference install's `mods/`. Real data: Bultach's NGCAddStartingShipsByFleetType resolves through Nexerelin. Tests: `tests/test_jar_linkage.py`.
  Status: DONE 2026-11-16
- 92.30 **Done 2026-11-16.** **Crafted descriptions, second and third samples (extends 92.15).** Bultach: 8 of 14 crafted rows contradicted their spec (a TELEPORTER/PHASE_DISPLACER system described as a weapons overdrive, a BURN_DRIVE given blast damage, an ENGINE_MOD given a fuel cost, a Bultach hull called Gestalt); corrected by hand. Musashi: 5 of 9 crafted rows contradicted the data: Tadaiji Lance
  (2800 energy/shot, range 1200, hints STRIKE, LARGE) and Bushi Rift Cannon (1300/shot, STRIKE) as "general combat" weapons; a
  phase cloak given an unsupported flux claim; a "slow" torpedo the spec does not show; the Raidsuit's class (ship_data
  designation Destroyer vs `.ship` hullSize FRIGATE). Feed `weapon_data` damage/shot, range, size, hints and tags, the system
  `.system` type, and hull designation/size into the prompt; reject rows that state a role contradicting STRIKE/PD hints.
  Built: facts now carry damage/shot, damage/second, range, hints, bays, speed, defense, active/cooldown, and the spec files' hullSize, weapon type/size/specClass, system type/aiType; the prompt reads STRIKE/PD/system types literally; `check_against_facts` rejects STRIKE-as-general, PD without defence, a wrong hull class and a system text not describing its spec type. Replayed on the batch's real drafts it rejects 5 of the 13 hand-found errors (the rest were judgement calls the richer facts and prompt address). Tests: `tests/test_descriptions_draft.py`.
  Status: DONE 2026-11-16
- 92.36 **Done 2026-11-16.** **Prune escalation sandboxes after verification.** Bultach Coalition's workspace was 2.1 GB, 1.7 GB of it
  `scratch/escalations` (one full working copy per agent attempt, 33 packets). Once a packet is APPLIED or FAILED, keep the note,
  the diff against the first backup and the verify result, and drop the sandbox copy (or hard-link unchanged files); report the
  bytes freed.
  Built: `escalation prune WS [--apply]` (`escalation/prune.py`): only attempts the ledger shows finished; changed files kept under attempt-N/changed/, PRUNED.json written, `working/` removed via safe_rmtree within scratch/. Real data (dry run): Bultach 21 attempts, 1722.9 MB. Tests: `tests/test_escalation_prune.py`.
  Status: DONE 2026-11-16
- 92.37 **Done 2026-11-16.** **Workspaces with no backup, and a supported copy to the main machine.** On White_Legion `bridgeforge-state/snapshot.json`
  is absent, so `state-snapshot` never ran after the six revivals; the only copy was the working disk (and this machine's `Done/`
  had already lost its files, 92.24). The six workspaces and zips were copied to Test1 by hand (`tar | ssh tar`, refusing existing
  names; 2.7 GB). `hygiene`/`board` should warn when revived workspaces have no snapshot destination, and a `sync-to HOST:PATH`
  (or `state-snapshot --to` over SSH) should copy named workspaces, refuse to overwrite, and verify file counts and hashes.
  Built (part): `board` has a Backup section listing UNATTENDED_DONE workspaces when no snapshot destination is configured. `sync-to` dropped (owner 2026-11-16: sync means GitHub; the six workspaces were copied to Test1 once, 52,252 files, counts and key hashes verified). Tests: `tests/test_board_92.py`.
  Status: DONE 2026-11-16
- 92.38 **Done 2026-11-16.** **CLAUDE.md names the target install by folder, not build.** CLAUDE.md says revivals target 0.98.5a-RC3 at
  `C:\Games\Starsector-0.98.5a-RC3`; on Test1 that folder holds RC7 (owner 2026-11-16), White_Legion's is `Starsector985a` (also
  RC7, read from `starfarer_obf.jar`). State the build as `target show` reports it, and make `target show` print the version read
  from the core beside the registry entry so a stale folder name cannot mislead (with 92.9).
  Built: CLAUDE.md states the build (0.98.5a, RC7 per `target show`) and warns that Test1's RC3-named folder holds RC7; see 92.9 for `target_core_reports`.
  Correction 2026-11-17 (92.40): that claim was wrong; Test1's RC3 folder reports RC3. CLAUDE.md now says so.
  Status: DONE 2026-11-16
- 92.39 **Done 2026-11-17.** **Acceptances did not travel between machines.** Everybody loves KoC's accepted
  `vanilla-path-shadowing` came back on Test1: its evidence names the absolute core path
  (`vanilla-path:C:/Program Files (x86)/.../Starsector985a/starsector-core/...` here, `C:\Games\...` there), so the baseline key
  differed. Built: `baseline.stable_evidence` cuts any absolute path up to a `starsector-core` folder (either slash, drive or POSIX)
  to `starsector-core/...`, for new keys and stored ones as they load. Tests: `tests/test_small_fixes_92.py`.
  Status: DONE 2026-11-17
- 92.40 **Test1's "RC7" was RC3; and a copy mangled non-ASCII names.** Live-test preparation on Test1 (2026-11-17):
  `core_game_version` read `0.98.5a-RC3` from `C:\Games\Starsector-0.98.5a-RC3` and its `starfarer_obf.jar` differed from
  White_Legion's RC7 (sha256 1d8301ec... vs 8b917602...), contradicting 92.38's note; Bultach raised an RC3-only
  `rc8-signature-changed` there. The RC7 install was copied to `C:\Games\Starsector-0.98.5a-RC7` (6143 files, same jar hash, reports
  RC7) and a separate test rig `_rig-0985a` points at it (the RC8 `_rig` is untouched). Separately, the `tar | ssh tar` workspace
  copy (92.37) turned Eridani's `图层 173.png`/`图层 174 拷贝.png` into code-page mojibake in all six places (fixed by renaming from
  code points; content hashes matched). Open: any cross-machine copy BridgeForge offers must compare names byte for byte, not
  only file counts and content hashes; `target show` should be run on each machine before a live session (92.9 makes it say the
  build).
  **Owner 2026-11-22:** its remainder (cross-machine copy tooling) is closed as covered ("For everything else I will follow
  your recommendations."): the Test1 procedure and the memory mirror cover it.
  Status: CLOSED (covered by the Test1 procedure and the memory mirror, owner 2026-11-22)

**91. Side by side: the old and the new build together (owner 2026-11-15: "for the side to side ideas,...** Moved to docs/archive/ROADMAP-3-done.md (all done).

**90. A new game build in one run (owner 2026-11-15: "Go ahead with item 90"; design `docs/MULTI_VERSION_COMPAT_DESIGN.md`, owner decisions the same day).**
The RC8 -> 0.98.5a move (item 89) took a dozen hand-run commands, each given the core path again, and a scratch script to merge
their results.
- 90.1 **Done 2026-11-15.** `bridgeforge-state/target.json` names the target build and core; `target show|set CORE [--status]|export
  --to FILE`. `targets/<build>/build.json` is the registry entry (build read from the core, SHA-256 of its three jars, the
  `gameVersion` strings meaning the build, save versions, status QUALIFIED/OBSERVED/RETIRED, previous build); a different install
  claiming a recorded build is refused. `export` drops local paths. `--vanilla-core @target` (any argument that is exactly
  `@target`, also in lists) resolves in `cli.main`; nothing resolves without the token. Local state: RC8 QUALIFIED, 0.98.5a-RC3
  OBSERVED and the target.
  Status: DONE 2026-11-15
- 90.2 **Done 2026-11-15.** `target-bump NEW_CORE [roots] [--from OLD] [--stats FINDING_STATS.json] [--no-set] [--restart --quiet]`:
  api-diff, target-impact (checkpoint in `targets/<build>/impact/`), `CATALOGUE.md/.json` (the item 89 scratch merge made
  permanent, joined to a full scan by folder name), registry entry, then the target moves. Real run RC8 -> 0.98.5a over `Done/` and
  `In operation/` (471 folders): BREAKS 35, RELINK 4, REVIEW 1, CLEAN 431; fixers alone clear 23 of 40. Item 89's v3 had BREAKS
  36: RevenantLib 1.3.0+bf.2 (RevenantLib PR #4) is now clean. Listed in `progress.LONG_RUNNING_COMMANDS`.
  Status: DONE 2026-11-15
- 90.3 **Done 2026-11-15.** `retarget [--impact FILE] [--apply]`: every CLEAN workspace not yet on the target gets `gameVersion`
  (the `mod-info-game-version-inexact` edit) and `bump_version` (`+bf.N`, a revival-report section ending READY_FOR_LIVE_TEST, a
  MOD_CHANGELOG line). Archives, non-CLEAN and already-moved mods are listed with the reason. Plans only without `--apply`;
  the 0.98.5a plan lists 287 workspaces, not applied (owner to decide).
  Status: DONE 2026-11-15
- 90.4 Open: a `dormant` verdict for dual-build mods (a call the old core lacks, made only in a method the old core's interfaces do
  not declare, as RevenantLib's forwards). Needs a per-method call-site listing from the ASM helper; linkage reads only the
  constant pool.
  **Owner 2026-11-22:** kept queued after the G series ("I want to be able to port mods to future updates specifically
  abandoned mods.").
  Status: PARKED (owner 2026-11-22: after the G series)
- 90.5 Open (design step 1 rest): per-build behaviour-fact states (CARRIED/RECHECK/PROVEN) classified by `target-bump`.
  **Owner 2026-11-22:** kept queued after the G series ("I want to be able to port mods to future updates specifically
  abandoned mods.").
  **Owner 2026-11-23 (roadmap reassessment):** 90.5 now also carries 82.4's scope (STATIC/OBSERVED/VALIDATED status, an applicability predicate and invalidation conditions for recorded facts and rulings).
  Status: PARKED (owner 2026-11-22: after the G series; carries 82.4)
- Tests: `tests/test_target_bump.py` (10: registry, fingerprint refusal, status kept, token resolution in paths/strings/lists,
  bump end to end with checkpoint removal, catalogue join, retarget plan and apply).

**89. 0.98.5a-RC3 as the target (owner 2026-11-15: "check against api of latest starsector ... find con...** Moved to docs/archive/ROADMAP-3-done.md (all done).

**88. Hand work from the Exotica RC4 and New Galactic Order sessions, made routine (owner-approved 2026-10-26: "all
approved for now set in roadmap").** Each entry names the hand work it replaces. Suggested order: 88.1-88.2, 88.3, then
88.4-88.5; 88.6 waits for a second mod with the same CSV layout problem. Nothing below is built yet.
- 88.1 `probe-group record` writes who ran the session: "Owner ran New Game..." is printed even for unattended
  `probe-group live` runs (NGO-LIVE-20261026; corrected by hand). Take it from the live run record.
  **Closed 2026-11-19 (roadmap review): already built.** 96.5 A1: the record credits the run, not the owner (`tests/test_build_labels.py`).
  Status: DONE 2026-11-19 (closed as already built)
- 88.2 The live harness treats "the game window is gone" after the probe's `done` marker and a graceful close as LIVE_DONE
  (87.9, EXO-RC3-LIVE-20261026).
  **Closed 2026-12-22 (owner: "Yes to all 3").** The harness closes the game only after `drive` has returned, and `drive` touches no
  window once the last battle has ended, so a window that closes then is LIVE_DONE. Test: `test_live_run`
  `test_a_window_that_closes_as_the_last_battle_ends_is_a_finished_run`. Not explained: why the October run was still
  navigating after its done marker; its harness result was not kept. A window lost earlier gives LIVE_STUCK with its stage (93.50).
  Status: CLOSED (already so; pinned by a test)
- 88.3 `rig-check`: scaffold, build, install and collect rig-only check mods. Today two were hand-made (`bf_exotica_check`,
  `bf_csv_quote_probe`): mod_info, plugin, javac against the jar and RC8, jar, copy into the rig, edit
  enabled_mods.json, grep `BF-*` lines. They produced the strongest evidence of the day (RC3 vs RC4; RC8-38/39).
  Collected lines go into the run record and `probe-group report`.
  **Closed 2026-12-25 (owner: "yes close 88.3, then continue roadmap work").** The `bridgeforge-rule-experiment` skill's scripts install such
  mods, run one gated boot, collect the prefixed lines and restore the rig; what is left, scaffolding and building them, is rarely needed.
  Status: CLOSED (covered by the bridgeforge-rule-experiment skill, owner 2026-12-25)
- 88.4 A/B live runs: `probe-group live --variant NAME=FOLDER` runs the same group against two builds of one mod and
  reports both (RC3 vs RC4 needed a hand swap of the rig folder, and the probe's class list then named the wrong build).
  **Built 2026-12-25** as an option of the queue, which already installs, plays and reports: `probe-group live-queue --plan P --group N
  --variant old=FOLDER --variant new=FOLDER`. The group is played once per build. A build's files and the probe's config come from its own
  folder (a workspace, a mod folder or an archive folder, only read) and go into the rig folder `<workspace>--<NAME>`. Findings are compared
  only between runs that finished their checks: not in every run, differing in text, the same everywhere, and what a run did not cover.
  - *Never evidence:* the run's manifest names the build, and `evaluate_run`, which `accept` and `record` both ask, refuses it, for every
    member of the group.
  - *The rig afterwards:* what is staged and set aside is written to `<rig>/live_variants.json` first. The queue's end undoes it; after a
    killed queue the next `install` or `rig-up` does.
  - *Independent review, same day, fixed:* `accept` could validate the workspace from a comparison run; a build parked inside the rig was
    deleted; another mod that depends on the compared one then ran on the left-over build; a member staging the compared mod blocked the
    second build; accepted findings and changed details were hidden. *Second review, fixed:* a folder with an open file was moved by copying
    and left half a mod behind (folders are renamed now, all or nothing); an install that failed halfway did not mark the run; builds missing
    different content read the same past the report's 40 ids.
  - *Known limit:* builds with different `PROBE_SCENARIO.json` files take different probe steps; the result says so.
  Tests: `tests/test_live_variants.py`.
  - *Live 2026-12-25, AB-FSF-20261225:* three FSF ExtendPack builds (before the crash fix, after it, after it without one unused weapon row),
    16 minutes. Each run was bound to its own build's files. The unused row was reported for the two builds that have it and the empty
    patrol for all three, as expected; the rig's own copy was back afterwards. The crash the first build can have did not come up: one run
    of each build does not show a difference that comes and goes.
  Status: DONE 2026-12-25 (#398)
- 88.5 `intake` reads .rar/.7z itself (7-Zip CLI, py7zr) and takes `--drop-junk` to remove desktop.ini/Thumbs.db with a
  record; both of today's archives were extracted by hand and NGO was blocked by a desktop.ini.
  **Finished 2026-12-24:** `intake` takes a `.7z` or `.rar` (`archive_unpack.py`). 7-Zip lists it first; refused are a name that leaves the
  folder, two names that differ only in case, a link, a volume of a set, an entry without a size and more than 800 MB. What it then
  writes must be what it listed. The ZIP made of it goes to `In operation/_raw-zips/`, and the intake record names the download and its
  SHA-256. An independent review attacked it with hostile archives. Not tried with a compressed `.rar` of a real mod: none was at hand.
  Test: `tests/test_archive_unpack.py`.
  Status: DONE 2026-12-24 (#386)
- 88.6 87.11's CSV layout check plus a `fix` that re-maps rows written in a reference core's layout by column name,
  refusing when a dropped column holds a value (hand script for NGO's ship_systems.csv, 2026-10-26).
  **Parked 2026-11-23 (owner, roadmap reassessment: "Park Exotica + minor items").** It waits for a second mod with the same CSV layout problem (item 88's header).
  Status: PARKED (owner 2026-11-23)
- 88.7 `test_guard` fails fast with "environment incomplete" when a declared dependency (psutil) is missing, instead of
  running into 141 import errors and replacing `bridgeforge-state/last-suite.json` with that result.
  **Built 2026-12-24:** it stops with exit 2 before anything runs, names what is missing and keeps the last result. Test:
  `tests/test_test_guard.py`.
  Status: DONE 2026-12-24 (#385)
- 88.8 **Done 2026-10-26.** The project `.venv` has `setuptools` 84.2.1 (`uv pip install --python .venv/Scripts/python.exe
  setuptools`); `tests.test_package_discovery` now passes locally (S branch).
  Status: DONE 2026-10-26
- 88.9 `bridgeforge ci-local --linux`: the WSL recipe (vendored manylinux wheels, tracked-file tarball, git repo,
  `set -e` and literal paths) as a command, run before pushing; the S branch passed every local check and failed 17
  tests on Ubuntu CI.
  **Closed 2026-11-23 (owner, roadmap reassessment: "Cull low-value"): culled.** A local copy of Ubuntu CI, which itself caught the 17 failures the entry names.
  Status: CLOSED (culled, 2026-11-23)
- 88.10 A "maintainer RC" workspace kind for third-party test builds (Exotica 2.1.1-RC4): no archive, the outputs are a
  diagnosis report and a test build, and `probe-group plan` keeps it out of revival groups.
  **Parked 2026-11-23 (owner, roadmap reassessment: "Park Exotica + minor items").** Exotica tooling, from the 2.1.1-RC4 test build.
  Status: PARKED (owner 2026-11-23)
- 88.11 Merge order: the S branch carries all of B0-B6; item 87 merges on top of it with three import fixes and a
  regeneration, done and verified in `integration/s-series-with-87` (87 affected tests OK). Merge S first, then that
  branch, rather than item 87 onto main directly.
  **Closed 2026-11-19 (roadmap review): culled.** A merge order for branches merged long ago.
  Status: CLOSED (culled, 2026-11-19)
- 88.12 **Done 2026-10-26.** `probe-group live` presses SPACE again after each 90 s without the probe's "combat END" (the round runs
  about 60 s once unpaused). The single press 2 s after deploying could leave the mission paused (EXO-RC4B-LIVE-20261026 stopped
  logging after deployment; the owner had been unpausing combat by hand). Five later unattended runs finished combat on their own.
  Test: `tests/test_live_run.py` (`test_combat_left_paused_by_the_first_space_is_unpaused_by_a_retry`).
  Status: DONE 2026-10-26
- 88.13-88.18 below come from the Exotica #76 Refit-screen sessions (EXO-MANUAL-20261027B-H) and the three upstream PRs
  (RkShaRkz/ExoticaTechnologies #77-#79); owner-approved 2026-10-27 ("yes add to roadmap"). Suggested order: 88.14, 88.16,
  88.15, 88.17, 88.13; 88.18 is deferred.
- 88.13 Kotlin compile check for a mod's source checkout (`kotlin-compile-check`), from the hand script that compile-checked
  the PRs. Current LazyLib/LunaLib/MagicLib jars carry Kotlin 2.1 metadata, which kotlinc 1.6.21 cannot read, so use kotlinc
  2.1.x. LunaLib's inline functions need `-jvm-target 17`, and `-language-version 1.9` (the K1 frontend) matches code written in
  the IDE. Unit tests whose mocks implement an older API are left out. Errors are compared with the unpatched checkout, so
  library drift (4 baseline javac errors from LazyLib 3.0 hiding `DrawableString.setColor`) is told apart from breakage.
  **Parked 2026-11-23 (owner, roadmap reassessment: "Park Exotica + minor items").** Exotica tooling, from the #76 Refit-screen sessions.
  Status: PARKED (owner 2026-11-23)
- 88.14 The script sandbox refuses `java.lang.reflect` in mod code ("File access and reflection are not allowed to scripts",
  EXO-MANUAL-20261027F; a fix that used it never ran). Add the RC8_BEHAVIOUR row, and have `delegate-method` and
  `patch-jar-class` refuse a helper class whose constant pool names `java/lang/reflect/*` or `java/io/File`; the safe form is
  MethodHandles with the reflect objects typed as Object (how Exotica's RefitButtonAdder does it).
  **Partly built (verified 2026-11-23):** the RC8-40 row is in `docs/RC8_BEHAVIOUR.md`, `bridgeforge/scan/scan_jarchecks.py` flags a jar class naming `java/lang/reflect/*`, `java/io/File` or `java/nio/file/*`, and `bridgeforge/rebuild_jar.py` refuses one; left: the same refusal in `delegate-method` and `patch-jar-class` (`bridgeforge/delegate_method.py`, `bridgeforge/bytecode/jar_patch.py`), which have none.
  **Finished 2026-12-24:** `delegate-method` refuses such a helper class, its nested classes included. `patch-jar-class` already refused it
  in a class it replaces and now does in a new nested one. One function, `sandbox_forbidden`, holds the rule. Tests:
  `tests/test_delegate_method.py`, `tests/test_jar_patch.py`.
  Status: DONE 2026-12-24 (#385)
- 88.15 `save-slots SAVE [SAVE2]`: per fleet member and per module slot, the mod tags (a prefix such as `$$EXOTICA$$`) and
  hull mods from a campaign.xml, and the difference between two saves. The saves were the decisive evidence in every #76 run;
  each was read with a hand script (`save_slots.py`).
  **Parked 2026-11-23 (owner, roadmap reassessment: "Park Exotica + minor items").** Exotica tooling, from the #76 Refit-screen sessions.
  Status: PARKED (owner 2026-11-23)
- 88.16 An `-Interactive` session copies its evidence when the game closes: the save folder(s) written during the session
  (campaign.xml and .bak), the stdout log and the triage, into the workspace's `reports/.../evidence/<TESTID>/`. Done by hand
  after each of seven runs.
  **Parked 2026-11-23 (owner, roadmap reassessment: "Park Exotica + minor items").** Exotica tooling, from the #76 Refit-screen sessions.
  Status: PARKED (owner 2026-11-23)
- 88.17 Manual-run protocol: a checklist names the build (jar sha), starts from New Game per build, and records the starting
  state. Runs D-G "reproduced" an AlphaSubcore bug only because they started from a save that already carried it; the
  maintainer's build from New Game was clean (run H).
  **Parked 2026-11-23 (owner, roadmap reassessment: "Park Exotica + minor items").** Exotica tooling, from the #76 Refit-screen sessions.
  Status: PARKED (owner 2026-11-23)
- 88.18 Deferred: a Refit-screen driver that records the owner's clicks once (fixed resolution and ship) and replays them per
  build with screenshot checks, so before/after runs need no person. Module positions and LunaLib panels make it fragile.
  **Closed 2026-11-19 (roadmap review): culled.** Deferred as fragile (a Refit-screen click replay); the probe and scenarios cover the same ground.
  Status: CLOSED (culled, 2026-11-19)
- 88.19-88.23 below come from the Ironclads v.11+bf.2 runs of 2026-10-30 (RC8-41, RC8-42). Proposed, not started.
- 88.19 `live --save-reload` calls a reload LIVE_DONE at the compare line, before the load ends: ICBF2-J28FR's Fatal came 243 ms
  later, was reported as LIVE_DONE, and `log-triage` said FATAL=0. Stay up after the compare line and fail on a dialog.
  **Done (verified 2026-11-23):** completed under 88.22 (PR #215): `save_reload_run.drive_reload` stays up `RELOAD_SETTLE_SECONDS` after the compare line and fails on a dialog, a Fatal line or an exit (`tests/test_save_fingerprint.py` `DriveTests`).
  Status: DONE 2026-11-23
- 88.20 Fast Rendering launchers set `-XX:+ShowMessageBoxOnError`. The box outlives the killed java (owner becomes csrss) and blocks
  every click of later runs; the watcher does not list it (two false LIVE_STUCK at new-game, CTL30-J28FR). Detect and record its
  text, press No, and refuse to start while one is open. The scratch driver did this with EnumWindows and BM_CLICK.
  **Parked 2026-11-23 (owner, roadmap reassessment: "Park Exotica + minor items").**
  Status: PARKED (owner 2026-11-23)
- 88.21 A total conversion that replaces `mission_list.csv` can never bind a combat run: `install` adds the probe's row, so the staged
  hash differs from the candidate (ICBF2C-J25 REFUSED). bf.2 needed a second run on exact bytes with no combat expected. Let the
  manifest name that one probe-row change, or add combat evidence that carries the staged difference openly.
  Delivered by 104.22: `record` accepts a staged copy that differs from the candidate by the probe's row only, and the run record
  names it as `staged_additions`.
  Status: DONE 2026-12-22 (#359, as 104.22)
- 88.22 `drive_reload` clicked Continue and started a New Game on Java 28 direct (ICBF2C-J28): the log shows a new sector and a new
  save, and the run ended as no compare line. FR096-IC7-J25FR hit the reverse: the New Game flow opened the load screen and loaded an
  old save, reported as stuck at new-game. Confirm the save-load log line after the click. Also: REMOVALS.json needs its `files`
  category (77.19), since bf.2 needed `--allow-unexplained` for four files known to be fine, and that path writes "recorded by the
  owner" into ARCHIVE_NOTE.md even when an agent wrote the reason on the owner's instruction.
  **88.19 and 88.22's load check Done 2026-11-22** (owner 2026-11-22: "follow your recommendation"; recommended because a
  false pass is the worst kind of test result). `save_reload_run.drive_reload` now:
  - **Continue:** after the click, waits for the game's own load line (`CampaignGameManager - Loading ..saves/..`, as
    `log_triage` reads it). With none, it is LIVE_STUCK at `continue` ("Continue loaded no save ... may have started a New
    Game"), not at the compare line much later.
  - **The compare line** must come after the click.
  - **Settling:** after the compare line it stays up for 20 s (`RELOAD_SETTLE_SECONDS`). A new dialog in
    `<TESTID>.windows.txt`, a Fatal line in the log, or the game exiting makes it LIVE_STUCK at `after-compare`, naming
    it. A passing reload's stages end with `settled`.
  - **A vanished window** is LIVE_STUCK at the stage in progress, with the log's last lines, as in `drive` (93.50).
  - **Tests:** `tests/test_save_fingerprint.py` `DriveTests`:
    - the load, compare and settle path;
    - a compare-line wait with no compare;
    - Continue that loads no save;
    - a dialog, a Fatal line and a dead game after the compare line;
    - a vanished window at Continue.
  - **Mutation-checked:** 5 mutants, all caught after a passing baseline.
  - **Review of #215:**
    - **The Fatal scan:** it starts at the end of the compare line itself. The wait polls once a second, so a Fatal
      243 ms after the line could land before the poll saw it.
    - **Dialogs:** they count from the Continue click, which also catches a dialog during the load.
    - **Tests:** a Fatal right behind the compare line, a dialog during the load, and old load and compare lines
      before the click. 4 more mutants, all caught.
  - **Left:**
    - 88.22's reverse case, a New Game that loaded an old save: 93.50 now moves the rig's old saves aside at install.
    - REMOVALS.json's `files` category (77.19) is not part of this.
  **Remainder 2026-12-24:** the `files` category was already there (77.27: `removals.FILES_CATEGORY`, written by `remove`, honoured by
  the archive's content parity). The archive note now says "Reason given:", not "recorded by the owner" (`tests/test_archive_gate.py`).
  Status: DONE 2026-12-24 (#388)
- 88.23 `fleet-presence` WARN "0 fleets" is mostly false: route fleets spawn only near the player (RC8-41 evidence). Count routes per
  faction from the save or the API instead. `faction-known-lists` should be read with hull bays: 0 known fighters matters on a carrier.
  Window screenshots (`*-window1.png`) can catch the desktop when the game is not in front; keep them out of shared evidence.
  **Built 2026-12-24, probe 0.3.11:**
  - `fleet-presence` counts `RouteManager` routes per faction. 0 fleets with routes waiting is INFO and says how many (not
    OK: a route may be a trade convoy, or its spawner may return no fleet); 0 fleets and no
    route is still a WARN.
  - `faction-known-lists`: 0 known fighters is a WARN only when the faction knows a hull with fighter bays, and names one.
  - The screenshots were done by 93.24 (the game's own window only).
  Compiled against RC10; `RouteManager.getRoutes`, `RouteData.getFactionId` and `ShipHullSpecAPI.getFighterBays` read with javap.
  **Seen live 2026-12-24** (DIAG-IRON-PW-0985a-20261224 against RC10LV-G38K-0985a-20261222, the same Ironclads build): the six false
  `fleet-presence` WARNs are INFO with 1 to 40 routes each; `faction-known-lists` went from seven WARNs to four, the four factions
  that know no ship and no weapon at all.
  Status: DONE 2026-12-24 (#388)
- 88.24 **Done 2026-11-01.** `java_matrix.flags_to_drop` leaves `--enable-preview` out of every generated JDK 28+ launcher (direct, FR, Mikohime) and
  records it in `dropped_flags`; on jdk-28+13 it corrupts save loads (RC8-42). Stock `fr.vmparams` is only read, and its line 41 still carries the flag.
  Tests: `tests/test_java_matrix.py` `EnablePreviewOnJava28`. Live: `J28DX-j28-base-1` and `J28DX-j28-fr-stock` -20261101b on regenerated launchers.
  Status: DONE 2026-11-01

**87. Kotlin jars and module identity, from the Exotica 2.1.1-RC3 diagnosis (owner 2026-10-26: "fix mod and create a RC4
version of Exotica", "apply lessons learned and handwork to bridgeforge").** Exotica's RC3 test build lost exotics on
multi-module ships: it keyed modules by hull variant id, which RC8-37 shows is not unique within a ship (11 of 12 RC8
stations repeat a module id; 598 of 2,023 local multi-module variants). The jar is Kotlin without public source, so RC4 was
built by delegating eight method bodies to a Java helper (`In operation/Exotica-Technologies-2.1.1-RC4/`, report in
`In operation/Exotica-Technologies/reports/EXOTICA_2.1.1-RC3_MULTIMODULE_DIAGNOSIS.md`). LIVE TEST NOT PERFORMED.
- 87.1 **Done 2026-10-26.** `delegate-method`: replace chosen method bodies with one static call into a separately compiled
  helper class (ASM, `bridgeforge/java/BridgeforgeDelegateMethod.java`); verified by bytecode that exactly the named methods
  changed and none were added or removed; the output is a new jar patched with the JDK `jar` tool. Tests:
  `tests/test_delegate_method.py` (runs the patched jar under `-Xverify:all`; refusals).
  Status: DONE 2026-10-26
- 87.2 **Done 2026-10-26.** `decompile-jar` counts Kotlin sources (`.kt`, which `rebuild-jar` cannot compile) apart from Java
  and says so in `next`; Exotica's jar gave 319 `.kt` beside 56 `.java`, reported as "56 source files". Test:
  `tests/test_decompile.py`.
  Status: DONE 2026-10-26
- 87.3 **Done 2026-10-26.** BridgeForge's own Java helpers (bytecode inspect/rewrite, Java AST) compile and run with one JDK
  (`JdkInfo.java`, `helper_java_tools`). On the owner's machine PATH has Java 8's `java` beside JDK 25's `javac`: the helpers
  compiled a version-69 class the runtime refused, so bytecode inspection and Java AST analysis failed there. Tests:
  `tests/test_java_toolchain.py`.
  Status: DONE 2026-10-26
- 87.4 **Done 2026-10-26.** `patch-jar-class` no longer refuses the loss of IntelliJ's `$$$reportNull$$$N` (`@NotNull`
  instrumentation javac never emits), like `lambda$`/`access$`. Test: `tests/test_jar_patch.py`.
  Status: DONE 2026-10-26
- 87.5 RC8-37 (module ids are not unique within a ship) and RC8-38 (`HullVariantSpec` identity; an unset module slot returns
  `SpecStore`'s shared spec) added to `docs/RC8_BEHAVIOUR.md`.
  **Closed 2026-11-19 (roadmap review): already built.** `docs/RC8_BEHAVIOUR.md` RC8-37 and RC8-38.
  Status: DONE 2026-11-19 (closed as already built)
- 87.6 Proposed, not built: a REVIEW scan finding for jar code that keys per-module state by `getHullVariantId()` while the
  mod (or a mod it supports) ships variants that repeat a module id (RC8-37). Needs owner approval.
  **Closed 2026-11-19 (roadmap review): culled.** Proposed, never approved; the Exotica fix it came from is upstream (PRs #80-#82).
  Status: CLOSED (culled, 2026-11-19)
- 87.7 Exotica RC4 live, 2026-10-26: smoke PASS; EXO-RC4-LIVE-20261026 LIVE_DONE with the rig-only `bf_exotica_check`
  13 PASS/0 FAIL/1 SKIP, while RC3-fix2 (EXO-RC3-LIVE-20261026) fails the two predicted checks (identical-module
  clobbering, prefix-sibling bleed). Results in the RC4 workspace's `working/reports/REVIVAL_REPORT.md`. Still pending:
  the owner's hands-on refit session (`docs/LOCAL_HANDOFF.md`, "Exotica 2.1.1-RC4").
  **Parked 2026-11-23 (owner, roadmap reassessment: "Park Exotica + minor items").** Exotica RC4 work.
  Status: PARKED (owner 2026-11-23)
- 87.8 **Done 2026-10-26.** `intake`'s publish rename waits about a minute (backoff capped at 8 s) instead of ~14 s. Exotica RC4
  (8 MB) and New Galactic Order (35 MB) both failed with "Access is denied" after the old retries and passed on an immediate
  rerun of the same bytes, as a first antivirus scan of new bytes would (the Yunru pack hit it on 2026-10-04). Test:
  `tests/test_raw_intake_and_lunalib_rule.py`.
  Status: DONE 2026-10-26
- 87.10 **Done 2026-10-26.** `csv-field-bare-quote` (REVIEW, low): a row that Python's `csv` reads as too wide but RC8
  reads whole because of a bare quote pair inside a quoted field (RC8-39, proven on the rig with a quote probe mod) is no
  longer reported as a MANUAL `csv-row-extra-columns` spill; the quote marks vanish in game. Found on New Galactic Order's
  descriptions.csv. Test: `tests/test_revival_lessons.py`.
  Status: DONE 2026-10-26
- 87.11 Proposed, not built: a check for CSV rows written in another layout than their file's header (New Galactic
  Order's ship_systems.csv: three rows in vanilla 0.9a's 26-column layout under the mod's 24-column header, so every value
  after column 8 loaded one column off, e.g. EMP active 0.5 s instead of 4). Detection: a too-wide row whose values line up
  with vanilla's header for that file (any reference core) once the missing columns are empty. Fixed by hand in NGO.
  **Closed 2026-11-19 (roadmap review): superseded by 88.6.**
  Status: CLOSED (superseded by 88.6, 2026-11-19)
- 87.9 Observation, not fixed: `probe-group live` raised "the game window is gone" on EXO-RC3-LIVE-20261026 after the probe's
  `done` marker (campaign, combat) and the graceful close, while `drive` still navigated to the mission list. The run was
  complete; the harness should treat a window that closes after `done` as LIVE_DONE.
  **Closed 2026-11-19 (roadmap review): superseded by 88.2.**
  Status: CLOSED (superseded by 88.2, 2026-11-19)

**86. Re-check the archive across environments and against AoTD (owner 2026-10-22; after item 83, uses...** Moved to docs/archive/ROADMAP-3-done.md (all done).
**S-series implementation (owner 2026-10-24: "plan S series implementation then proceed to start S1").**
[Implementation plan](docs/S_SERIES_IMPLEMENTATION_PLAN.md) translates S1-S4 into dependency-ordered slices. **S1 is complete and owner-accepted 2026-10-25 for the bounded RC8 local-new-game workflow**; [completion evidence](docs/S1_COMPLETION_REVIEW.md) and [progress/handoff](docs/S1_PROGRESS.md) retain the limits. Human active-review time is NOT_MEASURED in the accepted baseline. S2 baseline and S3 initial work retain their separate open delivery/acceptance gates; save upgrades, publication and S4 human/support commitments are not included.
**Owner 2026-11-17: "I'm not sure the S series is worthwhile now as the second user seems a bit extreme."** The "second
user" is S4's goal: a second operator who installs, reproduces, restores and supports the workflow
(docs/STRATEGIC_ROADMAP.md). Proposed for the owner's decision:
- Park S4.
- Stop treating S2 and S3 as gates.
- Keep the parts that serve the owner alone through the numbered items that already carry them: 95 (re-validating a new build
  from a catalogue), 93.30 (the scenario testbed), 94 (the feature genome) and the recipe and precedent work in 92 and 96.5.
- S1's accepted baseline stands as it is.
**Decided 2026-11-17 (owner: "Park S4. Stop treating S2 and S3 as gates.").** S4.1-S4.4 are parked. The local profile,
the private exchange kit and the fresh-workstation trial kit stay as they are, unused, and no second-operator trial is
awaited. S2 and S3 gate nothing. Their remaining work that serves the owner is queued as ordinary items in item 97.

**85. Automation and fewer tokens per task (owner-approved 2026-10-22)** Moved to docs/archive/ROADMAP-3-done.md (all done).

**84. Feature tracing and transplanting (owner-approved 2026-10-22; long term)** Moved to docs/archive/ROADMAP-3-done.md (all done).

**83. Structural refactor across the repos (owner-approved 2026-10-22)** Moved to docs/archive/ROADMAP-3-done.md (all done).

**82. Research that serves revivals: consolidate, compare, promote (owner-approved 2026-10-21).** Not a new research
architecture. S1 stays the critical path; runtime evidence is the limiting resource. Guiding rule: every research
capability must resolve a question from an active revival, eliminate repeated manual investigation, or improve the
reliability of existing evidence. Success criterion: a real question that previously needed manual inspection of several
mods is answered by `research report` with the relevant evidence, contradictions and next test, without invented
conclusions.
- P0 82.1 Comparative research report, read-only, with a question contract:
  `research report FEATURE --case WORKSPACE --question TEXT`. Answers: what feature, which mods implement it and how,
  which similarities/differences are supported, which conclusions remain hypotheses, which experiment (or existing gate)
  would resolve the important unknowns. Every claim carries STATIC / OBSERVED / VALIDATED and its evidence location.
  **Done (verified 2026-11-23):** `research report FEATURE --case WORKSPACE --question TEXT` is built (`bridgeforge/research/research_report.py`, `cmd_research.py`; `tests/test_research_report.py`).
- P0 82.2 Evidence reconciliation before any merge of code: the report consumes Atlas (census, exemplars, migrations)
  and the D-series (archaeology, behavior-map, hypotheses, probe-baseline/behavior-diff) independently and tabulates
  agreement: both detect (corroborating static evidence, not independent validation: same code), Atlas only
  (D-series coverage gap?), D-series only (Atlas blind spot?), both but different (semantic disagreement). Disagreements
  stay as evidence; the counts become the basis for deciding later which stack is authoritative per concept.
  - 82.1 and 82.2 progress 2026-10-22: `research report FEATURE --case WORKSPACE --question TEXT [--write DIR]` implemented
    (`bridgeforge/cmd_research.py`, `research_*.py`; `tests/test_research_report.py`, synthetic fixtures only). Read-only (the atlas
    database is opened `mode=ro`, `--write` inside the workspace is refused). Reuses `atlas.index_mod`, `atlas_migrations.mine`,
    `lookup.load_graph`, `behavior_discovery.build_behavior_model`, `dropped_sweep.check_workspace`, `removals`, `live_ledger.read_runs`
    and `gates.load_gates`. Missing inputs are listed with the producing command; archaeology is built in memory (about 25 s per tree)
    unless `--no-build`. A root-level `reports/` folder of a tree is BridgeForge's own output and is excluded from concept evidence.
    First pilot (Templar Crusade, 82.3 groundwork): `bridgeforge-state/research/templar-crusade/` (git-ignored).
  **Done (verified 2026-11-23):** `bridgeforge/research/research_reconcile.py` tabulates the four categories (`both-agree`, `atlas-only`, `dseries-only`, `both-different`) and notes that agreement is not validation (`tests/test_research_report.py`).
- P1 82.3 Active-case pilots: Templar Crusade first (removed vs replaced vs redistributed vs re-created: the
  semantic-classification problem behind the dropped-feature false positives), then SEEKER station modules (does the
  workflow generalize). Stopping condition per investigation, e.g. Templar is complete when the report identifies the
  relevant Crusade implementations, explains the apparent feature changes, lists unresolved differences and ties each
  needed runtime test to an existing gate. No need to explain every class.
  **Closed 2026-11-23 (owner, roadmap reassessment: "Close superseded/obsolete").** Both pilot cases were decided on 2026-10-20 (77.18: the Crusade re-created, SEEKER's twig accepted as re-created), and recorded removals (77.19) now keep intended drops out of the sweep.
- P1 82.4 Knowledge promotion: extend existing records (R4 standing rulings, the RC8 behaviour facts, REMOVALS,
  exemplars) with status STATIC / OBSERVED / VALIDATED, an applicability predicate, supporting evidence, counterexamples
  and invalidation conditions, so the question "does this still apply here?" can be answered. The statuses are not a
  ladder: an API-signature claim can be VALIDATED from authoritative static evidence; a fleet-spawning claim needs
  runtime evidence. VALIDATED means a defined acceptance test, including negative cases, within a declared scope.
  **Merged into 90.5 2026-11-23 (owner, roadmap reassessment).**
- P2 82.5 Runtime scheduling: research experiments are gates in `gates.json` (needs.scenario), so `board
  --live-pending` batches them with revival gates in the same rig sessions.
  **Closed 2026-11-19 (roadmap review): already built.** `gates.py` takes `scenario` needs.
- Later 82.6 Active research selection, once there is enough empirical data to measure uncertainty against; corpus
  acquisition (multiple releases of the same mods) for version timelines.
  **Closed 2026-11-19 (roadmap review): culled.** Speculative ('once there is enough empirical data'); no consumer.
- P1 82.7 Readable code in research reports (2026-10-22). `decompile-jar` (Vineflower 1.12.0) and `rebuild-jar` exist but
  serve revisions only; research reads class files directly (`atlas_classfile`). `research report` decompiles the classes
  a question touches into git-ignored `bridgeforge-state/research/<case>/decompiled/<jar-sha256>/`, records the jar hash
  and Vineflower version, and quotes the relevant methods. Bytecode stays authoritative; decompiled Java is a derived
  reading aid (STATIC), never evidence of runtime behaviour, never copied into a mod.
  **Done (verified 2026-11-23):** `bridgeforge/research/research_decompile.py` decompiles the classes a report touches into the git-ignored cache and quotes methods (`tests/test_research_report.py`).
- P2 82.8 Method link: run Vineflower with bytecode-source mapping so each decompiled line range maps to the
  `class#method descriptor` that `bytecode-inspect` and Atlas use; a finding made in readable code points at the exact
  bytecode method, and vice versa.
  **Done (verified 2026-11-23):** `bridgeforge/research/research_methods.py` maps decompiled line ranges to `class#method descriptor` both ways (`lookup_line`, `lookup_identity`; `tests/test_research_diff.py`).
- P2 82.9 Readable version diffs: for a migration pair, diff the decompiled text only of methods whose bytecode changed
  (`bytecode-diff` decides what changed; the decompiled diff explains it). No second decompiler (CFR) until two readings
  of one method disagree in a way that matters; Recaf stays a manual tool.
  - 82.8 and 82.9 progress 2026-10-22: Vineflower 1.12.0 options `-bsm=1` (bytecode-source-mapping) and `-dcl=1` (dump-code-lines) give
    (original line, decompiled line) pairs, but only in the extra field of an archive entry and only when the input is an archive too, so
    `research_decompile.run_vineflower` packs, decompiles and unpacks a temporary jar. `research_methods.py` joins the pairs with the bytecode
    helper's per-method line tables into `<class>.methods.json` (`a/b/C#name descriptor` -> decompiled range, else UNMAPPED with the reason) beside
    the cached `.java`; `lookup_line` and `lookup_identity` go both ways. `research diff OLD NEW` (a `research` subcommand: it shares the
    decompiler cache and `--write` rules of `research report`) uses `bytecode_diff.changed_methods` (per-method body digest) to pick the methods
    and diffs only their decompiled text. Tests: `tests/test_research_diff.py`. Limits found: a constructor Vineflower hides, or a method without a
    line table, is UNMAPPED; a compiler or debug-info change shows as a bytecode change whose decompiled text is identical (SAME_TEXT) or differs in
    local variable names only.
  **Done (verified 2026-11-23):** `research diff OLD NEW` (`bridgeforge/research/research_diff.py`) diffs only methods whose bytecode changed (`tests/test_research_diff.py`).
- P1 82.10 Release inventory as a command: `corpus releases ROOT...` scans folders and .zip/.7z/.rar archives for
  mod_info.json, writes releases.csv and RELEASES.md (copies per mod id, versions, game versions, forum thread and repo
  links from .version files) and a pairs queue for `atlas migrations --pairs-from`. Replaces the 2026-10-22 one-off
  script (`bridgeforge-state/release-inventory/`: 718 mod ids, 200 with two or more versions) and starts 82.6's corpus
  acquisition now.
  **Closed 2026-11-19 (roadmap review): already built.** `corpus/corpus_releases.py`, `bridgeforge corpus releases`.
- P2 82.11 Author changelogs as hints: parse the changelog shipped in each mod release (CHANGELOG.txt, changelog.md and
  similar) per version; `research report` quotes lines naming the feature, labelled AUTHOR CLAIM (weaker than STATIC:
  what the author says changed, not what the code shows). For Templar, a changelog line saying the Crusade moved or was
  cut is the fastest hint to confirm or refute in code.
  **Closed 2026-11-19 (roadmap review): already built.** `research/research_changelog.py` (AUTHOR CLAIM).
- P2 82.12 Old game API: `api-diff` and `api how` need an older `starfarer.api.jar`. Owner: locate old starsector-core
  installs (0.95.1a, 0.96a, 0.97a); then run `api-diff` once per step to RC8 and let `research report` and `atlas
  migrations --old-api/--new-api` use the results, so migration proposals rest on the authoritative API change, not
  only on mod-pair co-occurrence.
  **Parked 2026-11-23 (owner, roadmap reassessment: "Park Exotica + minor items").**
- Prohibited: a research conclusion never turns into a migration rule automatically. Sequence: research finding ->
  validated pattern (conditions) -> migration candidate (can it safely guide an intervention?) -> approved deterministic
  rule (explicit approval, safety checks, regression evidence). Learn API patterns from other mods, never copy their code
  without the usual attribution and permission rules.
  Status: PARKED (owner 2026-11-23: 82.12, old game API; the rest done or closed, 82.4 carried by 90.5)

**80. Less hand work across the projects (owner 2026-10-21: "work them all in your preferred order")** Moved to docs/archive/ROADMAP-3-done.md (all done).

**81. Dissection: research from current mods (owner 2026-10-21: "throw current mods at bridgeforge and...** Moved to docs/archive/ROADMAP-3-done.md (all done).

**Hygiene review 2026-10-19 (owner: "perform hygiene check then check roadmap for any worthwhile additions. implement if able then commit/push").** Item 77.3's lock-test timeout is implemented: the three live psutil scans query only their real fixture PIDs in a disposable subprocess with a 30-second timeout; fixture-child shutdown also has a deadline and kill/reap fallback. A regression verifies timeout propagation as a failure. Focused validation: 11 tests pass. This bounds test execution, not the production `who-locks` command, and supplies no game evidence. See `tests/test_locks.py`.

**78. Probe enhancements (owner 2026-10-20: "add and work them all")** Moved to docs/archive/ROADMAP-3-done.md (all done).

**79. Same treatment for other components (proposed 2026-10-20).** The probe gaps have counterparts elsewhere:
- 79.1 Scanner coverage report: per mod, which checks actually ran on which files (a scan can be as hollow as a probe
  run); unread file types listed instead of silently skipped.
  **Built 2026-12-24.** `bridgeforge scan-coverage MOD [--vanilla-core CORE] [--checks] [--json]` (`scan/scan_coverage.py`) runs one real
  scan, watches which of the mod's files are opened and by which check, and lists the files none opened by type, game data first.
  A shared listing counts for the check that asked first, and opening a file is not judging it; the report says neither more.
  Over ten mods the one kind of game data no check opened was the mission briefing (`mission_text.txt`). The language and
  encoding checks and the encoding fixer read it now: of 433 briefings in the queue none is badly encoded and 33 hold CJK text, 18 of
  them in FlowerGod, which is archived. Tests: `tests/test_scan_coverage.py`,
  `test_mission_briefings_are_player_text_and_other_txt_files_are_not`.
  Status: DONE 2026-12-24 (#392)
- 79.2 Offline save fingerprint: Salvor and VoidSmith compute the same fingerprint sections from a save's XML, so a
  repaired or edited save can be compared with the probe's in-game fingerprint (78.2) and with its own original.
  **Closed 2026-11-19 (roadmap review): already built.** `save/save_fingerprint_offline.py`.
  Status: DONE 2026-11-19 (closed as already built)
- 79.3 VoidSmith Save Workshop: every written copy carries an expected-fingerprint file; the probe's reload compares
  against it, closing "one Workshop copy loaded in game" and the capacity recompute question in one run.
  **Closed 2026-11-19 (roadmap review): culled.** A VoidSmith feature; belongs in that repository's plan.
  Status: CLOSED (culled, 2026-11-19)
- 79.4 Duel, raid and capacity sub-mods: the same manifest echo, done marker and scenario format as the main probe.
  **Closed 2026-11-23 (owner, roadmap reassessment: "Cull low-value"): culled.** Consistency work for side mods; the main probe already has all three (78.1, 78.4, 78.6).
  Status: CLOSED (culled, 2026-11-23)
- 79.5 Project Go assurance import: read the new record blocks (fingerprint, content parity, scenario, exercised) as
  gate evidence; a HOLLOW member never passes CAMPAIGN.
  **Closed 2026-11-19 (roadmap review): culled.** A Project Go feature; belongs in that repository's plan.
  Status: CLOSED (culled, 2026-11-19)
- 79.6 SPW: map `campaign_perf` and combat-perf into `performance-report.json` so revivals carry a performance
  baseline (SPW roadmap item 5).
  **Closed 2026-11-19 (roadmap review): culled.** An SPW feature; belongs in that repository's plan.
  Status: CLOSED (culled, 2026-11-19)
- 79.7 **Built offline, merged (#49); live pending where it needs the rig.** Rig harness: one launcher path (probe-group live, bf-test.ps1, boot-test) with the same manifest, exit and
  done-marker handling, instead of three.
  **Done (verified 2026-11-23):** one launcher path is built (`bridgeforge/launch.py`, used by `boot-test` and `probe-group live`; `tools/bf-test.ps1` calls it; `tests/test_one_launcher.py`); the rig-live part stays as written above.
  Status: DONE 2026-10-18

**Owner follow-ups 2026-10-20 ("add both to roadmap. We should reassess other mods to see if they dropped any features").**

**77.14 Accept a single finding outside a packet.** `escalation accept` only matches findings already in an escalation
packet, and `scan --write-baseline` accepts every current finding at once. The Templars 0.9.8f `port-dropped-feature`
acceptance had to add its three keys by hand with `baseline.finding_dict_baseline_key`. Add `baseline-accept-finding
<workspace> <FINDING_ID[:FILE_PART[:EVIDENCE_PART]]> --reason` that adds only the matching keys, writes the reason to
`reports/ESCALATION_REVIEW.md` like `escalation accept`, and refuses when nothing or more than the named findings match.
**Done (verified 2026-11-23):** `bridgeforge/baseline_accept_finding.py` (`baseline-accept-finding`) is built; it refuses no match and a short reason (`tests/test_baseline_accept_finding.py`).

**77.15 Templars Requisitions submarket (proposed recreation).** `TEM_MarketPlugin` ("Requisitions": the Templar
requisitions center, a MilitarySubmarketPlugin with Templar-only stock and commission rules) existed in 0.9.8f and was
removed upstream in 0.9.9e together with its `submarkets.csv` row, so the Templars 0.9.8f port lost it by inheriting the
newer base, not by a BridgeForge change. Owner decision pending: re-create it for RC8 (like the Crusade, a separate
`jars/` class plus the data row) or accept the upstream removal. `TEM_Radiated` (the Irradiated World condition) was
removed the same way and has no gameplay worth restoring unless a world uses it.
**Owner 2026-11-23: kept queued** (after the G series).

**77.16 Dropped-feature sweep across the queue (2026-10-20, report-only).** `scan_port.dropped_features(old, new)` was run
against each workspace's `original/` download (308 of 316 had one; local report in the session scratch,
`dropped-sweep/SWEEP.md`). Results: 19 workspaces with dropped items, 38 with port wording but no drops, 59 with only
strip/remove wording, 200 with nothing. Reviewed so far:
- **All the Domain Drones: real loss, shipped (BUGS.md FIX-001).** The whole `rules.csv` (430 triggers) is missing
  from `working/` and from both archived zips; only the fixer backup remains.
- **Yunru family (7 workspaces, 119 classes each): false positive.** Each `original/` holds the whole 9-part Yunru Core
  pack, so one part's working copy looks like it dropped the other eight. The sweep must compare with the matching
  sub-folder.
- **Templars 0.9.8f:** the known Crusade loss, which confirms the check works.
- Still to review by a person: Xenoargh AI Overhaul (53 classes) and FX Core (52), likely the owner-approved fold into
  RevenantLib; Ironclads (4 classes, 25 rules.csv triggers); SEEKER (5 classes); Better Deserving S-mods (4 classes);
  Mirfak Parcel Service (3 settings, 1 rule); and the remaining rows. Next: make the sweep a command (`dropped-features
  --queue`) that matches sub-folders, records intended removals (strip plans, RevenantLib folds) so they stop showing,
  and runs before `archive`; then review the remaining rows. Every confirmed loss gets a BUGS.md entry and a recreation
  or restore item.
- Built 2026-10-20: `dropped-features WORKSPACE | --queue DIR [--write DIR]` (old tree: PORT_SOURCE, else the
  `original/` mod root with the same mod id, else the only root, else UNDETERMINED) and `reports/REMOVALS.json` (77.19).
  Real queue: 11 DROPS_UNEXPLAINED, 9 UNDETERMINED, 296 CLEAN; all Yunru parts CLEAN; All the Domain Drones CLEAN after
  the FIX-001 restore. Unexplained to review: Xenoargh AI Overhaul (53 classes), Xenoargh FX Core (52), Templars 0.9.8f
  (31, decided), Ironclads (4 classes, 25 rules), SEEKER (5), Better Deserving S-mods (4), Mirfak Parcel Service (4),
  AI-War (2), Blackrock Drive Yards (2 settings), Maelstrom Imperium Unofficial Expansion (2). Not yet run before
  `archive`; strip and fold emission into REMOVALS.json waits for the code that applies a strip or retires a folded mod.

**Owner 2026-11-23: kept queued** (after the G series).

**Automation, gap coverage and hand-work reduction (proposed 2026-10-20, owner: "if there is further automation, gap
coverage or things to make hand work easier please add to roadmap").** Each closes a gap this session hit by hand.

**77.17 Live content parity (gap that let FIX-001 ship).** A LIVE_VALIDATED run proved boot and campaign load while the
mod's whole `rules.csv` was missing. Extend the probe's `content-ids` milestone to count what the game loaded per mod
(rules triggers, hulls, weapons, wings, industries, conditions, submarkets, planets/systems added) and compare with
counts taken from the candidate's `working/` data before launch; a shortfall FAILs the run with the missing ids.
**Done (verified 2026-11-23):** `bridgeforge/live/live_content_parity.py` (`expected_content`, `parity_findings`) compares per-kind counts of what the game loaded with the working copy's data (`tests/test_live_content_parity.py`).

**77.18 Archive content parity.** `archive-preflight` compares the archive's file list with `working/` and with
`original/` (by sub-folder for multi-mod packs): a data or script file in `original/` and absent from the archive needs a
recorded removal (77.19) or the archive is refused. Run `done-audit --content-parity` once over all 160 `Done/`
archives; each confirmed loss becomes a BUGS.md entry.
- Windows portability follow-up, 2026-10-20: resolve tool-owned materialization paths before guarded cleanup, and mark
  comparison errors UNDETERMINED rather than CLEAN. Both aliased-temp and failed-comparison regressions were reproduced
  before the fix; `tests.test_content_parity` covers them. Full suite: 2,314 tests, zero failures, 13 skips; hermeticity PASS.
- First pass done by hand 2026-10-20 (owner: "run a scan over all archived mods including ironclad"; static, offline;
  each shipped zip against its own `original/`; local report `done-audit/DONE_AUDIT.md` in the session scratch).
  154 folders: 124 CLEAN, 20 REVIEW, 5 LOSS_SUSPECTED, 5 UNDETERMINED; no `.bak` or orphaned fixer backup shipped.
  - **All the Domain Drones 0.6: real loss** (FIX-001; restore done in `working/`, live run and refresh pending).
  - **Templars 0.9.8f:** decided 2026-10-20 (Crusade re-created; reports/submarkets/console CSVs follow 0.9.9e).
  - **Roider Armatura 0.2: intended retirement, unrecorded.** The Dragline (ship, variant, `ship_data.csv` row,
    IndEvo whitelists, title-screen variant) was moved together to `scratch/retired/`; nothing shipped references it;
    its sprite was left in `graphics/`. Needs a REMOVALS.json entry with the reason, and the sprite removed or kept.
  - **SEEKER 0.3.0: owner decision needed.** The shipped mod lacks the "twig" campaign subsystem (5 classes:
    `SKR_PersistentRoot`, `SKR_PersistentRootShip`, `SKR_CampaignTWIGEntity`, `SKR_TwigCampaignTracker`, `MemKeys`), the
    `ART_dimention_armor` weapon and `data/config/twig/`. The workspace escalation flagged the persistent-root class as
    save-risky; no record says the removal was decided. Compare with `Done/SEEKER-0.6` before deciding.
  - **Ironclads v.11+bf.1: intended (REVIEW).** SystemBountyEvent replaced by RC8's SystemBountyManager (owner's
    faithful-route decision 2026-10-04); FleetSpawner/TimeManager dead code reachable only through Barnard, whose
    generation was already commented out in the original. The 25 rules.csv triggers come from cutting a 0.7 vanilla
    copy of rules.csv down to Ironclads' own 170 rows; most have the same id in RC8, about 16 do not (comm-relay
    sniffer, `dialogHegRelayInterference_*`, `cargoScanSuspicious`, `flavorTextMarketUmbra`) and were not reviewed one
    by one: owner confirmation advised. REVIVAL_PLAN says FleetSpawner/TimeManager were "left as shipped" but they are
    not in the zip (doc fix). The zip ships a stale `jars/IroncladsEcon - копия.jar` (remove on the next refresh).
  - REVIEW, likely intended: Xenoargh AI Overhaul (53 classes) and FX Core (52), the RevenantLib fold; EPTA Consortium
    (36) and 2.1.3 (14), Nomads (3), Neutrino 1.8.9 and Nostalgia (2 each), Another Random SWP and Tritachyon (1);
    source-only omissions (Flu-X, Bricky Construction, RevenantLib `.java`); junk shipped (`.old`, copy files) in
    Broken Star, Exigency 0.8, Jackundor's Advanced Arms, Leon Heavy Industries, Maelstrom Superweapons (older), Sylphon,
    Neutrino 1.8.9.
  - UNDETERMINED: Arkgneisis (`ArkLeg_dev`), BF-Legacy-Fleets, Nightcross, Omega Trauma (no original with the shipped
    id); Station Augments 2.4.3+bf.1 has no zip and no ARCHIVE_NOTE.
  - Next: write REMOVALS.json entries for the intended rows so they stop showing; add the junk-file and
    copy-of-jar check to `archive-preflight`; turn this pass into `done-audit --content-parity --write DIR`.
  - **Resolved the same day (owner decisions 2026-10-20; REMOVALS.json written in each `working/reports/`, local):**
    - SEEKER: the "twig" classes were adapters for the external Twig Library, which no longer exists; the Betelgeuse was
      already rebuilt on vanilla station modules (`docs/fable-solutions/SEEKER-twig-to-ship-modules.SOLUTION.md`,
      2026-09-09). Owner accepted it as re-created; per-segment supply drain, repair rates and 50% revive left out
      (can be re-added later; `In operation/SEEKER/working/reports/TWIG_RECREATION_PLAN.md`). Module save/reload check
      is LOCAL_HANDOFF 0b item 15.
    - Ironclads: all 25 dropped triggers (161 rows) verified as the 0.7 vanilla copy, 0 Ironclads-specific, none
      restored; the 33 per-system world scripts were never generated in the original either (its SectorGen.java
      comments out all but Lomonosov, Shington, Nexus and Centronom). The stray `IroncladsEcon - копия.jar` moved out
      of `working/`. Now EXPLAINED 87/87.
    - Xenoargh AI Overhaul and FX Core: lombok runtime classes stripped (no shipped class references `lombok/`), and AI
      Overhaul's own TravelDriveStats replaced by vanilla's. Not a RevenantLib fold.
    - Better Deserving S-mods (dead code upstream), AI-War (superseded upstream by AIW_*), Maelstrom Imperium Unofficial
      Expansion (copies of its dependency's classes), Mirfak/Blackrock/Seafood (design-type keys renamed by the English
      translation; Mirfak's "rule" was a comment row): all EXPLAINED. Roider's Dragline is file-level, which REMOVALS
      does not cover yet (77.19 extension: a `files` category).
    - Queue now: 1 DROPS_UNEXPLAINED (Templars 0.9.8f: exactly the open C4 reputation stages and the console command),
      9 UNDETERMINED (no original with the shipped id), the rest EXPLAINED or CLEAN.

**77.19 Recorded removals.** Strip plans, RevenantLib folds, renamed ids and upstream removals (Templars 0.9.9e) write one
line each to `reports/REMOVALS.json` (item, reason, decision source). The dropped-feature sweep (77.16), archive parity
(77.18) and the escalation sheet read it, so intended removals stop showing and unexplained ones stand out.
**Partly built (verified 2026-11-23):** `bridgeforge/removals.py` writes and reads `reports/REMOVALS.json`; the dropped-feature sweep, archive parity (`content_parity.py`) and the archive gate (`archive_checks.py`) read it (`tests/test_file_removals.py`); left: the escalation sheet does not read it directly.

**77.20 Apply an owner decision draft.** Decisions are drafted as Markdown with checkboxes and then applied by hand
(baseline keys, the reason in ESCALATION_REVIEW.md, ROADMAP_STATUS and LOCAL_HANDOFF lines). `decision apply DRAFT`
reads the ticked boxes from a structured block in the draft and performs the matching actions (77.14 accept, schedule a
roadmap line, add a rig step), printing what it changed. Unticked boxes do nothing.
**Done (verified 2026-11-23):** `bridgeforge/decision.py` (`decision apply`) is built (`tests/test_decision.py`; 80.4).

**77.21 Natural exit everywhere.** `tools/bf-test.ps1 launch` and `boot_test` still end the game with `taskkill /T /F`;
route them through `exit_observation` so every live record can carry NATURAL/KILLED, not only `probe-group live
--natural-exit`.
**Closed 2026-11-23 (owner, roadmap reassessment: "Cull low-value"): culled.** `probe-group live` already records a natural exit (78.6, `graceful_exit.py`).
**Note 2026-12-29 (106.3 area 9): that reason was wrong.** `probe-group live` never recorded one: all 368 automated runs of the two 0.98.5a rigs say KILLED (RC8-112).
The item stays culled; the exit record now says why a run was killed, and `docs/LOCAL_HANDOFF.md` 0b has the live run that may give the first natural exit.

**77.22 Evidence queue and rig-session planner.** `board --live-pending` gathers every LIVE PENDING / NOT_RUN gate from
BridgeForge, Salvor, VoidSmith, SPW and Project Go status files (via a small machine-readable gate list per repo, R7),
groups them by rig configuration (install, Java, launcher, LunaLib, enabled set) and prints one session checklist with
the exact commands. Today the checklist is assembled by hand from five roadmaps.
**Done (verified 2026-11-23):** `board --live-pending` is built (`bridgeforge/gates.py` `live_pending_plan`; `tests/test_gates.py`; 80.2).

**77.23 Shared fixtures stay identical and line-ending proof.** The runtime-context fixture hash failed on Ubuntu CI
because the Windows working copy had CRLF. Mark hashed fixture trees `-text` in `.gitattributes` (both here and in
Project Go), and add a CI job that fetches Project Go at a pinned commit and fails when the shared
`fixtures/translation-conformance` and `fixtures/runtime-context` differ by a byte.
**Partly built (verified 2026-11-23):** `.gitattributes` marks `fixtures/runtime-context/**` and `fixtures/translation-conformance/**` `-text`, and CI job `shared-fixtures` compares them byte for byte with Project Go (`tests/test_shared_fixtures.py`); left: the job checks out Project Go's `main`, not a pinned commit, and Project Go's own `.gitattributes` was not checked here.

**77.24 Post-write verification for every backing-up writer.** FIX-001's guard (a written file must exist with the planned
bytes, else stop with the backup kept) applies to `relink`, `patch-jar-class`, `translate-apply`, `revise finalize` and
archive staging too; one shared helper in `safeio` and a ratchet test like the safe-write one.
**Partly built (verified 2026-11-23):** `safeio.verify_written` and `verify_removed` exist and are used by `apply_fix`, `patch-jar-class`, the jar batch copy-back, `translate-apply`, `revise finalize` and archive staging (`tests/test_writer_verification.py`); left: the ratchet test that fails when a backing-up writer skips the check.

**77.25 Pre-commit lints what is committed.** The pre-commit hook runs `ruff check .` over the whole folder, so untracked
agent scratch blocks unrelated commits (2026-10-20 needed `.gitignore` entries). Lint the staged and tracked files in the
hook and leave whole-directory lint to 77.13's preflight report. Also track `tools/precommit-check.ps1` and
`tools/prepush-check.ps1`: `/tools/*.ps1` ignores them, so worktrees and fresh clones get hooks that call a missing script.
**Done (verified 2026-11-23):** `tools/precommit-check.ps1` lints the staged Python files only, and `tools/precommit-check.ps1` and `tools/prepush-check.ps1` are tracked.

**77.26 Test hermeticity: reference-rig manifests.** `test_shadow_triage...test_without_a_reference_core_the_fixer_behaves_as_before`
passes in a fresh worktree and fails in the owner's checkout, because `reference_rigs.reference_core_for_game_version`
reads the repository's local, ignored reference-rig manifests. Tests must pass `repo_root` (or a fixture root) so local
rigs cannot change their result; the suite's existing "Test hermeticity FAIL" check should catch this class.
**Done (verified 2026-11-23):** `tests/test_shadow_triage.py` `test_without_a_reference_core_the_fixer_behaves_as_before` passes `repo_root`, so local rig manifests cannot change its result.

**77.27 Hand removals leave a record (FIX-001's cause).** Files moved into hand-made `scratch/removed/` folders
(All the Domain Drones' repaired rules.csv, Aivon's special_items.csv, Yellowjackets' tpc.wpn) carry no reason, so a
mistaken move shipped. Add `remove WORKSPACE PATH --reason` that moves the file to `scratch/removed/<date>/`, writes a
`REMOVALS.json` entry (77.19) and refuses when the path is a data file the mod's own content references without a
replacement; `fixer-backup-orphaned`'s sibling check flags any `scratch/removed/` file without a REMOVALS entry.
**Done (verified 2026-11-23):** `bridgeforge/hand_remove.py` (`remove WORKSPACE PATH --reason`) moves the file, writes a `files` entry and refuses a referenced file; scanner finding `removed-without-record` flags an unrecorded `scratch/removed/` file (`tests/test_file_removals.py`).

**77.13 Proposed hygiene preflight (S4 supportability; scope/design still pending).** This audit found 21 Ruff errors in pre-existing untracked agent scripts, including syntax errors, while the isolated tracked checkout passed Ruff. Add a read-only preflight that reports tracked modifications, untracked code, ignored local evidence, interpreter/dependency availability and separate tracked-tree versus whole-directory lint results. It must never delete/move files, suppress whole-directory failures, stage unrelated work, or traverse private mod/save inputs. Reuse Git's file inventory and Ruff rather than inventing a second linter. Validate on synthetic dirty/untracked/ignored fixtures, filenames with spaces and Unicode, and missing tools; unavailable checks report INCOMPLETE. A future cleanup needs explicit file-level scope. This supports item 77.7's worktree rule without discarding agent work or hiding failing scripts.
**Done (verified 2026-11-23):** `bridgeforge/hygiene.py` (`hygiene`) is built, read-only, with tracked and whole-folder ruff kept apart (`tests/test_hygiene.py`; 80.8).

## Translation-schema slice of 77.3 (owner continuation, 2026-10-19)

Further owner continuation: "Repeat for all next phases if able." Runtime-context fields in `run_manifest` and
`write_run_record` are now implemented and fixture-tested against Go, with unknown exits null. Actual interactive exit
observation and a BOUND live run remain pending. Project Go gained an opt-in copied real-mod measurement task and safe
explicit evidence capture; FlowerGod requires 712 reviews after 908 policy approvals. GUI owner review and JSON-key
consumer evidence remain open. No release or archive is authorized by these implementation receipts.

Owner: "If able continue same process in next phase." Implemented the next Project Go schema-alignment slice of 77.3;
this does not schedule the other recommendations or change S1-S4. It supplies a source-bound, fixture-tested translation
contract that a later reproducible revival case can consume.

Schema v1 is retained with additive text-line/class kinds and optional role/group metadata. The original conformance
corpus stays intact; two new shared JSON fixtures cover exact text/class bytes and protected/linked behaviour. BridgeForge
validates identities before application and stages linked copies; linked in-place use is refused. Project Go validates the
metadata and tests both shared fixtures. See `fixtures/translation-conformance/SCHEMA_V1_EXTENSIONS.md` for boundaries.
Tests: `test_translation_extended_kinds`, `test_translation_roles`, `test_translation_extension_conformance` plus the
existing translation/conformance/batch tests; Project Go `TranslationExtensionConformanceTest` and full Gradle build.
Source/static/package validation is separate from runtime: LIVE TEST NOT PERFORMED. No schema-2 migration, release,
real-mod acceptance or runtime-record change is included.

<!-- page-nav:start -->
> Page 3 of 3 of the BridgeForge roadmap. Previous: [ROADMAP-2.md](docs/archive/ROADMAP-2.md). Newest entries: [ROADMAP-3.md](ROADMAP-3.md).
<!-- page-nav:end -->

## Proposed ideas (2026-10-06, owner asked for per-project ideas; proposed, not approved) (continued)

70. **Hardening BridgeForge overall (owner 2026-10-12: 'plan any possible hardening').** **Partly implemented; original plan: `docs/HARDENING_PLAN.md`.** Grounded in measurements (cli.main() is 2,852 lines; 182 non-atomic `write_text` sites against one atomic writer; 47 delete sites; 186 workspace accepted-finding baselines; ruff checks only syntax and pyflakes) and in the defect classes of 2026-10-11/12: shared generated launcher files and an agent flag after the main class, `merge_configs` silently dropping keys, accepted baselines hiding Zorg's port bugs, archives not tied to the tested files, stale Atlas cache key, predictions treated as findings. Five phases: H1 small and high value (atomic writes, guarded deletes, launcher self-test, config contract tests, baseline hygiene, archive guard, rig control, known-failure baseline), H2 (split cli.py and scanner.py behind golden snapshots, lint and types, untrusted-input limits, test reliability), H3 evidence discipline (prediction ledger, live ledger, roadmap-lint, base-rate checks), H4 portability (line endings, long paths, pip-audit, snapshots), H5 agent guardrails. Four owner decisions listed in the plan.
    **Archive note 2026-11-23 (owner, roadmap reassessment):** items 70-75 are history from the 2026-10 hardening and planning phase; their open parts live in later items, except item 74's pending live acceptance, which stays open in item 74.
    - 70 progress 2026-10-12 (H1.1, H1.2, H1.4, H1.5, H1.6, plus regression findings): `bridgeforge/safeio.py` (`atomic_write_text/json`, `safe_rmtree/safe_unlink` refusing paths outside the stated roots, the roots themselves and links out of them); 11 state writers use it (mod changelog, group config, enabled_mods, workspace manifest, baselines, archive note, group plan) and 12 tree deletes (3 left, in escalation and java_matrix); `tests/test_safeio_ratchet.py` with `tests/safeio_baseline.json` lets bare `write_text` (171 left, was 182) and `shutil.rmtree` only shrink. `tests/test_probe_contract.py`: every probe config key Python writes is read by `ProbeConfig.java` (or listed Python-only), every key it reads is written, `merge_configs` keeps every member key, setup kinds match both sides. `bridgeforge/baseline_audit.py`: baselines carry a stamp (mod version, date) and per-key reasons; `baseline-audit` lists OK/STALE_VERSION/UNSTAMPED/NO_BASELINE (real queue: 189 unstamped, 124 none); `baseline-accept` re-stamps with a written reason; `archive_gate` refuses a stale or unstamped baseline unless `reports/SHIPPED_CHANGES.json` has a written `baseline` reason (owner decision 2026-10-12). `archive_mod` writes `Changes since the previous archive` (files and, inside changed jars, classes) into every ARCHIVE_NOTE (the live-result-current gate, 36.11, already covered 'shipped files are the tested ones'). Regression pass REG-20261012 findings: with mission-fleets and class-sweep now merged into group configs, their FAIL lines had no owner and whole groups read UNCLEAR; group_members now carries missions and classes, summary lines are skipped, a class-sweep NoClassDefFoundError naming a disabled well-known library (Console Commands, LunaLib, MagicLib, LazyLib, Radar) is an optional integration, not a failure, and `probe-group regress --rejudge SOURCE` re-judges saved logs with no game. Real results so far: Aivon-Republic's missions name two variants that do not exist (aiv_marabeth_standard, aiv_rostell_FS). Tests: `tests/test_safeio.py`, `test_safeio_ratchet.py`, `test_probe_contract.py`, `test_baseline_audit.py`, `test_archive.py`, `test_probe_group.py`, `test_regress.py`.
    - 70 H1.3 and H1.8 built 2026-10-12: `env_check.verify_rig_launchers` reads what every rig launcher really passes to java and fails `java-matrix setup` on `agent-after-main-class` (a `-javaagent` after the main class is an application argument), `prepatcher-not-last-agent`, `argfile-missing`, `prep-launcher-without-agent`, `plain-launcher-with-agent` and `argfile-shared-between-variants`; `env-check` now counts only agents before the main class and resolves `%RT%` argument files for a relative launcher path (it did not). `tests/known_failures.json` + `test_guard`: a known environmental failure (`test_child_with_cwd_inside_target_is_found`, expires 2026-11-12, reason recorded) no longer fails the full run, a second failure, an expired entry or an unnamed failure still does, a now-passing entry is reported, and `--suite-line` names it. Tests: `tests/test_launcher_selftest.py`, `tests/test_test_guard.py`.
    - 70 H3.2 and H3.3 built 2026-10-12: `bridgeforge live-ledger [--mod M] [--attention]` reads the existing run records (`In operation/_live/*.json`) and regression passes (`_regress/*.json`) into one list per mod (last PASS with version, last run, mods whose latest run was not a PASS); `bridgeforge roadmap-lint` fails when a ROADMAP item marked Done names no test file, `Tests:` line, live test id or docs/ evidence file (329 items; 3 given evidence, 1 stub tolerated in `tests/roadmap_lint_baseline.json`, which may only shrink). Tests: `tests/test_live_ledger.py`, `tests/test_roadmap_lint.py`.
    - 70 H3.1 and H3.4 built 2026-10-12: `docs/atlas_predictions.json` (committed evidence) records what live runs showed about forecast findings; `bridgeforge atlas outcome RULE --mod M --id ID --outcome confirmed|refuted|inconclusive --run TEST --note ...` appends one (a run id and a note are required), `atlas precision` reports the hit rate per rule, and `atlas forecast` annotates matching findings `[prediction confirmed by RUN: ...]`. Seeded with the two decided cases: ATLAS-READS-REPLACED DNEEP x AoTD `farming` confirmed (GRP-DNEEP-SUPPLY-BEFORE-20261011) and Arkgneisis x AoTD `orbitalworks` refuted (GRP-ARK-AOTD-J28FRP-20261012): 1 of 2 held so far. `save-doctor --cycles` now reports the base rate with every MEMORY_CYCLE (cycles among N condition markets, how many share a memory), so a culprit is not named from one cycle alone. Tests: `tests/test_atlas_predictions.py`, `tests/test_save_cycles.py`.
    - 70 H1.7, H2.3, H2.4, H5 built 2026-10-12: `install --also-enable` and `rig-reset` (`tests/test_rig_control.py`); ruff now also runs flake8-bugbear (`B`, four noisy rules ignored in pyproject); `bridgeforge/zipsafe.py` `read_limited` bounds every jar entry read in the atlas, scanner and archive (`tests/test_untrusted_input.py`, including hostile-jar atlas build); `bridgeforge agent-diff-check BRANCH` lists files a branch deleted or cut by more than a fifth before merge (`tests/test_agent_diff_check.py`).
    - 70 H5.4 done 2026-10-12 (owner request): `CLAUDE.md` (layout after the cli.py and scanner.py splits, a Hardening rules section, the mission-variant lesson), the local `AGENTS.md` mirror, `docs/LOCAL_HANDOFF.md` section 0 and the memory index were brought up to date; each named command, file and count was checked against the repo that day.
    - 70 H4 part built 2026-10-12: `rig-doctor` gains an `environment` check (WARN when Windows `LongPathsEnabled` is off or the rig or repository path is non-ASCII; `tests/test_rig_doctor_environment.py`); CI gains a `Dependency audit` job (`pip-audit`). Still open in H4: LF policy and renormalize (done later the same day) and the snapshot trigger.
    - 70 H2.5 part built 2026-10-12: `.github/workflows/weekly.yml` runs the whole suite in reverse order every Monday (`tests/run_reversed.py`) and writes the time to the job summary; first result not yet seen. The `test_locks` failure stays in `tests/known_failures.json` with its expiry.
    - 70 regression pass REG-20261012 done 2026-10-12 (all 39 groups of the validated mods, Java 25 direct launcher, probe 0.2.27): the first judge read 71 items as needing a look, 16 after `--rejudge`, 6 after the judge fixes (sweep artefacts, Nexerelin and Second-in-Command integrations, `Cloak AI` debug prints as chatter; `tests/test_probe_group.py`). Real findings: Aivon-Republic, Sylphon-RnD and The Silent Armada had missions naming variants RC8 lacks (Fatal when the mission starts); fixed (`+bf.1`, `+bf.1`, `+bf.2`), live PASS (REG2/REG5/REG6) and re-archived. Two harness faults behind LIVE_STUCK, both fixed in `bridgeforge/live_run.py`: a probe row listed by the replacer and the probe mod counted twice (Ironclads, rerun REG3 PASS) and 40 wheel ticks short of the bottom of a 58-mission list (group 10, rerun REG4: 7 PASS plus the Silent Armada finding; `tests/test_live_run.py`). Open: Vayra's Ship Pack (`ii_*` variants) and Kadur Remnant (SWP and SEEKER variants) report missing mission variants that look like references to mods not in their group; not yet confirmed. `baseline-accept --all-unstamped` started the 90-day clock for 189 baselines. `audit-explain` now refuses a path without `working/` (it had created a stray folder).
    - 70 H4 (snapshot) and H2.1 (part) built 2026-10-12: `bridgeforge state-snapshot --to DIR` is an append-only copy of `Done/`, `bridgeforge-state/`, every `In operation/*/working` and the Claude memory folder (changed files keep the older version under `versions/<stamp>/`, nothing is deleted, per-source progress, resumable; `tests/test_state_snapshot.py`); `bridgeforge/cli_commands.py` registers commands that live in their own module and `tests/test_cli_golden.py` pins the `--help` hash of all 220 commands before the rest of the `cli.py` split (full suite before it: 1858 tests, OK (skipped=1), 322 s).
    - 70 H2.1 done 2026-10-12: `bridgeforge/cli.py` is 60 lines; every command's parser and handler moved verbatim into 12 `cmd_*.py` modules (253-640 lines) registered in `cli_commands.COMMAND_MODULES`, by an agent in a worktree, merged after `agent-diff-check` showed only the intended shrink. `tests/test_cli_golden.py` hashes the `--help` of all 220 commands and passed after every group; the two dead `*-local` argv rewrites (their parsers were removed in a565e81b) were deleted. Full suite on the merged tree: 1865 tests, OK (skipped=1), 276 s.
    - 70 H2.2 done 2026-10-12: `bridgeforge/scanner.py` is 615 lines (`scan_mod`, `_scan_jars` and a re-export block); 20 `scan_*.py` modules (213-737 lines) hold the checks, cut by AST so no code was retyped. A behaviour golden over 60 `In operation/*/original` mods (about 2,500 findings, order included) was identical after each of three commits. `_scan_jars` stays because tests rebind the jar-limit constants on `scanner`. 210 finding ids across 24 modules.
    - 61/62 first live run 2026-10-12: the matrix had never clicked the launcher (added 2026-10-11), so three of four variants hung at it; fixed (`auto_click=True`, asserted in `tests/test_java_matrix.py`). `java-matrix mass --preset compare --bundle 4` over the 150 archives (6,148 s): 137 SCREEN_PASS, 13 NEEDS_LUNALIB (Fast Rendering variants only; RC8-33), none environment-sensitive between Java 25 and 28 or direct and Fast Rendering, none failing everywhere. The Fast Rendering race hypothesis from the tester's log is not supported by this run.
    - 60g(5) measured 2026-10-12 with a temporary copy of the Seeker workspace carrying the pre-fix jar from `SEEKER-0.3.0-0.98a+bf.4.zip` (copy deleted afterwards, rig restored): the probe mission and the `seeker` duel did not reproduce the wreck re-dying (peak hulks 1, frame 17 ms), but the `overwhelm` duel (forced kill at 45 s) did: frames 17 ms before the kill and 2,875 ms on average after it, worst 7,748 ms, 2,340 hulks and 2,403 ships by the time the duel plugin's `real-time-after-kill` cap ended it at 98 s real (`PROOF-DUEL2-20261012`). So the bf.4 jar reproduces RC8-27 under the duel; the probe's own combat-perf runaway stop was not exercised, because the probe's mission never destroys Bone-Breaker. **Closed 2026-10-12 (second run):** `probe-group duel` gained `ubique` (SEEKER's Ubique, ART_vectorCruiser_prototype, overwhelmed; Phased Mainframe) and `probestop` (the overwhelm duel with the probe's own `BfProbeCombatPlugin` attached). Pre-fix bf.4 jar: Ubique after its destruction 658 ms frames, 722 ships and 2,089 projectiles (`UBQ-PREFIX-20261012`); bf.5 jar: 18.9 ms, 8 ships, 41 projectiles (`UBQ-FIXED-20261012`); the Bone-Breaker overwhelm on bf.5: 17 ms, 8 hulks. `probestop` on the bf.4 jar: the probe logged `combat-perf|FAIL|runaway|hulks=441 ships=475` and ended the combat at 46 s, where the duel plugin alone had let it reach 2,340 hulks at 98 s (`PROBESTOP-20261012`). So 0.2.24's runaway stop is proven live and both patched hull mods are confirmed fixed. Rig restored; the duel mod's mission list now has five rows.
    - Mission guards 2026-10-12 (owner: a mission that is player-facing must require its dependency, be guarded, or be hidden): a mod's variants inside `if (otherModEnabled) { }` are no longer reported as missing references (`probe_config._mission_fleet_refs`, `tests/test_mod_guarded_missions.py`); Vayra's Ship Pack's `bearsfruit` case blocks are guarded by its faction picker (accepted in `reports/probe_accepted.json` with the evidence). Real defects found and fixed: Kadur Remnant `vayra_k006` pooled Vayra's Ship Pack cruisers unconditionally (now guarded, 3.2.3support6+bf.1), and Vayra's Ship Pack declared no dependencies although its plugin stops at load without LazyLib (1.2.3+bf.1, which a solo run exposed because groups share libraries). The scanner now reads `getScriptClassLoader().loadClass(<library class>)` with a throwing catch as a required library. A sweep of every working copy found the same pattern in four unarchived mods (Concordance of Protection Syndicate, Foundation of Borken, Pearson Exotronics; Neutrino tomatopaste gets LazyLib through MagicLib), to be declared when they are revived. Both mods live PASS and re-archived.
    - Zorg18 V18+bf.9 (owner screenshots 2026-10-12): bf.8's Zeta change was wrong. ZorgGen's two constants (star corona -10000; Zeta I radius 0, orbit 100, 5000 days) are bf.7's again, so the ring bands, which orbit Zeta I, circle the star ball and not a planet 5000 units away (only those two constants differed between bf.7 and bf.8, javap diff). With Nexerelin the Zorg started neutral to everyone because its New Game resets relations after `onNewGameAfterEconomyLoad`: the Bf plugin now also runs after the time pass and `data/config/exerelinFactionConfig/zorg.json` sets `hostileToAll` 3 (Nexerelin `DiplomacyManager.handleHostileToAllFaction`: -1.0 to all, including the player); live day-1 log `BF-ZORG|relations` 23 of 23 hostile, player -1.0 (ZBF9C-NEX-20261012). Zeta I and II had never had markets in any version (only the Unimatrix station did); owner asked for the same market as Unimatrix, so the Bf plugin turns each planet's condition-only market into a size 10 Zorg colony (population, spaceport, Hive Exchange), new games only; the first attempt created nothing because a planet's `getMarket()` is already a condition-only market (live ZBF9D), the second works (ZBF9E-NEX-20261012: three Zorg markets, submarket stock OK). Same version, re-archived. Not live-tested: a player commissioned with the Zorg through Nexerelin.
    - Crash report 2026-10-13 (owner, Epta Consortium 2.0.3 in a modpack with Starpocalypse and Crab Shack): opening a market sorts its stock, RC8 runs each ship's hull mods' `advanceInCampaign`, and a stocked ship has `getFleetData().getFleet() == null`, so `seven_AIcoreRefunder_alphacore` (and beta, gamma) threw a NullPointerException at `member.getFleetData().getFleet().equals(...)`. The three classes in `jars/ChangingNexus.jar` were patched with the null guard the mod's own `seven_AIcoremod_*` already use (`patch-jar-class`; patched jar copied to the owner's Downloads as `ChangingNexus-refunder-fix.jar`; Epta is not archived). New check `hullmod-fleet-dereference-unguarded` (REVIEW, tier mechanical, `scan_combat.py`, `tests/test_hullmod_fleet_dereference.py`) finds the pattern in a hull mod's `advanceInCampaign`; it flags the original Epta (3 files) and nothing else in the 300 working copies. Not live-tested: opening a market with the patched jar.
    - 2026-10-13 (owner: Templars 0.9.8f through BridgeForge, archive it and 0.9.9e, and Epta Consortium too). **Epta Consortium 2.0.3 archived** (EPTA2-20261013): besides the refunder fix, the three combat spawns (defense funnels, NAS phase and gregariousness copies) now give the spawned ship a captain with a personality (the existing fixer's change, applied to the jar's sources and patched in); the remaining findings were accepted with evidence; the live run's two probe FAILs (a hidden faction with no ships or markets, a system 2.0.3 never generates) are accepted in the mod's `probe_accepted.json`. The owner's modpack runs Epta 2.1.2 with `EptaConsortium.jar`, so the refunder fix was also built for that jar (`Downloads/EptaConsortium-2.1.2-refunder-fix.jar`); the first Downloads jar is for 2.0.3 only (renamed `ChangingNexus-2.0.3-refunder-fix.jar`). **The patcher had let a class change its superclass**: with `import ...combat.*` and another rig mod's `data/hullmods/BaseHullMod` on the compile classpath, javac chose the same-package class and the patched `seven_defensefunnels` failed to load (EPTA-20261013); `patch-jar-class` now refuses a changed superclass or interface list (`tests/test_jar_patch.py`), and the source names the type explicitly. **Templars 0.9.9e archived** (TEM099E-20261013, PASS; was set aside on 2026-09-28 as superseded by Templars 2.5.1, archived now at the owner's word). Two scanner false positives fixed: `setCustomDescriptionId("star_antioch")` is not a star type (`tests/test_total_conversion_scans.py`), and RC8 still has the `StarAge` overload of `Misc.addNebulaFromPNG` (`tests/test_signature_rewrites.py`). **Templars 0.9.8f** (April 2018, the 0.8.1a era) **ported onto 0.9.9e's code and archived** (owner choice; TEM098F2-20261013 PASS; the first run built empty Templar patrols until 0.9.9e's `default_ship_roles.json` came along, and the hull, weapon and wing rows needed 0.9.9e's tags). It needed a real port: `relink` reports NEEDS_PORT with 12 members RC8 removed (old economy connections and demand, `FleetFactoryV2`, `getCompositionDoctrine`, the 0.7 `addMarket`/`addCondition`/`RepActionEnvelope` forms) plus the removed event system its Crusades use. Zorg in a Nexerelin random sector (ZRAND-NEX-20261013, `corvusMode` false preset in the rig's Nexerelin setup file, restored afterwards): Zeta is generated with all three markets and 23 of 23 factions hostile, player -1.0, at the sector's edge (10 light-years from the nearest market); Templars instead skips its own system there and Nexerelin builds Antioch for it (`enableAntioch`).
    - CI was red on every push from 2026-10-12 to 2026-10-13 and nobody looked (owner: 'add to queue a look at GitHub CI errors'). Causes, all CI-only: the `--help` golden hashed argparse's formatted text (laid out differently per Python), then defaults holding this machine's home folder and the checkout path, then Python 3.10/3.11 marking a `nargs='*'` positional required; `docs/COMMANDS.md` carried the home folder and a Windows path; `safeio` missed junctions on Python 3.10/3.11 (no `Path.is_junction`). The golden now compares each parser as data with paths normalised, the docs render `~` and forward slashes, and junctions are read from the reparse-point attribute. CI green on all twelve jobs (run after commit 'Fix CI golden: a nargs=* positional'). Lesson: after a push, `gh run watch` the run; a local suite on one Python does not prove the matrix.
    - **Epta Consortium 2.1.2+bf.1 archived** 2026-10-13 (owner: 'package epta for now'; folder labelled 2.1.3, embedded version 2.1.2), from the workspace another session prepared (refunder guards and spawned-captain patches, five jar classes replaced, all else byte-identical; checked with javap). Brought into the standard path: report and baseline moved into `working/reports` by revive, 22 escalations re-checked against 2.1.2 sources and accepted with evidence (14 carried from 2.0.3; new: cosmetic frame counters in seven_FluxOverwhelmingCompensation, the unreachable Alicerce generator, carrier bays from seven_fllightdeck_overhauling, the seven_megfunnel CSV tail, officer list in memory, three saved scripts holding a market); the '[BF r1]' name tag dropped (2.0.3 keeps the original name). Live EPTA213-20261013 PASS with probe_accepted Narcepolis patrol and Alicerce (as 2.0.3); the probe's save checked with `save-doctor --cycles`: no cycle. Open, not proven: the Artifact 667 bounty generated live, a save reload, a Nexerelin run. Found on the way: `save-doctor`/`save-compat` read XStream element names literally, so a class with `_` in its name (saved as `__`) was CLASS_UNRESOLVED and the save WILL_LIKELY_FAIL; element names are now decoded (`_decode_element_name`, `tests/test_save_doctor.py`).
    - 63 step 5 (re-prove item 38 against the Toolbox Scheduler Fork: javap and live checks of the six overridden industries and the temporary-market pattern) is deferred to later by the owner (2026-10-12); `docs/AOTD_COMPAT_PLAN.md` step 5 stays the spec. Steps 6 and 7 are done or recorded; 60g(5) is closed above.
71. **Templar Holy Crusade re-created for RC8 (owner 2026-10-13: 'is it possible to re-create the Templar crusade system in terms of RC8? design plan').** **Plan only: `docs/TEMPLAR_CRUSADE_PLAN.md`.** Feasible: RC8's `GenericRaidFGI` (fleet-group intel with prepare, travel, payload and return stages) is what vanilla's Persean League and Sindrian Diktat punitive expeditions and the Knights of Ludd takeover use; `RecentUnrest`, market accessibility, `FleetFactoryV3`/`FleetCreatorMission` and the RC8 `RepActionEnvelope` replace the removed 0.8 event system, `RecentUnrestEvent`, trade connections and `FleetFactoryV2` (javap 2026-10-13). Proposed as a separate companion mod (`tem_crusade_bf`) so no Templars archive changes; 0.9.8f's scheduler, target pick, timings, morale formula, six endings, unrest table and player reputation rules are kept. Phases C1 to C5 (about two days) and five owner decisions are in the plan. Not started.
    - Owner decisions 2026-10-13 (plan section 6): built into the Templars versions, not a companion: the 0.9.8f port, 0.9.9e and the newer Maelstrom Templars Expanded 2.5.1 (0.98 modpack V6.2), through one RC8-API-only jar `jars/TEM_Crusade.jar` that each version lists and calls from `TEMModPlugin.onGameLoad`; accessibility -20%; stability -3 plus a 5 to 10% chance per target market of one industry disrupted on a Templar victory; defenders: response fleets by default, `MilitaryResponseScript` behind `defenderMode`, both tried live.
    - C1 to C3 and the debug mode built 2026-10-13 (plan section 5a): `jars/TEM_Crusade.jar` (source in `In operation/_shared/TEM_Crusade`, shipped in each version's `jars/src`), wired into Templars 0.9.8f port, 0.9.9e and the newer Maelstrom Templars Expanded 2.5.1 (taken in from the 0.98 modpack V6.2 as workspace `Templars-Maelstrom-Expanded`; revive UNATTENDED_DONE after its nine escalations were re-checked against the 2.5.1 sources and accepted with the 0.9.9e reasons). Design change found reading `FGRaidAction`: vanilla already moves, fights, autoresolves and calls the target's patrols; the Crusade's effects sit in `doCustomRaidAction`, so `defenderMode military` is vanilla alone. Live, short stages, both clean in `log-triage` (FATAL 0, MOD-ERROR 0, no attributed exception): **TEMCRUSADE-099E-R1** (0.9.9e, `response`): launched from Ascalon on day 0 against Westernesse (4 Persean markets, 8 fleets), 4 response fleets (178 to 200 points, 20 to 29 ships), condition on 4 markets, 3 of 4 carried, no disruption (8% roll), `end_bad`, unrest 2, condition off. **TEMCRUSADE-251-R1** (2.5.1, `military`, probe save with the Crusade running: `cmdSave returned true`): Naraka (2 markets, 6 fleets), both carried, crusaders lost 21%, `end_crushed`, unrest 3, condition off. Run 1 showed the crusaders are an unspawned route away from the player (`crusaderFleets=0`), so the crushed/defeat split now reads the route's damage (`damageTaken`). One run per mode on different targets cannot say whether the response fleets matter; 200-point response fleets look strong for a balance pass. Open: loading a save with a Crusade in it, player reputation (C4), a run with the player present (spawned fleets), version bumps (`+bf.N`) and re-archive of the two archived versions, live run and archive of 2.5.1.
72. **Lost-feature detection and a re-creation escalation (owner 2026-10-13: 'can we add some sort of fixer/automation or an escalation protocol for things like this in terms of other mods?').** The Crusade was lost without any error: RC8's `starfarer.api.jar` still has `CampaignEventManagerAPI`, `CampaignEventPlugin`, `BaseEventPlugin`, `RecentUnrestEvent` and `SectorAPI.reportEventStage` (javap 2026-10-13, RC8 vs 0.8.1a: the events package went from 90 to 60 entries), so a mod built on the 0.8 event system compiles and links, while RC8's `data/campaign/events.json` runs only `rep_tracker` and `nearby_events` (all other vanilla events commented out). `FleetFactoryV2` is gone (FleetFactoryV3 replaces it). Planned:
    - (a) Finding `legacy-event-system` (MANUAL, never auto-applied): a mod that registers events in `data/campaign/events.json`, subclasses `BaseEventPlugin`/implements `CampaignEventPlugin`, or calls `startEvent`/`primeEvent`/`reportEventStage`; evidence names each event id and class. Its explanation gives the RC8 replacement table (`GenericRaidFGI`/`BaseIntelPlugin` for staged events and reports, `RecentUnrest` for unrest, `FleetFactoryV3`, market accessibility for trade effects), from `docs/TEMPLAR_CRUSADE_PLAN.md` section 2. Needs a live proof first: does RC8 still advance a mod-registered event plugin (probe check, row in `docs/RC8_BEHAVIOUR.md`)? The finding's wording depends on it ("never runs" or "runs, but its messages and reports have no UI").
    - (b) Finding `port-dropped-feature` (REVIEW): when a workspace is ported onto another version's code (as Templars 0.9.8f onto 0.9.9e), list what the old version had and the new lacks: classes by package, `events.json` ids, `reports.csv` ids, settings and options keys, `rules.csv` triggers. A dropped feature is reported, not restored.
    - (c) Escalation packet kind `recreation`: for (a) or (b), a plan skeleton in the shape of the Crusade plan (old mechanics, RC8 replacement for each, design, tests, phases, owner decisions), filled from the finding's evidence; the owner decides whether to build it. A sweep over `Done/` lists every archived mod with either finding.
    - **Status 2026-10-18: E4 built, E3 not built; live pending.** (b) `port-dropped-feature` (REVIEW) is `bridgeforge/scan_port.py`, driven by a per-mod `working/reports/PORT_SOURCE.json` (format: `docs/PORT_SOURCE_FORMAT.md`) and covering classes by package, `events.json` and `reports.csv` ids, settings keys and rules triggers; (c) the `recreation` escalation packet skeleton is implemented with it (item 73 E4). Tests: `tests/test_scan_port.py`. No real port record has been written yet, so no archived mod has been reported by this check; writing Templars 0.9.8f's record and rescanning is LOCAL_HANDOFF 0b item 9 (OBSERVED result still to come). (a) `legacy-event-system` (E3) is not built: it waits on the live proof of whether RC8 advances a mod-registered event plugin, and on the owner choosing per mod after the E4 sweep (AUTOMATION_PLAN decision 5).
73. **Less hand work: fixers, checks and automation (owner 2026-10-14: 'design a roadmap plan for further automation, fixers, checks and anything that would let bridgeforge do more in terms of hand work').** **Plan: `docs/AUTOMATION_PLAN.md`; implemented offline 2026-10-18 except B3 and E3 (status entry below).** Measured with `finding-stats` over stored scans (300 of 316 workspaces): hardest tier none 94, auto 21, input 37, decision 56, inspect 3, code 89; 115 unattended, and applying every mechanical fixer adds none, so the gain is now in the input, decision and code tiers. Largest blockers: `description-missing` (86 mods, the only blocker for 27), `content-reference-unresolved` (7), `obfuscated-internal-api-use` (5), `preset-entry-drops-vanilla-fields` and `settings-json-override-breadth` (4 each); 662 escalation packets and 102 hand-written escalation reviews. Many stored scans predate later fixes, so phase A re-measures first. Phases: A measure (fresh scan, stale-scan report, why auto-tier findings stay open, ledger promotion report), B fixers from verified agent fixes (generation guards, compile rewrites, detach-before-save template, preset merge, wing OP and weapon rows, import resolution from the provider index), C decisions answered once across the queue (decision sheet, precedent in packets, substitution proposals, settings classification), D drafted input (descriptions from other versions and sibling mods first, translation memory, shadowing triage), E self-reviewing escalation (generated review sheet, auto-accept when every gate passes, item 72's `recreation` and `port-dropped-feature`), F checks for hand-found crash classes (hyperspace market, saved live references, provider renames beyond industries, out-of-group mission variants, mission maps, obfuscated members), G live testing without a person (generic New Game driver, overnight regression, `rig-up`, watchdog, group accept, raid scenario mod), H archive chores (rest of 60b, `revise` for `+bf.N`, migration packs). Owner decisions 2026-10-14: crafted description drafts yes, standing approvals from agreeing rulings yes, auto-accept of agent changes that pass every gate yes; and (owner: 'follow your recommendations') overnight unattended runs on the dedicated rig yes, reporting only; lost-feature plans chosen per mod after the E4 sweep. Same day: `AGENTS.md` rewritten as version 2 (the old one kept in `bridgeforge-state/agents-md-history/`): the current `revive`/escalation/`accept`/`archive` pipeline, confidence vs tier vs complexity, what may run without a person, escalation-agent rules from the review flags, sister projects; it points to `CLAUDE.md` instead of mirroring it. The plan was rewritten the same day as an implementation spec (files, behaviour, tests, done-when per item) so any AI can build it. (Status when written: not started; see the 2026-10-18 entry below.)
    - **Specification revised 2026-10-17 (owner: 'ok add/modify roadmap with these recommendations and if possible a plan on how to implement for other agent.').** Item 75's `docs/ROADMAP_IMPLEMENTATION_HANDOFF.md` refines A2, B1/B4/B6, C1, D3, E2, G5 and H2. Content fingerprints precede authoritative A1 measurement; R1-R4 precede E2 activation. Existing supporting commands do not mean these extensions are built. Current summary: `docs/ROADMAP_STATUS.md`.
    - **Implemented offline 2026-10-18; live pending.** Built and unit-tested without the game; no rig run, no real-queue `revive` and no archive of a changed mod has happened, so every "done when" that names the queue or a live run is still open (they are LOCAL_HANDOFF 0b items 1-12). A: A3 `auto-open` (one reason per open auto-tier finding, first match wins, read-only; `tests/test_auto_open.py`); A4 `finding-stats --promotion DIR` (promotion shapes with a before/after example; `tests/test_promotion.py`); A2 is superseded by item 75 R2. A1's fresh scan was run 2026-10-14 (100 of 316 workspaces unattended, local `bridgeforge-state/finding-stats/2026-10-14`) and has not been repeated. B: B1 generation and orbit guards (`tests/test_fixers_guards.py`), B4 preset field merge (`tests/test_fixers_presets.py`, approval-only after the merge fix), B5 `value-proposals` (`tests/test_value_proposals.py`), B6 evidenced or approved weapon rows, B7 import resolution from the provider index in `revive` packets (`tests/test_revive_imports.py`); **B2 Done 2026-10-18** as a decision: no rewrite rule was added because no RC8 member was involved (reason in `signature_rewrites.py`, `tests/test_signature_rewrites.py`); B3 (detach-before-save template) is not built. C: C1 `escalation sheet` with precedent and standing rulings that need a versioned semantic predicate (`tests/test_escalation_sheet.py`), C2 precedent in packets (`tests/test_escalation_sheet.py`), C3 `substitution-proposals` and the `content-reference-substitute` fixer (`tests/test_substitution_proposals.py`, `tests/test_substitutes.py`), C4 settings override classification (`tests/test_settings_keys.py`). D: D1 `descriptions draft` (`tests/test_descriptions_draft.py`), D2 translation memory reuse in `translate-batch` (`tests/test_translate_batch.py`), D3 `shadow-triage` with removal only on owner approval (`tests/test_shadow_triage.py`). E: E1/E2 report-only eligibility in `escalation review`, `--auto-accept` refuses (`ENABLED = False` in `escalation_policy.py`; `tests/test_escalation_auto_accept.py`, `tests/test_escalation_review.py`), E4 as under item 72, E3 not built. F: F1 `market-on-hyperspace-entity`, F2 compiled saved-object references, F3 provider renames for hull mods, commodities and conditions, F4 `mission-variant-not-defined`, F5 `mission-map-reference-missing`, F6 obfuscated members classified against RC8's core jars (`obfuscated-internal-api-resolved`) (`tests/test_market_on_hyperspace_entity.py`, `tests/test_saved_object_compiled.py`, `tests/test_provider_renamed_ids.py`, `tests/test_mission_variant_not_defined.py`, `tests/test_mission_map_reference_missing.py`, `tests/test_obfuscated_members.py`). G: G1 generic New Game fallback (`tests/test_new_game_generic.py`), G2 `probe-group regress --changed-since` (`tests/test_regress_changed.py`), G3 `rig-up` (`tests/test_rig_up.py`), G4 launch watchdog `LAUNCH_NO_PROCESS` (`tests/test_launch_watchdog.py`), G5 `probe-group record --accept` (`tests/test_probe_group.py`), G6 the `bf_raid` mod and `raid_run.py` (`tests/test_raid_run.py`); H2 is superseded by item 75 R5. H: H1 aggregate proof test for `audit-explain --auto` (`tests/test_explain_proofs.py`; the real-queue run is LOCAL_HANDOFF 0b item 10), H3 migration evidence required when a revision drops ids or classes (`revision_renames.py`, `tests/test_revision_renames.py`, `revise migration`). B-fixer sweeps over all 316 workspaces are recorded in the commit bodies (PREDICTED effect on the queue until `revive` runs on it). Open owner decision: whether `revive` should try the REVIEW-only fixers (B1, B4) before packeting. Merged suite 2026-10-18: 2211 tests, only the known `test_locks` intermittent failing.

74. **Zorg18 and EPTA owner follow-up (2026-10-17).** Owner decisions and acceptance steps: docs/OWNER_MOD_FOLLOWUP_2026-10-17.md. Scope: unhide Zorg Zeta planets and provide their markets in existing saves as well as new games; replace EPTA campaign-map station with the standard orbital station and correct its base version from 2.1.2 to 2.1.3. Working revisions only; live acceptance and archiving pending.

75. **Trust prerequisites and long-term roadmap refinement (owner 2026-10-17: 'ok add/modify roadmap with these recommendations and if possible a plan on how to implement for other agent.').** **Specification; R1-R6 and R8 implemented offline 2026-10-18 (entry below), every live gate pending.** Agent-ready plan: `docs/ROADMAP_IMPLEMENTATION_HANDOFF.md`; current summary: `docs/ROADMAP_STATUS.md`. Extends items 70/73, preserving their scope and evidence gates.
    - R1: pre-launch staged mod/dependency/probe/launcher identity, log binding and drift refusal across standalone/group acceptance.
    - R2: registered scans with content/context fingerprints; legacy/unknown and incomplete evidence cannot be current.
    - R3: explicit validation applicability and outcomes before auto-acceptance; missing checks remain incomplete; protect application against stale/concurrent edits.
    - R4: semantic standing-ruling predicates, conflicts/revocations and narrow fixer refusal cases; balance and save changes remain owner decisions.
    - R5: prepare once, test exact candidate, finalize without changing tested bytes; recoverable journal and preserved archives.
    - R6: reusable copied-save upgrade/save/reload/repeat scenarios, including ownership and removed-colony cases; proxy checks stay separate from live proof.
    - R7: reconcile current statuses and per-level evidence while preserving history; report mechanical throughput, review burden and live-qualified/shipped outcomes separately. Initial summary added; detailed audit pending.
    - R8: isolated snapshot restore, hash/environment checks and CLI/rig qualification before machine cutover.
    - **Order:** schemas/current-state audit; R2/A2 then A1/A3, with R1 independently; R4 and R3 report-only, then E2 only after R1-R4 pass; R5/R6 before automated revision or migration acceptance; R8 before snapshot-based cutover. Continue safe draft/report work meanwhile. Each contract names files, negative tests, acceptance and live handoff requirements. Planning approval does not authorize publication or untested archives.
    - **Implemented offline 2026-10-18; live pending.** R1: `run_manifest.py` and `run-manifest prepare|release|check` bind a run to the files staged in the rig; `accept` needs `--rig` and a manifest, group and standalone acceptance share one evaluator, legacy runs read provenance UNKNOWN; the startup-marker echo of the manifest id is not built (`tests/test_run_manifest.py`, 22 tests). R2: `scan_registry.py`, `scan-registry.json`, CURRENT/STALE/UNKNOWN/INCOMPLETE by input content, `finding-stats --rescan-stale` (`tests/test_scan_registry.py`, 16); the real queue reads UNKNOWN until that has run. R3: `escalation_policy.py` gates with PASS/FAIL/INCOMPLETE/NOT_APPLICABLE, report-only, `--auto-accept` refuses until R1/R2/R4 have live evidence and an `AUTO_ACCEPT_POLICY.json` exists (`tests/test_escalation_auto_accept.py`, 20). R4: versioned semantic predicates for standing rulings (three independent mods) and fixer refusals for C1, B1, B4, B5, B6, D3; proposals never edit mod data; stale approvals are refused. R5: `revise prepare|finalize|status|migration` with a journal; never edits tested bytes, no push (`tests/test_revise.py`, 14). R6: `save-upgrade plan|evaluate`, eight cases, PROXY_ONLY and LIVE_PENDING kept distinct from VERIFIED, no in-game evidence emitter yet (`tests/test_save_upgrade.py`, 13). R7: initial table in `docs/ROADMAP_STATUS.md`, updated 2026-10-18; the per-sub-item audit of item 70 is still open. R8: `snapshot-restore-check`, best verdict RESTORED_OFFLINE, `recoverable` stays false without the rig step (`tests/test_snapshot_restore.py`, 8). Live acceptance of each is LOCAL_HANDOFF 0b, R1 first (items 1-5); the Zorg bf.9 to bf.10 save-upgrade run and a real restore remain unrun.

**Documentation/source audit 2026-10-18 (S1 / item 75 R7):** `docs/archive/DOCS_AUDIT_2026-10-18.md` records the owned-document/GitHub checks and corrected entry points/status claims. **Open S1 blocker DOC-001:** current `archive --refresh` deletes the prior archive despite the preservation contract. Do not use standalone/group refresh on known-good artifacts until preservation and failure/retry tests are fixed. See `BUGS.md`; documentation changes do not close the implementation issue.
**Update 2026-10-18: DOC-001 fixed** (`3304c1d1`): `archive --refresh` and `probe-group record --archive --refresh` move the old archive to `Done/_replaced-<date>/<Mod>[-N]` and restore it if the new write fails (`tests/test_archive_preserves.py`, 5 tests, plus the group-path assertion in `tests/test_probe_group.py`). Not yet exercised on a real `Done/` archive: the first real refresh is the check. The paragraph above is kept as the record of what the audit found.

76. **Bounded execution and analysis reuse (S2; owner 2026-10-18: 'add to roadmap. Anything else like this we can improve or add?').** **Plan only:** `docs/EXECUTION_EFFICIENCY_PLAN.md`. Extend existing `revive-queue --jobs` and Java matrix `--parallel`, not a new distributed platform. E1 measures bottlenecks/resources; E2 reuses content/context-bound facts and recomputes affected work; E3 runs independent analysis under bounded resource/write ownership; E4 integrates cancellation, input-bound resume and bottleneck reporting. S1 supplies case identities, ownership and serial timing; S2 owns throughput delivery. Compare serial/cold/warm/parallel results and recovery controls before changing defaults; preserve qualification, owner review and live limits. Proposed adjacent improvements are analysis reuse, selective recomputation, backpressure, duplicate-work coalescing and observable recovery. No application implementation, expanded live concurrency or new policy is authorized by this planning entry.
    **Closed 2026-11-23 (owner, roadmap reassessment: "Close superseded/obsolete").** Superseded: S2 gates nothing since 2026-11-17 (item 97), and its reuse and parallel work is queued as 95.7 (scan cache) and 95.9 (parallel scanning).

77. **Recommendations after items 73 and 75 (2026-10-18; owner: "take a look at roadmaps and add recommendations as well as long term recommendations").** **Proposed, not approved; nothing here is scheduled.** Grounded in the state recorded in `docs/ROADMAP_STATUS.md` (items 73/75 implemented offline, every live gate pending) and the proposed S1-S4 strategy (`docs/STRATEGIC_ROADMAP.md`, `docs/VISION.md`); it does not change that strategy or any owner decision.
    - **Near term, in order (turn offline work into evidence):**
      - 77.1 **R1 live proof first** (`docs/LOCAL_HANDOFF.md` 0b item 1). Acceptance now fails closed without a bound run, so until one bound run passes and one edited candidate is refused, no new archive can be accepted. This is the single most valuable next hour of rig time.
        **Closed 2026-11-23 (owner, roadmap reassessment: "Close superseded/obsolete").** Bound runs are now routine: live runs read `run-manifest check` ACCEPTABLE, and drifted ones are refused at record (93.41, 93.60).
      - 77.2 **Register the queue** (`finding-stats --rescan-stale --vanilla-core ...`, 0b item 2) and publish the first authoritative counts as CURRENT / STALE / UNKNOWN buckets. Every later measure (unlocks, review burden, auto-open reasons) depends on fresh, fingerprinted scans.
        **Closed 2026-11-23 (owner, roadmap reassessment: "Close superseded/obsolete").** Never approved or scheduled (item 77's header); `target-bump` has since measured the whole queue on the new target (90.2).
      - 77.3 **Small code follow-ups** that unblock the sister projects: `manifest.java_version` and `process_exit_code` in run records (Project Go's runtime gates); accept Project Go's new schema-v1 unit kinds and fields, or agree a schema 2 with Go and shared conformance fixtures; a public installed-mods function for Salvor; a hard timeout for `test_locks` so a hung `open_files()` fails instead of stalling a suite (`docs/ROADMAP_STATUS.md`, cross-project follow-ups).
        **Closed 2026-11-23 (owner, roadmap reassessment: "Close superseded/obsolete").** Built: run records carry `java_version` and `process_exit_code`, `save_doctor.installed_mods` is Salvor's provider, and the lock-test timeout and translation-schema slice are done (the 2026-10-19 entries on this page).
      - 77.4 **Owner decisions waiting:** whether `revive` should try REVIEW-only fixers (B1 guards, B4 preset merge) before packeting; a command and approval flow for B6 weapon-row drafts; whether to build B3's detach-before-save template now that F2 finds 29 compiled cases.
        **Closed 2026-11-23 (owner, roadmap reassessment: "Close superseded/obsolete").** A list of owner questions, not work; item 73's status entry keeps the open ones (B1/B4 before packeting, B3 not built).
      - 77.5 **First revision through `revise prepare` -> bound live run -> `revise finalize`**, on Zorg bf.10 or EPTA 2.1.3+bf.2 (item 74), with the R6 save-upgrade scenario for Zorg. That one run exercises R1, R5 and R6 together and closes item 74.
        **Closed 2026-11-23 (owner, roadmap reassessment: "Close superseded/obsolete").** Never approved or scheduled (item 77's header); copied-save upgrades are queued as 97.1, and item 74 keeps its own open steps.
      - 77.6 **Release 0.4.0 after 77.1-77.5.** Source is 0.3.0 with 300+ commits since `v0.3.0` and no GitHub release for it; 0.4.0 is warranted by items 73/75, but tag it only once R1 has live evidence. Salvor pins `bridgeforge>=0.3,<0.4`: widen its range in the same change, after its provider contract test passes on 0.4.0.
        **Closed 2026-11-23 (owner, roadmap reassessment: "Close superseded/obsolete").** v0.4.0 was tagged and published on 2026-11-17 (96.4), and Salvor now pins `bridgeforge>=0.4,<0.5`.
      - 77.7 **Local agent hygiene.** Agents work in a git worktree, never in the main checkout; run `agent-diff-check` before merging; leave no untracked scripts in the checkout (the 2026-10-18 leftovers made the pre-commit hook fail for every commit there). Keep every document under 64k tokens, paged with next-page notes (owner 2026-10-18; `ROADMAP.md` and VoidSmith's work log were split that day).
        **Closed 2026-11-23 (owner, roadmap reassessment: "Close superseded/obsolete").** A standing rule, not work: agents use worktrees, and `agent-diff-check` (70) and `hygiene` (77.13) are built.
    - **Long term, by proposed release:**
      - 77.8 **S1, reproducible revival case.** Build the case record on what now exists: R1 manifests (what ran), R2 registry (what was scanned), the escalation ledger and rulings (what was decided), R5 journals (what shipped). The gap is one object that ties them per mod version; `docs/ARCHITECTURE_GAPS.md` G1/G2 describe it. Measure S1 by "a second person can replay why this archive is what it is".
        **Done 2026-10-25 for the owner-accepted bounded S1 scope** (owner: "Approve the controlled repair pilot"; "Accept the bounded S1 baseline"). [S1 completion review](docs/S1_COMPLETION_REVIEW.md) records artifact-only independent agent resume, requalification, correct stale-evaluator refusal, fresh local archive/exact retry, and current P3-P6 refusal controls. The exact-subject controlled comment-encoding repair has review PASS and full javac/RC8 Janino PASS (1/1), with executable code unchanged; unrelated whole-mod findings remain refused. Owner review time is "not measured", retained as NOT_MEASURED in the accepted baseline. Tests: `tests/test_case_identity.py`, `tests/test_case_workspace.py`, `tests/test_case_qualification.py`, `tests/test_case_operations.py`, `tests/test_case_cli.py`; fresh guarded suite 2,717 tests, OK (12 unchanged skips), hermeticity PASS. No production code or safety baseline changed in closeout; prior whole-case failures, save upgrades/publication and S2-S4 gates remain separate.
      - 77.9 **S2, bounded production lane.** Item 76's measured parallelism plus item 73's metrics: track review minutes per mod, false-positive and refusal rates per check and fixer, and promotion of recurring agent fixes, not just cleared finding counts. A fixer or check that never fires on real data, or always refuses, should be retired or narrowed. **2026-10-25 continuation:** opt-in pure-parsing reuse measured on the approved eight training cases, three rounds/96 equal complete responses; approximately 8.9% first-scan/28.0% repeated-scan reduction, with measured memory tradeoff and unchanged defaults. Owner 2026-10-25: "Accept the opt-in tradeoff", for this local parsing slice only. Guarded 2,723 tests/12 skips PASS, 83.1469862% coverage; isolated wheel checks PASS. See `docs/S2_ANALYSIS_REUSE.md`. Subsequent private serial/two-worker portfolio trial: three equal/preserved rounds, 43.2% median elapsed reduction, narrow cancel/crash/context/altered-response/existing-lock controls PASS; `docs/S2_PORTFOLIO_TRIAL.md`. Production portfolio/resource/recovery integration, governed recipe promotion and overall S2 acceptance remain open; defaults unchanged.
        **Closed 2026-11-23 (owner, roadmap reassessment: "Close superseded/obsolete").** Superseded: S2 gates nothing since 2026-11-17, and its remaining work is queued as ordinary items in item 97.
      - 77.10 **S3, behaviour and upgrade qualification.** Make R6 scenarios and soak runs routine for every revision that touches campaign state; grow `docs/RC8_BEHAVIOUR.md` only from observed runs; give the probe a startup marker that echoes the manifest id (R1 slice 2, not built) so log identity stops depending on paths and timestamps.
        **Closed 2026-11-23 (owner, roadmap reassessment: "Close superseded/obsolete").** Superseded: S3 gates nothing since 2026-11-17 (its remaining work is in item 97), and the probe's manifest-id echo is built (78.1).
      - 77.11 **S4, supportable kit.** Prove a restore on a second machine with R8 before any cutover (item 64); move the rig harness behind a documented, scripted setup so the live gates are not tied to one workstation; keep the agent contract (`AGENTS.md`) and `CLAUDE.md` current with each release.
        **Closed 2026-11-23 (owner, roadmap reassessment: "Close superseded/obsolete").** Superseded: the owner parked S4 on 2026-11-17 (S4.1-S4.4, item 97).
      - 77.12 **One evidence model across the four projects.** BridgeForge's run records, RC8 behaviour rows and translation method are already consumed by Project Go, Salvor and VoidSmith. Version those contracts (run record, translation schema, save-module API), give each a shared fixture that both sides test against, and change them only in both repositories at once. That is what keeps the sister tools from drifting apart as each grows.
        **Closed 2026-11-23 (owner, roadmap reassessment: "Close superseded/obsolete").** Superseded: CI's `shared-fixtures` job compares the shared fixtures with Project Go byte for byte (77.23), and item 94 adds sister conformance tests per phase (D3).

<!-- page-nav:start -->
> End of the last page.
<!-- page-nav:end -->

Item 83 B6 documentation checkpoint 2026-10-23: current package map, module placement, shim retirement and CLAUDE paths documented in [ARCHITECTURE.md](ARCHITECTURE.md); [B6 evidence](docs/REFACTOR_B6_CLOSEOUT.md) records validation/publication and remaining gates. B0/B1/B2/research are merged (#64/#65/#72/#73). The rest of the stack and applicable cross-repository work remain open; item 83 is not Done.

Item 83 publication checkpoint 2026-10-23: remaining B3 families, B4 audit and B5 are pushed with green hosted push CI; B6 documentation passes the full local suite (2,619 tests, 12 skips). [Stack ledger](docs/REFACTOR_STACK.md) records exact tips/runs. Draft PR creation requires owner approval; review/merge and item 83 completion remain pending.
