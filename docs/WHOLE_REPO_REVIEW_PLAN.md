# Whole-repository review plan (ROADMAP-3 item 106)

Owner, 2026-12-25: "setup a plan to review entire repo for issues like this once all major roadmap items are done."
Queued first on 2026-12-26. The inventory (106.1) and the pilot (106.2) are done, 2026-12-28: see the log. The other areas (106.3) are reviewed and wait for one rig boot; 106.4 is done, 2026-12-30. Track the three reported failures in ROADMAP-3 item 107.

## Why

The independent reviews of the December 2026 features kept finding real faults after the features' own tests had passed. Much of the
older code never had such a review. Often the tests missed the fault because the test and the code shared the same wrong belief.

## When

Start with 106.1 and 106.2 before the new suite work. The owner approved the rest after the pilot (2026-12-28). Finish **before 98.21** (the Java 28 and Mikohime
live tests, which the owner put last), so that those tests prove the code as it will stay.

## What to look for

Each kind below was found in this repository.

| # | Kind of fault | Where it was found |
|---|---|---|
| K1 | A missing log line, file or row is read as proof of something | 93.69: "no ship was logged" also means "the battle is paused" |
| K2 | A name is matched as a piece of text, not as a whole word | 93.11: `MODULE` matched `SHIP_WITH_MODULES`, so parent ships never fought |
| K3 | A process goes on after the one that started it has ended | 93.17: a killed run's workers began new agent attempts |
| K4 | A check passes without having looked at the file | 79.1: mission briefings were never read |
| K5 | A test's stand-in behaves in a way the real thing cannot | 93.69: the fake game logged ships while paused |
| K6 | A fix is made in one caller, and another caller needs it too | #391: `regress` did not enable Prepatcher |
| K7 | Data is read differently from how the game reads it | #392: commented-out CSV rows were given battle slots |
| K8 | A rule that hides false alarms can also hide a true one | #391: a known-good row was looked up by id, not by its line |
| K9 | A test still passes when the fix is taken out | 93.69: the round's own part of the log was not tested |

## How

**Phase 1: list the suspects.** For each kind, a script or search lists every place it could occur, so that the review can say how much
it covered. Starting sizes, measured 2026-12-25: 72 process or thread starts in 49 files (K3), 41 tests against hints or tags (K2), 18
files that read probe or log lines (K1), 10 fake classes in the tests (K5). Each place gets a verdict: sound, fault, or unclear.

**Phase 2: a pilot on one area.** `live/`, `rig/` and `probe/` (41 files, 10,300 lines): most of the recent faults were there. Measure the
tokens used, the faults confirmed and the false alarms. The owner decides from those numbers whether to go on, and how fast.

**Phase 3: the other areas**, highest risk first. One fresh agent reviews one area, read-only, and gets the table above.

| Order | Area | Python lines | What a fault there costs |
|---|---|---|---|
| 1 | `fixers/`, and the root modules that write to mods (revive, archive, jars, safeio) | 5,400 + part of the root | a mod is damaged |
| 2 | `escalation/` and the agent commands | 2,200 | a wrong change is accepted |
| 3 | `scan/` | 12,300 | a fault in a mod is missed |
| 4 | `save/`, `bytecode/` | 8,500 | a wrong report on a save or jar |
| 5 | `genome/` | 10,500 | a wrong gene proof |
| 6 | `atlas/`, `corpus/`, `research/` | 8,200 | wrong background facts |
| 7 | the rest of the root (47,300 lines in all), split by subject | the rest | varies |
| 8 | Java: the probe and the helper tools | 7,100 | a wrong live verdict |
| 9 | the tests' stand-ins, CI, hooks and scripts | by list | a fault goes unseen |

**Phase 4: fix and prevent.**
- A finding counts only when it is confirmed: a failing test, a run, or the lines that prove it. Unconfirmed ones are listed as such.
- Faults that can damage a mod or accept a wrong change are fixed at once. The rest are grouped by kind, a pull request per group.
- Every fix has a test that fails without it.
- When a kind turns up three times or more, it gets a check that stops new ones, as 105.1 did for silent handlers.
- If a fault could have made an archived mod's result wrong, list those mods and ask the owner before retesting any.

## Rules for the review

- Reviewers change nothing, and do not check work they did themselves.
- No review job runs on Test1 while a live run is going.
- No re-reading of code already covered by the ratchets in item 105 for the same fault.
- One area at a time is recorded in `docs/WHOLE_REPO_REVIEW_LOG.md` (created in phase 1): commit reviewed, places looked at, verdicts, and what
  was **not** looked at. An interrupted review resumes from there.

## Done when

Every place listed in phase 1 has a verdict, every area has an entry in the log, no confirmed fault of the first two rows' cost is open,
and the rest are fixed or are roadmap items.

## Cost

One review of a small change used about 150,000 tokens (2026-12-25). A whole area is larger, so expect several million tokens in all. The
pilot replaces this guess with a measurement before the main cost is spent.

## Moved here

From ROADMAP-3 96.5, closed 2026-12-25: P10, a process pool for `corpus-index` and `target-impact` (about 5 minutes to 1.5), and A4, the
modules that still read `mod_info.json` themselves instead of through `mod_files.read_mod_info`.
