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
