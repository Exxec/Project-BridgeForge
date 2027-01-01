# BridgeForge: notes for Claude sessions

BridgeForge is an offline, evidence-first toolkit for reviving legacy Starsector mods on
0.98.5a-RC10 (Java 17; see "Target" below). Charter: `docs/PROJECT_CHARTER.md`. Command guide:
`docs/BRIDGEFORGE_REVIVAL_GUIDE.md`. Active plan: [ROADMAP-3.md](ROADMAP-3.md); earlier decisions/history:
[page 1](docs/archive/ROADMAP.md) and [page 2](docs/archive/ROADMAP-2.md). Release history: `CHANGELOG.md`. Direction for fixers, checks and automation: item 73,
`docs/AUTOMATION_PLAN.md`, including the owner's 2026-10-14 decisions on what may run without a person. Local sessions also
have `AGENTS.md` (gitignored), the agent contract: who may decide what, escalation rules, sister projects.

## Strategic development policy (owner instructions, 2026-10-17)

Before proposing substantial implementation, read `docs/VISION.md`, `docs/STRATEGIC_ROADMAP.md` and
`docs/NEXT_MILESTONE.md`. Identify the strategic milestone advanced. Prioritize milestone blockers, critical-path
capabilities, required architecture, completion validation, then optional improvements/debt. Separate working,
incomplete, blocked and next work. Necessary small fixes may be bundled; they must not replace milestone progress.
Strategic direction changes require explicit owner approval and a recorded proposal with supporting evidence.
S1 is complete and owner-accepted (2026-10-25, `docs/S1_COMPLETION_REVIEW.md`); S2-S4 keep the status
`docs/STRATEGIC_ROADMAP.md` gives them. This policy does not itself approve implementation or publication.

DOC-001 (source-audited 2026-10-18, fixed the same day): `archive --refresh` and group `--archive --refresh` move the prior
archive to `Done/_replaced-<date>/` and restore it if the new write fails; never delete an archive. Implementation status of
items 73/75 was in `docs/archive/ROADMAP_STATUS-2026-11-26.md`; status now lives in ROADMAP-3's `Status:` lines and `docs/ROADMAP_BOARD.md` (item 101); the runs still needed on this machine are in `docs/LOCAL_HANDOFF.md` section 0b.
## Target (owner 2026-12-17)

Revivals now target **0.98.5a-RC10**, the second hotfix of 0.98.5a (owner 2026-12-17: "yes" to the bump; ROADMAP-3 item 100); its
registry entry is QUALIFIED since 2027-01-01.
Trust the build the core reports (`bridgeforge target show` prints `target_core_reports`), not a folder name or memory.
- **White_Legion:** RC9 was installed over RC7 in `C:\Program Files (x86)\Fractal Softworks\Starsector985a` (Java 17; its
  `jre\bin` has `javac`). Check what that core reports before using it as RC10.
- **Test1:** RC10 is `C:\Games\Starsector-0.98.5a-RC10`, installed beside RC9 (`C:\Games\Starsector-0.98.5a-RC9`, the
  previous target and the old core of the RC9 -> RC10 comparison) and RC7 (`C:\Games\Starsector-0.98.5a-RC7`, the build the
  gene bank (94.G3) was described against). The 0.98.5a rig `In operation\_rig-0985a` links to RC10 (repointed 2026-12-17,
  100.3) and runs Fast Rendering v1.0.10 with StarsectorPrepatcher 0.23.0, which is built for RC10 and needs no name table;
  `_rig-genes` stays on RC7 for the gene bank until 98.6.
  `C:\Games\Starsector-0.98.5a-RC3` reports RC3 (believed to be RC7 until checked, 2026-11-17; items 92.38, 92.40).
Pass `--vanilla-core @target` (any core argument resolves the token from `bridgeforge-state/target.json`; `bridgeforge
target show`). RC9 is the previous target and the reference for archives validated from 2026-11-25 to 2026-12-17; RC7 is
the reference for archives validated from 2026-11-15 to 2026-11-25; RC8
(`C:\Program Files (x86)\Fractal Softworks\Starsector`) is the reference for archives validated
before 2026-11-15. When a new game version appears: `bridgeforge
target-bump NEW_CORE` (api-diff, target-impact, catalogue and registry entry in `bridgeforge-state/targets/<build>/`, then
the new build becomes the target), the gated fixers the catalogue lists (`rc8-signature-changed`,
`jar-call-signature-changed`, `forwarding-class-method-missing`), then `bridgeforge retarget` (plan) and `--apply` for the
workspaces left CLEAN. `target export --to FILE` writes the registry the sister repos pin
(`docs/MULTI_VERSION_COMPAT_DESIGN.md`). ROADMAP-3 items 89 and 90. `target-impact`'s next steps restore an archive to a
workspace first and name `relink` for return-type-only calls (95.13); `retarget` carries a baseline that was current before
it to the new version (95.10). `Done/` keeps only the latest archive of each mod (owner 2026-11-17; older copies move to
`Done/_replaced-<date>/`); `close "Done/<Mod>" --status SUPERSEDED|NOT_REVIVABLE --reason ...`, on the owner's word, makes
`done-audit` and `target-impact` list an archive instead of checking it (95.15).

## Non-negotiables

- Understand first, modify second, validate always. Never edit an input mod in place; work on
  copies under `In operation/` or emit patches.
- Findings are `SAFE`, `REVIEW`, `MANUAL` or `UNKNOWN` with explicit confidence. `MANUAL` and
  `UNKNOWN` are never auto-applied. Compiling is not proof of behaviour.
- A claim about the game or its API needs evidence (javap output, a vanilla file, a log line).
  Record the evidence and date in the code comment or roadmap entry, as the existing code does.
  Proven runtime behaviour goes in `docs/RC8_BEHAVIOUR.md` (one row per fact, cite its id in code).
- The real Starsector install is read-only. Rig commands refuse to run unless the rig's
  `starsector-core` is a junction/symlink.
- Never commit Fractal Softworks game files (jars, art, data). The probe's mission icon is
  copied in locally for that reason (see `.gitignore`).

## Long-running commands (rule since 2026-09-27)

Every command that walks a whole queue, corpus or archive must (1) print one progress line per item
as it finishes (`[12/305] Mod: detail (38.2s)`, via `bridgeforge/progress.py`'s `report`), with
`--quiet` to turn it off, and (2) append each finished item to a checkpoint (`progress.Checkpoint`,
a `*.partial.jsonl` whose header names the inputs) so an interrupted run resumes instead of starting
over, deleting it once the full result is written. List the command in
`progress.LONG_RUNNING_COMMANDS`; `tests/test_progress.py` enforces it. Found when `finding-stats
--scan` ran 44 minutes silent over 305 workspaces, with `dependency-graph` and `corpus-index build`
the same. When running such a command from a session, run it in the background and read its
progress rather than waiting blind.

## Things learned the hard way

- Measure "before" states on a mod's `original/`, not `working/`: working copies are already
  fixed, so `compile-check` or `rebuild-from-reference` there shows nothing. `original/` usually nests
  the mod one folder down (`original/<Mod Name>/`).
- `rebuild-from-reference` merges only `.ship`/`.wpn`/`.variant`/`.skin`/`.system` JSON, not `.java`
  or CSV. It reports a CONFLICT only where the mod and RC8 both changed a value; a value only RC8
  changed takes RC8's.
- Reference installs (White_Legion only; Test1 has RC8 alone there, checked 2027-01-01) sit beside RC8 in `C:\Program Files (x86)\Fractal Softworks\`: `Starsector62`,
  `Starsector7.2`, `Starsector8.1`, `Starsector9a` (0.9a, 2018-11), `Starsector9.0` (0.91a,
  2019-05), `Starsector9.5.1a`. `SectorAPI.addMessage`/`createFleet(String, String)` were removed
  between 0.8.1a and 0.9, so API-drift checks for them need the 0.8.1a reference.

- Judge loose scripts with RC8's own Janino (`compile-check` runs it; 2026-09-27), not by pattern: Janino 2.7.8
  accepts a typed for-each over `List<String>`, but rejects lambdas and a method call on a generic-typed value
  (erased to Object). The game runs with `-noverify`, so the harness does too. 47 of 48 mods the old pattern
  flagged compile clean.
- RC8 content behaviour, live-proven 2026-09-27: a variant naming a missing weapon is a Fatal dialog at New
  Game; a missing hull mod in a variant is a Fatal once a fleet gets that variant (RC8-86, 2026-12-26). A Fatal dialog never reaches the redirected log:
  `bf-test.ps1` records dialog text in `<TESTID>.windows.txt`, and `log-triage` reads it.
- Automated runs close the game themselves (its window's close command, RC8-112); `<rig>/logs/<TESTID>.exit.json` says NATURAL, or KILLED and why.
- `bf-test launch` logs only the session it starts; a player relaunch logs only to the rig's `starsector.log`.
- Rebuild or patch a jar only with the JDK `jar` tool (or `patch-jar-class`): a jar rewritten with .NET `ZipArchive` Update mode loaded no class at all in RC8 (every class fell back to loose-script compile; Station Augments 2026-10-11).
- Edit code with Write/Edit, not Python-in-bash heredocs: `
`, `

` and `\"` inside a heredoc'd Python string are
  unescaped once by Python and land as real newlines or quotes, which broke six edits in one session. For a long
  generated file, write it to the scratchpad with Write and run it. Git Bash's `/tmp` is not Python's `/tmp` on Windows.
- The shipped copy is every root file and every top-level folder except tool/build folders (`copy_drift`); allowlists
  dropped `sun_fr/` (GRP-3) and a root `*.json.default` (GRP-7), both Fatal at startup. Probe groups must enable
  dependencies of dependencies (SPARKLE -> SOTF -> four libraries).
- A mission whose `MissionDefinition.java` names a variant RC8 lacks is Fatal when that mission is started, not at New Game
  (found 2026-10-12 in Aivon Republic, Sylphon RnD and Silent Armada; `content-ids|mission-variant:` FAIL in the probe). A
  mission row listed by both a list-replacing mod and the probe mod is one row (the game loads an id once).
- `settings.json` lists add to vanilla's, not replace (`ruleCommandPackages`, 2026-09-27; ROADMAP item 19).
- 0.6-era stations sold from the station's own cargo; RC8 trades only through markets. Give the entity a market;
  for a hostile faction, a submarket with `isBlackMarket()` is reachable with the transponder off (`rules.csv`
  `marketPostOpenNoTrade`). A one-off commodity nothing produces needs the `nonecon` tag or it will not show.
  "Any weapon" random stock must skip `restricted`/`threat`/`omega`/`dweller`/`no_sell` weapons.
- Addon retargets: check the base mod's renamed ids and sprite prefixes, and compare PNG sizes before reusing
  art (SOTF `fronsec_` -> `sotf_`, Vow redrawn). SOTF hulls are `codex_unlockable`: absent from the codex until met.

## Work that needs a local machine

Anything that needs the game install, a test rig, Windows or `In operation/` cannot be finished
in a cloud session. Build and test what you can, then add an entry to `docs/LOCAL_HANDOFF.md`
(what to run, what "done" looks like, which roadmap item) and say so in the roadmap entry.

## Skills (owner 2026-11-17)

`.claude/skills/` holds the project's skills. Use them rather than re-deriving the steps:
- `bridgeforge-pr`: the commit and PR routine, with `scripts/checks.sh` and `scripts/mutate_check.py`;
- `bridgeforge-revive`: one mod from intake to archive;
- `bridgeforge-catalogue`: Done/ against a new game build;
- `bridgeforge-rule-experiment`: whether a fixer is needed, by javap or one rig-only scratch-mod boot (item 99).
- `bridgeforge-parallel-items`: several roadmap items at once in worktrees, each independently reviewed before its PR.
- `bridgeforge-new-check`: a scanner check from its crash to its merge, with a one-minute sweep over every original and live-tested copy.
- `suite-start` and `suite-finish`: begin or resume a session from the last handoff, and close one with a handoff that can be checked;
- `suite-tools`: which sister project's check answers a question, and what its answer does not prove;
- `variant-benchmark`: make, rank and play ship variants against the fixed benchmark fleets;
- `release-manager`: prepare a release for the owner's yes (tagging and publishing need that yes for the very version);
- `skill-maintainer`: write or repair a skill so that what it tells a session to type still works.

The machine-specific skills live in each machine's `~/.claude/skills`, not in this public repository: `test1-run` (running
on the second PC), `memory-mirror`, `live-run`, `bridgeforge-live-triage`, `gene-boot-run`, `prepatcher-table` and
`gradle-mutation-check`.

## Layout

- `bridgeforge/` the package. `cli.py` builds/dispatches through `cli_commands.COMMAND_MODULES`; each owner module
  defines `add_parser(subcommands)` and `run_cli(args)`. Domain implementations live in `research/`, `atlas/`, `corpus/`,
  `escalation/`, `probe/`, `rig/`, `live/`, `bytecode/`, `scan/`, `save/` and `genome/`; B2 rewrites live in `fixers/` with its public API
  exported by `fixers/__init__.py`. Full placement and shim rules: [ARCHITECTURE.md](ARCHITECTURE.md).
  Scanner orchestration is `scan/scanner.py`; checks and shared parsing live beside it. Internal imports use those
  implementations, not the 11 root Salvor compatibility facades. `tests/refactor_module_moves.json` and
  `tests/test_refactor_imports.py` pin those boundaries. Do not remove a facade before its consumer pin/import migration.
- `paths.py` is the one place that says where things are (96.5 A2): `checkout_root()` is the source tree, `data_root()`
  holds `In operation/`, `Done/` and `bridgeforge-state/`. They are the same folder unless `BRIDGEFORGE_DATA_ROOT` names
  another, as White_Legion needs: its checkouts are worktrees under `bridgeforge-state/github-fixes/`. Never compute either
  from `__file__` (`tests/test_paths.py`). The suite never sees the variable. `hygiene` reports a plain (non-editable) or
  out-of-date installed copy of bridgeforge in the interpreter.
- `case_workspace.py` is the S1 read-only adapter for both workspace dialects; it grants no mutation or qualification rights.
  S1 is complete; its record is `docs/S1_PROGRESS.md`.
- `tests/` unittest suite; `tests/support.py` has `resolved_temp_dir()`, `link_dir()` and `write_text()` (import it as `_write`; 96.5 C9). `tests/run_partitioned.py` runs CI's
  shards (`--shard K/N`, by `tests/module_timings.json`) and the pre-push hook's fast partition (`tests/slow_tests.json`).
- `probe-mod/` the in-game probe (Java, public API only); built by `build-probe-mod`.
- Gitignored and local-only: `In operation/`, `Done/`, `AGENTS.md`, `tools/*.ps1` (except
  `bf-test.ps1` and the scripts the hooks call), `.githooks/` (old local hooks; the tracked ones are `tools/githooks/`). RevenantLib is a separate private repo, `Exxec/RevenantLib`
  (`working/`, `original/`, `reports/`); `revenantlib-check` verifies it provides what the fixers call.

## Hardening rules (ROADMAP item 70, 2026-10-12)

- Write files with `safeio.atomic_write_text`/`atomic_write_json` and delete trees with `safeio.safe_rmtree(path, allowed_roots)`
  (refuses junctions and paths outside the roots). `tests/test_safeio_ratchet.py` counts bare `write_text`/`rmtree` per file
  against `tests/safeio_baseline.json`, which may only shrink.
- Read jar and zip entries of untrusted mods only through `zipsafe.read_limited`, `zipsafe.read_class` (None for an oversize
  class, so a walk goes on with the rest of the jar) or `zipsafe.entry_sha256` (a streamed hash); never `ZipFile.read` or
  `.open(...).read()` without a size. `tests/test_safeio_ratchet.py` `BoundedZipReadTests` fails on a new one (93.33).
  An entry's name is untrusted too: give javap a class only as `zipsafe.javap_class_name(entry)`, and skip the entry when that
  is None. javap's launcher reads an argument starting with `-J` as a JVM option (93.45). Write a javac `@` file only through
  `java_toolchain.javac_argument_line`, which refuses a line break (javac ends a token there even inside quotes), and give
  every javac run `-proc:none`: a mod's jar on the classpath may declare an annotation processor (93.46). Never build a
  cmd.exe line or a PowerShell script from a mod's text: pass a path to PowerShell in an environment variable, and make a
  name from a mod's id plain first (`mass_test.log_name_for`). `launch.command_line` refuses `"`, `%` and `!` (93.47).
  Write a jar entry to disk only under a name `javap_class_name` accepts, and check the path stays in its folder: Python's
  zipfile on Windows reads `\` in a name as `/`, Java does not (93.48).
- Accepted-finding baselines are stamped with the mod version and expire on any version change (`baseline-audit`,
  `baseline-accept`); `archive` refuses a stale baseline unless `reports/SHIPPED_CHANGES.json` carries a written `baseline` reason.
- `tests/known_failures.json` lists known environmental failures by full test id (`tests.test_x.Class.test_y`) with an expiry;
  `test_guard` reports them without failing.
- `tests/test_cli_golden.py` pins the `--help` hash of every command: a change to the command line fails it; if deliberate,
  `python -m tests.test_cli_golden --write` and review the diff.
- Before merging an agent's branch run `bridgeforge agent-diff-check BRANCH` (deleted files, files cut by over a fifth).
- Line endings are LF (`.gitattributes`; batch files CRLF). `state-snapshot --to DIR` keeps an append-only copy of `Done/`,
  `bridgeforge-state/`, the working copies and the memory folder. It runs by itself after every archive when
  `bridgeforge-state/snapshot.json` names a destination (owner rule 2026-10-12: after major new revisions, not on a weekly
  clock). `rig-reset` returns a rig to a known state.
- Live harness: the game launcher waits for a click (`auto_click=True` for any new boot path); the probe row in the mission
  list is found by unique mission id and the list is scrolled two ticks per row. A LIVE_STUCK with no `combat-round` line in
  the log means another mission started, not that the probe's combat hung. `probe-group live` pins the resolution and
  `canSkipTutorial` and restores the owner's values (93.28). `rig-doctor`'s `launcher_prefs` check asks only whether a
  licence key is stored: the key is never read, printed or copied (owner rule 2026-11-17).
- Run ruff as `uvx ruff@0.17.5 check .` (Test1's project `.venv` has the same version, checked 2027-01-01). `[tool.ruff] required-version` in `pyproject.toml` pins it: ruff refuses to run at another version, the
  hooks and `checks.sh` run `uvx ruff@<pin>`, and CI's ruff-action names the same version (96.5 C8; change them together). It runs pyflakes, flake8-bugbear (`B`),
  flake8-bandit (`S`) and blind-except (`BLE`); `pyproject.toml` names the rules that are off and why.
- Workspace arguments take a path (`"In operation/<name>"`); `audit-explain` refuses one without `working/`.

## Checks before committing

```bash
uvx ruff@0.17.5 check .                   # pyflakes + bugbear + bandit + syntax; one-line statements are house style
python -m bridgeforge.test_guard --jobs   # full suite in parts at once (9 minutes in 20 parts on Test1); also fails if the checkout changed
python tools/type-check.py                # pinned mypy; no file may gain type errors
python -m bridgeforge docs-index          # after adding a check or CLI option; commit docs/*.md
uv lock --check                           # after touching pyproject dependencies
```

The tracked hooks in `tools/githooks/` run ruff and `docs-index --check` before a commit. Before a push they lint the branch's
changed files, check the docs, then run the fast cases of the cross-cutting tests plus the tests named after or importing a
changed module (`merge_train.select_test_modules`; a module over 25 importers is left to CI; 96.5 C5). Enable them once per clone with `git config core.hooksPath tools/githooks`. The relative
path works in every worktree, and `bridgeforge hygiene` reports when they are off (96.5 C1).

Optional extra: `pip install ".[archives]"` (py7zr) lets `corpus-index` read `.7z`; tests needing it skip
without it. The web-session hook installs it.

After a push, watch the run (`gh run watch <id> --exit-status`): CI was red for a day unnoticed (2026-10-13) because a local suite on
one Python passed while argparse output, home and checkout paths, and junction handling differ on the CI matrix.

CI (`.github/workflows/ci.yml`) runs all of these, plus four time-balanced test shards on Windows and four on Ubuntu with
Python 3.15 (`tests/run_partitioned.py --shard K/4`, weighted by `tests/module_timings.json`; refresh it with
`tools/module-timings.py` from a `--timings` run when shards drift apart). The Ubuntu shards run under coverage and a coverage
job combines them and applies the floor (`[tool.coverage.report] fail_under` in pyproject; raise it when coverage rises, never
lower it); 96.5 C2. A pull request that changes only documents runs Lint and the test modules in
`tests/doc_tests.json`; a push to main always runs everything (`tools/ci-scope.py`, ROADMAP-3 96.5 C3).

## Test conventions

- Use `resolved_temp_dir()` for path-sensitive fixtures: Windows runners use 8.3 temp aliases
  (`RUNNER~1`) and product code resolves paths.
- Use `link_dir()` for a rig's `starsector-core`: a junction on Windows, a symlink elsewhere.
- Tests must not write into the checkout (`test_guard` fails the run if they do).
- Every new finding id needs a test that names it; `tests/untested_checks_baseline.json` may
  only shrink (`test_untested_findings_can_only_shrink`).
- `tests/support.py` is shipped in the sdist (`MANIFEST.in`).

## Mod changelog (owner rule 2026-09-30)

`MOD_CHANGELOG.md` lists bigger updates to revived mods by date, with mod name and version (`archive` adds one per
archived mod). Add a line with `bridgeforge mod-changelog add MOD "what changed" --version V` for any other bigger
update: a new revision, a crash fixed, a translation. When a shipped mod changes after archiving, iterate its version
(`+bf.N`) and record it there.

Both machines write these records, so they are fragments (96.5 A7): an entry is a file in `mod-changelog.d/` and a
licence decision is `bridgeforge/release_policy.d/<mod>.json`. Never edit `MOD_CHANGELOG.md` or `release_policy.json` by hand
for a new record. Readers (`mod_changelog.merged_text`, `release._load_policy`, the master log) see the file and its
fragments together; `release-notes assemble` folds both at release time, and `release-notes --check` lists them.

## Commits and roadmap

- Commit subjects follow the roadmap: "Fix item N: ...", "Add item N: ...". The body explains
  what was found, the evidence, and ends with the full-suite result, e.g.
  "Full suite: 966 tests, OK (skipped=10)."
- Every sub-item of `ROADMAP-3.md` (`- NN.M ...`, and a top-level `**NN. ...**` item without sub-items) ends with one
  `  Status:` line (item 101): `OPEN`, `PR #N`, `NEEDS-LIVE (what)`, `NEEDS-OWNER (what)`, `PARKED (owner DATE)`,
  `DONE DATE (#PR)` or `CLOSED (why)`; a remainder takes its least-finished state plus a note. Add or update it with the
  change: `PR #N` when the PR opens, `DONE <date> (#PR)` when the item is finished. Keep the evidence (what was built,
  which tests cover it) in the prose; older entries still carry `**Done <date>.**` and `roadmap-lint` still checks them.
  After a merge, `bridgeforge roadmap-status merged N` sets DONE on every item that says only `PR #N`.
  Then regenerate the board (`bridgeforge roadmap-board --write docs/ROADMAP_BOARD.md`). `roadmap-lint` fails a new
  sub-item without a Status line; `tests/roadmap_status_baseline.json` only shrinks (`roadmap-status prune-baseline`).
  Before a release or a roadmap review, run `bridgeforge roadmap-board --gh` (merged PRs still named as open work, open PRs
  no Status line names), and `roadmap-archive-done` to move finished items to `docs/archive/ROADMAP-3-done.md`.

## Changelog fragments (ROADMAP-3 item 80.1)

A pull request adds `changelog.d/<slug>.md` (one bullet) and never edits `CHANGELOG.md`; `bridgeforge release-notes assemble
[--version V]` moves the fragments under the top `## <version> (unreleased)` heading at release time. See `changelog.d/README.md`.

## Generated files and merges (ROADMAP-3 item 80.1)

`tests/cli_help_golden.json`, `docs/COMMANDS.md`, `docs/CHECKS.md` and `docs/ROADMAP_BOARD.md` (item 101) are generated. `.gitattributes` marks them `merge=bfregen`.
Enable the driver once per clone (git never runs a repository-supplied driver by itself):

```
git config merge.bfregen.name "regenerate generated files"
git config merge.bfregen.driver "python tools/merge-regen.py %O %A %B %P"
```

On a conflict the driver takes the other side and records the path in `<git-dir>/bf-regen-needed`; then run
`python tools/regen-generated.py` (reruns `python -m tests.test_cli_golden --write`, `python -m bridgeforge docs-index` and `roadmap-board --write`),
review and commit. Without the driver, resolve such a conflict the same way by hand. `test_cli_golden` and `test_checks_index`
still fail a stale file in CI.
