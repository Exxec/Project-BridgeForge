"""Install or remove rig-only scratch mods for a rule experiment (ROADMAP-3 item 99), keeping the rig restorable.

  python scratch_mods.py install RIG BUILT_DIR   copy every zz-bf-* folder of BUILT_DIR into RIG/mods, enable them
  python scratch_mods.py restore RIG             remove the folders that install added, put enabled_mods.json back
  python scratch_mods.py status RIG              say whether an experiment is pending and which zz-bf-* folders exist

`install` refuses when an earlier experiment is still pending (restore it first) and when a folder it would copy is
already in the rig: another experiment's scratch mod is never overwritten. It writes two files beside enabled_mods.json:
`enabled_mods.before-experiment.json` (the backup) and `experiment-installed.json` (the folders it added). `restore`
removes only those folders, never another `zz-bf-*` folder it did not install (Test1's rig keeps older experiments'
mods, disabled), writes enabled_mods.json back, checks it against the backup, and then deletes both files.
"""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

PREFIX = "zz-bf-"
BACKUP = "enabled_mods.before-experiment.json"
INSTALLED = "experiment-installed.json"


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
    if (mods / BACKUP).exists() or (mods / INSTALLED).exists():
        raise SystemExit(f"an earlier experiment is pending in {mods}: run `restore` first.")
    new = _scratch(built)
    if not new:
        raise SystemExit(f"no {PREFIX}* folders in {built}")
    clashes = [m.name for m in new if (mods / m.name).exists()]
    if clashes:
        raise SystemExit(f"already in the rig, not overwritten: {clashes}. Rename the scratch mods.")
    shutil.copy2(mods / "enabled_mods.json", mods / BACKUP)
    (mods / INSTALLED).write_text(json.dumps([m.name for m in new]), encoding="utf-8")
    enabled = json.loads((mods / "enabled_mods.json").read_text(encoding="utf-8"))
    ids = list(enabled.get("enabledMods", []))
    for mod in new:
        shutil.copytree(mod, mods / mod.name)
        if _mod_id(mod) not in ids:
            ids.append(_mod_id(mod))
    (mods / "enabled_mods.json").write_text(json.dumps({**enabled, "enabledMods": ids}), encoding="utf-8")
    print(f"installed {[m.name for m in new]}; enabled {len(ids)} mods; backup {mods / BACKUP}")


def restore(rig: Path) -> None:
    mods = _mods(rig)
    record, backup = mods / INSTALLED, mods / BACKUP
    if not record.exists() and not backup.exists():
        print("no experiment pending: nothing changed")
        return
    if not record.exists() or not backup.exists():
        raise SystemExit(f"only one of {BACKUP} and {INSTALLED} exists in {mods}: restore by hand")
    for name in json.loads(record.read_text(encoding="utf-8")):
        folder = mods / name
        if name.startswith(PREFIX) and folder.parent == mods and folder.is_dir():
            shutil.rmtree(folder)
            print(f"removed {name}")
    shutil.copy2(backup, mods / "enabled_mods.json")
    if (mods / "enabled_mods.json").read_bytes() != backup.read_bytes():
        raise SystemExit("enabled_mods.json does not match the backup after restore; backup kept")
    backup.unlink()
    record.unlink()
    print("enabled_mods.json restored from the backup")


def status(rig: Path) -> None:
    mods = _mods(rig)
    pending = json.loads((mods / INSTALLED).read_text(encoding="utf-8")) if (mods / INSTALLED).exists() else None
    print(f"experiment pending: {pending is not None or (mods / BACKUP).exists()}" + (f" (installed {pending})" if pending else ""))
    print(f"zz-bf-* folders present: {[m.name for m in _scratch(mods)]}")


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
