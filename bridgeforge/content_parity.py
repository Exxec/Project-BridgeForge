"""Archive content parity (ROADMAP item 77.18): what the author's `original/` shipped under `data/` that a shipped tree lacks.

FIX-001 shipped a LIVE_VALIDATED archive whose whole `rules.csv` was gone. A shipped tree (a folder or a zip, read in place) is
compared with the matching original mod root (chosen by mod id, as the dropped-feature sweep does) and every `data/` file the
original has and the shipped tree lacks is classed:

- MISSING: a real loss, unless `reports/REMOVALS.json` records it (its `files` category).
  A vanilla-path CSV (rules.csv, ...) is merged by the game, never a shadow of vanilla, so it is MISSING too.
- SHADOW_REMOVAL: the same path exists in vanilla core (not a CSV): the file only overrode the game.
- RENAMED: the same file name or the same bytes ships elsewhere.
- JUNK: `.old`, `~`, nested archives, desktop.ini, "copy of" files, shortcuts, artwork sources and
  office files: the author's litter.
- SOURCE_OMITTED: a `.java` file whose class ships in a jar.

A `graphics/` or `sounds/` file that is gone in the same sense (MISSING or SHADOW_REMOVAL) is listed as `asset_missing`, one whose bytes ship
elsewhere as `asset_moved`: REVIEW (106.3). There the same name alone is no match (`ships/base.png` is not `weapons/base.png`), and a picture or
sound under a copy's name counts as content (`techno_rave_1(1).ogg` is what sounds.json plays).

Verdicts (worst first): LOSS_SUSPECTED, REVIEW, UNDETERMINED, CLEAN. Read-only for the audited trees.
"""
from __future__ import annotations

import fnmatch
import hashlib
import io
import lzma
import re
import tempfile
import time
import zipfile
import zlib
from contextlib import contextmanager
from pathlib import Path, PurePosixPath
from typing import Callable, Iterator

from .archive_intake import _normalized_member_name, inspect_zip_archive
from .file_drops import NEVER_LOADED_GLOBS, _java_class_path
from .file_hash import tree_state
from .mod_files import jar_entries
from .progress import Checkpoint, report
from .removals import RemovalsError, covers, explain_classes_by_files, load_removals, split_explained
from .safeio import atomic_write_json, atomic_write_text, safe_rmtree
from bridgeforge.zipsafe import ZipEntryTooLarge, read_limited

VERDICTS = ("LOSS_SUSPECTED", "REVIEW", "UNDETERMINED", "CLEAN")
RESULT_JSON, RESULT_MD, CHECKPOINT = "CONTENT_PARITY.json", "CONTENT_PARITY.md", "CONTENT_PARITY.partial.jsonl"
CLASSES = ("MISSING", "SHADOW_REMOVAL", "RENAMED", "JUNK", "SOURCE_OMITTED")
LOSS_CATEGORIES = ("rules.csv", "events.json", "reports.csv")  # an unexplained drop here is a loss, as for MISSING files
HASH_LIMIT = 64 * 1024 * 1024  # larger files are matched by name only
JAR_LIMIT = 256 * 1024 * 1024
ROOT_DEPTH = 5
READ_HAZARDS = frozenset({"archive-entry-limit", "archive-size-limit", "archive-path-traversal", "archive-symlink-member",
                          "archive-duplicate-member", "archive-path-collision"})
_JUNK_SUFFIXES = (".old", "~", ".orig")
_ARCHIVE_SUFFIXES = (".zip", ".7z", ".rar")
_JUNK_NAMES = frozenset({"desktop.ini", "thumbs.db", ".ds_store"})
_COPY_NAME = re.compile("копия|copy of| - copy|\\(\\d\\)\\.", re.IGNORECASE)
_BACKUP = re.compile(r"\.bak(\.\d+)?$|\.pre-bf", re.IGNORECASE)
ASSET_FOLDERS = ("graphics", "sounds")
_MEDIA_SUFFIXES = (".png", ".jpg", ".jpeg", ".gif", ".ogg", ".wav", ".mp3")
_ASSET_LITTER = (".tmp", ".log")  # an editor's: CjyToyBox's sounds/misc/gwv4FCE.tmp, Musashi's graphics/mm/ships/debug.log
UNDECIDED_SHOWN = 20
_ID = re.compile(r'"id"\s*:\s*"([^"]+)"')
_STATUS = re.compile(r"report status:\s*\*\*([^*]+)\*\*", re.IGNORECASE)


def is_junk(relative: str, archives: bool = True) -> bool:
    """True for editor/OS litter and copies. `archives` also counts a nested .zip/.7z/.rar (the audit does; archiving does not)."""
    low = relative.lower()
    name = PurePosixPath(low).name
    if low.endswith(_JUNK_SUFFIXES) or name in _JUNK_NAMES or _COPY_NAME.search(low):
        return True
    return archives and low.endswith(_ARCHIVE_SUFFIXES)


def _is_work_file(relative: str) -> bool:
    """A shortcut, artwork source or office file (`file_drops.NEVER_LOADED_GLOBS`, which the dropped-feature sweep reads too): its absence is no
    loss. FSF ExtendPack's two shortcuts under data/variants stopped its archive although their move was on record (2026-12-25)."""
    name = PurePosixPath(relative.casefold()).name
    return any(fnmatch.fnmatchcase(name, pattern) for pattern in NEVER_LOADED_GLOBS)


_NAMING_SUFFIXES = (".json", ".csv", ".java", ".ship", ".wpn", ".proj", ".variant", ".skin", ".faction", ".system")  # not .txt: a readme only talks about a file


def named_in_archive(archive: zipfile.ZipFile, names: list[str]) -> set[str]:
    """The `names` (never OS litter) whose file name a data or source file of the archive mentions: real content under a copy's name.
    104.57: Terraformers' sounds.json plays `techno_rave_1(1).ogg`; `--strip-junk` dropped it and the game stopped at start-up
    (RC10X-20261226-R1G35)."""
    wanted = {name: PurePosixPath(name.replace("\\", "/")).name for name in names}
    wanted = {name: base for name, base in wanted.items() if base.lower() not in _JUNK_NAMES}
    found: set[str] = set()
    for info in archive.infolist() if wanted else ():
        if info.filename in wanted or not info.filename.lower().endswith(_NAMING_SUFFIXES):
            continue
        try:
            text = read_limited(archive, info).decode("utf-8", errors="replace")
        except (ZipEntryTooLarge, zipfile.BadZipFile, RuntimeError, NotImplementedError, OSError, EOFError, zlib.error, lzma.LZMAError):
            continue  # unreadable here: extraction reports it, and the file stays listed as junk
        found.update(name for name, base in wanted.items() if name not in found and base in text)
    return found


def junk_members(names: list[str]) -> list[str]:
    """The members `archive-preflight` and `archive` refuse (nested archives are not refused)."""
    return sorted(n for n in names if is_junk(n.replace("\\", "/"), archives=False))


class Tree:
    """A read-only file tree: a folder or a zip (optionally below a prefix), names relative and '/'-separated."""

    def __init__(self, sizes: dict[str, int], read: Callable[[str], bytes], directory: Path | None = None):
        self.sizes, self._read, self.directory = sizes, read, directory
        self.folded = {name.casefold(): name for name in sizes}

    def has(self, relative: str) -> bool:
        return relative.casefold() in self.folded

    def read(self, relative: str) -> bytes:
        return self._read(self.folded.get(relative.casefold(), relative))

    def under(self, prefix: str) -> "Tree":
        """The files below `prefix` (a mod root), names relative to it."""
        cut = "" if prefix in ("", ".") else prefix.rstrip("/") + "/"
        sizes = {n[len(cut):]: s for n, s in self.sizes.items() if n.startswith(cut)}
        directory = self.directory / prefix if self.directory is not None and cut else self.directory
        return Tree(sizes, lambda n: self._read(cut + n), directory)

    def mod_roots(self) -> list[str]:
        found = sorted({str(PurePosixPath(n).parent) for n in self.sizes if PurePosixPath(n).name == "mod_info.json"
                        and len(PurePosixPath(n).parts) <= ROOT_DEPTH + 1}, key=lambda r: (r.count("/"), r.lower()))
        return [r for r in found if not any(o != r and (o == "." or r.startswith(o + "/")) for o in found)]

    @contextmanager
    def materialized(self) -> Iterator[Path]:
        """A directory holding the tree: the folder itself, or a temporary extraction of a zip (the one place a zip is written out)."""
        if self.directory is not None:
            yield self.directory
            return
        temp = Path(tempfile.mkdtemp(prefix="bf-parity-")).resolve()
        try:
            for name in self.sizes:
                target = temp.joinpath(*PurePosixPath(name).parts)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(self._read(name))
            yield temp
        finally:
            safe_rmtree(temp, [temp.parent])


@contextmanager
def open_tree(path: Path) -> Iterator[Tree]:
    """Open a folder or a zip. A zip with extraction hazards or over archive_intake's limits raises ValueError."""
    path = Path(path)
    if path.is_dir():
        sizes = {p.relative_to(path).as_posix(): p.stat().st_size for p in sorted(path.rglob("*")) if p.is_file()}
        yield Tree(sizes, lambda n: (path / n).read_bytes(), directory=path)
        return
    hazards = sorted(f["id"] for f in inspect_zip_archive(path)["findings"] if f["id"] in READ_HAZARDS)
    if hazards:  # shipped junk is reported by the audit, not a reason to skip it
        raise ValueError("archive refused by preflight: " + ", ".join(hazards))
    with zipfile.ZipFile(path) as archive:
        members = {}
        for entry in archive.infolist():
            name = _normalized_member_name(entry.filename)
            if name and not entry.is_dir():
                members[name] = entry
        yield Tree({n: e.file_size for n, e in members.items()}, lambda n: read_limited(archive, members[n]))


def _digest(data: bytes) -> str:
    return hashlib.sha1(data).hexdigest()


def _info_of(data: bytes) -> object:
    """A mod_info.json's content, read as the game does; None when it cannot be."""
    from bridgeforge.scan.scan_json import _parse_json

    try:
        return _parse_json(data.decode("utf-8-sig", "replace"))[0]
    except ValueError:  # the caller searches the text for what it needs, or takes every jar
        return None


def mod_id_of(data: bytes) -> str:
    """The `id` of a mod_info.json, as `dropped_sweep.mod_id` reads it from a file. The first `"id"` in the text may be a dependency's (106.3)."""
    info = _info_of(data)
    if isinstance(info, dict):
        return str(info.get("id") or "")
    found = _ID.search(data.decode("utf-8-sig", "replace"))
    return found.group(1) if found else ""


def _jar_classes(shipped: Tree) -> set[str]:
    """The top-level classes (`pkg/Name.class`) in the jars the game loads: those mod_info.json names, or all when it names none that
    ships. By its bare name, or in a jar nothing loads, another mod's `Util` stood in for a script that was lost (106.3)."""
    names: set[str] = set()
    jars = [member for member in shipped.sizes if member.lower().endswith(".jar")]
    named = {entry.replace("\\", "/").casefold() for entry in jar_entries(_info_of(shipped.read("mod_info.json")))} if shipped.has("mod_info.json") else set()
    for member in [jar for jar in jars if jar.casefold() in named] or jars:
        if shipped.sizes[member] > JAR_LIMIT:
            continue
        try:
            with zipfile.ZipFile(io.BytesIO(shipped.read(member))) as jar:
                names.update(n.removesuffix(".class").split("$")[0] + ".class" for n in jar.namelist() if n.endswith(".class"))
        except (zipfile.BadZipFile, OSError):
            continue
    return names


def _vanilla_has(vanilla_core: Path | None, relative: str) -> bool:
    return vanilla_core is not None and (Path(vanilla_core) / relative).is_file()


def classify_missing(old: Path, shipped: Tree, vanilla_core: Path | None = None, removals: list[dict] | None = None,
                     assets: bool = False) -> dict:
    """Class every file of `old` below data/ (`assets`: below graphics/ and sounds/) that `shipped` lacks. Returns
    `{CLASS: [...], "EXPLAINED": [...]}` (RENAMED as 'a -> b')."""
    removals = removals or []
    result: dict[str, list[str]] = {name: [] for name in (*CLASSES, "EXPLAINED")}
    files = [path for folder in (ASSET_FOLDERS if assets else ("data",)) for path in sorted((Path(old) / folder).rglob("*")) if path.is_file()]
    if not files:
        return result
    by_name: dict[str, list[str]] = {}
    by_size: dict[int, list[str]] = {}
    for name, size in shipped.sizes.items():
        by_name.setdefault(PurePosixPath(name).name.casefold(), []).append(name)
        by_size.setdefault(size, []).append(name)
    jar_classes: set[str] | None = None
    for path in files:
        relative = path.relative_to(old).as_posix()
        if _BACKUP.search(relative) or shipped.has(relative):
            continue
        low = relative.lower()
        if low.endswith(".java") and jar_classes is None:
            jar_classes = _jar_classes(shipped)
        if (assets and low.endswith(_ASSET_LITTER)) or (not (assets and low.endswith(_MEDIA_SUFFIXES)) and (is_junk(relative) or _is_work_file(relative))):
            result["JUNK"].append(relative)
        elif low.endswith(".java") and jar_classes and not jar_classes.isdisjoint((_java_class_path(path), relative[: -len(".java")] + ".class")):
            result["SOURCE_OMITTED"].append(relative)
        elif _vanilla_has(vanilla_core, relative) and not low.endswith(".csv"):
            result["SHADOW_REMOVAL"].append(relative)
        elif any(covers(r, "files", relative) for r in removals):  # the `files` removal category, where it exists
            result["EXPLAINED"].append(relative)
        else:
            moved = _find_moved(path, relative, shipped, {} if assets else by_name, by_size)
            if moved:
                result["RENAMED"].append(f"{relative} -> {moved}")
            else:
                note = " [vanilla-path CSV: merged by the game, not a shadow]" if _vanilla_has(vanilla_core, relative) else ""
                result["MISSING"].append(relative + note)
    return result


def _find_moved(path: Path, relative: str, shipped: Tree, by_name: dict[str, list[str]], by_size: dict[int, list[str]]) -> str:
    same_name = by_name.get(PurePosixPath(relative).name.casefold())
    if same_name:
        return same_name[0]
    size = path.stat().st_size
    candidates = by_size.get(size, [])
    if candidates and size <= HASH_LIMIT:
        wanted = _digest(path.read_bytes())
        return next((c for c in candidates if _digest(shipped.read(c)) == wanted), "")
    return ""


def _count(root: Path, folder: str) -> int:
    base = Path(root) / folder
    return sum(1 for p in base.rglob("*") if p.is_file()) if base.is_dir() else 0


def _safe_removals(dirs: list[Path], notes: list[str]) -> list[dict]:
    found: list[dict] = []
    for directory in dirs:
        try:
            found += load_removals(directory)
        except RemovalsError as exc:
            notes.append(f"REMOVALS error: {str(exc)[:150]}")
    return found


def _unread_jars(root: Path) -> dict[str, str]:
    """{jar the game loads from `root` whose classes cannot be listed: why} (what `scan_port` passes over in silence)."""
    from bridgeforge.scan.scan_classfile import _loaded_mod_jars
    from bridgeforge.scan.scan_common import MAX_JAR_ENTRIES

    found: dict[str, str] = {}
    for path in _loaded_mod_jars(Path(root)):
        relative = path.relative_to(root).as_posix() if path.is_relative_to(root) else path.name
        try:
            with zipfile.ZipFile(path) as jar:
                if len(jar.namelist()) > MAX_JAR_ENTRIES:
                    found[relative] = f"over {MAX_JAR_ENTRIES} entries"
        except FileNotFoundError:
            continue  # a jar that is gone is a loss, not one that cannot be read
        except (OSError, zipfile.BadZipFile) as exc:
            found[relative] = str(exc)
    return found


def _held_before(old: Path, unread: list[str]) -> set[str] | None:
    """The classes the original's jars of the same names hold, or None when one of the `unread` jars has no readable namesake there."""
    from bridgeforge.scan.scan_classfile import iter_class_files_in_jars

    jars: dict[str, Path] = {}
    for path in sorted(Path(old).rglob("*.jar")):
        jars.setdefault(path.name.casefold(), path)
        jars[path.relative_to(old).as_posix().casefold()] = path
    namesakes = [jars.get(relative.casefold()) or jars.get(PurePosixPath(relative).name.casefold()) for relative in unread]
    if None in namesakes:
        return None
    unlisted: list[str] = []
    held = {name[: -len(".class")].replace("/", ".") for _, name, _ in iter_class_files_in_jars(namesakes, unlisted, skipped_entries=unlisted)}
    return None if unlisted else held


def _set_undecided_aside(classes: dict, dropped: dict[str, list[str]], held: set[str] | None) -> list[str]:
    """Take what a jar that cannot be read may still hold out of the losses, in place, and return its names: the lost classes in `held` (the
    original's jar of that name; None: all of them, for nothing says what the jar holds) and the sources of those classes that did not ship."""
    def class_of(source: str) -> str:
        return source[: -len(".java")].replace("/", ".")

    lost = [name for name in dropped.get("classes", []) if held is None or name in held]
    sources = [name for name in classes["MISSING"] if name.lower().endswith(".java") and (held is None or class_of(name) in held)]
    classes["MISSING"] = [name for name in classes["MISSING"] if name not in sources]
    kept = [name for name in dropped.pop("classes", []) if name not in lost]
    if kept:
        dropped["classes"] = kept
    return sorted({*lost, *map(class_of, sources)})


def compare_root(old: Path, shipped: Tree, vanilla_core: Path | None, removals: list[dict]) -> dict:
    from bridgeforge.scan.scan_port import class_places, dropped_features

    classes = classify_missing(old, shipped, vanilla_core, removals)
    assets = classify_missing(old, shipped, vanilla_core, removals, assets=True)
    with shipped.materialized() as new_root:
        dropped = dropped_features(Path(old), new_root)
        broken = _unread_jars(new_root)
        undecided = _set_undecided_aside(classes, dropped, _held_before(Path(old), list(broken))) if broken else []
        # With nothing undecided the jar hides nothing: every class and source of the original that it could hold is there without it.
        unread = [f"shipped {jar}: {why}" for jar, why in broken.items() if undecided] + [f"original {jar}: {why}" for jar, why in _unread_jars(Path(old)).items()]
        split = explain_classes_by_files(split_explained(dropped, removals), class_places(Path(old)), removals)
        deficit = {k: _count(old, k) - _count(new_root, k) for k in ASSET_FOLDERS}
    # Litter, files that ship under another path and recorded removals are no loss: the count alone (`asset_deficit`) cannot tell them apart.
    return {"classes": classes, "unread_jars": unread, "undecided": undecided, "asset_missing": sorted(assets["MISSING"] + assets["SHADOW_REMOVAL"]),
            "asset_moved": assets["RENAMED"], "unexplained": {c: e["unexplained"] for c, e in split.items() if e["unexplained"]},
            "explained": {c: e["explained"] for c, e in split.items() if e["explained"]}, "asset_deficit": deficit}


def verdict_of(row: dict) -> str:
    if not row.get("determined"):
        return "UNDETERMINED"
    unexplained = row.get("unexplained", {})
    if row["missing"] or row.get("orphans") or any(unexplained.get(c) for c in LOSS_CATEGORIES):
        return "LOSS_SUSPECTED"
    if row.get("unread_jars"):
        return "UNDETERMINED"  # before REVIEW: the classes were not compared, and the notes name the jar
    if unexplained or row["shadow"] or row["renamed"] or row["junk"] or row["src"] or row.get("baks") or row.get("shipped_junk") or row.get("asset_missing") or row.get("asset_moved"):
        return "REVIEW"
    return "UNDETERMINED" if any(root["original"] is None for root in row.get("roots") or []) else "CLEAN"  # one mod of a pack was not compared


def audit_shipped(shipped_path: Path, original_base: Path | None, *, name: str, vanilla_core: Path | None = None,
                  removals_dirs: list[Path] | None = None) -> dict:
    """Compare a shipped folder or zip with the originals under `original_base`. Never raises for an unreadable archive."""
    row: dict = {"mod": name, "shipped": Path(shipped_path).name, "verdict": "UNDETERMINED", "notes": [], "roots": [], "determined": False,
           "missing": [], "explained_missing": [], "shadow": [], "renamed": [], "junk": [], "src": [], "unexplained": {}, "explained": {},
           "baks": [], "orphans": [], "asset_deficit": {}, "asset_missing": [], "asset_moved": [], "shipped_junk": [], "unread_jars": []}
    try:
        with open_tree(Path(shipped_path)) as tree:
            _audit_tree(row, tree, original_base, vanilla_core, list(removals_dirs or []))
    except (ValueError, OSError, zipfile.BadZipFile) as exc:
        row["determined"] = False
        row["notes"].append(f"unreadable: {str(exc)[:200]}")
    row["verdict"] = verdict_of(row)
    return row


def _audit_tree(row: dict, tree: Tree, original_base: Path | None, vanilla_core: Path | None, removals_dirs: list[Path]) -> None:
    from .dropped_sweep import mod_id, mod_roots
    from .fixer_backups import orphaned_backups_in

    row["baks"] = [n for n in tree.sizes if _BACKUP.search(n)]
    row["orphans"] = orphaned_backups_in(list(tree.sizes))
    row["shipped_junk"] = junk_members(list(tree.sizes))
    roots = tree.mod_roots()
    if not roots:
        row["notes"].append("no mod_info.json in the shipped tree")
        return
    found = mod_roots(Path(original_base), 6) if original_base and Path(original_base).is_dir() else []
    originals = {r: mod_id(r / "mod_info.json") for r in found}
    if not originals:
        row["notes"].append("no matching original")
        return
    for root in roots:
        sub = tree.under(root)
        shipped_id = mod_id_of(sub.read("mod_info.json"))
        match = next((r for r, i in originals.items() if shipped_id and i == shipped_id), None)
        if match is None and len(originals) == 1 and len(roots) == 1:
            match = next(iter(originals))
            row["notes"].append("original matched as the only mod root (id differs)")
        row["roots"].append({"shipped": root, "id": shipped_id, "original": str(match) if match else None})
        if match is None:
            if len(roots) > 1:
                row["notes"].append(f"{root} ({shipped_id or 'no id'}): no original with its id, not compared")
            continue
        row["determined"] = True
        extra = [tree.directory / root] if tree.directory is not None else []
        part = compare_root(match, sub, vanilla_core, _safe_removals(removals_dirs + extra, row["notes"]))
        classes = part["classes"]
        row["asset_missing"] += part["asset_missing"]
        row["asset_moved"] += part["asset_moved"]
        row["unread_jars"] += part["unread_jars"]
        row["notes"] += [f"classes not compared, a jar cannot be read: {jar}" for jar in part["unread_jars"]]
        if part["undecided"]:
            row["notes"].append(f"{len(part['undecided'])} not compared: {', '.join(part['undecided'][:UNDECIDED_SHOWN])}" + (", ..." if len(part["undecided"]) > UNDECIDED_SHOWN else ""))
        for key, field in (("MISSING", "missing"), ("EXPLAINED", "explained_missing"), ("SHADOW_REMOVAL", "shadow"),
                           ("RENAMED", "renamed"), ("JUNK", "junk"), ("SOURCE_OMITTED", "src")):
            row[field] += classes[key]
        for key, value in part["unexplained"].items():
            row["unexplained"].setdefault(key, []).extend(value)
        for key, value in part["explained"].items():
            row["explained"].setdefault(key, []).extend(value)
        for key, value in part["asset_deficit"].items():
            row["asset_deficit"][key] = row["asset_deficit"].get(key, 0) + value
    if not row["determined"]:
        row["notes"].append("no original root with the shipped id")


def pick_zip(folder: Path) -> tuple[Path | None, str]:
    """The mod's zip in a Done/ folder: the newest plain one (a -with-readme copy only when nothing else), plus a note."""
    zips = sorted(Path(folder).glob("*.zip"))
    plain = [z for z in zips if "-with-readme" not in z.name and "backup" not in z.name.lower()]
    pool = plain or zips
    if not pool:
        return None, ""
    chosen = sorted(pool, key=lambda z: (z.stat().st_mtime, z.name))[-1]
    return chosen, (f"{len(plain)} plain zips; took the newest" if len(plain) > 1 else "")


def archive_status(folder: Path) -> str:
    try:
        text = (Path(folder) / "ARCHIVE_NOTE.md").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return "no ARCHIVE_NOTE"
    found = _STATUS.search(text)
    return (found.group(1).strip() if found else "?")[:80]


def audit_done_folder(folder: Path, queue: Path, vanilla_core: Path | None = None) -> dict:
    zip_path, note = pick_zip(folder)
    status = archive_status(folder)
    if zip_path is None:
        return {"mod": folder.name, "shipped": "", "status": status, "verdict": "UNDETERMINED", "notes": ["no zip"], "roots": []}
    base = next((b for b in (folder / "original", Path(queue) / folder.name / "original") if b.is_dir()), None)
    row = audit_shipped(zip_path, base, name=folder.name, vanilla_core=vanilla_core,
                        removals_dirs=[Path(queue) / folder.name / "working", folder / "workspace"])
    row["status"] = status
    if note:
        row["notes"].insert(0, note)
    return row


def content_parity(done: Path, queue: Path, out_dir: Path | None = None, vanilla_core: Path | None = None, quiet: bool = False) -> dict:
    """Audit every folder in Done/; write CONTENT_PARITY.json/.md to `out_dir` (default `done`). Resumable by a checkpoint."""
    done, queue = Path(done).resolve(), Path(queue).resolve()
    out = Path(out_dir).resolve() if out_dir else done
    out.mkdir(parents=True, exist_ok=True)
    folders = sorted(p for p in done.iterdir() if p.is_dir() and not p.name.startswith("_"))
    header = {"done": str(done), "queue": str(queue), "vanilla_core": str(vanilla_core) if vanilla_core else None,
              "mods": [f.name for f in folders]}
    rows = []
    with Checkpoint(out / CHECKPOINT, header) as checkpoint:
        for number, folder in enumerate(folders, 1):
            started = time.perf_counter()
            state = tree_state(folder, queue / folder.name / "original", queue / folder.name / "working" / "reports")
            cached = checkpoint.get(folder.name)
            if cached is not None and cached.get("state") != state:
                cached = None  # the archive was replaced since the interrupted run judged it (106.3 B10)
            try:
                row = ({key: value for key, value in cached.items() if key != "state"} if cached is not None
                       else audit_done_folder(folder, queue, vanilla_core))
            except OSError as exc:  # a folder another process holds open: report it, go on
                row = {"mod": folder.name, "shipped": "", "verdict": "UNDETERMINED", "notes": [f"ERROR {exc}"[:200]], "roots": []}
            if cached is None:
                checkpoint.add(folder.name, {**row, "state": state})
            rows.append(row)
            if not quiet:
                report(number, len(folders), folder.name, row["verdict"], None if cached is not None else time.perf_counter() - started)
        rows.sort(key=lambda r: (VERDICTS.index(r["verdict"]), r["mod"].lower()))
        counts = {v: sum(1 for r in rows if r["verdict"] == v) for v in VERDICTS}
        result = {"schema_version": 1, "mode": "CONTENT_PARITY", "done": str(done), "counts": counts, "mods": rows}
        atomic_write_json(out / RESULT_JSON, result, indent=2, ensure_ascii=False)
        atomic_write_text(out / RESULT_MD, render_markdown(result))
        checkpoint.finish()
    return result


def render_markdown(result: dict) -> str:
    rows = result["mods"]
    lines = ["# Done/ content parity", "",
             "OFFLINE static comparison of each shipped zip with its `original/`. A live test is not performed here.", "",
             "Counts: " + ", ".join(f"{k} {v}" for k, v in result["counts"].items()) + f" (of {len(rows)} folders).", "",
             "| verdict | mod | shipped | status | MISSING data files | unexplained drops | src/junk/shadow/renamed | backups |",
             "|---|---|---|---|---|---|---|---|"]
    for r in rows:
        if r["verdict"] == "CLEAN":
            continue
        missing = r.get("missing", [])
        shown = "; ".join(missing[:5]) + (f" (+{len(missing) - 5})" if len(missing) > 5 else "")
        drops = "; ".join(f"{k} {len(v)}" for k, v in r.get("unexplained", {}).items()) or "-"
        notes = "".join(f"; graphics/sounds {what}: {len(found)} ({'; '.join(found[:3])}{'; ...' if len(found) > 3 else ''})"
                        for what, found in (("gone", r.get("asset_missing", [])), ("moved", r.get("asset_moved", []))) if found) + (("; " + "; ".join(r["notes"])) if r.get("notes") else "")
        counts = "/".join(str(len(r.get(k, []))) for k in ("src", "junk", "shadow", "renamed"))
        lines.append(f"| {r['verdict']} | {r['mod']} | {r.get('shipped', '')} | {r.get('status', '')[:30]} | {shown or '-'} | "
                     f"{drops}{notes} | {counts} | {len(r.get('baks', []))}+{len(r.get('orphans', []))} |")
    lines += ["", "CLEAN: " + ", ".join(r["mod"] for r in rows if r["verdict"] == "CLEAN"), ""]
    return "\n".join(lines)
