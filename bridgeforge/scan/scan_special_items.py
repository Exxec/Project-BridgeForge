"""special_items.csv numbers the game cannot load without (ROADMAP-3 104.30, docs/RC8_BEHAVIOUR.md RC8-84)."""
from __future__ import annotations

import re
from pathlib import Path

from ..game_csv import loader_rows
from ..models import ScanResult
from .scan_common import _relative

_ITEMS = Path("data/campaign/special_items.csv")
# The loader reads these two with JSONObject.getDouble, which throws, and base price too unless the cell is empty. Cargo space
# and rarity have a default (0.98.5a-RC10 SpecStore$17, javap 2026-12-26).
_REQUIRED_NUMBERS = ("order", "stack size")
_NUMBER_OR_EMPTY = "base price"
_NAMED = 25
# What Java's Double.valueOf takes, after String.trim: ASCII digits, an exponent, a type suffix, a hexadecimal float.
_JAVA_DOUBLE = re.compile(
    r"[\x00-\x20]*[-+]?(?:NaN|Infinity|(?:(?:[0-9]+\.?[0-9]*|\.[0-9]+)(?:[eE][-+]?[0-9]+)?"
    r"|0[xX](?:[0-9a-fA-F]+\.?[0-9a-fA-F]*|\.[0-9a-fA-F]+)[pP][-+]?[0-9]+)[fFdD]?)[\x00-\x20]*")


def _bad_numbers(row: dict[str, str]) -> list[str]:
    bad = [column for column in _REQUIRED_NUMBERS if not _JAVA_DOUBLE.fullmatch(row.get(column, ""))]
    price = row.get(_NUMBER_OR_EMPTY, "")
    return [*bad, _NUMBER_OR_EMPTY] if price and not _JAVA_DOUBLE.fullmatch(price) else bad


def _scan_special_item_numbers(root: Path, result: ScanResult) -> None:
    try:
        text = (root / _ITEMS).read_bytes().decode("utf-8-sig", errors="replace")
    except OSError:
        return  # no such table; an unreadable file is the inventory's finding
    # The game skips a row whose id is empty, without trimming it first.
    hits = [f"item:{row['id'].strip() or '(spaces)'} {column}={row.get(column, '').strip() or 'blank'}"
            for row in loader_rows(text) if row.get("id") for column in _bad_numbers(row)]
    if not hits:
        return
    more = [f"... {len(hits) - _NAMED} more"] if len(hits) > _NAMED else []
    result.add(
        id="special-item-number-missing", category="assets", severity="critical", classification="MANUAL", confidence="DETERMINISTIC",
        explanation=("A special item has no number where the game needs one: `order` and `stack size` on every row, and `base price` unless it "
                     "is empty. The game stops with a Fatal dialog before the main menu (RC8-84). Write the number the author meant; `order` "
                     "only sorts the item in cargo."),
        file=_relative(root, root / _ITEMS), evidence=hits[:_NAMED] + more)
