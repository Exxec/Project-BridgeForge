# BridgeForge repository architecture

Source-audited 2026-10-23 on the B6 stack based on `577afd3a` (B5). This is the implementation map for approved ROADMAP-3 item 83. It describes source layout and contracts, not live-game qualification or completion of proposed S1-S4 capabilities. `CLAUDE.md` is the committed agent companion; local `AGENTS.md` governs operation.

## Package map

Domain code lives in the packages below and the rest at the package root. B3 moved 114 modules; 11 root compatibility facades remain. Tests retain their leaf filenames in the flat `tests/` directory.

| Package | Responsibility |
|---|---|
| `bridgeforge/research/` | Evidence retrieval, research inputs and research command handlers. |
| `bridgeforge/atlas/` | Atlas database, extraction, census, matching and reports. |
| `bridgeforge/corpus/` | Corpus indexing, release inventory and corpus command handlers. |
| `bridgeforge/escalation/` | Packets, agents, sheets, rules and escalation decisions. |
| `bridgeforge/probe/` | Probe build/configuration, group planning, installation and reporting (`probe_record`: report, record, smoke); `revalidate_plan`: which archived groups a new build smokes or plays live (95.11). |
| `bridgeforge/rig/` | Rig setup, preferences, diagnosis, reset and rig command handlers. |
| `bridgeforge/live/` | Live-run orchestration, log/result handling and the live ledger. |
| `bridgeforge/bytecode/` | Java/bytecode/JAR analysis, toolchain and helper compilation. |
| `bridgeforge/scan/` | Scanner orchestration, parsing, registry and check families. |
| `bridgeforge/save/` | Save inspection, fingerprints, compatibility, upgrade planning and save commands. |
| `bridgeforge/fixers/` | B2 domain rewrites, common helpers and the public fixer API. |
| `bridgeforge/genome/` | The feature genome (ROADMAP-3 item 94): gene manifests (`gene.py`), proofs, the gene bank, insertion and the `gene` command. |

Root modules hold entry points (`__main__.py`, `cli.py`, `cli_commands.py`), shared models/safety/storage helpers (`models.py`, `safeio.py`, `zipsafe.py`, `source_paths.py`), workspace/archive/translation workflows not moved by B3, and the explicitly retained consumer facades. B3 did not relocate every workflow or invent a new dependency/plugin layer.

## Commands and dispatch

The generated [command/options catalogue](docs/COMMANDS.md) lists every command and counts them. The owner chose to keep this CLI on 2026-10-23: B4 grouping and deprecations are declined; see [the reference audit](docs/REFACTOR_B4_COMMAND_AUDIT.md).

`cli.py` builds the parser and handles argv/stream setup; `cli_commands.COMMAND_MODULES` imports each owner module and calls its `add_parser`. `dispatch` finds the owner and calls `run_cli`. There is no `CommandRegistry` class. Package moves change registry module paths, not command names, flags, defaults, exit codes or output contracts. To find a command's module, look up its name in `cli_commands.py`.

## Where a new module goes

1. Put domain implementation in the matching package above; keep parsing/dispatch in the owner command module and reusable logic in its leaf implementation. Shared mechanisms with real cross-domain consumers can remain at root; do not create a new package solely for one CLI name.
2. Use implementation imports, for example `from bridgeforge.scan.scanner import scan_mod` or `from bridgeforge.save.save_reader import ...`. Avoid root consumer shims inside BridgeForge. For fixers, preserve the existing public `bridgeforge.fixers` API exported by `fixers/__init__.py`.
3. Register a new command through `cli_commands.COMMAND_MODULES`; its module provides `add_parser(subcommands)` and `run_cli(args)`. A CLI change needs an intentional golden review and regenerated `docs/COMMANDS.md`, not a baseline update to conceal a refactor regression.
4. Retain descriptive leaf names and matching `tests/test_<leaf>*.py` files so touched-module selection continues to find them. Nested source paths are supported; `tests/test_source_paths.py` guards the selector and recursive audit inventory.
5. Enumerate source through `source_paths.python_sources` or `family_sources`, not a root-only glob. Checks, source fingerprints and safety ratchets must include nested files. Use `safeio`/`zipsafe` for their existing write/read boundaries; module moves must not broaden exemptions.
6. Resolve resource and repository roots explicitly. A new directory level changes `__file__` relationships; preserve the intended data location and add a focused resource-location regression where needed.

## Consumer shim rule

The move manifest `tests/refactor_module_moves.json` is the reviewed inventory of 114 B3 moves and 11 allowed facades. `tests/test_refactor_imports.py` rejects internal old-path imports, and its compatibility checks preserve object identity.

Root shims exist for Project Salvor consumers and import the implementation objects rather than copying logic. They are not the preferred internal API. Current exceptions:

| Old consumer module | Implementation |
|---|---|
| `bridgeforge.rig_prefs` | `bridgeforge.rig.rig_prefs` |
| `bridgeforge.live_run` | `bridgeforge.live.live_run` |
| `bridgeforge.scanner` | `bridgeforge.scan.scanner` |
| `bridgeforge.save_compat` | `bridgeforge.save.save_compat` |
| `bridgeforge.save_content_compat` | `bridgeforge.save.save_content_compat` |
| `bridgeforge.save_cycles` | `bridgeforge.save.save_cycles` |
| `bridgeforge.save_doctor` | `bridgeforge.save.save_doctor` |
| `bridgeforge.save_fingerprint_offline` | `bridgeforge.save.save_fingerprint_offline` |
| `bridgeforge.save_inspect` | `bridgeforge.save.save_inspect` |
| `bridgeforge.save_reader` | `bridgeforge.save.save_reader` |
| `bridgeforge.save_removal_plan` | `bridgeforge.save.save_removal_plan` |

The scanner facade also preserves `_load_lenient_json_file`; the save-doctor facade preserves `_installed`, because consumers use those private aliases. Preserve these identities until the consumer migrates. After the save-family merge and Salvor pin/import update, run Salvor against the installed BridgeForge wheel, then remove only the no-longer-needed shims in a separate reviewed change. Update the manifest and guards together; do not retire shims just because BridgeForge itself no longer imports them.

Keep move and facade commits distinct when merging if retaining the recorded `git log --follow` history matters. A facade intentionally shrinks its old file; review the moved implementation and the phase evidence rather than treating the facade as deleted logic.

## Resources and source identity

Bundled data stays at its existing package locations: `compat_sets/`, `rules/`, `scenarios/`, `packs/`, `probe_profiles/`, `java/`, `java-tools/bytecode/lib/`, and root JSON catalogues/policies. Python domain packages do not own a duplicate data copy. `pyproject.toml` remains the package-data contract. Java helper class names such as `bridgeforge.bytecode.BridgeforgeBytecode` and `BridgeforgeBytecodeRewrite` are Java namespaces, not retired Python import paths.

B3 resource guards preserve repository/profile/catalogue/Java-source locations. Source-file paths participate in stored analysis identities; after the intended stack merges, refresh stored scans with `finding-stats --rescan-stale` on the authorized queue. This documentation change does not run that mutation or renew any evidence.

## Test and CI layout

Normal discovery remains `python -m bridgeforge.test_guard`, which runs unittest and checks that checkout/probe files stay unchanged. `tests/run_partitioned.py` provides B5 fast/slow selection by the measured IDs in `tests/slow_tests.json`, rejects stale/duplicate IDs and assigns new cases to fast. CI runs four time-balanced shards on Windows and four on Ubuntu with Python 3.15 and the JDK named in `.java-version`. The Ubuntu shards run under coverage; the coverage job combines them and applies the floor. Weekly reversed-order testing remains separate. See [B5 timings and validation](docs/REFACTOR_B5_TEST_SPEED.md) for environment limits and refresh instructions.

B0/B3 guards cover recursive source inventories, safe-write allowances, internal import paths, resources, consumer identities and the CLI golden. Synthetic/static, package/consumer, hosted CI and observed game behavior remain separate evidence classes.

## Workspace and evidence boundaries

`workspace.py`/`pipeline.py` use `workspace-manifest.json`, `original-reference/` and `working-copy/`. `intake.py`/`revive.py` use the convention workspace's `original/`, `working/`, `reports/` and `scratch/`. Do not pass one layout blindly to commands expecting the other. The `case` commands read both through `case_workspace.py` (S1); B-series source moves implement no physical workspace migration.

Inputs, game installs, mod sources, saves and archives are outside this refactor. Module layout does not establish runtime correctness or authorization to mutate them. Current qualification limitations belong in [architecture gaps](docs/ARCHITECTURE_GAPS.md), [roadmap status](docs/ROADMAP_STATUS.md), [local handoff](docs/LOCAL_HANDOFF.md) and their dated evidence.

## Review and close-out

[The stack ledger](docs/REFACTOR_STACK.md) identifies branch parents and PRs; [B6 evidence](docs/REFACTOR_B6_CLOSEOUT.md) distinguishes documentation implementation from review/merge completion. Item 83 is done (2026-11-23). No new live test was performed for B6.
