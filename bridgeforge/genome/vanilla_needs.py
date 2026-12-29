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

REMOVED = "vanilla-need-removed"


class _Core:
    def __init__(self, core: Path) -> None:
        from bridgeforge.genome.campaign import _CampaignIndex
        from bridgeforge.genome.closure import _settings
        from bridgeforge.vendor_plan import _Index

        self.core, self.index, self.campaign, self.settings = core, _Index(core), _CampaignIndex(core), _settings(core)

    def has(self, need: str) -> bool | None:
        """Whether the core defines `need`; None when its form is not one describe writes."""
        from bridgeforge.genome.gene_set import _anchor_missing

        if need.startswith("file ") or need.startswith("file:"):  # vendor-plan's form and the faction closure's
            return (self.core / need[len("file "):]).is_file()
        kind, _, ident = need.partition(":")
        if kind == "setting":
            return ident in self.settings
        if kind == "graphics":
            return tuple(ident.split("/", 1)) in self.campaign.graphics
        if not ident:
            return None
        why = _anchor_missing(self.core, need, self.index, self.campaign)
        return True if why is None else None if "is not checked" in why else False


@lru_cache(maxsize=4)
def _read(core: str) -> _Core:
    """Reading a core takes about three seconds, so a run over a whole bank reads each once."""
    return _Core(Path(core))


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
