"""Whether an open finding asks anything of anybody: one answer for revive, `check-impact` and `auto-open` (106.3)."""
from __future__ import annotations

from .automation import ACTIONABLE, tier_for
from .standing_acceptance import accepts


def _informational(finding: dict) -> bool:
    """A SAFE finding no fixer handles is a note, not work: nothing to fix, approve or decide. Fantastic Furniture's
    null-guarded getEntityById("gilead") lookups (SAFE) still became an agent packet, and an agent failed twice on
    it (pilot 4, 2026-09-29)."""
    from .fixers import SUPPORTED_FINDINGS  # the fixers import the scanner; not needed to load this module

    # A lookup the code already null-checks is a note even though its id now has a fixer (the lookup guard,
    # 2026-09-30): the fixer only touches unguarded ones.
    handled = bool({"null-guarded", "nothing-reads-lists", "created-in-same-file"} & set(finding.get("evidence") or []))
    return finding.get("classification") == "SAFE" and (finding.get("id") not in SUPPORTED_FINDINGS or handled)


def asks(finding: dict) -> bool:
    """An open finding somebody or something has to act on: not a note, and no standing acceptance covers it (100.8)."""
    return tier_for(finding["id"]) in ACTIONABLE and not _informational(finding) and not accepts(finding)
