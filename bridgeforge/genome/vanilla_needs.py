"""What a gene needs from the game, looked up in two cores (ROADMAP-3 106.3, review area 5).

`gene impact` compared the gene's own members with both cores and never its `needs.vanilla`: a variant whose vanilla hull mod, weapon,
commodity and sprite were all gone from the new core read CLEAN. Each need is now asked of both cores:

- `vanilla-need-removed` (REVIEW): the new core lacks it. The detail says when the old core lacks it too: then the gene was described
  against another build, and it still cannot work on the new one.
- A need in a form this module cannot look up is returned apart, and the report lists it as not checked.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from bridgeforge.genome.holder import Holder

REMOVED = "vanilla-need-removed"


@lru_cache(maxsize=4)
def _read(core: str) -> Holder:
    """Reading a core takes about three seconds, so a run over a whole bank reads each once."""
    return Holder(Path(core))


def need_hits(needs: list[str], old_core: Path, new_core: Path) -> tuple[list[dict], list[str]]:
    """([{kind, detail} for each need the new core lacks], [needs that were not checked])."""
    hits, unchecked = [], []
    for need in sorted(set(needs)):
        there = _read(str(new_core)).has(need)
        if there is None:
            unchecked.append(need)
        elif not there:
            before = _read(str(old_core)).has(need)
            hits.append({"kind": REMOVED, "detail": need if before else f"{need} (the old core lacks it too: described on another build)"})
    return hits, unchecked


__all__ = ["REMOVED", "need_hits"]
