"""94.G2 slice 19: what a carrier must hold for the game to load it, beyond the anchors its genes define.

P2's and P3's carriers passed static isolation and were then Fatal at load (P2B-CAR-20261122, P3B-CAR-20261122): their hulls
use a hull style only the donor's `data/config/hull_styles.json` defines. With the styles added by hand, P3's carrier went on to
a missing cover image the style names (DIAG-P3-STYLES-20261123). RC8_BEHAVIOUR RC8-49: a hull's `style` must be defined, in the
core's file or a mod's merged into it, and every file a style names must exist, or the game is Fatal at load.

`load_gaps` lists every such gap at once, where the game shows only the first. A style's files are its string values that name
an image or sound file: vanilla RC7's styles name them under thirteen keys (`slotCover*`, `dHullOverlay*`, `damageDecal*`,
`fluxVent*`), all `.png` (read 2026-11-23). A `.skin` may set `style` too (vanilla's `brawler_tritachyon` and
`buffalo_tritachyon` do), so skins are read as well. A style or file a declared dependency's folder holds counts as present:
the game merges that mod's files too (review of slice 19).
"""
from __future__ import annotations

from pathlib import Path

from bridgeforge.scan.scan_hull_needs import HULL_STYLES, _styles, files_named, hull_style_gaps, phase_sprite_gaps  # noqa: F401


def load_gaps(carrier: Path, vanilla_core: Path, dependencies: list[Path] | None = None, *, carrier_only: bool = True) -> list[dict]:
    """[{finding, file, ...}]: each hull or skin whose `style` neither the carrier, a declared dependency's folder nor the core
    defines (`hull-style-undefined`); each file a style the carrier defines names that none of them holds
    (`hull-style-file-missing`); each hull, skin or styles file that cannot be read (`hull-file-unreadable`,
    `hull-styles-unreadable`); each phase sprite a carrier hull needs that none of them holds (`hull-phase-sprite-missing`,
    RC8-51; slice 21); and what a ship needs once it is built for combat (slice 22, `combat_needs.combat_gaps`): its engine
    styles, its hull style's sound sets and, with `carrier_only`, the sounds its code plays (RC8-52, RC8-53) and its ship-role
    entries' variants (`ship-role-variant-missing`, RC8-46, slice 23)."""
    carrier = Path(carrier)
    others = [Path(d) for d in dependencies or []] + [Path(vanilla_core)]
    from bridgeforge.genome.combat_needs import combat_gaps

    from bridgeforge.genome.faction_fleet import role_gaps

    # `carrier_only`: checks that only make sense on a carrier, not on a donor or its subtraction copy: the code walk (slice
    # 22) and ship-role entries (slice 23; a subtraction rightly leaves a removed variant's role entries behind).
    return (hull_style_gaps(carrier, others) + phase_sprite_gaps(carrier, others) + combat_gaps(carrier, others, code=carrier_only)
            + (role_gaps(carrier, others) if carrier_only else []))


def dependency_folders(provider_roots: list[Path], mod_ids: list[str]) -> list[Path]:
    """The folders under `provider_roots` (mods/ folders) whose mod_info id is one of `mod_ids`."""
    from bridgeforge.mod_files import read_mod_info

    wanted, found = set(mod_ids), []
    for root in provider_roots:
        for folder in sorted(Path(root).iterdir()) if Path(root).is_dir() else []:
            info = read_mod_info(folder) if folder.is_dir() else None
            if isinstance(info, dict) and info.get("id") in wanted:
                found.append(folder)
    return found


__all__ = ["HULL_STYLES", "dependency_folders", "files_named", "load_gaps"]
