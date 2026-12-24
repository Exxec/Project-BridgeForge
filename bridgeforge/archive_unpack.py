"""A `.7z` or `.rar` download as a ZIP that `intake` can take (ROADMAP-3 88.5): both of 2026-10-26's archives were unpacked by hand.

The download is untrusted, so 7-Zip's command line reads it as the one format its first bytes say, on a listing checked first: names,
links, volumes and how much it would write. What it wrote is counted against that listing (review 2026-12-24: two names differing in
case became one file, and a renamed gzip that said 5 bytes wrote 950 MB). The ZIP goes to `In operation/_raw-zips/`, holds the archive's files under their own names and nothing else, and passes `intake`'s own
checks as any ZIP does. The download itself is only read; the intake record names it and its SHA-256.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path

PACKED_SUFFIXES = frozenset({".7z", ".rar"})
MAX_FILES = 20_000  # as `archive_intake.inspect_zip_archive`
MAX_BYTES = 800 * 1024 * 1024
TIMEOUT_SECONDS = 600
_FORMATS = ((b"7z\xbc\xaf\x27\x1c", "7z"), (b"Rar!\x1a\x07\x01\x00", "rar5"), (b"Rar!\x1a\x07\x00", "rar"))
_ARCHIVES = (".zip", ".7z", ".rar", ".tar", ".gz")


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


def _format(archive: Path) -> str:
    with archive.open("rb") as handle:
        head = handle.read(8)
    found = next((name for mark, name in _FORMATS if head.startswith(mark)), None)
    if found is None:
        raise ValueError("its first bytes are not those of a .7z or .rar archive")
    return found


def _block(text: str) -> dict[str, str]:
    return dict(line.split(" = ", 1) for line in text.splitlines() if " = " in line)


def _listed(text: str) -> tuple[dict[str, str], list[dict[str, str]]]:
    """(the archive's own properties, its entries) from a `7z l -slt` listing: `Name = value` lines, the entries after a line of dashes."""
    about, _, body = text.replace("\r\n", "\n").partition("\n----------\n")
    return _block(about), [entry for block in body.split("\n\n") if "Path" in (entry := _block(block))]


def _is_folder(entry: dict[str, str]) -> bool:
    return entry.get("Folder") == "+" or entry.get("Attributes", "").startswith("D")


def _is_listed_link(entry: dict[str, str]) -> bool:
    """A Windows attribute `L`, a POSIX mode that starts with `l`, or a link target 7-Zip names."""
    attributes = entry.get("Attributes", "").split()
    return bool(attributes and ("L" in attributes[0] and attributes[0].isupper() or any(re.match(r"l[r-][w-]", part) for part in attributes))
                or any(entry.get(name, "").strip() for name in ("Symbolic Link", "Hard Link")))


def _check_listing(about: dict[str, str], entries: list[dict[str, str]]) -> dict[str, int]:
    """{normalised name: size} of the files. Raises ValueError with what intake cannot take."""
    from .archive_intake import _normalized_member_name

    if not entries:
        raise ValueError("the archive lists no files")
    if about.get("Multivolume") == "+" or int(about.get("Volumes", "1") if about.get("Volumes", "1").isdigit() else 1) > 1:
        raise ValueError("it is one volume of several; unpack the set and give the folder")
    links = [e["Path"] for e in entries if _is_listed_link(e)]
    if links:
        raise ValueError(f"it holds links, which intake never follows: {', '.join(links[:4])}")
    names = [(_normalized_member_name(e["Path"].replace("\\", "/")), e) for e in entries]
    unsafe = [e["Path"] for name, e in names if not name]
    if unsafe:
        raise ValueError(f"names that leave the folder or that Windows cannot hold: {', '.join(unsafe[:4])}")
    unsized = [e["Path"] for _, e in names if not _is_folder(e) and not e.get("Size", "").isdigit()]
    if unsized:
        raise ValueError(f"no size is given for {', '.join(unsized[:4])}")
    files = [(str(name), int(e["Size"])) for name, e in names if not _is_folder(e)]
    size = sum(count for _, count in files)
    if len(entries) > MAX_FILES or size > MAX_BYTES:
        raise ValueError(f"{len(entries)} entries, {size} bytes unpacked: over the limit of {MAX_FILES} entries and {MAX_BYTES} bytes")
    folded = [name.casefold() for name, _ in files]
    parents = {name.casefold().rsplit("/", cut)[0] for name, _ in names if name for cut in range(1, name.count("/") + 1)}
    clashing = sorted({name for name in folded if folded.count(name) > 1 or name in parents}) if len(set(folded)) < len(folded) or parents & set(folded) else []
    if clashing:
        raise ValueError(f"two entries with one name, letter case aside: {', '.join(clashing[:4])}")
    if not any(name.rsplit("/", 1)[-1] == "mod_info.json" for name in folded):
        inner = [name for name, _ in files if name.lower().endswith(_ARCHIVES)]
        raise ValueError("there is no mod_info.json in it" + (f"; it holds {', '.join(inner[:3])}: unpack it and give that one" if inner else ""))
    return dict(files)


def _zip_folder(folder: Path, target: Path, listed: dict[str, int]) -> None:
    """Pack what 7-Zip wrote, when it is exactly the files that were listed."""
    from .move_machine import is_link

    paths = sorted(folder.rglob("*"))
    links = [p.relative_to(folder).as_posix() for p in paths if is_link(p)]
    if links:
        raise ValueError(f"it holds links, which intake never follows: {', '.join(links[:4])}")
    written = {p.relative_to(folder).as_posix(): p.stat().st_size for p in paths if p.is_file()}
    if written != listed:
        differ = sorted(name for name in {*written, *listed} if written.get(name) != listed.get(name))
        raise ValueError(f"7-Zip did not write what it had listed: {', '.join(differ[:4])}")
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as made:
        for path in paths:
            name = path.relative_to(folder).as_posix()
            info = zipfile.ZipInfo(name if path.is_file() else f"{name}/")  # a fixed date: the same archive gives the same ZIP
            info.compress_type, info.external_attr = zipfile.ZIP_DEFLATED, (0o644 if path.is_file() else 0o40755) << 16
            made.writestr(info, path.read_bytes() if path.is_file() else b"")


def as_zip(archive: Path, repo_root: Path) -> Path:
    """`In operation/_raw-zips/<name>-<start of the archive's SHA-256>.zip` with the archive's files. Raises ValueError with what is
    wrong; nothing is overwritten."""
    from .archive_intake import _sha256
    from .intake import RAW_ZIP_FOLDER, _rename_with_retry, operation_root

    archive = Path(archive).expanduser().resolve()
    if not archive.is_file():
        raise ValueError(f"no file {archive}")
    tool = seven_zip()
    if tool is None:
        raise ValueError(f"{archive.name}: reading {archive.suffix} needs 7-Zip (7-zip.org); install it, or unpack the archive and give the folder")
    try:
        digest, kind = _sha256(archive), f"-t{_format(archive)}"
        listed = _check_listing(*_listed(_run([tool, "l", "-slt", "-sccUTF-8", kind, "-p", "--", str(archive)])))
        folder = operation_root(Path(repo_root), create=True) / RAW_ZIP_FOLDER
        folder.mkdir(exist_ok=True)
        target = folder / f"{archive.stem}-{digest[:8]}.zip"
        # A virus scanner may hold a new file for a moment: what cannot be removed at once stays as `.unpack-*`, and the ZIP is still made.
        with tempfile.TemporaryDirectory(dir=folder, prefix=".unpack-", ignore_cleanup_errors=True) as scratch:
            unpacked, made = Path(scratch) / "files", Path(scratch) / "made.zip"
            _run([tool, "x", "-y", "-bd", kind, "-p", f"-o{unpacked}", "--", str(archive)])
            if _sha256(archive) != digest:
                raise ValueError("it changed while it was read")
            _zip_folder(unpacked, made, listed)
            if target.exists():
                if _sha256(target) != _sha256(made):
                    raise ValueError(f"{target} already exists with different content; intake never overwrites it")
                return target
            _rename_with_retry(made, target)
    except ValueError as exc:
        raise ValueError(f"{archive.name}: {exc}") from exc
    return target
