---
name: suite-sync
description: "Inspect or synchronize the seven BridgeForge suite repositories and report divergent branches and open pull requests."
---

From the BridgeForge root run `python -m tools.suite_session` for an offline inventory. Local tracking refs can be stale.
Use `--fetch` to refresh them and `--github` to read open PRs and check results. List duplicate paths and compare their
branches. Treat missing repos, unknown tracking, unavailable checks and nonzero exits as unresolved.

Only when asked to synchronize, use `--apply` for clean main/master checkouts after reviewing the inventory.
It fetches again. It never switches branches, stashes, rebases, pushes or merges PRs. Report changed commits and
skips separately. Leave unrelated clones and local work intact.
