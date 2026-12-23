# S-series implementation plan

**Owner decision, 2026-11-17:** "Park S4. Stop treating S2 and S3 as gates." S4 (the second operator, supported configurations, private exchange, support and publication) is parked. S2 and S3 gate nothing. Their remaining work is queued as ordinary items in [ROADMAP-3](../ROADMAP-3.md) item 97.

**Current S1 status, 2026-10-25:** complete for the owner-accepted bounded RC8 local-new-game scope.
[S1_COMPLETION_REVIEW.md](S1_COMPLETION_REVIEW.md) records the exact approvals, controlled-P2/full-build evidence,
independent agent resume, archive/retry and refusal controls. Active human-review time is NOT_MEASURED in the
accepted baseline; S2 comparisons must measure it before claiming a reduction. Earlier proposal/approval gates
below are historical where superseded by the current status and evidence.

Owner instruction, 2026-10-24: "plan S series implementation then proceed to start S1". This authorizes planning S1-S4 and starting S1 implementation; later release acceptance, real-asset selection, game/save changes and publication retain their existing gates. The 2026-10-17 strategy remains the outcome definition. No calendar dates or version numbers are promised.

Implementation base: `docs/b6-closeout` (`8736e13a`), branch `feat/s1-workspace-contracts`. The B stack is published/validated but not all merged; this is a dependent implementation branch, not a change to main. Keep main, originals and unrelated worktrees intact. No PR creation, push or merge is included in this slice.

## Delivery order

| Slice | Deliverable and existing seams | Acceptance / dependency |
|---|---|---|
| S1.1 | Compatibility/policy map; bounded qualification profile design | Record differences among workspace/intake, validate, archive CLI/primitive, release and promotion before adapting them; profile enforcement waits for explicit supported-flow review |
| S1.2 | Read-only workspace view over both dialects | Open valid layouts without writes; refuse mixed layouts, traversal, junctions, overlapping roles and unsupported schemas; original selection is explicit or referenced, never guessed from a first match |
| S1.3 | Versioned case, candidate and receipt records | Stable case ID; exact selected bytes plus dependency/core/tool/policy context; changed inputs invalidate receipts; legacy provenance remains unknown; reuse scan registry/run-manifest/revise identities where semantics match |
| S1.4 | Shared qualification evaluator and selected caller adapters | Same declared profile/inputs give identical obligations/results; missing obligations remain INCOMPLETE; existing legacy APIs retain their meanings; compile/static/package/dependency/API/live/save dimensions remain separate |
| S1.5 | Prepare/run/finalize operation receipts | Exact staged identities; refuse post-test mutation; no final version bump; failure injection preserves originals/prior archives; retry/concurrent/stale operations cannot duplicate writes |
| S1.6 | Minimal operator flow, guide and pilot | Review CLI spelling before adding it; cover P1-P6 in NEXT_MILESTONE, both workspace forms, real eligible rig positive and drift negative; measure operator steps/active review/elapsed wait; independent resume and owner acceptance |
| S2.1 | Fresh cohort baseline and resolution snapshots | S1 accepted contracts; owner-selected training/holdout cohort, source/provider authority and denominators; no historical stored scan treated as fresh measurement |
| S2.2 | Content-bound analysis reuse | Explicit cache keys over all relevant inputs/tool versions; cold/warm equality, changed-input refusal and bounded memory; existing indexes remain rebuildable views |
| S2.3 | Governed recipe/ruling reuse | Executable preconditions, positive/refusal/idempotence tests, revocation and held-out review; MANUAL/UNKNOWN/save/balance gates unchanged; E2 stays disabled absent its independent gates |
| S2.4 | Resumable portfolio orchestration | Follow EXECUTION_EFFICIENCY_PLAN; read-only work parallel first, ordered mutation/ledgers/archives; three repeatable runs, cancellation/worker failure recovery; owner sets worthwhile measured improvement before defaults expand |
| S3.1 | Feature/behavior obligations and reference observations | S1 identities plus S2 provenance; known baseline versus unavailable reference explicit; expected deviations need scope/authority |
| S3.2 | Scenario families and impact selection | New-game/campaign/combat/integration families each have healthy and known-bug controls; uncertain impact widens tests or remains unresolved; reuse D-series/probe/scenario tools |
| S3.3 | Copied-save upgrade lineage | Explicit owner-authorized old-save load/migration/save/restart/reload/repeat; primary saves untouched; persistent identity/idempotence assertions; static XML/class checks never become runtime proof |
| S3.4 | Maintained qualification and regression feedback | Changed provider/rule/candidate reopens affected obligations; residual human test list; runtime findings become tested checks/recipes with healthy controls |
| S4.1 | Supported version/configuration contracts | S1-S3 outcomes; explicit offline/live tiers, migration/refusal behavior and declared toolchain; additional game target is a separate support investment |
| S4.2 | Private-payload exchange and recovery | License/local-only/credits survive export/import; corrupt/interrupted restore refuses safely; rebuild indexes and reproduce qualification in an isolated destination |
| S4.3 | Second-operator clean-machine trial | Independent setup/resume/recovery without hidden paths/hooks/chat; measure manual setup and operational limits |
| S4.4 | Support/release acceptance | Owner approves supported environments, retention, maintenance commitment and publication scope; CI portability and real live qualification reported independently |

```mermaid
flowchart LR
  A[S1.1 contracts] --> B[S1.2 workspace view]
  B --> C[S1.3 identities and receipts]
  C --> D[S1.4 qualification]
  D --> E[S1.5 operations]
  E --> F[S1.6 pilot acceptance]
  F --> G[S2 bounded production]
  G --> H[S3 lifecycle and upgrades]
  H --> I[S4 supportable kit]
```

## First supported lane and unresolved choices

Start with offline, read-only adaptation of a single RC8 revival workspace, supporting manifest and convention/intake physical layouts without relocating data. The eventual initial operator lane is local-maintainer qualification, not distributable publication. The proposed `rc8-local-new-game/v1` obligation design is in S1_CONTRACT_MAP.md; it is not an enabled approval policy. P5 save/persistence changes remain human-routed and cannot pass a new-game profile as upgrade qualification.

S1 may implement offline contracts before pilot selection. Before mutating integration/finalization, settle the supported entry points, exact qualification profile and local-archive policy. Real pilot identities/licenses, rig/reviewer capacity and scope are still needed for S1.6; no private mod or save is selected by this plan. S2-S4 are planned, not started or operationally accepted.

## Status and handoff

| Slice | State | Evidence / next action |
|---|---|---|
| S1.1 | COMPLETE, bounded scope accepted 2026-10-25 | S1_CONTRACT_MAP.md and S1_COMPLETION_REVIEW.md; versioned local-new-game v2 |
| S1.2 | Initial read-only adapter IMPLEMENTED OFFLINE | `bridgeforge/case_workspace.py`, synthetic `tests/test_case_workspace.py`; results in S1_PROGRESS.md |
| S1.3 | Case/candidate/receipt store IMPLEMENTED OFFLINE and validated | S1_CASE_RECORDS.md and S1_PROGRESS.md; generic receipts remain unverified |
| S1.4 | Read-only evaluator IMPLEMENTED OFFLINE and validated | S1_CASE_RECORDS.md; no legacy caller policy change |
| S1.5 | Prepare/run/finalize library IMPLEMENTED OFFLINE and validated | S1_CASE_RECORDS.md; private legacy archive adapter, exact retries/preservation |
| S1.6 | COMPLETE for owner-accepted bounded scope, 2026-10-25 | S1_COMPLETION_REVIEW.md; both-layout live/archive evidence, approved controlled repair/full compile, P3-P6 refusals, independent agent resume and accepted limited timing baseline |
| S2.1 | READ-ONLY BASELINE STARTED, owner-approved 2026-10-25 | S2_COHORT_PROPOSAL.md and S2_PROGRESS.md; three serial baseline passes verified, defaults unchanged, threshold deferred; S1 bounded acceptance is recorded separately |
| S2.2 | INITIAL OPT-IN PARSING REUSE, measured tradeoff accepted | S2_ANALYSIS_REUSE.md; owner "Accept the opt-in tradeoff", three rounds/96 equal responses, explicit payload/entry limits, defaults unchanged; broader acceptance remains open |
| S2.3 | INITIAL TRIAL AND GATE, 2026-11-01 | S2_RECIPE_GOVERNANCE.md; `recipe-trial` on the approved cohort: three equal runs, 2 ready for owner review, 1 blocked, 24 needing more evidence; approves nothing, no policy or default change |
| S2.4 | INITIAL PRODUCTION READ-ONLY LANE IMPLEMENTED AND VALIDATED | S2_PRODUCTION_PORTFOLIO.md; 2,741 tests/12 skips, three equal real-cohort runs, actual coordinator death/recovery, exact reuse, unchanged defaults; broader S2 acceptance remains open |
| S3.1 | INITIAL READ-ONLY IMPLEMENTATION, owner-directed 2026-10-25 | S3_PROGRESS.md and S3_COMPARISON_GUIDE.md; exact case-bound obligations and comparison, unknown feature preservation |
| S3.2 | INITIAL OBSERVATION ADAPTER | S3_PROGRESS.md and S3_OPERATOR_GUIDE.md; approved cohort eligibility, bound catalogs/named runs and preserved real callback-control pair; broader family support remains open |
| S3.3 | APPROVED 2026-11-01, not started | S3_COPIED_SAVE_PILOT_PLAN.md: owner approved the exact synthetic pilot only; observer not built, no old-save upgrade or migration observed |
| S3.4 | INITIAL RULE-REVALIDATION EVIDENCE | S3_GENERATION_CONTROL_EVIDENCE.md; changed rule refuses reuse of actual passing observation; full maintained qualification remains open |
| S4.1 | INITIAL DECLARED LOCAL PROFILE | S4_WORKSTATION_TRIAL.md; Windows x64/Python 3.15 and RC8 local-new-game, broader support not accepted |
| S4.2 | INITIAL PRIVATE EXCHANGE/VERIFIED CODE KIT | S4_WORKSTATION_TRIAL.md; cold synthetic restore/rebind and actual local kit smoke, fresh-workstation restore still open |
| S4.3 | AWAITING FRESH-WORKSTATION HUMAN TRIAL | Owner: "I have another workstation i will test from." Trial kit and return instructions prepared; operator identity and independent-human evidence not yet observed |
| S4.4 | OPEN | Support/retention/publication commitment requires owner decision after actual trial and S1-S3 outcomes |

Keep S1_PROGRESS.md updated with exact branch, checks, limits and resume instructions so another maintainer can continue without this chat. Every slice gets focused acceptance/refusal tests, full guarded regression, unchanged legacy CLI goldens, coverage/no-weakened-baseline checks, lint and an evidence receipt. No minimum automation percentage or speedup is invented. LIVE TEST NOT PERFORMED.


## Active S1-S4 goal (owner instruction, 2026-10-24)

"set goal for all S series, if need be run automated live test."

The active goal now covers implementation and validation of all S1-S4 in dependency order, not only S1. Automated live testing is authorized where required, using the dedicated isolated rig with its ownership, staged-input/run-manifest and existing policy checks. Inspect current rig/process ownership before staging; serialize GUI/live resources. Preserve originals, primary saves and prior archives. Ordinary implementation/verification may continue without per-slice confirmation; gameplay/save-content decisions, licence/publication, PR creation, main merges, second-operator evidence and owner support/acceptance commitments remain distinct gates. A synthetic/automated test does not impersonate an independent human operator.

Next: S1.3's content-bound candidate/receipt spine, followed by durable case records and qualification adapters. Reuse `copy_drift._collect`/`run_manifest.FILESET_ALGORITHM` for the shipped set only after validating physical payload boundaries. Retain scan-registry's broader analysis-input identity separately; generated reports must not invalidate shipped payload identity. Bind receipts to candidate AND explicit dependency/core/tool/rule/policy context; missing context/provenance cannot become acceptance. Keep decisions and evidence outside frozen payloads and test stale inputs, same-version drift, tampering, unsupported schemas, interruptions and retries before wiring mutations.

## Status check, 2026-10-26

Committed and pushed: `feat/s1-workspace-contracts` (S1 base) and `feat/s1-completion-20261025` (S1 closeout, S2-S4
initial slices, commit 28a52b29). Neither is merged; no PR is open. Verification on this machine: 2,761 tests, 1
environmental failure (`test_package_discovery` builds a wheel and the project `.venv` has no `setuptools`), 12 skips,
hermeticity PASS; the pre-push hook's 1,617 tests PASS.

What remains, by gate:

| Slice | Remaining | Waits on |
|---|---|---|
| S2.3 | Reserved holdout with providers, affected-case invalidation, sampled review (`S2_RECIPE_GOVERNANCE.md`) | Implementation (the owner's `data-file-not-utf8` case closed 2026-12-22, item 97.2) |
| S2 overall | Portfolio resources/defaults accepted 2026-11-01 (S2_PROGRESS.md); measured owner review minutes before any review-time claim; sampled independent review | Owner |
| S3.2 / S3.4 | Broader scenario families; full maintained qualification | Implementation and live rig runs |
| S3.3 | Copied-save upgrade pilot (`S3_COPIED_SAVE_PILOT_PLAN.md`), approved 2026-11-01 | Implementation: separate-slot observer and review, then the rig run |
| S4.3 | Fresh-workstation human trial with the local kit (`S4_WORKSTATION_TRIAL.md`) | Owner's second workstation |
| S4.4 | Support, retention and publication commitment | Owner decision after S4.3 and S1-S3 outcomes |

Environment notes found while verifying (not S-series defects):
- PATH on this workstation has Java 8's `java` beside JDK 25's `javac`. This branch's AST/bytecode helpers call bare
  `java`/`javac`, so their tests fail unless JDK 25's `bin` is first on PATH (the pre-push hook too). ROADMAP-3 item 87
  (`feat/87-kotlin-jar-delegation`) fixes it in code with `helper_java_tools`.
- The project `.venv` lacks `setuptools`; `test_package_discovery` needs it locally (CI installs it).
- `test_guard` rewrites `bridgeforge-state/last-suite.json` in the checkout it runs in: a wrong-interpreter run on
  2026-10-26 replaced this worktree's copy; the S1 evidence remains `bridgeforge-state/closure/full-suite.log`.

Merge order: this branch carries the B0-B6 package moves (`bridgeforge/bytecode/bytecode.py`, `java_ast.py`,
`java_toolchain.py`, `jar_patch.py`). Item 87 edits those files at their old paths on `origin/main`, so whichever
merges second is rebased; git's rename detection should carry the edits, then rerun the suite.

Ubuntu CI, 2026-10-26: the first pushes failed 17 tests on Linux only (Windows passed). Two causes, both fixed: the
launcher parse (`run_manifest._JAVA_EXE`) recognised only `java*.exe`, so a POSIX `<jdk>/bin/java` was never bound and
every bound case refused; and on POSIX an abruptly killed coordinator left its analysis worker running (now
`PR_SET_PDEATHSIG` on Linux, `portfolio_process._die_with_parent`). Reproduced and verified in WSL Ubuntu; macOS has no
parent-death signal and is not covered.
