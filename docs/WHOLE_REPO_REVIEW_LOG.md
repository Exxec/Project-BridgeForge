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

Not started.
