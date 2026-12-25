"""Which rig's mods/ holds a queue's libraries (ROADMAP-3 98.23 i).

Test1's queue has `_rig`; White_Legion's rig is `_rig-0985a`, so revive found no Nexerelin there and stopped on four
`jar-linkage-unresolved` packets that Test1 does not raise (2026-11-27)."""
from __future__ import annotations

from pathlib import Path


def queue_rig_mods(queue: Path, core: Path | None = None) -> Path | None:
    """`<queue>/_rig/mods`; without one, the mods/ of the `_rig-*` rig whose core is `core`, else of the queue's only rig.

    An only rig counts whatever its core, as `_rig` always has. With several and none on `core` the answer is None: nothing says
    which one the queue's mods are tested in."""
    queue = Path(queue)
    first = queue / "_rig" / "mods"
    if first.is_dir():
        return first
    rigs = [rig for rig in sorted(queue.glob("_rig-*")) if (rig / "mods").is_dir() and (rig / "starsector-core").is_dir()]
    if core is not None:
        wanted = Path(core).resolve()
        for rig in rigs:
            if (rig / "starsector-core").resolve() == wanted:
                return rig / "mods"
    return rigs[0] / "mods" if len(rigs) == 1 else None
