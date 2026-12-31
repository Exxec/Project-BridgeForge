"""Where BridgeForge keeps its compiled Java helpers: a private, per-user folder in the temp directory (ROADMAP-3 93.51).

The AST, bytecode, bytecode-rewrite and delegate-method helpers are compiled once and reused from the temp folder. They
were kept in a shared `<temp>/bridgeforge-<kind>/` and reused without a check, so on a shared POSIX `/tmp` another local
user could plant a class there that BridgeForge would then run. Each user now has their own folder: created with mode
0700, and refused when it is a link, belongs to another user or others may write to it. Windows' temp folder is already
per user, so there only the folder name changes.
"""
from __future__ import annotations

import getpass
import os
import stat
import tempfile
import time
from collections.abc import Callable
from pathlib import Path

from bridgeforge.safeio import REPLACE_WAITS


class HelperCacheUnsafe(RuntimeError):
    """The helper cache folder could hold another user's files."""


def _owner_tag() -> str:
    getuid = getattr(os, "getuid", None)
    if getuid is not None:
        return str(getuid())
    return "".join(ch for ch in getpass.getuser() if ch.isalnum() or ch in "-_") or "user"


_ELSEWHERE = "or set TMPDIR to a folder only you can write to"


def _check_private(folder: Path) -> None:
    # On Windows only the link test runs (a junction is not S_ISLNK): this relies on %TEMP% being per user, as it is by
    # default. A TEMP/TMP pointed at a shared folder would need an ACL check here.
    info = os.lstat(folder)
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
        raise HelperCacheUnsafe(f"{folder} is not a plain folder; remove it, {_ELSEWHERE}.")
    if hasattr(os, "getuid"):
        if info.st_uid != os.getuid():
            raise HelperCacheUnsafe(f"{folder} belongs to another user; ask an administrator to remove it, {_ELSEWHERE}.")
        if info.st_mode & 0o077:
            raise HelperCacheUnsafe(f"{folder} is open to other users (mode {oct(info.st_mode & 0o777)}); remove it, {_ELSEWHERE}.")


def helper_cache_root(base: Path | None = None) -> Path:
    """This user's private helper cache folder, created if missing and checked every time."""
    root = Path(base if base is not None else tempfile.gettempdir()) / f"bridgeforge-helpers-{_owner_tag()}"
    try:
        root.mkdir(mode=0o700)
    except FileExistsError:
        pass
    _check_private(root)
    return root


def helper_directory(kind: str, digest: str, unavailable: type[Exception] = HelperCacheUnsafe) -> Path:
    """The folder for one compiled helper (`kind`, e.g. "ast") at one source digest, inside the private root.

    An unsafe folder raises `unavailable`, the caller's own "helper unavailable" error, so a scan degrades as it does
    without a JDK instead of ending (a planted folder would otherwise stop every scan)."""
    try:
        return helper_cache_root() / kind / digest
    except (HelperCacheUnsafe, OSError) as exc:  # OSError: a locked root on Test1 (100.17)
        if unavailable is HelperCacheUnsafe:
            raise
        raise unavailable(str(exc)) from exc


def helper_built(marker: Path, unavailable: type[Exception] = HelperCacheUnsafe) -> bool:
    """Whether a helper's marker class is there; a marker that cannot be read is the caller's "helper unavailable" error.

    Before Python 3.14, `is_file()` inside an access-denied folder raises PermissionError instead of answering False, and it
    escaped the jar fixer past revive's refusal handling (this machine, 2026-12-19, ROADMAP-3 104.6)."""
    try:
        return marker.is_file()
    except OSError as exc:
        raise unavailable(f"Could not read the helper {marker} ({exc}); remove its folder, {_ELSEWHERE}.") from exc


def make_helper_folder(folder: Path, unavailable: type[Exception] = HelperCacheUnsafe) -> Path:
    """Create a helper's folder before compiling into it; an OSError is the caller's "helper unavailable" error.

    On Test1 a locked, pending-delete `bytecode/<digest>` folder made mkdir raise FileExistsError and the scan ended
    (8 suite errors, 2026-12-18, ROADMAP-3 100.17); a scan now goes on as it does without a JDK."""
    try:
        folder.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise unavailable(f"Could not make the helper folder {folder} ({exc}); remove it, {_ELSEWHERE}.") from exc
    return folder


def _put(source: Path, target: Path) -> None:
    """Move `source` to `target` unless the same bytes are there. Another file there is what a build cut short left: replaced.

    While another process puts the same class there, Windows refuses even to read it for a moment (Errno 13, one full suite of
    2026-12-30), so a refusal is tried again as `safeio` does. A file held longer still raises."""
    for wait in REPLACE_WAITS:
        try:
            return _put_once(source, target)
        except PermissionError:
            time.sleep(wait)
    _put_once(source, target)


def _put_once(source: Path, target: Path) -> None:
    try:
        os.rename(source, target)  # on Windows refused when the target exists; on POSIX it swaps the file whole
    except FileExistsError:
        if target.read_bytes() != source.read_bytes():
            os.replace(source, target)


def build_helper(folder: Path, marker: Path, compile_into: Callable[[Path], None], unavailable: type[Exception] = HelperCacheUnsafe) -> Path:
    """Compile a helper with `compile_into(a folder of its own)`, then move its classes into `folder`, `marker` last.

    Several processes may build one helper at once (95.9). javac used to write straight into the shared folder, and a scan beside it
    loaded a class still being written: `source-ast-unavailable`, "Truncated class file" (review 2026-12-24, 8 of 10 runs with 16
    workers). Now a helper whose marker is there is whole, and a class already there is left alone: on Windows even an identical
    copy moved over it can fail the Java that is opening it (2 of 14 test runs, 2026-12-24)."""
    make_helper_folder(folder, unavailable)
    try:
        with tempfile.TemporaryDirectory(dir=folder.parent, prefix=".build-", ignore_cleanup_errors=True) as own:
            compile_into(Path(own))
            last = marker.relative_to(folder)
            built = sorted((p.relative_to(own) for p in Path(own).rglob("*") if p.is_file()), key=lambda name: (name == last, name))
            for name in built:
                (folder / name).parent.mkdir(parents=True, exist_ok=True)
                _put(Path(own) / name, folder / name)
    except OSError as exc:
        raise unavailable(f"Could not build the helper in {folder} ({exc}); remove it, {_ELSEWHERE}.") from exc
    return folder
