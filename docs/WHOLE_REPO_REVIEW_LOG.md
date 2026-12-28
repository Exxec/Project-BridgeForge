# Whole-repository review log (ROADMAP-3 item 106)

The plan and the nine kinds of fault are in [WHOLE_REPO_REVIEW_PLAN.md](WHOLE_REPO_REVIEW_PLAN.md). One entry per area: the commit reviewed, the
places looked at, the verdicts, and what was **not** looked at. An interrupted review resumes from here.

## Phase 1: the places to look at (2026-12-28)

`python tools/review-suspects.py` lists them; `--area live,rig,probe` prints one area's places with file and line. The list is made anew from the
code each time, so an entry below names its commit. A place is not a fault: most will be sound. The rules are wide on purpose, and cannot see a
fault that is written some other way, so a reviewer reads the area as well.

| Area | K1 | K2 | K3 | K4 | K5 | K6 | K7 | K8 | K9 | All |
|---|---|---|---|---|---|---|---|---|---|---|
| atlas | 9 | 1 | 0 | 19 | 0 | 16 | 1 | 2 | 0 | 48 |
| bytecode | 52 | 5 | 9 | 24 | 0 | 38 | 0 | 5 | 0 | 133 |
| corpus | 9 | 0 | 1 | 6 | 0 | 14 | 0 | 2 | 0 | 32 |
| escalation | 34 | 1 | 2 | 19 | 0 | 17 | 1 | 10 | 0 | 84 |
| fixers | 115 | 5 | 0 | 38 | 0 | 37 | 15 | 3 | 0 | 213 |
| genome | 66 | 2 | 3 | 42 | 0 | 71 | 2 | 9 | 0 | 195 |
| live | 51 | 3 | 1 | 43 | 0 | 13 | 6 | 1 | 0 | 118 |
| probe | 43 | 3 | 2 | 30 | 0 | 25 | 1 | 3 | 0 | 107 |
| probe-mod | 183 | 0 | 0 | 81 | 0 | 0 | 0 | 0 | 0 | 264 |
| research | 13 | 0 | 1 | 13 | 0 | 12 | 0 | 3 | 0 | 42 |
| rig | 17 | 1 | 0 | 10 | 0 | 15 | 0 | 0 | 0 | 43 |
| root | 413 | 43 | 56 | 345 | 0 | 298 | 30 | 40 | 0 | 1225 |
| save | 26 | 0 | 0 | 27 | 0 | 14 | 1 | 0 | 0 | 68 |
| scan | 207 | 52 | 3 | 187 | 0 | 70 | 15 | 10 | 0 | 544 |
| tests | 0 | 0 | 96 | 0 | 22 | 0 | 0 | 0 | 457 | 575 |
| tools | 6 | 8 | 6 | 7 | 0 | 9 | 0 | 1 | 0 | 37 |
| **All** | 1244 | 124 | 180 | 891 | 22 | 649 | 72 | 89 | 457 | 3728 |

K9 (a test that still passes when its fix is taken out) cannot be read from the code. What is listed is the likeliest form: a test that asserts only
that something is absent or empty. A reviewer proves one by taking the fix out (`mutate_check.py`).

## Phase 2: the pilot on `live/`, `rig/` and `probe/`

Not started.
