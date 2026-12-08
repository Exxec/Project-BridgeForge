"""Install or remove rig-only scratch mods for a rule experiment (ROADMAP-3 item 99), keeping the rig restorable.

  python scratch_mods.py install RIG BUILT_DIR   copy every zz-bf-* folder of BUILT_DIR into RIG/mods, enable them
  python scratch_mods.py restore RIG             remove every zz-bf-* folder from RIG/mods, put enabled_mods.json back
  python scratch_mods.py status RIG              say whether a backup is pending and which scratch mods are present

`install` refuses when a backup from an earlier experiment is still there: restore that one first. The backup is
`RIG/mods/enabled_mods.before-experiment.json`; `restore` removes it only after enabled_mods.json is written back, and
checks that the restored list equals the backup. Scratch mods are always named `zz-bf-*`, and only those are touched.
"""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

PREFIX = "zz-bf-"
BACKUP = "enabled_mods.before-experiment.json"


def _mods(rig: Path) -> Path:
    mods = rig / "mods"
    if not (mods / "enabled_mods.json").is_file():
        raise SystemExit(f"not a rig: {mods / 'enabled_mods.json'} is missing")
    return mods


def _scratch(folder: Path) -> list[Path]:
    return sorted(p for p in folder.iterdir() if p.is_dir() and p.name.startswith(PREFIX))


def _mod_id(mod: Path) -> str:
    info = json.loads((mod / "mod_info.json").read_text(encoding="utf-8"))
    return str(info["id"])


def install(rig: Path, built: Path) -> None:
    mods = _mods(rig)
    if (mods / BACKUP).exists():
        raise SystemExit(f"{mods / BACKUP} exists: an earlier experiment was not restored. Run `restore` first.")
    new = _scratch(built)
    if not new:
        raise SystemExit(f"no {PREFIX}* folders in {built}")
    shutil.copy2(mods / "enabled_mods.json", mods / BACKUP)
    enabled = json.loads((mods / "enabled_mods.json").read_text(encoding="utf-8"))
    ids = list(enabled.get("enabledMods", []))
    for mod in new:
        target = mods / mod.name
        if target.exists():
            shutil.rmtree(target)
        shutil.copytree(mod, target)
        if _mod_id(mod) not in ids:
            ids.append(_mod_id(mod))
    (mods / "enabled_mods.json").write_text(json.dumps({**enabled, "enabledMods": ids}), encoding="utf-8")
    print(f"installed {[m.name for m in new]}; enabled {len(ids)} mods; backup {mods / BACKUP}")


def restore(rig: Path) -> None:
    mods = _mods(rig)
    for mod in _scratch(mods):
        shutil.rmtree(mod)
        print(f"removed {mod.name}")
    backup = mods / BACKUP
    if not backup.exists():
        print("no backup pending: enabled_mods.json left as it is")
        return
    shutil.copy2(backup, mods / "enabled_mods.json")
    if (mods / "enabled_mods.json").read_bytes() != backup.read_bytes():
        raise SystemExit("enabled_mods.json does not match the backup after restore; backup kept")
    backup.unlink()
    print("enabled_mods.json restored from the backup")


def status(rig: Path) -> None:
    mods = _mods(rig)
    print(f"backup pending: {(mods / BACKUP).exists()}")
    print(f"scratch mods present: {[m.name for m in _scratch(mods)]}")


def main(argv: list[str]) -> None:
    if len(argv) < 2 or argv[0] not in {"install", "restore", "status"} or (argv[0] == "install") != (len(argv) == 3):
        raise SystemExit(__doc__)
    rig = Path(argv[1])
    if argv[0] == "install":
        install(rig, Path(argv[2]))
    elif argv[0] == "restore":
        restore(rig)
    else:
        status(rig)


if __name__ == "__main__":
    main(sys.argv[1:])
