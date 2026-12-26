# Whole-repository review log

## 2026-12-26 · 106.1 inventory

The initial scan used the tracked tree at `6b9629f6dcd275bfdd587e60d6df40675e0230ee`.
This is the revision immediately before the inventory tool was added. Regenerate at the commit being
reviewed before assigning a packet. No site has a verdict yet. The pilot and wider review are pending.

The search examined 1,033 files (965 Python, 54 Java, 12 shell, PowerShell and YAML files, and two Git
hooks). It excluded 1,122 other tracked files, including documents, data, archives and binary fixtures.
It found 14,896 distinct combinations of path, line and kind. Sixty scanned files had no matches.
Neither a hit nor a file with no hits establishes a verdict.

| Kind | Search in Python | All sites | Pilot sites |
|---|---|---:|---:|
| K1 | Evidence reads and missing-data conditions, including indirect reads in pilot modules | 949 | 316 |
| K2 | Text membership and name, ID, tag or hint matching | 1,712 | 152 |
| K3 | Process, thread and worker calls, including the two P10 entry points | 439 | 5 |
| K4 | Exception exits and success or empty-result returns | 1,369 | 154 |
| K5 | Test doubles, patches and stand-in types | 347 | 0 |
| K6 | Selected high-impact call names used in multiple files | 2,024 | 156 |
| K7 | Decoders, row splitting, metadata readers and literal mod_info.json references (A4) | 3,023 | 135 |
| K8 | Conditional exemptions, known-good lists and suppression checks | 72 | 7 |
| K9 | Test function definitions for assertion and mutation review | 4,961 | 0 |

| Area key | Files | Sites |
|---|---:|---:|
| pilot | 46 | 925 |
| writes | 48 | 436 |
| agents | 11 | 145 |
| scan | 39 | 621 |
| save-bytecode | 35 | 309 |
| genome | 38 | 429 |
| research | 44 | 305 |
| other | 232 | 1,999 |
| java | 54 | 510 |
| tests | 452 | 9,029 |
| automation | 34 | 188 |

These are search candidates. The searches include tests and helper code. They use different definitions
from the earlier estimates in the [review plan](WHOLE_REPO_REVIEW_PLAN.md). K6 groups names without
resolving runtime dispatch. Generic data reads, dynamic imports, generated calls, wrappers and multiline
expressions can escape detection. Non-Python searches use line patterns and can include quoted examples.
K9 counts definitions, so it can differ from the number of tests discovered at runtime. The pilot covers
the three production packages. Their separate test files belong to the tests area. Check the unmatched
file list for blind spots and skip duplicate checks already covered by item 105, recording why.

## Reproduce or prepare a review

From the BridgeForge root run `python -m tools.review_inventory`. Add `--output FILE` for the full list
of scanned paths, exclusions and sites. The input is the committed tree, so staged and local edits do not
enter the counts. Use a new private file outside Git for each output. To reproduce the table above use
`--revision 6b9629f6dcd275bfdd587e60d6df40675e0230ee` with this version of the tool.

For a real assignment, start from the intended clean revision and use its full commit ID in place of SHA.
Use the code author's identifier in place of AUTHOR. Keep the same revision, tool version, area and kind
across pages. The offset counts sites from zero within the filtered selection. Omit --kind for all kinds.

```text
python -m tools.review_inventory --revision SHA --area pilot --kind K1 --author AUTHOR --offset 0 --limit 25 --output INVENTORY
python -m tools.suite_review assign INVENTORY PACKET --reviewer REVIEWER
python -m tools.suite_review check INVENTORY PACKET
```

Follow the [packet instructions](SHARED_SKILLS.md#independent-review-packets). The next offset is the
previous offset plus the number of returned sites. Stop at total_matching. Assignment requires matching
HEAD and clean reviewed files. A changed revision needs a new inventory. Never reuse a bare offset across
different inventories. An empty selection, invalid Python, unavailable source or redirected source fails
the operation. No review process or game is launched.

## Review sessions

Append an entry per batch with date, source and tool commits, area, kind, offsets, reviewer, locations,
verdicts, supporting evidence and outstanding gaps. For the pilot also record tokens spent, false alarms
and confirmed faults. Record the owner's decision before expanding beyond the pilot.
