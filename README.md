# BridgeForge

Offline, evidence-first tooling for reviving legacy Starsector mods: inspect preserved inputs, apply authorized
repairs on copies, escalate judgment, and qualify candidates with separate static, package and live evidence.
Revivals target Starsector 0.98.5a-RC10 / Java 17 (the second 0.98.5a hotfix, since 2026-12-17); 0.98.5a-RC9, 0.98.5a-RC7 and 0.98a-RC8, the previous targets, are the reference builds
(`bridgeforge target show`). A clean scan or successful compile is not proof that a mod loads, preserves its features
or is safe for existing saves.

**Version status, checked 2027-01-01:** this checkout identifies as 0.4.4 (the bundled probe mod is 0.3.21), the newest
[published release](https://github.com/Exxec/Project-BridgeForge/releases/tag/v0.4.4); its [receipt](docs/RELEASE_0_4_4.md) records the source, the checks
and the hashes. 0.4.3 was neither tagged nor published. The release before it is
[0.4.2](https://github.com/Exxec/Project-BridgeForge/releases/tag/v0.4.2), a full release, like
[0.4.1](https://github.com/Exxec/Project-BridgeForge/releases/tag/v0.4.1) before it (earlier ones are pre-releases). 0.4.1
fixed four security problems found in 0.4.0: do not use 0.4.0 on mods you do not trust. 0.3.0 was tagged but never published.
0.4.2's [publication receipt](docs/RELEASE_0_4_2.md) records the exact source, the checks and the artifact hashes;
[0.4.1's](docs/RELEASE_0_4_1.md), [0.4.0's](docs/RELEASE_0_4_0.md) and [0.2.0's](docs/RELEASE_0_2_0.md) receipts do the same for
those releases. Main can be ahead of the newest release: later
changes wait as fragments in `changelog.d/` until they are assembled under the next version in the [CHANGELOG](CHANGELOG.md). For a
given wheel, use the docs at its tag.

Start with the [documentation index](docs/INDEX.md), [revival guide](docs/BRIDGEFORGE_REVIVAL_GUIDE.md),
[CLI reference](docs/COMMANDS.md) and [roadmap board](docs/ROADMAP_BOARD.md) (generated from ROADMAP-3's `Status:` lines).
The long-term direction is in [VISION](docs/VISION.md), [STRATEGIC_ROADMAP](docs/STRATEGIC_ROADMAP.md)
and [NEXT_MILESTONE](docs/NEXT_MILESTONE.md); each page's first lines say what is done. Claude sessions also use
the project skills in `.claude/skills/`, among them the commit and pull-request routine, one mod from intake to archive, and
cataloguing `Done/` against a new game build.

Requires Python 3.15+. From a source checkout, create a virtual environment, activate it, then install:

```powershell
python -m pip install -e .
# Optional .7z corpus reader:
python -m pip install -e ".[archives]"
python -m bridgeforge --help
```

Run the checks before committing (the full suite takes about 10 minutes with `--jobs`; CI runs it on Windows and Ubuntu with Python 3.15):

```powershell
python -m pip install "setuptools>=68"     # for the real-backend packaging regression
uvx ruff@0.17.5 check .                    # lint; pyproject.toml refuses any other ruff version
python tools/type-check.py
python -m bridgeforge.test_guard --jobs    # full suite; also fails if the checkout changed
python -m bridgeforge docs-index --check   # docs/COMMANDS.md and docs/CHECKS.md are generated
```

Add a `changelog.d/<slug>.md` fragment instead of editing `CHANGELOG.md`; see [CLAUDE.md](CLAUDE.md) for the contributor rules.

Java/API inspection and compilation require the corresponding locally supplied JDK/game/library inputs.
Live testing additionally requires a configured isolated rig and the supported Windows driver. No game, mod or save
payload is supplied. Most maintainer PowerShell helpers and `.githooks/` are local/gitignored; a GitHub clone does
not include or require the owner's private helper scripts or absolute checkout path.

```powershell
py -3 -m bridgeforge scan C:\path\to\OldMod --output .\artifacts
```

The command writes `MODERNIZATION_REPORT.md` and `bridgeforge.compat.json` to the output directory. Pass
`--vanilla-core C:\path\to\Starsector\starsector-core` for checks requiring vanilla data; absent inputs mean unavailable
evidence. `--target-starsector` and `--target-java` select the analysis target (default `0.98.x` / Java 17), not a promise
that every selected target has been live-qualified.

The convention-layout workflow uses `intake` then `revive --vanilla-core @target` to scan/fix/rescan and prepare
unresolved owner/agent packets, then group live runs (`probe-group`) and `archive`; the
[revival guide](docs/BRIDGEFORGE_REVIVAL_GUIDE.md) section 0a gives the order. Only approved finding families can be
applied unattended. Live acceptance, archiving and publication remain separate gates, and acceptances and archiving are
the owner's decisions. See the guide before applying or launching anything. `archive --refresh` and
`probe-group record --archive --refresh` move the previous archive to `Done/_replaced-<date>/` and put it back if the
new write fails (DOC-001, fixed 2026-10-18; [BUGS.md](BUGS.md)); it has been used on real
`Done/` archives since 2026-11-19.

**Trust gates added 2026-10-18, used in live runs since 2026-11.** Acceptance of a live run now needs a run manifest that binds
the run to the staged rig files (`run-manifest prepare|release|check`, `accept --rig`, `probe-group record --accept`).
Scan freshness is judged by input content through `scan-registry.json` (`finding-stats --rescan-stale`). A revision is
prepared, tested and then finalized without changing the tested bytes (`revise prepare|finalize`). Auto-acceptance of agent
changes is report-only: `escalation run --auto-accept` refuses until its prerequisites have live evidence. Details and the
command sequence are in the [revival guide](docs/BRIDGEFORGE_REVIVAL_GUIDE.md) section 12; status per item is in
[ROADMAP_BOARD](docs/ROADMAP_BOARD.md).

**Added 2026-10-21.** `archive` and `revise finalize` now run `dropped-features` (what the older tree had
that `working/` lacks, minus `reports/REMOVALS.json`; record deliberate removals with `remove`) and a content-parity audit, and
refuse unexplained drops unless `--allow-unexplained REASON` is given. `gates.json` holds each repo's open live gates
(`gates check|lint|record`); `board --live-pending --repos DIR...` turns them into one rig session plan. `decision apply DRAFT`
runs the ticked actions of an owner decision draft, `hygiene` is a read-only preflight for agent sessions, `merge-train PR...`
merges stacked pull requests in order (it skips ones already merged), and `atlas api-usage|save-risk|libraries|migrations|exemplars`
and `api how` give static research over indexed mods, which is no proof of behaviour in the game; see the
[revival guide](docs/BRIDGEFORGE_REVIVAL_GUIDE.md) section 12b.

**Added 2026-11-15 to 2026-11-17 (ROADMAP-3 items 89-96).** A game-build registry: `target show|set|export`, and
`--vanilla-core @target` on any command. `target-impact OLD_CORE NEW_CORE` lists per mod what a new build breaks, with the
next steps (an archive is restored to a workspace first; `relink` recompiles return-type-only calls); `target-bump` runs it
with `api-diff`, `vanilla-migration` and a catalogue, then moves the target, and `retarget` moves the CLEAN workspaces,
carrying their current baselines. Gated fixers rewrite changed calls in sources and jars. `intake` takes several sources,
raw folders and `--strip-junk`; `src-to-jar` rebuilds a jar from its edited source after proving the original source
reproduces it; `close` also marks a `Done/` archive SUPERSEDED or NOT_REVIVABLE, which `done-audit` and `target-impact` then
list instead of checking; `rig-doctor` checks the launcher preferences an unattended run needs (the licence key for
presence only, never read). The six-mod batch, United Aurora Federation and Sunrider ran live on the 0.98.5a rig on
2026-11-17, started through local wrapper scripts; `probe-group live --direct` has replaced those (ROADMAP-3 95.4). See the
[revival guide](docs/BRIDGEFORGE_REVIVAL_GUIDE.md) sections 0a, 2c, 6b, 12c and 12d.

Project Go extraction observations can be joined to exact selected candidate bytes with the read-only
[localization coverage API](docs/LOCALIZATION_COVERAGE_IMPORT.md). A hash match does not establish complete coverage,
approval, rights or runtime compatibility.

## Convention-layout intake and revival

For the convention layout, start from the repository root:

```powershell
python -m bridgeforge intake C:\downloads\OldMod.zip --name OldMod --archaeology
python -m bridgeforge board
python -m bridgeforge board --write
```

`intake` preserves the ZIP in `In operation/OldMod/original/archive`, extracts the
full upstream tree under `original/extracted`, and creates a byte-matching copy of
the selected mod root under `working`. Scan/dossier evidence goes in `reports`;
`--archaeology` adds D0 evidence. Ambiguous ZIPs need `--selected-root`; no existing
mod folder is ever replaced. One call takes several sources; a raw mod folder is zipped
into `In operation/_raw-zips/` first, `--from-mods DIR` matches loose names to that
folder's mods, and `--strip-junk` takes in `<name>-clean.zip` when junk members are the
only hazards (the raw archive is kept). Intake means `ASSESSMENT_REQUIRED`: complete and
score the per-mod revival plan before editing. No compile or live test is implied.

`board` reads declared report/test/risk evidence without scanning or changing mods.
`--write` updates only `In operation/STATUS.generated.json` and `.md`, preserving
manual `STATUS.md`. Missing evidence is unknown, and a folder under `Done` is not
automatically a verified release. `rig-doctor` also warns about project-layout strays.
See [P12 workflow details](docs/P12_LAYOUT_TOOLING.md).
See [guarded promotion](docs/P12_PROMOTION.md) for dry-run-first `promote`,
prior-release retention, and explicit validation/release gates.
Vacuum's local layout and outstanding live gates are recorded in
[P12C layout evidence](docs/P12_VACUUM_LAYOUT.md).

## Manifest-based workspace workflow

The following is a separate implemented workflow. `workspace` creates `original-reference/`, `working-copy/`
and `workspace-manifest.json`; convention-layout `intake` uses `original/` and `working/`. Their workspace-only
commands are not interchangeable. The `case` commands (strategic S1) read both layouts.

```powershell
py -3 -m bridgeforge workspace C:\path\to\OldMod --output C:\work\OldMod-bridgeforge
py -3 -m bridgeforge plan C:\work\OldMod-bridgeforge --target-starsector 0.98.5a-RC10
py -3 -m bridgeforge apply C:\work\OldMod-bridgeforge --approve metadata-target-starsector-version
```

`workspace` makes an immutable reference and a separate working copy. `plan` creates a diff-backed plan and accepts additional validated JSON rule packs through `--rules`. `apply --safe` modifies only planned `SAFE` rules; `REVIEW` rules always need an explicit `--approve <rule-id>`. `rollback` restores the working copy from a named checkpoint.

Java migration packs can provide a `replace-import` rule. This particular rule parses Java through the selected JDK's
compiler API and replaces the confirmed import declaration. Other explicitly selected fixers/patch tools can change
method bodies; that is not a general semantic-migration guarantee.

## Build-environment model

`build-plan` records a selected JDK (using its `release` metadata), Java target, API/dependency JARs, discovered source roots, and an exact `javac` preview. `--starsector-install <path>` opt-in inventories every non-source JAR in that selected install's `starsector-core`, records its SHA-256 values, and supplies that captured core classpath; this covers game-bundled compile types that `starfarer.api.jar` alone does not expose. It does not compile; that remains a separately controlled step.

`compile` runs only that recorded profile and writes raw output plus classified diagnostics. If a requested API or dependency JAR is missing, `build-plan` records deterministic `compile-validation-unavailable` review findings instead of aborting; `compile` then records `UNAVAILABLE` and the pipeline continues without making a compile-compatibility claim. `compile-feedback` links available diagnostics to already-planned rule candidates and explicitly performs no automatic modification.

After a successful compile, `package-jar <workspace> <working-copy-relative-jar>` creates a deterministic JAR in `package-artifacts/`; it never replaces the input JAR. The accompanying `package-manifest.json` records input/output SHA-256 values and confirms the input was preserved.

## Controlled runtime smoke checks

`runtime-profile` records an opt-in command only. `runtime-smoke` inspects that profile unless `--execute` is supplied explicitly. A profile can label user-authored `--scenario` checks as `campaign-load`, `mission-launch`, or `custom-ui`, and records the staged workspace mod path; those labels do not prove that the game loaded it. A profile can constrain validation to a log inside its working directory with `--log-file` and one or more `--expect-log` markers; a zero exit code still fails when an expected marker is absent. This is controlled process/log evidence, not a claim of behavioral or save compatibility.

`validate` operates on the manifest-based workspace, verifies the reference and structurally re-scans its working copy.
Its current report sets runtime validation to `NOT_CONFIGURED`; creating a runtime profile does not make `validate`
execute or import a live run. Use the separately controlled runtime/probe tools and their evidence. For active Java
sources, compile validation is `REQUIRED_NOT_RUN` until a recorded full-project compile exists; a successful one-file
probe is `PARTIAL`. Compile PASS requires coverage of all active source files. `save-risk` compares persistent-ID-shaped
fields as review context; neither that comparison nor class/ID resolution proves cross-patch save compatibility.

## Integrity and automation artifacts

`doctor --json` provides machine-readable local-tool, workspace, and migration-pack compatibility checks. `conflicts <workspace>` writes `conflicts.json` and detects planned-edit conflicts plus duplicate class entries across bundled JARs. `provenance <workspace>` writes `provenance.json`, containing deterministic SHA-256 hashes for the original reference, working copy, and relevant generated artifacts.

`corpus-compare <mod-directory> --baseline <baseline.json>` is an explicit local-only comparison against a sanitized baseline. It reports fingerprint and finding mismatches as JSON and neither stores the selected path nor copies mod content into the repository. See [docs/JSON_COMPATIBILITY_POLICY.md](docs/JSON_COMPATIBILITY_POLICY.md) for the verified trailing-comma JSON policy and [docs/MIGRATION_PACK_CONTRACT.md](docs/MIGRATION_PACK_CONTRACT.md) for the evidence required before a library migration rule can load.

`archive-preflight <archive.zip>` inspects ZIP metadata without extracting it. It reports traversal, symlink, duplicate-member, wrapper-layout, and mod-root ambiguity evidence. `archive-stage <archive.zip> --output <empty-directory>` extracts only an archive whose preflight has no extraction hazards; it never writes beside or replaces the supplied archive. `corpus-audit` accepts `--max-files-per-mod` and `--max-jars-per-mod` to skip oversized inputs deterministically rather than making partial compatibility claims. Scanner and corpus artifacts retain read-only migration context for configured-class packaging, campaign identifier ownership, mission fleet references, and declared/direct API dependency evidence.

`dependency-api-check <mod> --inventory <inventory.json>` compares direct optional-mod imports with one or more explicit local API inventories. It only establishes whether imported class names are present in the supplied inventory; versions, methods, runtime load order, and behavior remain unverified.

The scanner reports `target-interface-method-missing` for supported missing RC8 interface-method shapes. A narrow fixer
exists for evidenced default implementations; it refuses unsupported/shadowed sources and remains subject to the normal
confidence/approval policy. Other interface changes still require review; successful compilation is not behavior proof.

`cross-mod-analyze <mods...>` builds a read-only graph only for the mod folders supplied on that command line: dependency edges, duplicate class ownership, and source-defined campaign-ID lookup resolution. Use `--alias DIRECTORY_NAME=MOD_ID` when a selected legacy metadata file is deliberately non-strict. `campaign-identity-inventory <mods...>` and `campaign-identity-check <mod> --inventory <ids.json>` create and consume the same kind of explicit, source-defined system/entity registry.

`release-lineage <releases...>` compares a user-ordered release sequence without inferring chronology or maintainer intent. `decompiler-review` records a hash-bound plan for a user-supplied adapter and runs it only with `--execute`; its output remains untrusted review evidence and is never compiled or applied by BridgeForge.

`library-api-inventory <library.jar> --library-id <id> --library-version <version>` records a supplied library identity alongside its class inventory. Without explicit identity/version evidence, `library-api-match` reports that assessment as unverified; wildcard imports, reflection, and bytecode-only references remain review findings rather than missing-API claims.

`migration-pack-candidate` creates a non-loadable research contract for a proposed MagicLib/LazyLib/AshLib mapping. It always requires provenance, before/after fixtures, full compile evidence, idempotence, conflict review, and save-risk assessment before a separately reviewed pack rule may exist; it never creates an executable migration.

The scanner’s LazyLib 2.6–3.0 detector is read-only and requires AST variable-type evidence before reporting the four blocked `LazyFont.DrawableString` candidates: `appendText`, `setColor`, `getColor`, and `checkRebuild`. `drawText` and `KeplerOrbit` are MANUAL only; LazyLib 3.0 Kotlin/internal-JAR evidence is dependency packaging review only. See [the candidate backlog](docs/LAZYLIB_2_6_TO_3_0_CANDIDATE_BACKLOG.json).

AshLib is also handled read-only: BridgeForge records `ashlib.version` and direct `ashlib.*` import evidence, but its public legacy-to-2.2.3 history supplies no documented removed/deprecated API replacement. Consequently, it emits no source rewrite candidates. See [the AshLib evidence record](docs/ASHLIB_CANDIDATE_BACKLOG.json).

GraphicsLib/ShaderLib is handled the same way. Its documented 0.98a removal of `MissileSelfDestruct` and `data/config/no_self_destruct.csv` is reported as MANUAL only because no replacement is documented; version/import evidence is read-only. See [the GraphicsLib evidence record](docs/GRAPHICSLIB_CANDIDATE_BACKLOG.json).

`release-evaluate <before-directory> <after-directory>` compares two explicitly selected releases without modifying either. Its machine-readable report distinguishes byte-identical content continuity and scanner-finding deltas from bytecode and runtime evidence; it never claims behavioral or save compatibility without an explicit runtime test.

## Behaviour discovery (roadmap D0-D6)

`archaeology` builds a deterministic static architecture, cross-reference and
lifecycle map; `behavior-map` derives linked behaviors, risks, hypotheses and
unknowns. `probe-baseline` imports hash-bound runtime observations without a
verdict, `hypotheses --tests` proposes adversarial tests, `behavior-diff`
classifies runtime and static changes against `expected-changes.json`, and
`coverage` emits a counts-only evidence matrix plus residual tests.

For historical behavior, `rig-create --game-version <v> --install <dedicated-dir>`
records a hash-bound reference-rig manifest without launching or modifying the
old install. Pass that manifest to `rig-doctor --reference-manifest`; the RC8
probe is deliberately skipped. `save-baseline <save> --build <id> --scenario
<name> --output <json>` turns selected `save-inspect` observations into the same
no-verdict D2 contract. Historical compatibility sets are named `era-<version>`;
unverified exact library builds remain explicit warnings. See
[docs/P10_REFERENCE_RIG_STATUS.md](docs/P10_REFERENCE_RIG_STATUS.md).

The `expect add|approve|retire|check` lifecycle keeps deliberate changes tied
to RISK/HYP/TEST ids. The CLI `release` gate requires `--behavior-diff`; open
HIGH risks, preserved unknowns, unapproved or unexplained deltas, and expected
changes that did not occur block packaging. See
[docs/DISCOVERY_FIRST_WORKFLOW.md](docs/DISCOVERY_FIRST_WORKFLOW.md).

## Bytecode inspection and remapping

`bytecode-inspect <class-or-jar>...` reads class-file bytes through pinned ASM 9.7.1 and emits JSON only; it never defines, loads, or executes a mod class. `bytecode-diff <before>... --after <after>...` compares symbolic class inventories, method opcode sequences, instruction/branch counts, and exception-table counts. `bytecode-plan <input>... --rules <rules.json>` produces review-only exact remap candidates. `bytecode-apply <input> --rules <rules.json> --approve <rule-id> --output <path>` applies only explicitly approved, exact same-descriptor method/field or type-opcode remaps to a distinct output copy; a semantic verifier rejects any other class, method, or instruction change, and JAR application also verifies every unselected archive member is byte-for-byte unchanged. See [docs/BYTECODE_BOUNDARY.md](docs/BYTECODE_BOUNDARY.md).

## Orchestration, review, and opportunity reports

`pipeline <workspace>` runs scan, plan, apply, optional bytecode/compile validation, validate, save-risk, and review-bundle in one auditable step and writes `MODERNIZATION_REPORT.md`. `packs [--root <dir>]` lists bundled migration packs with their ID, status, and scope. `review-bundle <workspace>` writes a bounded `findings.json`, an affected-file list, acceptance-criteria and context notes, and copies of the affected working-copy files, for a scoped human/agent review handoff. `inspect <workspace>` prints the workspace's paths, checkpoints, and planned migrations as JSON. `export-patch <workspace> --output <dir>` copies only the migration manifest, plan, and diff into a standalone patch package; it never includes the original mod. `opportunities <workspace>` reports heuristic, review-only library-adoption signals (MagicLib, LunaLib, AshLib, LazyLib) with no automatic change path.

## Safety

Scanning is read-only with respect to the selected mod directory. Generated artifacts are written only to `--output`.

These tools enforce reproducibility, scope, packaging, and evidence discipline. They do not automatically resolve REVIEW or MANUAL findings.


S1 local case workflow: see [the operator guide](docs/S1_OPERATOR_GUIDE.md) for the opt-in `case` commands, explicit input bindings, resumable local operations and remaining pilot gates. Existing commands retain their contracts; offline tests do not establish live or save-upgrade qualification.
