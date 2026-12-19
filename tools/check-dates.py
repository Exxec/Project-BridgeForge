"""Write bridgeforge/check_dates.json: the day each literal scan finding id first appeared in `bridgeforge/` (ROADMAP-3 95.2).

    python tools/check-dates.py [--ref origin/main]

The day is the commit date of the first mainline commit (`git log --first-parent REF`, merge diffs against their first parent)
whose added lines name the id. It is a lower bound for the check: an id may be named before its check reports it.
`previous_build.check_newer` therefore labels a finding only when that day is strictly after the mod's last live validation.

An existing entry is kept as it is (history does not change). An id with no mainline commit yet (a new check on a branch) gets
today's date and `"commit": null`; the date it merges is close to that. An id no longer in the checks index is dropped.
`tests/test_previous_build.py` fails when the table and the index disagree. Needs a full clone (not a shallow one).
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from bridgeforge.checks_index import gather  # noqa: E402
from bridgeforge.previous_build import CHECK_DATES, load_check_dates  # noqa: E402
from bridgeforge.safeio import atomic_write_json  # noqa: E402


def first_days(ids: list[str], ref: str) -> dict[str, dict]:
    """{id: {"date", "commit"}} from one walk of the mainline history."""
    if not ids:
        return {}
    shallow = subprocess.run(["git", "rev-parse", "--is-shallow-repository"], capture_output=True, text=True, cwd=ROOT, check=True)
    if shallow.stdout.strip() == "true":
        raise SystemExit("a shallow clone cannot date check ids; run this in a full clone")
    pattern = "|".join(re.escape(i) for i in ids)
    out = subprocess.run(["git", "log", "--first-parent", "--reverse", "--format=@@%cs %h", "-p", "-U0", "-E", f"-G({pattern})",
                          ref, "--", "bridgeforge"], capture_output=True, text=True, encoding="utf-8", errors="replace",
                         cwd=ROOT, check=True).stdout
    tokens = {i: re.compile(rf"(?<![a-z0-9-]){re.escape(i)}(?![a-z0-9-])") for i in ids}
    found: dict[str, dict] = {}
    day = commit = None
    for line in out.splitlines():
        if line.startswith("@@") and not line.startswith("@@ "):
            day, commit = line[2:].split(" ", 1)
        elif line.startswith("+") and not line.startswith("+++"):
            for identifier, token in tokens.items():
                if identifier not in found and token.search(line):
                    found[identifier] = {"date": day, "commit": commit}
    return found


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--ref", default="origin/main", help="the mainline to read (default origin/main)")
    args = parser.parse_args()
    literal = sorted(key for key in gather().checks if "{" not in key)
    table = {key: value for key, value in load_check_dates().items() if key in literal}
    dated = first_days([i for i in literal if i not in table], args.ref)
    today = date.today().isoformat()
    for identifier in literal:
        table.setdefault(identifier, dated.get(identifier) or {"date": today, "commit": None})
    atomic_write_json(CHECK_DATES, {"schema_version": 1, "source": "tools/check-dates.py (git log --first-parent, ROADMAP-3 95.2)",
                                    "ids": dict(sorted(table.items()))}, indent=1)
    print(f"{len(table)} id(s) dated; {len(dated)} from history this run, "
          f"{sum(1 for v in table.values() if v['commit'] is None)} without a mainline commit. Written: {CHECK_DATES}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
