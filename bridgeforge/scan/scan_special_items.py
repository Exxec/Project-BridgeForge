"""special_items.csv numbers the game cannot load without (ROADMAP-3 104.30, docs/RC8_BEHAVIOUR.md RC8-84)."""
from __future__ import annotations

from pathlib import Path

from ..game_csv import game_rows
from ..models import ScanResult
from .scan_common import _relative

_ITEMS = Path("data/campaign/special_items.csv")
# The loader reads these two with JSONObject.getDouble, which throws; it gives cargo space and rarity a default, and takes a
# blank base price (0.98.5a-RC10 SpecStore$17, javap 2026-12-26).
_REQUIRED_NUMBERS = ("order", "stack size")
_NAMED = 25


def _is_number(cell: object) -> bool:
    """Whether Java's Double.valueOf takes the cell: it trims, and allows a type suffix (`1f`), which Python does not."""
    text = cell.strip() if isinstance(cell, str) else ""
    if text[-1:] in ("f", "F", "d", "D"):
        text = text[:-1]
    try:
        float(text)
    except ValueError:
        return False
    return "_" not in text


def _scan_special_item_numbers(root: Path, result: ScanResult) -> None:
    rows = game_rows(root / _ITEMS) if (root / _ITEMS).is_file() else None
    hits = [f"item:{row['id'].strip()} {column}={(row.get(column) or '').strip() or 'blank'}"
            for row in rows or [] if (row.get("id") or "").strip()
            for column in _REQUIRED_NUMBERS if not _is_number(row.get(column))]
    if not hits:
        return
    more = [f"... {len(hits) - _NAMED} more"] if len(hits) > _NAMED else []
    result.add(
        id="special-item-number-missing", category="assets", severity="critical", classification="MANUAL", confidence="DETERMINISTIC",
        explanation=("A special item has no number in `order` or `stack size`. The game needs both on every row and stops with a Fatal dialog "
                     "before the main menu (RC8-84). Write the number the author meant; `order` only sorts the item in cargo."),
        file=_relative(root, root / _ITEMS), evidence=hits[:_NAMED] + more)
