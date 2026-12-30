---
name: suite-start
description: "Begin or resume a BridgeForge work session: read the last handoff and check whether it is still true, see what is under way and what can start, what waits for the owner, and whether this machine is free. Use it at the start of a session, after a crash or a long break, when the owner says \"continue\", \"resume\" or \"where were we?\", and before taking a new roadmap item."
---

# Starting a session

1. `bridgeforge suite-start` (`--github` also asks for the projects' checks). Exit 2: a part could not be read; it is named, so look at that first.
2. **The handoff is a record, not an order.** For each tree: AS LEFT needs no look; IN MAIN means everything committed then is
   merged and nothing was loose; NOT READ means it could not be compared, so nothing is known; MOVED ON, CHANGED or GONE means somebody was there since: read the
   new commits (`git log`) before touching it. Check the evidence and the pending jobs again: a job may have ended, a pull request may be merged.
3. **Before taking an item:** `bridgeforge roadmap-next ITEM`. It reads its task, what it names, and branches somebody pushed without a pull request. Work that
   was begun is gone on with or taken over, not made a second time (119-122 were begun twice, 2026-12-26 and 2026-12-29).
4. `bridgeforge worktree take ITEM --by WHO` for a folder of its own. Two to four items at once at the most.
5. While a live run plays: no suites, no big searches, and the checkout the run uses stays as it is.
6. **Before solving a fault or asserting something about the game:** `bridgeforge knowledge WORDS`. HOLDS: the failure was seen on the target and a test
   proves the remedy (not the game). NAMES IT (exit 3): read the text, it may say "by javap only". OTHER BUILD and STALE have to be tried again. It prints handoffs too: not for a pull request.

What the owner has to decide is in `bridgeforge owner-inbox`. A green light from a tool is not the owner's yes.
