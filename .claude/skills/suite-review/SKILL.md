---
name: suite-review
description: "Coordinate independent BridgeForge review assignments from the item 106 inventory, record evidence and detect stale coverage."
---

Read docs/WHOLE_REPO_REVIEW_PLAN.md and docs/SHARED_SKILLS.md. Use only the approved review phase.
Work from the inventory prepared for 106.1. If it is unavailable, report the gap. Never infer a completed review
from an empty search. Assign a reviewer independent of the author, only when delegation is authorized.
Run `python -m tools.suite_review assign INVENTORY PACKET --reviewer NAME` at the intended clean source revision.
Keep the inventory and packet private and outside the source checkout.

Give the reviewer the assigned sites and K1–K9 definitions. Keep the reviewer read-only. As coordinator,
record each response in its original slot. Verify faults against source, tests or existing runs. Preserve gaps.
Run `python -m tools.suite_review check INVENTORY PACKET`. Treat stale results as historical and assign a new
packet after changes. Treat clear as limited to the assigned sites. The tool cannot establish who actually reviewed
the code or whether their evidence is accurate.

Record the area, commit, counts, site verdicts, evidence, unresolved locations and skipped work in
docs/WHOLE_REPO_REVIEW_LOG.md when performing the actual review. Include pilot cost and false alarms for 106.2.
Obtain the owner's decision before extending the review beyond the pilot.
