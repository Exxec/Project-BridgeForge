"""One way to cut a finding's list short, and to tell that it was cut (ROADMAP-3 106.3).

A check that shows only the first items of a list must say so. Several stopped at ten or five without a word: a gene's isolation proof
then read the twelfth hull with a missing ship system, which the donor's own scan had left out, as the carrier's fault.
"""
from __future__ import annotations

import re

# `... 3 more`, `... and 3 more`, a bare `...`: some items of the list are not shown.
CUT_LINE = re.compile(r"(?:^|\s)\.\.\.(?:$|[\s)])")

# The checks that cut their list without saying so until 2026-12-29. A finding accepted before then may have had hidden items, and
# nobody was told: the line alone does not make it a new finding (`baseline.new_details`). Every other check always showed the line.
SILENT_UNTIL_MARKED = frozenset({
    "bundled-source-stale", "console-command-optional", "csv-slash-quote-escape", "csv-vanilla-row-override", "fleet-source-bare-market",
    "fleet-type-name-missing", "forwarding-class-method-missing", "hardcoded-hyperspace-coordinates", "hull-system-missing",
    "jar-call-signature-changed", "jar-interface-method-missing", "jar-linkage-unresolved", "jar-not-listed", "json-duplicate-key",
    "legacy-market-condition", "library-import-unused-in-jar", "loose-script-janino-risk", "loose-script-shadowed-by-jar",
    "mission-variant-not-defined", "module-variant-missing", "obfuscated-internal-api-resolved", "obfuscated-internal-api-use",
    "optional-library-integration", "person-names-duplicate-row", "place-name-undefined", "procgen-planet-row-missing",
    "procgen-star-row-missing", "replace-drops-rc8-entries", "replace-entry-stale", "rule-command-not-provided", "rules-csv-curly-quote-unreadable",
    "rules-csv-duplicate-id", "rules-csv-whitespace-only-line", "sandbox-forbidden-in-unused-library", "script-sandbox-forbidden-api",
    "settings-json-override-breadth", "settings-json-override-merged", "ship-modules-never-built", "ship-role-variant-missing",
    "skill-unregistered", "star-type-undefined", "target-interface-method-missing", "texture-name-undefined", "undeclared-library-dependency",
    "vanilla-class-duplicated-in-jar", "vanilla-file-identical-copy", "vanilla-path-shadowing", "wing-variant-missing",
})


def first_items(items, limit: int) -> list[str]:
    """The first `limit` items; a longer list ends with `... N more`."""
    items = list(items)
    return items[:limit] + ([f"... {len(items) - limit} more"] if len(items) > limit else [])


def is_cut_line(text: object) -> bool:
    return CUT_LINE.search(str(text)) is not None
