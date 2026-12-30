"""Which rig's mods/ holds a queue's libraries (ROADMAP-3 98.23 i).

Test1's queue has `_rig`; White_Legion's rig is `_rig-0985a`, so revive found no Nexerelin there and stopped on four
`jar-linkage-unresolved` packets that Test1 does not raise (2026-11-27). Test1 had the reverse: `_rig` is its RC8 rig, and it was
taken for the RC10 audit too, so 12 expansions were judged without the base mod that lies in the RC10 rig (2026-12-30, 104.71)."""
from __future__ import annotations

from pathlib import Path


def queue_rig_mods(queue: Path, core: Path | None = None) -> Path | None:
    """The mods/ of the rig whose core is `core` (`_rig` before a `_rig-*`), else `<queue>/_rig/mods`, else of the queue's only rig.

    An only rig counts whatever its core, as `_rig` always has. With several and none on `core` the answer is None: nothing says
    which one the queue's mods are tested in."""
    queue = Path(queue)
    first = queue / "_rig"
    rigs = [rig for rig in (first, *sorted(queue.glob("_rig-*"))) if (rig / "mods").is_dir() and (rig / "starsector-core").is_dir()]
    if core is not None:
        wanted = Path(core).resolve()
        for rig in rigs:
            if (rig / "starsector-core").resolve() == wanted:
                return rig / "mods"
    if (first / "mods").is_dir():
        return first / "mods"
    return rigs[0] / "mods" if len(rigs) == 1 else None
