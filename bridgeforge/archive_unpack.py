"""A `.7z` or `.rar` download as a ZIP that `intake` can take (ROADMAP-3 88.5): both of 2026-10-26's archives were unpacked by hand.

7-Zip's command line does the reading, on a listing checked first: how much it would write, and that no name leaves the folder. The
ZIP goes to `In operation/_raw-zips/`, holds the archive's files under their own names and nothing else, and passes `intake`'s own
checks as any ZIP does. The download itself is only read; the intake record names it and its SHA-256.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path

PACKED_SUFFIXES = frozenset({".7z", ".rar"})
MAX_FILES = 20_000  # as `archive_intake.inspect_zip_archive`
MAX_BYTES = 800 * 1024 * 1024
TIMEOUT_SECONDS = 600


def seven_zip() -> str | None:
    """7-Zip's own install first: a `7z` on PATH may be another program under its name (NanaZip on Test1)."""
    for folder in (os.environ.get("ProgramFiles"), os.environ.get("ProgramW6432")):
        if folder and (Path(folder) / "7-Zip" / "7z.exe").is_file():
            return str(Path(folder) / "7-Zip" / "7z.exe")
    return shutil.which("7z") or shutil.which("7zz")


def _run(command: list[str]) -> str:
    # `-p` with nothing after it: an encrypted archive fails instead of asking for its password.
    try:
        done = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL,
                              timeout=TIMEOUT_SECONDS, check=False)
    except subprocess.TimeoutExpired as exc:
        raise ValueError(f"7-Zip did not finish in {TIMEOUT_SECONDS} s") from exc
    if done.returncode:
        reason = [line for line in (done.stderr + "\n" + done.stdout).splitlines() if "ERROR" in line.upper()]
        raise ValueError(f"7-Zip could not read it: {'; '.join(reason[:3]) or f'exit code {done.returncode}'}")
    return done.stdout


def _listed(text: str) -> list[dict[str, str]]:
    """The entries of a `7z l -slt` listing: blocks of `Name = value` lines after the line of dashes."""
    _, _, body = text.replace("\r\n", "\n").partition("\n----------\n")
    blocks = [dict(line.split(" = ", 1) for line in block.splitlines() if " = " in line) for block in body.split("\n\n")]
    return [block for block in blocks if "Path" in block]


def _check_listing(entries: list[dict[str, str]]) -> None:
    from .archive_intake import _normalized_member_name

    if not entries:
        raise ValueError("the archive lists no files")
    unsafe = [e["Path"] for e in entries if _normalized_member_name(e["Path"].replace("\\", "/")) is None]
    if unsafe:
        raise ValueError(f"names that leave the folder: {', '.join(unsafe[:4])}")
    size = sum(int(e["Size"]) for e in entries if e.get("Size", "").isdigit())
    if len(entries) > MAX_FILES or size > MAX_BYTES:
        raise ValueError(f"{len(entries)} entries, {size} bytes unpacked: over the limit of {MAX_FILES} entries and {MAX_BYTES} bytes")


def _zip_folder(folder: Path, target: Path) -> None:
    from .move_machine import is_link

    paths = sorted(folder.rglob("*"))
    links = [p.relative_to(folder).as_posix() for p in paths if is_link(p)]
    if links:
        raise ValueError(f"the archive holds links, which intake never follows: {', '.join(links[:4])}")
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as made:
        for path in paths:
            if path.is_file():
                info = zipfile.ZipInfo(path.relative_to(folder).as_posix())  # a fixed date: the same archive gives the same ZIP
                info.compress_type, info.external_attr = zipfile.ZIP_DEFLATED, 0o644 << 16
                made.writestr(info, path.read_bytes())


def as_zip(archive: Path, repo_root: Path) -> Path:
    """`In operation/_raw-zips/<name>.zip` with the archive's files. Raises ValueError with what is wrong; nothing is overwritten."""
    from .archive_intake import _sha256
    from .intake import RAW_ZIP_FOLDER, operation_root

    archive = Path(archive).expanduser().resolve()
    if not archive.is_file():
        raise ValueError(f"no file {archive}")
    tool = seven_zip()
    if tool is None:
        raise ValueError(f"{archive.name}: reading {archive.suffix} needs 7-Zip (7-zip.org); install it, or unpack the archive and give the folder")
    try:
        _check_listing(_listed(_run([tool, "l", "-slt", "-sccUTF-8", "-p", "--", str(archive)])))
        folder = operation_root(Path(repo_root), create=True) / RAW_ZIP_FOLDER
        folder.mkdir(exist_ok=True)
        target = folder / f"{archive.stem}.zip"
        with tempfile.TemporaryDirectory(dir=folder, prefix=".unpack-") as scratch:
            unpacked, made = Path(scratch) / "files", Path(scratch) / "made.zip"
            _run([tool, "x", "-y", "-bd", "-p", f"-o{unpacked}", "--", str(archive)])
            _zip_folder(unpacked, made)
            if target.exists():
                if _sha256(target) != _sha256(made):
                    raise ValueError(f"{target} already exists with different content; intake never overwrites it")
                return target
            os.replace(made, target)
    except ValueError as exc:
        raise ValueError(f"{archive.name}: {exc}") from exc
    return target
