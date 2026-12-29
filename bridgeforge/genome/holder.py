"""Whether a mod, a carrier or the game core holds a part, asked by the names a gene writes (ROADMAP-3 106.3, review area 5).

The forms are describe's own: `kind:id`, `class a.B`, `file graphics/x.png` or `file:graphics/x.png`, `setting:key`,
`graphics:category/key`, `projectile:id`, `string:category/id`. Another form gives None, "cannot tell", never a guess.
"""
from __future__ import annotations

from functools import cached_property
from pathlib import Path

STRINGS = "data/strings/strings.json"


class Holder:
    def __init__(self, root: Path) -> None:
        from bridgeforge.genome.campaign import _CampaignIndex
        from bridgeforge.genome.closure import _settings
        from bridgeforge.vendor_plan import _Index

        # `loaded`: a class counts only where the game loads it, not in a jar mod_info.json does not list (106.3)
        self.root, self.index = Path(root), _Index(Path(root), loaded=True)
        self.campaign, self.settings = _CampaignIndex(Path(root)), _settings(root)

    @cached_property
    def texts(self) -> dict:
        from bridgeforge.genome.campaign import _json_object

        return _json_object(self.root / STRINGS)

    def has(self, part: str) -> bool | None:
        from bridgeforge.genome.gene_set import _anchor_missing

        if part.startswith(("file ", "file:")):
            return self.index.has_file(part[len("file "):])
        if part.startswith("class "):
            name = part[len("class "):]
            # A loose script is compiled from its package path only, so a source elsewhere defines nothing for the game.
            return None if " " in name else name in self.index.jar_classes or self._at_its_path(name)
        kind, _, ident = part.partition(":")
        if not ident or " " in kind:
            return None
        if kind == "setting":
            return ident in self.settings
        if kind == "projectile":
            return ident in self.index.proj
        if kind in ("graphics", "string"):
            category, _, key = ident.partition("/")
            if kind == "graphics":
                return (category, key) in self.campaign.graphics
            held = self.texts.get(category)
            return isinstance(held, dict) and key in held
        why = _anchor_missing(self.root, part, self.index, self.campaign)
        return True if why is None else None if "is not checked" in why else False


    def _at_its_path(self, name: str) -> bool:
        return name in self.index.sources and self.index.has_file(f"{name.replace('.', '/')}.java")

    def not_loaded(self, part: str) -> bool:
        """A class the folder holds, but only in a jar it does not list or as a source outside its package path."""
        from bridgeforge.vendor_plan import _Index

        name = part[len("class "):]
        if not part.startswith("class ") or self.has(part) is not False:
            return False
        return name in self.index.sources or name in _Index(self.root).jar_classes  # every jar, read only for such a class


__all__ = ["Holder"]
