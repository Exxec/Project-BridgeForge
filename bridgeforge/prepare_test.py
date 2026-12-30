from __future__ import annotations

from pathlib import Path
from typing import Any

from .build_tag import DEFAULT_LABEL, BuildTagError, apply_build_tag
from .copy_drift import compare_copies
from .rig_guard import RigRefused, rig_of_mod_folder, writable_rig


class PrepareTestError(ValueError):
    """Raised when prepare-test cannot resolve mod roots, sync files, or reach a synced state."""


def _mod_root_for_sync(path: Path) -> Path:
    """Resolve the same working/deployed mod-root convention `compare_copies` uses, for copy operations."""
    from .mod_files import ModRootError, find_mod_root

    try:
        return find_mod_root(path)
    except ModRootError as exc:
        raise PrepareTestError(str(exc)) from exc


def _check_rig(working_root: Path, rig_root: Path, rig_mod_dir: Path, *, writes: bool, sync: bool, boot: Path | None) -> str | None:
    """Everything that can refuse the job, asked before the first write (106.3 D2, D3): a write into the rig needs a linked core, a rig
    no run owns and, for a sync, the same mod id on both sides; a boot must start the rig that holds the folder. Returns a note when
    the ids could not be compared."""
    from .mod_files import read_mod_info

    rig = rig_of_mod_folder(rig_mod_dir) if writes or boot is not None else None
    if boot is not None and Path(boot).expanduser().resolve() != rig:
        raise RigRefused(f"{rig_mod_dir} is in the rig {rig}, not in {boot}: --boot would test another rig's copy")
    if writes and rig is not None:
        writable_rig(rig, "prepare-test")
    if not sync:
        return None
    target = Path(rig_mod_dir).expanduser().resolve()
    if rig is not None and target.parent != rig / "mods":
        raise RigRefused(f"{rig_mod_dir} is a link to {target}, outside the rig; --sync refused, nothing was written")
    ids = [(read_mod_info(folder) or {}).get("id") for folder in (working_root, rig_root)]
    if None in ids:
        return "not compared: " + " and ".join(name for name, found in zip(("the working copy", "the rig copy"), ids) if found is None) + " gives no mod id"
    if ids[0] != ids[1]:
        raise RigRefused(f"{working_root} is the mod {ids[0]} and {rig_root} is {ids[1]}; --sync refused, nothing was written")
    return None


def prepare_test(
    working_dir: Path,
    rig_mod_dir: Path,
    sync: bool = False,
    bump: bool = False,
    label: str = DEFAULT_LABEL,
    boot: Path | None = None,
    mods: list[str] | None = None,
    timeout: int = 240,
    log_name: str | None = None,
    keep_mods: bool = False,
    record_manifest: bool = False,
) -> dict[str, Any]:
    """Bump/sync a rig test copy from its working copy, then optionally run a boot test.

    Never copies rig -> working, never deletes files at the rig, and never launches Starsector
    itself -- that is delegated entirely to `boot_test.run_boot_test`, imported lazily so this
    module has no hard dependency on it.
    """
    working_resolved = Path(working_dir).expanduser().resolve()
    rig_resolved = Path(rig_mod_dir).expanduser().resolve()
    if not working_resolved.is_dir():
        raise PrepareTestError(f"{working_resolved} is not an existing directory.")
    if not rig_resolved.is_dir():
        raise PrepareTestError(f"{rig_resolved} is not an existing directory.")

    result: dict[str, Any] = {
        "schema_version": 1,
        "mode": "PREPARE_TEST",
        "working_dir": str(working_resolved),
        "rig_mod_dir": str(rig_resolved),
    }

    working_root, rig_root = _mod_root_for_sync(working_resolved), _mod_root_for_sync(rig_resolved)  # both, before anything is written
    same_folder = working_root == rig_root  # a workspace and a junction to its working/ are one copy too
    try:  # in a junctioned rig folder the tag is written into the rig's own copy
        note = _check_rig(working_root, rig_root, rig_mod_dir, writes=bump if same_folder else sync, sync=sync and not same_folder, boot=boot)
    except ValueError as exc:  # RigRefused, or the ManifestError of a rig a run owns
        raise PrepareTestError(str(exc)) from exc
    if note:
        result["mod_ids"] = note

    if bump:
        try:
            result["bump"] = apply_build_tag(working_root, label=label, record_manifest=record_manifest)
        except BuildTagError as exc:
            raise PrepareTestError(f"--bump failed: {exc}") from exc

    if same_folder:
        result["status"] = "SAME_FOLDER"
        result["message"] = "same folder (junction), nothing to sync"
    else:
        _bring_in_step(result, working_resolved, rig_resolved, sync)

    if boot is not None:
        result["boot_test"] = _boot(result, Path(boot), rig_root, list(mods or []), timeout=timeout, log_name=log_name, keep_mods=keep_mods)

    return result


def _bring_in_step(result: dict[str, Any], working_resolved: Path, rig_resolved: Path, sync: bool) -> None:
    """Compare the two copies and, with `sync`, copy working -> rig; fills `result`."""
    drift = compare_copies(working_resolved, rig_resolved)
    result["drift_before_sync"] = drift

    if drift["status"] == "PASS":
        result["status"] = "PASS"
        result["synced"] = False
    elif not sync:
        result["status"] = "DRIFT"
        result["synced"] = False
    else:
        working_root = _mod_root_for_sync(working_resolved)
        rig_root = _mod_root_for_sync(rig_resolved)
        copied: list[str] = []
        for relative in [*drift["missing_in_deployed"], *[item["path"] for item in drift["different"]]]:
            source = working_root / relative
            destination = rig_root / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(source.read_bytes())
            copied.append(relative)
        result["synced"] = True
        result["synced_files"] = copied
        result["extra_in_deployed"] = drift["extra_in_deployed"]
        post_drift = compare_copies(working_resolved, rig_resolved)
        result["drift_after_sync"] = post_drift
        if post_drift["status"] != "PASS":
            raise PrepareTestError(
                f"After --sync, {post_drift['drift_count']} drift item(s) remain (never deleted extras, "
                f"never synced rig -> working): {post_drift}"
            )
        result["status"] = "PASS"


def _boot(result: dict[str, Any], rig: Path, rig_root: Path, mods: list[str], *, timeout: int, log_name: str | None,
          keep_mods: bool) -> dict[str, Any]:
    """Boot the rig with `mods` and the mod under test: the boot writes enabled_mods.json from that list, so without its id the game
    passed without ever loading it."""
    from .mod_files import read_mod_info

    if result["status"] not in ("PASS", "SAME_FOLDER"):
        return {"status": "SKIPPED", "reason": "working and rig copies are not in sync"}
    try:
        from . import boot_test as boot_test_module
    except ImportError:
        return {"status": "UNAVAILABLE", "reason": "boot-test module unavailable"}
    mod_id = (read_mod_info(rig_root) or {}).get("id")
    if not isinstance(mod_id, str) or not mod_id:
        return {"status": "REFUSED", "reason": f"{rig_root} gives no mod id, so a boot could not load it"}
    if mod_id not in mods:
        mods = [*mods, mod_id]
        result["boot_note"] = f"added {mod_id}, the mod under test, to --mods"
    result["boot_mods"] = mods
    return boot_test_module.run_boot_test(rig, mods, timeout=timeout, log_name=log_name, keep_mods=keep_mods, auto_click=True)


def prepared(result: dict[str, Any], *, boot_asked: bool) -> bool:
    """The copies are in step and, when a boot was asked for, it passed: a refused, skipped or failed boot exited 0 (106.3 D3)."""
    boot = result.get("boot_test")
    return result["status"] in ("PASS", "SAME_FOLDER") and (not boot_asked or (isinstance(boot, dict) and boot.get("status") == "PASS"))
