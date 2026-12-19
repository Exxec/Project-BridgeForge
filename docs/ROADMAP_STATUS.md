# Current roadmap view

This page no longer keeps a hand-written status table: it fell behind `ROADMAP-3.md` (last real update 2026-11-26) and
contradicted it. Since ROADMAP-3 item 101 (2026-12-18), every sub-item of `ROADMAP-3.md` carries one `Status:` line
(`OPEN`, `PR #N`, `NEEDS-LIVE (...)`, `NEEDS-OWNER (...)`, `PARKED (owner DATE)`, `DONE DATE (#N)` or `CLOSED (...)`), and the
board is generated from those lines:

- **[ROADMAP_BOARD.md](ROADMAP_BOARD.md)**: decisions needed, then the work by state. Regenerate it with
  `bridgeforge roadmap-board --write docs/ROADMAP_BOARD.md`; `--check` says whether it is stale.
- `bridgeforge roadmap-board --gh` compares the Status lines with GitHub's pull requests (merged PRs still named as open
  work, open PRs no Status line names, two PRs on one item). Read-only.
- `bridgeforge roadmap-status apply TABLE.json` sets many Status lines at once; `roadmap-archive-done` moves finished items to
  `docs/archive/ROADMAP-3-done.md`.

The old table, with its R1-R8 and item 70-97 rows, is kept as history in
[archive/ROADMAP_STATUS-2026-11-26.md](archive/ROADMAP_STATUS-2026-11-26.md) (`gates.json` anchors point there). Where it
disagrees with `ROADMAP-3.md`, the roadmap decides.
